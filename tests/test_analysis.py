"""cppcheck and lizard extensions, the shared analysis model, runner events, SQL tables and views."""

import json
import os
import uuid

import pytest
from sqlalchemy import text

import qualix_cppcheck
import qualix_lizard
from qualix.core.config import ActionConfig
from qualix.core.runner import ActionRunner
from qualix.plugins.base import ExtensionRegistry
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
from qualix.reports.store import (
    ReportCodeMetricRow,
    ReportEventRow,
    ReportFindingRow,
    SqlReportStore,
)
from qualix.plugins.analysis import FindingsParseAction
from qualix_cppcheck import CppcheckParseAction, parse_cppcheck_xml
from qualix_lizard import LizardAnalyzeAction, parse_lizard_report

BACKENDS = ["sqlite"] + [
    name for name, env in (("mariadb", "QUALIX_TEST_MARIADB_URL"), ("postgres", "QUALIX_TEST_POSTGRES_URL"))
    if os.environ.get(env)
]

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

EMPTY_CPPCHECK_XML = """<?xml version="1.0"?><results version="2"><cppcheck version="2.18.3"/><errors/></results>"""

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


@pytest.fixture
def registry():
    registry = ExtensionRegistry()
    qualix_cppcheck.setup(registry)
    qualix_lizard.setup(registry)
    return registry


@pytest.fixture(params=BACKENDS)
def db_url(request, tmp_path):
    if request.param == "sqlite":
        return f"sqlite:///{tmp_path / 'reports.db'}"
    return os.environ[{"mariadb": "QUALIX_TEST_MARIADB_URL", "postgres": "QUALIX_TEST_POSTGRES_URL"}[request.param]]


@pytest.fixture
def project(db_url):
    name = "test-" + uuid.uuid4().hex[:12]
    yield name
    store = SqlReportStore(db_url)
    store.create_schema()
    with store.engine.begin() as connection:
        for table in ("report_test_cases", "report_findings", "report_code_metrics", "report_coverage"):
            connection.execute(text(
                f"DELETE FROM {table} WHERE event_id IN "
                "(SELECT event_id FROM report_events WHERE project = :p)"), {"p": name})
        connection.execute(text("DELETE FROM report_events WHERE project = :p"), {"p": name})
    store.engine.dispose()


def _rows(url, query, **params):
    store = SqlReportStore(url)
    store.create_schema()
    with store.engine.connect() as connection:
        return [dict(row._mapping) for row in connection.execute(text(query), params)]


# --------------------------------------------------------------------------- adapters


def test_cppcheck_adapter_keeps_tool_severity_cwe_symbol_and_primary_location(tmp_path):
    report = tmp_path / "cppcheck.xml"
    report.write_text(CPPCHECK_XML)
    records = parse_cppcheck_xml(str(report))
    assert records[0] == {
        "record_type": "analysis_run", "report_type": STATIC_ANALYSIS, "tool": "cppcheck",
        "tool_version": "2.18.3", "source_file": str(report),
    }
    null = records[1]
    assert (null["rule_id"], null["severity"], null["tool_severity"], null["category"]) == (
        "nullPointer", "error", "error", "error")
    assert (null["file"], null["line"], null["column"], null["symbol"], null["cwe"]) == ("src/a.c", 12, 5, "p", 476)
    assert records[2]["severity"] == "note" and records[2]["tool_severity"] == "style"
    assert records[4]["line"] is None  # cppcheck uses line 0 for "no line"
    assert records[5]["file"] is None  # no location at all


def test_cppcheck_adapter_rejects_old_xml_format(tmp_path):
    report = tmp_path / "cppcheck.xml"
    report.write_text('<results><error file="a.c" line="1" id="x" severity="error" msg="m"/></results>')
    with pytest.raises(ValueError, match="xml-version=2"):
        parse_cppcheck_xml(str(report))


def test_lizard_measures_functions_and_files(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "m.c").write_text(C_SOURCE)
    (tmp_path / "src" / "skip_test.c").write_text(C_SOURCE)
    action = LizardAnalyzeAction("cx", {
        "working_directory": str(tmp_path), "output_directory": str(tmp_path / "out"),
        "paths": ["src"], "exclude": ["*_test.c"], "thresholds": {"cyclomatic_complexity": 5},
        "source_root": str(tmp_path),
    })
    assert action.validate_config()
    result = action.execute(str(tmp_path), "unused")
    assert result["status"] == "success" and result["files"] == 1
    records = action.parse_results("unused")
    assert records[0]["tool"] == "lizard" and records[0]["thresholds"] == {"cyclomatic_complexity": 5}
    file, simple, branchy = records[1:]
    assert (file["entity_kind"], file["file"], file["cyclomatic_complexity"]) == ("file", "src/m.c", 7)
    assert (simple["name"], simple["cyclomatic_complexity"], simple["over_threshold"]) == ("simple", 1, False)
    assert (branchy["name"], branchy["cyclomatic_complexity"], branchy["parameter_count"]) == ("branchy", 6, 3)
    assert branchy["over_threshold"] is True and branchy["max_nesting_depth"] is None


def test_lizard_reports_missing_paths(tmp_path):
    action = LizardAnalyzeAction("cx", {"working_directory": str(tmp_path), "output_directory": str(tmp_path), "paths": ["nope"]})
    assert action.execute(str(tmp_path), str(tmp_path))["status"] == "error"


def test_lizard_report_format_is_checked(tmp_path):
    (tmp_path / "other.json").write_text('{"format": "other"}')
    with pytest.raises(ValueError, match="qualix-lizard-report"):
        parse_lizard_report(str(tmp_path / "other.json"))


def test_missing_report_fails_instead_of_looking_clean(tmp_path):
    action = CppcheckParseAction("sa", {"output_directory": str(tmp_path), "report_pattern": "cppcheck.xml"})
    with pytest.raises(FileNotFoundError):
        action.parse_results(str(tmp_path))


# --------------------------------------------------------------------------- normalization


def test_findings_paths_exclusions_and_fingerprints(tmp_path):
    base = tmp_path / "repo" / "component"
    base.mkdir(parents=True)
    run = make_run(STATIC_ANALYSIS, "Cppcheck", "2.18", "r.xml")

    def findings(shift):
        return [
            run,
            make_finding("cppcheck", "constVariablePointer", "ctx const", "style", file="src/a.c", line=30 + shift, symbol="ctx"),
            make_finding("cppcheck", "constVariablePointer", "ctx const", "style", file="src/a.c", line=40 + shift, symbol="ctx"),
            make_finding("cppcheck", "normalCheckLevelMaxBranches", "limit", "information", file="src/a.c"),
        ]

    first = finalize_findings(findings(0), str(base), source_root=str(tmp_path / "repo"),
                              exclude_rules=["normalCheckLevelMaxBranches"])
    shifted = finalize_findings(findings(5), str(base), source_root=str(tmp_path / "repo"),
                                exclude_rules=["normalCheckLevelMaxBranches"])
    assert first[0]["tool"] == "cppcheck" and len(first) == 3
    assert {f["file"] for f in first[1:]} == {"component/src/a.c"}
    # Two identical findings stay distinct; moving code keeps both fingerprints.
    assert first[1]["fingerprint"] != first[2]["fingerprint"]
    assert [f["fingerprint"] for f in first[1:]] == [f["fingerprint"] for f in shifted[1:]]


def test_severity_normalization():
    assert [normalize_severity(s) for s in ("error", "Warning", "style", "performance", None, "high")] == [
        "error", "warning", "note", "note", "note", "error"]


def test_thresholds_are_validated():
    with pytest.raises(ValueError, match="Unknown threshold"):
        finalize_metrics([], ".", thresholds={"complexity": 3})
    with pytest.raises(ValueError, match="Invalid code_metrics"):
        finalize_metrics([make_code_metrics("t", "function", "a.c", nloc=-1)], ".")


def test_summary_ignores_runner_enrichment_keys():
    records = finalize_findings([
        make_run(STATIC_ANALYSIS, "cppcheck", "2", "r.xml"),
        make_finding("cppcheck", "x", "m", "warning", file="/abs/a.c"),
    ], "/")
    records[1].update({"action_name": "a", "tags": ["t"], "git": {"commit": "c"}})
    data = summarize_findings(records)
    assert data["findings_summary"] == {"total": 1, "error": 0, "warning": 1, "note": 0}
    assert "tags" not in data["findings"][0] and data["tools"] == [{"name": "cppcheck", "version": "2"}]


# --------------------------------------------------------------------------- runner + store


def _actions(tmp_path, db_url, report=CPPCHECK_XML):
    src = tmp_path / "comp" / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "m.c").write_text(C_SOURCE)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    (out / "cppcheck.xml").write_text(report)
    common = {"append_report_file": str(tmp_path / "reports.json"), "report_store_url": db_url,
              "working_directory": str(tmp_path / "comp"), "source_root": str(tmp_path)}
    static = ActionConfig(name="comp-static-analysis", extension="cppcheck:parse",
                          metadata={"component": "comp"}, config={
                              **common, "output_directory": str(out), "report_pattern": "cppcheck.xml",
                              "exclude_rules": ["normalCheckLevelMaxBranches", "toomanyconfigs"]})
    complexity = ActionConfig(name="comp-complexity", extension="lizard:analyze",
                              metadata={"component": "comp"}, config={
                                  **common, "output_directory": str(tmp_path / "lizard"), "paths": ["src"],
                                  "thresholds": {"cyclomatic_complexity": 5}})
    return static, complexity


def test_runner_stores_analysis_events_rows_and_views(db_url, project, tmp_path, registry):
    runner = ActionRunner()
    runner.registry = registry
    static, complexity = _actions(tmp_path, db_url)
    assert runner.run_action(static, project, "comp")["status"] == "success"
    assert runner.run_action(complexity, project, "comp")["status"] == "success"

    events = json.loads((tmp_path / "reports.json").read_text())["reports"]
    assert SqlReportStore(db_url).load(project) == events
    sa, cx = events
    assert (sa["report_type"], sa["tool"], sa["module"]) == (STATIC_ANALYSIS, "cppcheck", "comp-static-analysis")
    assert sa["data"]["findings_summary"] == {"total": 3, "error": 1, "warning": 0, "note": 2}
    assert sa["raw_reports"][0]["name"] == "cppcheck.xml"
    assert (tmp_path / sa["raw_reports"][0]["path"]).exists()
    assert (cx["report_type"], cx["tool"]) == (COMPLEXITY, "lizard")
    assert cx["data"]["summary"]["functions"] == 2 and cx["data"]["summary"]["functions_over_threshold"] == 1

    findings = _rows(db_url, "SELECT * FROM findings_flat WHERE project = :p ORDER BY line_no", p=project)
    assert [(f["rule_id"], f["severity"], f["file"], f["line_no"]) for f in findings] == [
        ("nullPointer", "error", "comp/src/a.c", 12),
        ("constVariablePointer", "note", "comp/src/a.c", 30),
        ("constVariablePointer", "note", "comp/src/a.c", 40),
    ]
    assert findings[0]["component"] == "comp" and findings[0]["cwe"] == 476
    metrics = _rows(db_url, "SELECT * FROM code_metrics_flat WHERE project = :p AND entity_kind = 'function' "
                            "ORDER BY start_line", p=project)
    assert [(m["name"], m["cyclomatic_complexity"], bool(m["over_threshold"])) for m in metrics] == [
        ("simple", 1, False), ("branchy", 6, True)]

    [daily] = _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project)
    assert daily["analysis_status"] == "ERRORS"
    assert (daily["findings_total"], daily["findings_error"], daily["findings_note"]) == (3, 1, 2)
    assert (daily["functions_total"], daily["files_total"], daily["ccn_max"]) == (2, 1, 6)
    assert daily["ccn_avg"] == pytest.approx(3.5)
    assert daily["findings_per_kloc"] == pytest.approx(1000 * 3 / daily["nloc_total"])
    # Analysis modules never appear in the test/coverage dashboard view.
    assert _rows(db_url, "SELECT * FROM component_daily WHERE project = :p", p=project) == []


class ClangTidyStandIn(FindingsParseAction):
    """What a future qualix_clang extension would look like: it only translates its tool's
    report into the shared finding records."""

    default_report_pattern = "clang-tidy.txt"

    @property
    def plugin_type(self):
        return "clang:tidy"

    def parse_report(self, path):
        records = [make_run(STATIC_ANALYSIS, "clang-tidy", "21.0.0", path)]
        for line in open(path).read().splitlines():  # "file:line:col: level: message [check]"
            file, line_no, column, level, rest = line.split(":", 4)
            message, check = rest.rsplit(" [", 1)
            records.append(make_finding("clang-tidy", check.rstrip("]"), message.strip(),
                                        tool_severity=level.strip(), file=file, line=line_no,
                                        column=column, category=check.split("-", 1)[0]))
        return records


def test_another_analyzer_shares_findings_tables_and_views(db_url, project, tmp_path, registry):
    registry.register_action("clang", "tidy", ClangTidyStandIn)
    runner = ActionRunner()
    runner.registry = registry
    static, _ = _actions(tmp_path, db_url)
    (tmp_path / "out" / "clang-tidy.txt").write_text(
        "src/m.c:5:9: warning: use of a moved value [bugprone-use-after-move]\n")
    clang = ActionConfig(name="comp-clang-tidy", extension="clang:tidy", metadata={"component": "comp"},
                         config={**static.config, "report_pattern": "clang-tidy.txt"})
    assert runner.run_action(static, project, "comp")["status"] == "success"
    assert runner.run_action(clang, project, "comp")["status"] == "success"
    by_tool = _rows(db_url, "SELECT tool, severity, category, COUNT(*) AS n FROM findings_flat "
                            "WHERE project = :p GROUP BY tool, severity, category ORDER BY tool, severity",
                    p=project)
    assert [(r["tool"], r["severity"], r["category"], r["n"]) for r in by_tool] == [
        ("clang-tidy", "warning", "bugprone", 1),
        ("cppcheck", "error", "error", 1),
        ("cppcheck", "note", "style", 2),
    ]
    [daily] = _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project)
    assert (daily["static_analysis_modules"], daily["findings_total"], daily["findings_warning"]) == (2, 4, 1)


def test_clean_run_is_recorded_and_latest_run_wins(db_url, project, tmp_path, registry):
    runner = ActionRunner()
    runner.registry = registry
    static, _ = _actions(tmp_path, db_url)
    assert runner.run_action(static, project, "comp")["status"] == "success"
    (tmp_path / "out" / "cppcheck.xml").write_text(EMPTY_CPPCHECK_XML)
    assert runner.run_action(static, project, "comp")["status"] == "success"
    events = _rows(db_url, "SELECT * FROM analysis_events_flat WHERE project = :p ORDER BY reported_at", p=project)
    assert [e["findings_total"] for e in events] == [3, 0]
    [daily] = _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project)
    assert (daily["analysis_status"], daily["findings_total"], daily["findings_per_kloc"]) == ("CLEAN", 0, None)


def test_notes_only_status(db_url, project, tmp_path, registry):
    runner = ActionRunner()
    runner.registry = registry
    style_only = CPPCHECK_XML.replace('severity="error"', 'severity="style"')
    static, _ = _actions(tmp_path, db_url, report=style_only)
    assert runner.run_action(static, project, "comp")["status"] == "success"
    [daily] = _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project)
    assert (daily["analysis_status"], daily["findings_note"], daily["findings_per_kloc"]) == ("NOTES", 3, None)


def test_blocked_analysis_does_not_touch_test_dashboard(db_url, project, tmp_path, registry):
    runner = ActionRunner()
    runner.registry = registry
    static, _ = _actions(tmp_path, db_url)
    runner.outcomes[("comp", "comp-build")] = {"status": "failed"}
    blocked = static.model_copy(update={"depends": ["comp-build"]})
    assert runner.run_action(blocked, project, "comp")["status"] == "skipped"
    [event] = SqlReportStore(db_url).load(project)
    assert event["data"] == {"blocked_report_type": STATIC_ANALYSIS, "blocked_by": ["comp-build"]}
    [daily] = _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project)
    assert (daily["analysis_status"], daily["blocked_modules"]) == ("BLOCKED", 1)
    assert _rows(db_url, "SELECT * FROM component_daily WHERE project = :p", p=project) == []


def test_confluence_ignores_analysis_events(db_url, project, tmp_path, registry):
    from qualix_confluence.reports import load_reports, load_store

    runner = ActionRunner()
    runner.registry = registry
    static, complexity = _actions(tmp_path, db_url)
    runner.run_action(static, project, "comp")
    runner.run_action(complexity, project, "comp")
    runner.outcomes[("comp", "comp-build")] = {"status": "failed"}
    runner.run_action(static.model_copy(update={"depends": ["comp-build"]}), project, "comp")
    assert len(SqlReportStore(db_url).load(project)) == 3
    assert load_store(db_url, project) == []
    assert load_reports(str(tmp_path / "reports.json"), project) == []


def test_analysis_tables_are_backfilled_for_existing_events(tmp_path, registry):
    runner = ActionRunner()
    runner.registry = registry
    static, complexity = _actions(tmp_path, f"sqlite:///{tmp_path / 'unused.db'}")
    static.config.pop("report_store_url")
    complexity.config.pop("report_store_url")
    runner.run_action(static, "p", "comp")
    runner.run_action(complexity, "p", "comp")
    events = json.loads((tmp_path / "reports.json").read_text())["reports"]

    url = f"sqlite:///{tmp_path / 'old.db'}"
    old = SqlReportStore(url)
    from sqlmodel import Session, SQLModel
    SQLModel.metadata.create_all(old.engine, tables=[ReportEventRow.__table__])  # pre-analysis schema
    with Session(old.engine) as session:
        session.add_all([ReportEventRow.from_event(event) for event in events])
        session.commit()
    store = SqlReportStore(url)
    store.create_schema()
    store.create_schema()  # idempotent
    with store.engine.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM report_findings")).scalar() == 3
        assert connection.execute(text("SELECT COUNT(*) FROM report_code_metrics")).scalar() == 3


def test_row_projection_clips_and_ignores_other_types():
    event = {"event_id": "e", "report_type": STATIC_ANALYSIS, "tool": "cppcheck", "data": {"findings": [
        {"tool": "cppcheck", "rule_id": "r" * 300, "severity": "note", "message": "m" * 5000, "line": 3}]}}
    [row] = ReportFindingRow.from_event(event)
    assert len(row.rule_id) == 255 and len(row.message) == 2048 and row.line_no == 3 and row.file is None
    assert ReportCodeMetricRow.from_event(event) == []
    assert ReportFindingRow.from_event({**event, "report_type": "unit_test"}) == []


DRILL_XML = """<?xml version="1.0"?><results version="2"><cppcheck version="2.18.3"/><errors>
<error id="uninitvar" severity="warning" msg="Uninitialized variable: i"><location file="src/m.c" line="5" column="9"/></error>
<error id="constParameter" severity="style" msg="Parameter 'a' can be const"><location file="src/m.c" line="2" column="5"/></error>
<error id="unusedStructMember" severity="style" msg="Unused member"><location file="src/m.c" line="11" column="1"/></error>
<error id="nullPointer" severity="error" msg="Null pointer"><location file="src/m.h" line="3" column="1"/></error>
</errors></results>"""


def test_drill_down_component_file_function_finding(db_url, project, tmp_path, registry):
    runner = ActionRunner()
    runner.registry = registry
    static, complexity = _actions(tmp_path, db_url, report=DRILL_XML)
    assert runner.run_action(static, project, "comp")["status"] == "success"
    assert runner.run_action(complexity, project, "comp")["status"] == "success"
    [component] = _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project)
    day = str(component["report_day"])
    assert component["component_key"] == f"{project}|comp|{day}"

    files = {r["file"]: r for r in _rows(db_url, "SELECT * FROM file_analysis_daily WHERE project = :p", p=project)}
    source, header = files["comp/src/m.c"], files["comp/src/m.h"]
    assert source["file_key"] == f"{project}|comp|{day}|comp/src/m.c"
    assert source["file_id"] == f"{project}|comp|comp/src/m.c"
    assert source["component_key"] == component["component_key"]
    assert (source["functions_total"], source["ccn_max"], source["findings_total"], source["findings_warning"]) == (2, 6, 3, 1)
    assert source["findings_per_kloc"] == pytest.approx(1000 * 3 / source["nloc"])
    # A file with findings but no metrics still appears (no FULL OUTER JOIN needed).
    assert (header["nloc"], header["functions_total"], header["findings_error"]) == (None, None, 1)

    functions = {r["name"]: r for r in _rows(
        db_url, "SELECT * FROM function_analysis_daily WHERE project = :p", p=project)}
    assert (functions["branchy"]["findings_total"], functions["branchy"]["findings_warning"]) == (1, 1)
    assert (functions["simple"]["findings_total"], functions["simple"]["findings_note"]) == (1, 1)
    assert functions["branchy"]["file_key"] == source["file_key"]
    assert functions["branchy"]["function_id"].startswith(f"{project}|comp|comp/src/m.c|branchy(")

    findings = {r["line_no"]: r for r in _rows(db_url, "SELECT * FROM findings_daily WHERE project = :p", p=project)
                if r["file"] == "comp/src/m.c"}
    assert findings[5]["function_name"] == "branchy"
    assert findings[5]["function_key"] == functions["branchy"]["function_key"]
    assert findings[11]["function_name"] is None and findings[11]["function_key"] is None
    assert findings[11]["file_key"] == source["file_key"]


def test_function_findings_are_null_without_static_analysis(db_url, project, tmp_path, registry):
    runner = ActionRunner()
    runner.registry = registry
    _, complexity = _actions(tmp_path, db_url)
    assert runner.run_action(complexity, project, "comp")["status"] == "success"
    rows = _rows(db_url, "SELECT name, findings_total FROM function_analysis_daily WHERE project = :p", p=project)
    assert sorted(rows, key=lambda r: r["name"]) == [
        {"name": "branchy", "findings_total": None}, {"name": "simple", "findings_total": None}]
    [file] = _rows(db_url, "SELECT findings_total, findings_per_kloc FROM file_analysis_daily WHERE project = :p", p=project)
    assert file == {"findings_total": None, "findings_per_kloc": None}


GCOVR_JSON = {
    "gcovr/format_version": "0.14",
    "files": [
        {"file": "src/m.c",
         "lines": [
             {"line_number": 2, "function_name": "simple", "count": 5, "branches": []},
             {"line_number": 5, "function_name": "branchy", "count": 1,
              "branches": [{"branchno": 0, "count": 1}, {"branchno": 1, "count": 0}]},
             {"line_number": 6, "function_name": "branchy", "count": 0, "branches": []},
         ],
         "functions": [{"name": "simple", "lineno": 2, "execution_count": 5},
                       {"name": "branchy", "lineno": 4, "execution_count": 1}]},
        {"file": "src/x.cpp",
         "lines": [{"line_number": 3, "function_name": "ns::lonely(int)", "count": 0, "branches": []}],
         "functions": [{"demangled_name": "ns::lonely(int)", "lineno": 3, "execution_count": 0}]},
    ],
}


def _coverage_action(tmp_path, db_url):
    out = tmp_path / "cov"
    out.mkdir(exist_ok=True)
    (out / "coverage.json").write_text(json.dumps(GCOVR_JSON))
    return ActionConfig(name="comp-coverage", extension="gcov:parse", metadata={"component": "comp"}, config={
        "output_directory": str(out), "report_pattern": "coverage.json",
        "working_directory": str(tmp_path / "comp" / "tests"), "coverage_root": str(tmp_path / "comp"),
        "source_root": str(tmp_path), "append_report_file": str(tmp_path / "reports.json"),
        "report_store_url": db_url})


def test_gcov_function_coverage_handles_c_and_cpp_names():
    from qualix_gcov.gcov_actions import function_coverage

    simple, branchy = function_coverage(GCOVR_JSON["files"][0])
    assert simple == {"name": "simple", "start_line": 2, "execution_count": 5, "lines_total": 1,
                      "lines_covered": 1, "branches_total": 0, "branches_covered": 0}
    assert (branchy["lines_total"], branchy["lines_covered"], branchy["branches_total"], branchy["branches_covered"]) == (2, 1, 2, 1)
    [lonely] = function_coverage(GCOVR_JSON["files"][1])
    assert (lonely["name"], lonely["execution_count"], lonely["lines_covered"]) == ("ns::lonely(int)", 0, 0)


def test_coverage_by_component_file_and_function(db_url, project, tmp_path, registry):
    import qualix_gcov

    qualix_gcov.setup(registry)
    runner = ActionRunner()
    runner.registry = registry
    static, complexity = _actions(tmp_path, db_url, report=DRILL_XML)
    (tmp_path / "comp" / "tests").mkdir()
    for action in (static, complexity, _coverage_action(tmp_path, db_url)):
        assert runner.run_action(action, project, "comp")["status"] == "success"

    event = SqlReportStore(db_url).load(project)[-1]
    assert event["data"]["counts"]["lines_total"] == 4  # component totals unchanged
    assert [f["file"] for f in event["data"]["files"]] == ["comp/src/m.c", "comp/src/x.cpp"]

    [component] = _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project)
    assert (component["coverage_modules"], component["line_coverage_pct"]) == (1, 50.0)
    assert component["branch_coverage_pct"] == 50.0 and component["analysis_status"] == "ERRORS"

    files = {r["file"]: r for r in _rows(db_url, "SELECT * FROM file_analysis_daily WHERE project = :p", p=project)}
    source = files["comp/src/m.c"]
    assert (source["coverage_lines_total"], source["coverage_lines_covered"]) == (3, 2)
    assert source["line_coverage_pct"] == pytest.approx(200 / 3) and source["ccn_max"] == 6
    assert source["coverage_functions_total"] == 2 and source["function_coverage_pct"] == 100.0
    # A file only the coverage tool saw still appears.
    assert (files["comp/src/x.cpp"]["nloc"], files["comp/src/x.cpp"]["line_coverage_pct"]) == (None, 0.0)

    functions = {r["name"]: r for r in _rows(
        db_url, "SELECT * FROM function_analysis_daily WHERE project = :p", p=project)}
    simple, branchy, lonely = functions["simple"], functions["branchy"], functions["ns::lonely(int)"]
    assert (simple["execution_count"], simple["line_coverage_pct"], simple["crap_score"]) == (5, 100.0, 1.0)
    assert branchy["line_coverage_pct"] == 50.0 and branchy["branch_coverage_pct"] == 50.0
    assert branchy["crap_score"] == pytest.approx(6 * 6 * 0.5 ** 3 + 6)
    assert branchy["findings_total"] == 1 and branchy["cyclomatic_complexity"] == 6
    # Measured by coverage only: no metrics, still listed with its keys.
    assert (lonely["metric_id"], lonely["cyclomatic_complexity"], lonely["line_coverage_pct"]) == (None, None, 0.0)
    assert lonely["file_key"] == files["comp/src/x.cpp"]["file_key"]
    assert lonely["component_key"] == component["component_key"]

    rows = _rows(db_url, "SELECT entity_kind, COUNT(*) AS n FROM coverage_flat WHERE project = :p "
                         "GROUP BY entity_kind ORDER BY entity_kind", p=project)
    assert [(r["entity_kind"], r["n"]) for r in rows] == [("file", 2), ("function", 3)]


def test_coverage_only_day_has_component_row(db_url, project, tmp_path, registry):
    import qualix_gcov

    qualix_gcov.setup(registry)
    runner = ActionRunner()
    runner.registry = registry
    (tmp_path / "comp" / "tests").mkdir(parents=True)
    assert runner.run_action(_coverage_action(tmp_path, db_url), project, "comp")["status"] == "success"
    [component] = _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project)
    assert (component["analysis_status"], component["findings_total"], component["line_coverage_pct"]) == (
        "NOT RUN", None, 50.0)
    functions = _rows(db_url, "SELECT name, crap_score FROM function_analysis_daily WHERE project = :p", p=project)
    assert sorted(f["name"] for f in functions) == ["branchy", "ns::lonely(int)", "simple"]
