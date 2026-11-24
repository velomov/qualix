"""cppcheck, lizard and gcov tasks run by the engine: events, SQL rows and the analysis views."""

import json
import textwrap

import pytest
from sqlalchemy import text

from qualix.reports.analysis import COMPLEXITY, STATIC_ANALYSIS
from qualix.reports.store import ReportEventRow, SqlReportStore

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


DRILL_XML = """<?xml version="1.0"?><results version="2"><cppcheck version="2.18.3"/><errors>
<error id="uninitvar" severity="warning" msg="Uninitialized variable: i"><location file="src/m.c" line="5" column="9"/></error>
<error id="constParameter" severity="style" msg="Parameter 'a' can be const"><location file="src/m.c" line="2" column="5"/></error>
<error id="unusedStructMember" severity="style" msg="Unused member"><location file="src/m.c" line="11" column="1"/></error>
<error id="nullPointer" severity="error" msg="Null pointer"><location file="src/m.h" line="3" column="1"/></error>
</errors></results>"""


def _rows(url, query, **params):
    store = SqlReportStore(url)
    store.create_schema()
    with store.engine.connect() as connection:
        return [dict(row._mapping) for row in connection.execute(text(query), params)]


CLANG_PLUGIN = '''
from qualix.api import FindingsParser
from qualix.api.records import STATIC_ANALYSIS, make_finding, make_run


class ClangTidyStandIn(FindingsParser):
    """What a future qualix_clang extension would look like: it only translates its tool's
    report into the shared finding records."""

    name = "clang-tidy"
    default_files = ["clang-tidy.txt"]

    def parse_report(self, path, options):
        records = [make_run(STATIC_ANALYSIS, "clang-tidy", "21.0.0", path)]
        for line in open(path).read().splitlines():  # "file:line:col: level: message [check]"
            file, line_no, column, level, rest = line.split(":", 4)
            message, check = rest.rsplit(" [", 1)
            records.append(make_finding("clang-tidy", check.rstrip("]"), message.strip(),
                                        tool_severity=level.strip(), file=file, line=line_no,
                                        column=column, category=check.split("-", 1)[0]))
        return records


def setup(app):
    app.add_parser(ClangTidyStandIn)
'''


def _config(
    workspace,
    tmp_path,
    project,
    db_url,
    report=CPPCHECK_XML,
    plugins=(),
    extra_tasks=None,
    static_extra=None,
):
    """The old cppcheck + lizard actions as tasks of a workspace configuration."""
    src = tmp_path / "comp" / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "m.c").write_text(C_SOURCE)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    (out / "cppcheck.xml").write_text(report)
    sinks = {"history": {"use": "store", "target": str(tmp_path / "reports.json")}}
    if db_url:
        sinks["db"] = {"use": "store", "target": db_url}
    tasks = {
        "comp-static-analysis": {
            "cwd": str(tmp_path / "comp"),
            "metadata": {"component": "comp"},
            "parse": {
                "with": "cppcheck",
                "files": str(out / "cppcheck.xml"),
                "source_root": str(tmp_path),
                "exclude_rules": ["normalCheckLevelMaxBranches", "toomanyconfigs"],
            },
            **(static_extra or {}),
        },
        "comp-complexity": {
            "run": "${python} -m qualix_lizard src -o ../lizard/lizard-metrics.json",
            "cwd": str(tmp_path / "comp"),
            "metadata": {"component": "comp"},
            "parse": {
                "with": "lizard",
                "files": str(tmp_path / "lizard" / "lizard-metrics.json"),
                "source_root": str(tmp_path),
                "thresholds": {"cyclomatic_complexity": 5},
            },
        },
        **(extra_tasks or {}),
    }
    return workspace.config(
        {
            "project": project,
            "plugins": ["qualix_cppcheck", "qualix_lizard", *plugins],
            "archive_dir": str(tmp_path),
            "sinks": sinks,
            "tasks": tasks,
        }
    )


def _run(workspace, config, *tasks):
    _, outcomes, _ = workspace.run(config, tasks)
    return outcomes


def _ok(workspace, config, task):
    outcome = _run(workspace, config, task)[task]
    assert outcome.status == "success", outcome.message
    return outcome


# --------------------------------------------------------------------------- runner + store


def test_missing_report_fails_instead_of_looking_clean(workspace, tmp_path):
    config = _config(workspace, tmp_path, "p", None)
    (tmp_path / "out" / "cppcheck.xml").unlink()
    assert _run(workspace, config, "comp-static-analysis")["comp-static-analysis"].status == "error"


def test_runner_stores_analysis_events_rows_and_views(db_url, project, workspace, tmp_path):
    config = _config(workspace, tmp_path, project, db_url)
    _ok(workspace, config, "comp-static-analysis")
    _ok(workspace, config, "comp-complexity")

    events = json.loads((tmp_path / "reports.json").read_text())["reports"]
    assert SqlReportStore(db_url).load(project) == events
    sa, cx = events
    assert (sa["report_type"], sa["tool"], sa["module"]) == (
        STATIC_ANALYSIS,
        "cppcheck",
        "comp-static-analysis",
    )
    assert sa["component"] == "comp"
    assert sa["data"]["findings_summary"] == {"total": 3, "error": 1, "warning": 0, "note": 2}
    assert sa["raw_reports"][0]["name"] == "cppcheck.xml"
    assert (tmp_path / sa["raw_reports"][0]["path"]).exists()
    assert (cx["report_type"], cx["tool"]) == (COMPLEXITY, "lizard")
    assert (
        cx["data"]["summary"]["functions"] == 2
        and cx["data"]["summary"]["functions_over_threshold"] == 1
    )

    findings = _rows(
        db_url, "SELECT * FROM findings_flat WHERE project = :p ORDER BY line_no", p=project
    )
    assert [(f["rule_id"], f["severity"], f["file"], f["line_no"]) for f in findings] == [
        ("nullPointer", "error", "comp/src/a.c", 12),
        ("constVariablePointer", "note", "comp/src/a.c", 30),
        ("constVariablePointer", "note", "comp/src/a.c", 40),
    ]
    assert findings[0]["component"] == "comp" and findings[0]["cwe"] == 476
    metrics = _rows(
        db_url,
        "SELECT * FROM code_metrics_flat WHERE project = :p AND entity_kind = 'function' "
        "ORDER BY start_line",
        p=project,
    )
    assert [
        (m["name"], m["cyclomatic_complexity"], bool(m["over_threshold"])) for m in metrics
    ] == [("simple", 1, False), ("branchy", 6, True)]

    [daily] = _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project)
    assert daily["analysis_status"] == "ERRORS"
    assert (daily["findings_total"], daily["findings_error"], daily["findings_note"]) == (3, 1, 2)
    assert (daily["functions_total"], daily["files_total"], daily["ccn_max"]) == (2, 1, 6)
    assert daily["ccn_avg"] == pytest.approx(3.5)
    assert daily["findings_per_kloc"] == pytest.approx(1000 * 3 / daily["nloc_total"])
    # Analysis modules never appear in the test/coverage dashboard view.
    assert _rows(db_url, "SELECT * FROM component_daily WHERE project = :p", p=project) == []


def test_another_analyzer_shares_findings_tables_and_views(db_url, project, workspace, tmp_path):
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "clang.py").write_text(textwrap.dedent(CLANG_PLUGIN))
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "clang-tidy.txt").write_text(
        "src/m.c:5:9: warning: use of a moved value [bugprone-use-after-move]\n"
    )
    config = _config(
        workspace,
        tmp_path,
        project,
        db_url,
        plugins=["tools/clang.py"],
        extra_tasks={
            "comp-clang-tidy": {
                "cwd": str(tmp_path / "comp"),
                "metadata": {"component": "comp"},
                "parse": {
                    "with": "clang-tidy",
                    "files": str(tmp_path / "out" / "clang-tidy.txt"),
                    "source_root": str(tmp_path),
                },
            }
        },
    )
    _ok(workspace, config, "comp-static-analysis")
    _ok(workspace, config, "comp-clang-tidy")
    by_tool = _rows(
        db_url,
        "SELECT tool, severity, category, COUNT(*) AS n FROM findings_flat "
        "WHERE project = :p GROUP BY tool, severity, category ORDER BY tool, severity",
        p=project,
    )
    assert [(r["tool"], r["severity"], r["category"], r["n"]) for r in by_tool] == [
        ("clang-tidy", "warning", "bugprone", 1),
        ("cppcheck", "error", "error", 1),
        ("cppcheck", "note", "style", 2),
    ]
    [daily] = _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project)
    assert (
        daily["static_analysis_modules"],
        daily["findings_total"],
        daily["findings_warning"],
    ) == (2, 4, 1)


def test_clean_run_is_recorded_and_latest_run_wins(db_url, project, workspace, tmp_path):
    config = _config(workspace, tmp_path, project, db_url)
    _ok(workspace, config, "comp-static-analysis")
    (tmp_path / "out" / "cppcheck.xml").write_text(EMPTY_CPPCHECK_XML)
    _ok(workspace, config, "comp-static-analysis")
    events = _rows(
        db_url,
        "SELECT * FROM analysis_events_flat WHERE project = :p ORDER BY reported_at",
        p=project,
    )
    assert [e["findings_total"] for e in events] == [3, 0]
    [daily] = _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project)
    assert (daily["analysis_status"], daily["findings_total"], daily["findings_per_kloc"]) == (
        "CLEAN",
        0,
        None,
    )


def test_notes_only_status(db_url, project, workspace, tmp_path):
    style_only = CPPCHECK_XML.replace('severity="error"', 'severity="style"')
    config = _config(workspace, tmp_path, project, db_url, report=style_only)
    _ok(workspace, config, "comp-static-analysis")
    [daily] = _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project)
    assert (daily["analysis_status"], daily["findings_note"], daily["findings_per_kloc"]) == (
        "NOTES",
        3,
        None,
    )


def _blocked_config(workspace, tmp_path, project, db_url):
    return _config(
        workspace,
        tmp_path,
        project,
        db_url,
        extra_tasks={"comp-build": {"run": "exit 1"}},
        static_extra={"needs": ["comp-build"]},
    )


def test_blocked_analysis_does_not_touch_test_dashboard(db_url, project, workspace, tmp_path):
    config = _blocked_config(workspace, tmp_path, project, db_url)
    outcomes = _run(workspace, config, "comp-build", "comp-static-analysis")
    assert outcomes["comp-build"].status == "failed"
    assert outcomes["comp-static-analysis"].status == "blocked"
    [event] = SqlReportStore(db_url).load(project)
    assert event["data"] == {"blocked_report_type": STATIC_ANALYSIS, "blocked_by": ["comp-build"]}
    [daily] = _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project)
    assert (daily["analysis_status"], daily["blocked_modules"]) == ("BLOCKED", 1)
    assert _rows(db_url, "SELECT * FROM component_daily WHERE project = :p", p=project) == []


def test_confluence_ignores_analysis_events(db_url, project, workspace, tmp_path):
    from qualix_confluence.reports import load_reports, load_store

    config = _config(workspace, tmp_path, project, db_url)
    _ok(workspace, config, "comp-static-analysis")
    _ok(workspace, config, "comp-complexity")
    config = _blocked_config(workspace, tmp_path, project, db_url)
    _run(workspace, config, "comp-build", "comp-static-analysis")
    assert len(SqlReportStore(db_url).load(project)) == 3
    assert load_store(db_url, project) == []
    assert load_reports(str(tmp_path / "reports.json"), project) == []


def test_analysis_tables_are_backfilled_for_existing_events(workspace, tmp_path):
    config = _config(workspace, tmp_path, "p", None)
    _ok(workspace, config, "comp-static-analysis")
    _ok(workspace, config, "comp-complexity")
    events = json.loads((tmp_path / "reports.json").read_text())["reports"]

    url = f"sqlite:///{tmp_path / 'old.db'}"
    old = SqlReportStore(url)
    from sqlmodel import Session, SQLModel

    SQLModel.metadata.create_all(
        old.engine, tables=[ReportEventRow.__table__]
    )  # pre-analysis schema
    with Session(old.engine) as session:
        session.add_all([ReportEventRow.from_event(event) for event in events])
        session.commit()
    store = SqlReportStore(url)
    store.create_schema()
    store.create_schema()  # idempotent
    with store.engine.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM report_findings")).scalar() == 3
        assert connection.execute(text("SELECT COUNT(*) FROM report_code_metrics")).scalar() == 3


def test_drill_down_component_file_function_finding(db_url, project, workspace, tmp_path):
    config = _config(workspace, tmp_path, project, db_url, report=DRILL_XML)
    _ok(workspace, config, "comp-static-analysis")
    _ok(workspace, config, "comp-complexity")
    [component] = _rows(
        db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project
    )
    day = str(component["report_day"])
    assert component["component_key"] == f"{project}|comp|{day}"

    files = {
        r["file"]: r
        for r in _rows(db_url, "SELECT * FROM file_analysis_daily WHERE project = :p", p=project)
    }
    source, header = files["comp/src/m.c"], files["comp/src/m.h"]
    assert source["file_key"] == f"{project}|comp|{day}|comp/src/m.c"
    assert source["file_id"] == f"{project}|comp|comp/src/m.c"
    assert source["component_key"] == component["component_key"]
    assert (
        source["functions_total"],
        source["ccn_max"],
        source["findings_total"],
        source["findings_warning"],
    ) == (2, 6, 3, 1)
    assert source["findings_per_kloc"] == pytest.approx(1000 * 3 / source["nloc"])
    # A file with findings but no metrics still appears (no FULL OUTER JOIN needed).
    assert (header["nloc"], header["functions_total"], header["findings_error"]) == (None, None, 1)

    functions = {
        r["name"]: r
        for r in _rows(
            db_url, "SELECT * FROM function_analysis_daily WHERE project = :p", p=project
        )
    }
    assert (functions["branchy"]["findings_total"], functions["branchy"]["findings_warning"]) == (
        1,
        1,
    )
    assert (functions["simple"]["findings_total"], functions["simple"]["findings_note"]) == (1, 1)
    assert functions["branchy"]["file_key"] == source["file_key"]
    assert functions["branchy"]["function_id"].startswith(f"{project}|comp|comp/src/m.c|branchy(")

    findings = {
        r["line_no"]: r
        for r in _rows(db_url, "SELECT * FROM findings_daily WHERE project = :p", p=project)
        if r["file"] == "comp/src/m.c"
    }
    assert findings[5]["function_name"] == "branchy"
    assert findings[5]["function_key"] == functions["branchy"]["function_key"]
    assert findings[11]["function_name"] is None and findings[11]["function_key"] is None
    assert findings[11]["file_key"] == source["file_key"]


def test_function_findings_are_null_without_static_analysis(db_url, project, workspace, tmp_path):
    config = _config(workspace, tmp_path, project, db_url)
    _ok(workspace, config, "comp-complexity")
    rows = _rows(
        db_url,
        "SELECT name, findings_total FROM function_analysis_daily WHERE project = :p",
        p=project,
    )
    assert sorted(rows, key=lambda r: r["name"]) == [
        {"name": "branchy", "findings_total": None},
        {"name": "simple", "findings_total": None},
    ]
    [file] = _rows(
        db_url,
        "SELECT findings_total, findings_per_kloc FROM file_analysis_daily WHERE project = :p",
        p=project,
    )
    assert file == {"findings_total": None, "findings_per_kloc": None}


GCOVR_JSON = {
    "gcovr/format_version": "0.14",
    "files": [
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
    ],
}


def _coverage_config(workspace, tmp_path, project, db_url, report=CPPCHECK_XML):
    out = tmp_path / "cov"
    out.mkdir(exist_ok=True)
    (out / "coverage.json").write_text(json.dumps(GCOVR_JSON))
    (tmp_path / "comp" / "tests").mkdir(parents=True, exist_ok=True)
    return _config(
        workspace,
        tmp_path,
        project,
        db_url,
        report=report,
        plugins=["qualix_gcov"],
        extra_tasks={
            "comp-coverage": {
                "cwd": str(tmp_path / "comp" / "tests"),
                "metadata": {"component": "comp"},
                "parse": {
                    "with": "gcov",
                    "files": str(out / "coverage.json"),
                    "coverage_root": str(tmp_path / "comp"),
                    "source_root": str(tmp_path),
                },
            }
        },
    )


def test_coverage_by_component_file_and_function(db_url, project, workspace, tmp_path):
    config = _coverage_config(workspace, tmp_path, project, db_url, report=DRILL_XML)
    for task in ("comp-static-analysis", "comp-complexity", "comp-coverage"):
        _ok(workspace, config, task)

    event = SqlReportStore(db_url).load(project)[-1]
    assert event["data"]["counts"]["lines_total"] == 4  # component totals unchanged
    assert [f["file"] for f in event["data"]["files"]] == ["comp/src/m.c", "comp/src/x.cpp"]

    [component] = _rows(
        db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project
    )
    assert (component["coverage_modules"], component["line_coverage_pct"]) == (1, 50.0)
    assert component["branch_coverage_pct"] == 50.0 and component["analysis_status"] == "ERRORS"

    files = {
        r["file"]: r
        for r in _rows(db_url, "SELECT * FROM file_analysis_daily WHERE project = :p", p=project)
    }
    source = files["comp/src/m.c"]
    assert (source["coverage_lines_total"], source["coverage_lines_covered"]) == (3, 2)
    # float(): PostgreSQL returns the percentage as NUMERIC (Decimal)
    assert float(source["line_coverage_pct"]) == pytest.approx(200 / 3) and source["ccn_max"] == 6
    assert source["coverage_functions_total"] == 2 and source["function_coverage_pct"] == 100.0
    # A file only the coverage tool saw still appears.
    assert (files["comp/src/x.cpp"]["nloc"], files["comp/src/x.cpp"]["line_coverage_pct"]) == (
        None,
        0.0,
    )

    functions = {
        r["name"]: r
        for r in _rows(
            db_url, "SELECT * FROM function_analysis_daily WHERE project = :p", p=project
        )
    }
    simple, branchy, lonely = (
        functions["simple"],
        functions["branchy"],
        functions["ns::lonely(int)"],
    )
    assert (simple["execution_count"], simple["line_coverage_pct"], simple["crap_score"]) == (
        5,
        100.0,
        1.0,
    )
    assert branchy["line_coverage_pct"] == 50.0 and branchy["branch_coverage_pct"] == 50.0
    assert branchy["crap_score"] == pytest.approx(6 * 6 * 0.5**3 + 6)
    assert branchy["findings_total"] == 1 and branchy["cyclomatic_complexity"] == 6
    # Measured by coverage only: no metrics, still listed with its keys.
    assert (lonely["metric_id"], lonely["cyclomatic_complexity"], lonely["line_coverage_pct"]) == (
        None,
        None,
        0.0,
    )
    assert lonely["file_key"] == files["comp/src/x.cpp"]["file_key"]
    assert lonely["component_key"] == component["component_key"]

    rows = _rows(
        db_url,
        "SELECT entity_kind, COUNT(*) AS n FROM coverage_flat WHERE project = :p "
        "GROUP BY entity_kind ORDER BY entity_kind",
        p=project,
    )
    assert [(r["entity_kind"], r["n"]) for r in rows] == [("file", 2), ("function", 3)]


def test_coverage_only_day_has_component_row(db_url, project, workspace, tmp_path):
    config = _coverage_config(workspace, tmp_path, project, db_url)
    _ok(workspace, config, "comp-coverage")
    [component] = _rows(
        db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project
    )
    assert (
        component["analysis_status"],
        component["findings_total"],
        component["line_coverage_pct"],
    ) == ("NOT RUN", None, 50.0)
    functions = _rows(
        db_url, "SELECT name, crap_score FROM function_analysis_daily WHERE project = :p", p=project
    )
    assert sorted(f["name"] for f in functions) == ["branchy", "ns::lonely(int)", "simple"]
