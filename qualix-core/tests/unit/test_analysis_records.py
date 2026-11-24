"""cppcheck and lizard adapters and the shared analysis model: severity, paths, fingerprints,
thresholds, summaries and SQL row projection."""

import pytest

from qualix.reports.analysis import (
    COMPLEXITY,
    STATIC_ANALYSIS,
    finalize_findings,
    finalize_metrics,
    make_code_metrics,
    make_finding,
    make_run,
    normalize_severity,
    summarize_findings,
)
from qualix.reports.store import ReportCodeMetricRow, ReportFindingRow
from qualix_cppcheck import parse_cppcheck_xml
from qualix_lizard import parse_lizard_report
from qualix_lizard.__main__ import main as lizard_main

CPPCHECK_XML = """<?xml version="1.0" encoding="UTF-8"?>
<results version="2">
    <cppcheck version="2.18.3"/>
    <errors>
        <error id="nullPointer" severity="error" msg="Null pointer dereference: p" verbose="v" cwe="476" file0="src/a.c">
            <location file="src/a.c" line="12" column="5" info="Null pointer dereference"/>
            <location file="src/a.c" line="10" column="9" info="Assignment p=NULL"/>
            <symbol>p</symbol>
        </error>
        <error id="constVariablePointer" severity="style" msg="Variable 'ctx' can be const" verbose="v" cwe="398" file0="src/a.c">
            <location file="src/a.c" line="30" column="19"/>
            <symbol>ctx</symbol>
        </error>
        <error id="constVariablePointer" severity="style" msg="Variable 'ctx' can be const" verbose="v" cwe="398" file0="src/a.c">
            <location file="src/a.c" line="40" column="19"/>
            <symbol>ctx</symbol>
        </error>
        <error id="normalCheckLevelMaxBranches" severity="information" msg="Limiting analysis" verbose="v" file0="src/a.c">
            <location file="src/a.c" line="0" column="0"/>
        </error>
        <error id="toomanyconfigs" severity="information" msg="Too many configurations" verbose="v"/>
    </errors>
</results>
"""

EMPTY_CPPCHECK_XML = (
    """<?xml version="1.0"?><results version="2"><cppcheck version="2.18.3"/><errors/></results>"""
)

C_SOURCE = """
int simple(int a) { return a + 1; }

int branchy(int a, int b, int c) {
    if (a) { return 1; }
    if (b) { return 2; }
    if (c) { return 3; }
    for (int i = 0; i < a; i++) { if (i == b) return 4; }
    return 0;
}
"""

GCOVR_FILES = [
    {
        "file": "src/m.c",
        "lines": [
            {"line_number": 2, "function_name": "simple", "count": 5, "branches": []},
            {
                "line_number": 5,
                "function_name": "branchy",
                "count": 1,
                "branches": [{"branchno": 0, "count": 1}, {"branchno": 1, "count": 0}],
            },
            {"line_number": 6, "function_name": "branchy", "count": 0, "branches": []},
        ],
        "functions": [
            {"name": "simple", "lineno": 2, "execution_count": 5},
            {"name": "branchy", "lineno": 4, "execution_count": 1},
        ],
    },
    {
        "file": "src/x.cpp",
        "lines": [
            {"line_number": 3, "function_name": "ns::lonely(int)", "count": 0, "branches": []}
        ],
        "functions": [{"demangled_name": "ns::lonely(int)", "lineno": 3, "execution_count": 0}],
    },
]


# --------------------------------------------------------------------------- adapters


def test_cppcheck_adapter_keeps_tool_severity_cwe_symbol_and_primary_location(tmp_path):
    report = tmp_path / "cppcheck.xml"
    report.write_text(CPPCHECK_XML)
    records = parse_cppcheck_xml(str(report))
    assert records[0] == {
        "record_type": "analysis_run",
        "report_type": STATIC_ANALYSIS,
        "tool": "cppcheck",
        "tool_version": "2.18.3",
        "source_file": str(report),
    }
    null = records[1]
    assert (null["rule_id"], null["severity"], null["tool_severity"], null["category"]) == (
        "nullPointer",
        "error",
        "error",
        "error",
    )
    assert (null["file"], null["line"], null["column"], null["symbol"], null["cwe"]) == (
        "src/a.c",
        12,
        5,
        "p",
        476,
    )
    assert records[2]["severity"] == "note" and records[2]["tool_severity"] == "style"
    assert records[4]["line"] is None  # cppcheck uses line 0 for "no line"
    assert records[5]["file"] is None  # no location at all


def test_cppcheck_adapter_rejects_old_xml_format(tmp_path):
    report = tmp_path / "cppcheck.xml"
    report.write_text(
        '<results><error file="a.c" line="1" id="x" severity="error" msg="m"/></results>'
    )
    with pytest.raises(ValueError, match="xml-version=2"):
        parse_cppcheck_xml(str(report))


def test_lizard_measures_functions_and_files(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "m.c").write_text(C_SOURCE)
    (tmp_path / "src" / "skip_test.c").write_text(C_SOURCE)
    monkeypatch.chdir(tmp_path)
    assert lizard_main(["src", "-x", "*_test.c", "-o", "out/lizard-metrics.json"]) == 0
    raw = parse_lizard_report(str(tmp_path / "out" / "lizard-metrics.json"))
    assert raw[0]["files_analyzed"] == 1
    records = finalize_metrics(
        raw, str(tmp_path), source_root=str(tmp_path), thresholds={"cyclomatic_complexity": 5}
    )
    assert records[0]["tool"] == "lizard" and records[0]["report_type"] == COMPLEXITY
    assert records[0]["thresholds"] == {"cyclomatic_complexity": 5}
    file, simple, branchy = records[1:]
    assert (file["entity_kind"], file["file"], file["cyclomatic_complexity"]) == (
        "file",
        "src/m.c",
        7,
    )
    assert (simple["name"], simple["cyclomatic_complexity"], simple["over_threshold"]) == (
        "simple",
        1,
        False,
    )
    assert (branchy["name"], branchy["cyclomatic_complexity"], branchy["parameter_count"]) == (
        "branchy",
        6,
        3,
    )
    assert branchy["over_threshold"] is True and branchy["max_nesting_depth"] is None


def test_lizard_reports_missing_paths(tmp_path):
    output = tmp_path / "out.json"
    assert lizard_main([str(tmp_path / "nope"), "-o", str(output)]) == 2
    assert not output.exists()


def test_lizard_report_format_is_checked(tmp_path):
    (tmp_path / "other.json").write_text('{"format": "other"}')
    with pytest.raises(ValueError, match="qualix-lizard-report"):
        parse_lizard_report(str(tmp_path / "other.json"))


# --------------------------------------------------------------------------- normalization


def test_findings_paths_exclusions_and_fingerprints(tmp_path):
    base = tmp_path / "repo" / "component"
    base.mkdir(parents=True)
    run = make_run(STATIC_ANALYSIS, "Cppcheck", "2.18", "r.xml")

    def findings(shift):
        return [
            run,
            make_finding(
                "cppcheck",
                "constVariablePointer",
                "ctx const",
                "style",
                file="src/a.c",
                line=30 + shift,
                symbol="ctx",
            ),
            make_finding(
                "cppcheck",
                "constVariablePointer",
                "ctx const",
                "style",
                file="src/a.c",
                line=40 + shift,
                symbol="ctx",
            ),
            make_finding(
                "cppcheck", "normalCheckLevelMaxBranches", "limit", "information", file="src/a.c"
            ),
        ]

    first = finalize_findings(
        findings(0),
        str(base),
        source_root=str(tmp_path / "repo"),
        exclude_rules=["normalCheckLevelMaxBranches"],
    )
    shifted = finalize_findings(
        findings(5),
        str(base),
        source_root=str(tmp_path / "repo"),
        exclude_rules=["normalCheckLevelMaxBranches"],
    )
    assert first[0]["tool"] == "cppcheck" and len(first) == 3
    assert {f["file"] for f in first[1:]} == {"component/src/a.c"}
    # Two identical findings stay distinct; moving code keeps both fingerprints.
    assert first[1]["fingerprint"] != first[2]["fingerprint"]
    assert [f["fingerprint"] for f in first[1:]] == [f["fingerprint"] for f in shifted[1:]]


def test_severity_normalization():
    assert [
        normalize_severity(s) for s in ("error", "Warning", "style", "performance", None, "high")
    ] == ["error", "warning", "note", "note", "note", "error"]


def test_thresholds_are_validated():
    with pytest.raises(ValueError, match="Unknown threshold"):
        finalize_metrics([], ".", thresholds={"complexity": 3})
    with pytest.raises(ValueError, match="Invalid code_metrics"):
        finalize_metrics([make_code_metrics("t", "function", "a.c", nloc=-1)], ".")


def test_summary_ignores_runner_enrichment_keys():
    records = finalize_findings(
        [
            make_run(STATIC_ANALYSIS, "cppcheck", "2", "r.xml"),
            make_finding("cppcheck", "x", "m", "warning", file="/abs/a.c"),
        ],
        "/",
    )
    records[1].update({"action_name": "a", "tags": ["t"], "git": {"commit": "c"}})
    data = summarize_findings(records)
    assert data["findings_summary"] == {"total": 1, "error": 0, "warning": 1, "note": 0}
    assert "tags" not in data["findings"][0] and data["tools"] == [
        {"name": "cppcheck", "version": "2"}
    ]


def test_row_projection_clips_and_ignores_other_types():
    event = {
        "event_id": "e",
        "report_type": STATIC_ANALYSIS,
        "tool": "cppcheck",
        "data": {
            "findings": [
                {
                    "tool": "cppcheck",
                    "rule_id": "r" * 300,
                    "severity": "note",
                    "message": "m" * 5000,
                    "line": 3,
                }
            ]
        },
    }
    [row] = ReportFindingRow.from_event(event)
    assert (
        len(row.rule_id) == 255
        and len(row.message) == 2048
        and row.line_no == 3
        and row.file is None
    )
    assert ReportCodeMetricRow.from_event(event) == []
    assert ReportFindingRow.from_event({**event, "report_type": "unit_test"}) == []


def test_gcov_function_coverage_handles_c_and_cpp_names():
    from qualix_gcov.parser import function_coverage

    simple, branchy = function_coverage(GCOVR_FILES[0])
    assert simple == {
        "name": "simple",
        "start_line": 2,
        "execution_count": 5,
        "lines_total": 1,
        "lines_covered": 1,
        "branches_total": 0,
        "branches_covered": 0,
    }
    assert (
        branchy["lines_total"],
        branchy["lines_covered"],
        branchy["branches_total"],
        branchy["branches_covered"],
    ) == (2, 1, 2, 1)
    [lonely] = function_coverage(GCOVR_FILES[1])
    assert (lonely["name"], lonely["execution_count"], lonely["lines_covered"]) == (
        "ns::lonely(int)",
        0,
        0,
    )
