"""Report store backends: JSON file and SQL (SQLite always; MariaDB/PostgreSQL when configured).

Set QUALIX_TEST_MARIADB_URL / QUALIX_TEST_POSTGRES_URL to a *dedicated test database* to run the
same tests against a server, e.g. mysql+pymysql://qualix:qualix@127.0.0.1:3306/qualix_test
"""

import json
import os
import uuid

import pytest
from sqlalchemy import text
from typer.testing import CliRunner

from qualix import cli
from qualix.core.config import ActionConfig
from qualix.core.runner import ActionRunner
from qualix.reports.store import (
    JsonReportStore,
    ReportEventRow,
    ReportStoreError,
    ReportTestCaseRow,
    SqlReportStore,
    open_store,
)

BACKENDS = ["sqlite"] + [
    name for name, env in (("mariadb", "QUALIX_TEST_MARIADB_URL"), ("postgres", "QUALIX_TEST_POSTGRES_URL"))
    if os.environ.get(env)
]


@pytest.fixture(params=BACKENDS)
def db_url(request, tmp_path):
    if request.param == "sqlite":
        return f"sqlite:///{tmp_path / 'reports.db'}"
    return os.environ[{"mariadb": "QUALIX_TEST_MARIADB_URL", "postgres": "QUALIX_TEST_POSTGRES_URL"}[request.param]]


@pytest.fixture
def project(db_url):
    """A unique project per test, removed afterwards (server databases are shared)."""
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


def ev(project, day="2026-11-11", time="12:00:00.000000", kind="unit_test", component="link",
       module=None, tests=(8, 8, 0, 0, 0), counts=None, blocked_by=None, git=None, event_id=None,
       testcases=None):
    event = {
        "event_id": event_id or uuid.uuid4().hex,
        "timestamp": f"{day}T{time}Z",
        "project": project,
        "component": component,
        "module": module or f"{component}-{'coverage' if kind == 'coverage' else 'unit-tests'}",
        "report_type": kind,
        "tool": "junit",
        "schema_version": "1.0",
    }
    if kind == "unit_test":
        total, passed, failed, skipped, error = tests
        event["data"] = {"tests": {"total": total, "passed": passed, "failed": failed,
                                   "skipped": skipped, "error": error}, "duration_sec": 0.5}
        if testcases is not None:
            event["data"]["suites"] = [{"name": "suite", "testcases": testcases}]
    elif kind == "coverage":
        lt, lc, bt, bc, ft, fc = counts or (100, 85, 50, 30, 20, 19)
        event["data"] = {"summary": {}, "counts": {
            "lines_total": lt, "lines_covered": lc, "branches_total": bt,
            "branches_covered": bc, "functions_total": ft, "functions_covered": fc}}
    else:
        event["data"] = {"blocked_report_type": "unit_test", "blocked_by": blocked_by or ["link-build"]}
    if git:
        event["git"] = git
    event["raw_reports"] = []
    return event


def test_roundtrip_preserves_events_exactly_and_in_order(db_url, project):
    git = {"branch": "bugfix/x", "commit": "a" * 40, "describe": "v1-2-gaaaa", "commit_date": None,
           "dirty": False}
    events = [
        ev(project, time="12:00:00.000002", git=git),
        ev(project, time="12:00:00.000001", kind="coverage"),
        ev(project, day="2026-11-12", kind="blocked"),
    ]
    store = SqlReportStore(db_url)
    for event in events:
        store.append(event)
    loaded = store.load(project)
    # Microsecond ordering survives (MariaDB DATETIME defaults to whole seconds otherwise).
    assert loaded == [events[1], events[0], events[2]]
    with store.engine.connect() as connection:
        row = connection.execute(
            text("SELECT git_branch, git_commit, tests_total, report_day, duration_ms FROM report_events_flat "
                 "WHERE event_id = :e"), {"e": events[0]["event_id"]}).one()
    assert row[0] == "bugfix/x" and row[1] == "a" * 40 and row[2] == 8
    assert str(row[3]) == "2026-11-11" and row[4] == 500


def test_duplicates_are_idempotent_and_conflicts_rejected(db_url, project):
    store = SqlReportStore(db_url)
    event = ev(project)
    store.append(event)
    store.append(event)
    assert len(store.load(project)) == 1
    changed = {**event, "module": "other"}
    with pytest.raises(ReportStoreError):
        store.append(changed)
    assert store.append_many([event, ev(project, kind="coverage")]) == 1


def _python_daily(events):
    """The dashboard's own rules (qualix_confluence.reports.metrics), per component and day."""
    from collections import defaultdict

    from qualix_confluence.reports import ReportEvent, metrics

    groups = defaultdict(list)
    for item in events:
        model = ReportEvent.model_validate(item)
        groups[(model.component, model.timestamp.date().isoformat())].append(model)
    return {key: metrics(value) for key, value in groups.items()}


def test_component_daily_view_matches_dashboard_rules(db_url, project):
    events = [
        # day 1: passing tests + coverage, two test modules
        ev(project, time="10:00:00"),
        ev(project, time="10:00:01", module="link-other-tests", tests=(4, 3, 1, 0, 0)),
        ev(project, time="10:00:02", kind="coverage"),
        # day 2: stale skipped run, then blocked (blocked supersedes the same module), no coverage
        ev(project, day="2026-11-12", time="09:00:00", tests=(8, 0, 0, 8, 0)),
        ev(project, day="2026-11-12", time="10:00:00", kind="blocked"),
        ev(project, day="2026-11-12", time="10:00:00.500000", kind="blocked", module="link-coverage",
           blocked_by=["link-unit-tests"]),
        # day 3: tests only -> coverage must be NULL, not carried forward from day 1
        ev(project, day="2026-11-13", tests=(8, 6, 0, 2, 0)),
        # another component, coverage only -> NOT RUN with coverage numbers
        ev(project, component="libhop", kind="coverage", counts=(10, 0, 0, 0, 0, 0)),
        # same module twice in a day: the later one wins
        ev(project, component="ctl", time="08:00:00", tests=(2, 0, 2, 0, 0)),
        ev(project, component="ctl", time="09:00:00", tests=(2, 2, 0, 0, 0)),
    ]
    store = SqlReportStore(db_url)
    store.append_many(events)
    with store.engine.connect() as connection:
        rows = connection.execute(text(
            "SELECT component, report_day, status, tests_total, tests_passed, tests_failed, "
            "tests_skipped, tests_error, pass_rate, lines_pct, branches_pct, functions_pct "
            "FROM component_daily WHERE project = :p"), {"p": project}).all()
    expected = _python_daily(events)
    assert len(rows) == len(expected) == 5

    def same(a, b):
        return (a is None and b is None) or (a is not None and b is not None and abs(float(a) - b) < 1e-6)

    for row in rows:
        want = expected[(row[0], str(row[1]))]
        assert row[2] == want["status"], (row[0], row[1])
        assert list(row[3:8]) == [want[k] for k in ("total", "passed", "failed", "skipped", "error")]
        for got, key in zip(row[8:], ("pass_rate", "lines", "branches", "functions")):
            assert same(got, want[key]), (row[0], row[1], key, got, want[key])
    statuses = {(r[0], str(r[1])): r[2] for r in rows}
    assert statuses[("link", "2026-11-12")] == "BLOCKED"
    assert statuses[("ctl", "2026-11-11")] == "PASSED"


def test_json_store_refuses_to_overwrite_unreadable_file(tmp_path):
    path = tmp_path / "reports.json"
    path.write_text("{ truncated")
    with pytest.raises(ReportStoreError):
        JsonReportStore(str(path)).append(ev("demo"))
    assert path.read_text() == "{ truncated"  # history not wiped


def test_json_store_roundtrip_and_format(tmp_path):
    path = tmp_path / "reports.json"
    store = JsonReportStore(str(path))
    first, second = ev("demo"), ev("demo", kind="coverage")
    store.append(first)
    store.append(second)
    store.append(first)
    assert json.loads(path.read_text()) == {
        "schema_version": "2.0", "project": "demo", "reports": [first, second]}
    assert not list(tmp_path.glob("*.tmp"))


def test_open_store_expands_environment_and_rejects_unset(monkeypatch, tmp_path):
    monkeypatch.setenv("QUALIX_X_DB", f"sqlite:///{tmp_path / 'x.db'}")
    assert isinstance(open_store("${QUALIX_X_DB}"), SqlReportStore)
    with pytest.raises(ReportStoreError):
        open_store("${QUALIX_UNSET_DB_FOR_TEST}")


def test_runner_dual_writes_json_and_database(db_url, project, tmp_path):
    import qualix_junit
    from qualix.plugins.base import ExtensionRegistry

    registry = ExtensionRegistry()
    qualix_junit.setup(registry)
    runner = ActionRunner()
    runner.registry = registry
    (tmp_path / "unit_tests.xml").write_text('<testsuite name="s"><testcase name="t"/></testsuite>')
    aggregate = tmp_path / "reports.json"
    action = ActionConfig(name="tests", extension="junit:parse", metadata={"component": "c"}, config={
        "output_directory": str(tmp_path), "report_pattern": "unit_tests.xml",
        "append_report_file": str(aggregate), "report_store_url": db_url,
    })
    assert runner.run_action(action, project, "c")["status"] == "success"
    from_json = json.loads(aggregate.read_text())["reports"]
    assert SqlReportStore(db_url).load(project) == from_json
    assert from_json[0]["raw_reports"][0]["path"].startswith("raw-reports/")
    with SqlReportStore(db_url).engine.connect() as connection:
        cases = connection.execute(text(
            "SELECT suite, name, status, duration_sec FROM test_cases_flat WHERE project = :p"),
            {"p": project}).all()
    assert [tuple(c) for c in cases] == [("s", "t", "passed", 0.0)]


def test_runner_reports_unreachable_database_as_error(tmp_path):
    import qualix_junit
    from qualix.plugins.base import ExtensionRegistry

    registry = ExtensionRegistry()
    qualix_junit.setup(registry)
    runner = ActionRunner()
    runner.registry = registry
    (tmp_path / "unit_tests.xml").write_text('<testsuite name="s"><testcase name="t"/></testsuite>')
    action = ActionConfig(name="tests", extension="junit:parse", config={
        "output_directory": str(tmp_path), "report_pattern": "unit_tests.xml",
        "report_store_url": "mysql+pymysql://nobody:wrong@127.0.0.1:1/none",
        "raw_reports_directory": str(tmp_path),
    })
    assert runner.run_action(action, "demo", "c")["status"] == "error"


def test_publisher_renders_identically_from_json_and_database(db_url, project, tmp_path):
    from qualix_confluence import ConfluencePublishAction

    events = [ev(project, git={"branch": "b", "commit": "c" * 40, "describe": None,
                               "commit_date": None, "dirty": True}),
              ev(project, kind="coverage"), ev(project, day="2026-11-12", kind="blocked")]
    aggregate = tmp_path / "reports.json"
    aggregate.write_text(json.dumps({"schema_version": "2.0", "project": project, "reports": events}))
    SqlReportStore(db_url).append_many(events)
    common = {"project": project, "server_url": "https://example.atlassian.net/wiki",
              "space_key": "QA", "parent_page_id": "1", "preview": True}
    outputs = {}
    for name, source in (("json", {"report_file": str(aggregate)}),
                         ("db", {"report_store_url": db_url, "raw_reports_directory": str(tmp_path)})):
        action = ConfluencePublishAction("p", {**common, **source, "output_directory": str(tmp_path / name)})
        action.extension_settings = {}
        action.execute(".", ".")
        outputs[name] = {p.name: p.read_bytes() for p in (tmp_path / name).iterdir()}
    assert outputs["json"] == outputs["db"] and len(outputs["db"]) >= 3


def test_publisher_requires_exactly_one_source():
    from qualix_confluence.config_models import ConfluencePublishConfig

    base = {"project": "p", "server_url": "https://example.atlassian.net/wiki", "space_key": "Q",
            "parent_page_id": "1"}
    with pytest.raises(ValueError):
        ConfluencePublishConfig.model_validate(base)
    with pytest.raises(ValueError):
        ConfluencePublishConfig.model_validate({**base, "report_file": "a", "report_store_url": "b://"})


def test_cli_import_is_idempotent(db_url, project, tmp_path):
    aggregate = tmp_path / "reports.json"
    events = [ev(project, time="10:00:00"), ev(project, time="10:00:01", kind="coverage")]
    aggregate.write_text(json.dumps({"schema_version": "2.0", "project": project, "reports": events}))
    args = ["import-reports", "--from", str(aggregate), "--to", db_url, "--project", project]
    first = CliRunner().invoke(cli.app, args)
    second = CliRunner().invoke(cli.app, args)
    assert first.exit_code == 0 and "Imported 2 new" in first.output
    assert second.exit_code == 0 and "Imported 0 new" in second.output
    assert SqlReportStore(db_url).load(project) == events


def test_row_projection_handles_every_event_shape():
    row = ReportEventRow.from_event(ev("p", kind="blocked", blocked_by=["a", "b"]))
    assert row.blocked_by == "a,b" and row.tests_total is None and row.lines_total is None


def test_password_from_separate_variable_is_quoted_and_hidden(monkeypatch):
    monkeypatch.setenv("QUALIX_REPORT_DB_PASSWORD", "p@ss:w/rd#1")
    store = open_store("postgresql+psycopg://qualix_admin@db.example:5432/qualix")
    assert store.engine.url.password == "p@ss:w/rd#1"
    assert store.engine.url.host == "db.example" and store.engine.url.database == "qualix"
    assert "p@ss" not in store.url and "***" in store.url


def test_password_in_url_takes_precedence(monkeypatch, tmp_path):
    monkeypatch.setenv("QUALIX_REPORT_DB_PASSWORD", "ignored")
    store = open_store("mysql+pymysql://u:inline@127.0.0.1:1/x")
    assert store.engine.url.password == "inline"


CASES = [
    {"name": "fast", "classname": "A", "status": "passed", "duration_sec": 0.25},
    {"name": "slow", "classname": "B", "status": "failed", "duration_sec": 12.5},
    {"name": "unknown", "classname": "C", "status": "skipped", "duration_sec": None},
]


def _cases(store, project):
    with store.engine.connect() as connection:
        return [tuple(r) for r in connection.execute(text(
            "SELECT project, component, module, report_day, git_branch, suite, name, classname, "
            "status, duration_sec, duration_ms FROM test_cases_flat WHERE project = :p ORDER BY name"),
            {"p": project}).all()]


def test_test_cases_are_stored_once_and_queryable(db_url, project):
    store = SqlReportStore(db_url)
    event = ev(project, testcases=CASES, git={"branch": "develop"})
    store.append(event)
    store.append(event)  # idempotent: no duplicate test rows
    store.append(ev(project, kind="coverage"))
    rows = _cases(store, project)
    assert [(r[6], r[8], r[9], r[10]) for r in rows] == [
        ("fast", "passed", 0.25, 250), ("slow", "failed", 12.5, 12500), ("unknown", "skipped", None, None)]
    assert rows[0][:5] == (project, "link", "link-unit-tests", rows[0][3], "develop")
    assert str(rows[0][3]) == "2026-11-11"
    assert event in store.load(project)  # payload stored unchanged


def test_events_without_testcases_produce_no_rows():
    assert ReportTestCaseRow.from_event(ev("p")) == []
    assert ReportTestCaseRow.from_event(ev("p", kind="coverage")) == []
    long = ReportTestCaseRow.from_event(ev("p", testcases=[{"name": "x" * 2000, "status": "passed"}]))
    assert len(long[0].name) == 1024 and long[0].classname == "" and long[0].duration_sec is None


def test_existing_database_is_backfilled_when_table_is_added(tmp_path):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    old = SqlReportStore(url)
    # A database created before report_test_cases existed.
    from sqlmodel import Session, SQLModel
    SQLModel.metadata.create_all(old.engine, tables=[ReportEventRow.__table__])
    with Session(old.engine) as session:
        session.add(ReportEventRow.from_event(ev("p", testcases=CASES)))
        session.add(ReportEventRow.from_event(ev("p")))  # pre-change event: nothing to backfill
        session.commit()
    store = SqlReportStore(url)
    store.create_schema()
    assert len(_cases(store, "p")) == 3
    store.create_schema()  # running again does not duplicate
    assert len(_cases(store, "p")) == 3
