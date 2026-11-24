"""Report store backends (unit level: qualix.reports.store only): JSON file and SQL (SQLite always; MariaDB/PostgreSQL when configured).

Set QUALIX_TEST_MARIADB_URL / QUALIX_TEST_POSTGRES_URL to a *dedicated test database* to run the
same tests against a server, e.g. mysql+pymysql://qualix:qualix@127.0.0.1:3306/qualix_test
"""

import json
import os
import uuid

import pytest
from sqlalchemy import text

from qualix.reports.store import (
    DETAIL_ROWS,
    JsonReportStore,
    ReportEventRow,
    ReportMetricRow,
    ReportStoreError,
    ReportTestCaseRow,
    SqlReportStore,
    flatten_metrics,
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
        for table in [row.__tablename__ for row in DETAIL_ROWS]:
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


# -- generic metrics (report_metrics / report_metrics_flat) ---------------------------------------

def _metrics(store, project):
    with store.engine.connect() as connection:
        return [tuple(r) for r in connection.execute(text(
            "SELECT component, module, report_type, tool, git_branch, name, value, subject "
            "FROM report_metrics_flat WHERE project = :p ORDER BY name, subject"),
            {"p": project}).all()]


def test_flatten_metrics_keeps_numbers_by_dotted_path():
    data = {"tests": {"total": 3, "passed": 2}, "duration_sec": 0.5, "ok": True,
            "suites": [{"tests": 3}], "tool": "x", "nested": {"deep": {"n": 1}, "flag": False}}
    assert flatten_metrics(data) == [
        {"name": "tests.total", "value": 3.0, "subject": None},
        {"name": "tests.passed", "value": 2.0, "subject": None},
        {"name": "duration_sec", "value": 0.5, "subject": None},
        {"name": "nested.deep.n", "value": 1.0, "subject": None},
    ]
    assert flatten_metrics([1, 2]) == [] and flatten_metrics({}) == []


def test_event_with_explicit_metrics_stores_only_those(db_url, project):
    event = {**ev(project, component="c", module="loc"), "report_type": "loc", "tool": "cloc",
             "data": {"files": 3, "lines": {"code": 100}},
             "metrics": [{"name": "lines.code", "value": 100, "subject": "src/a.c"},
                         {"name": "files", "value": "3"},
                         {"name": "broken", "value": "n/a"}, {"value": 1.0, "name": "x" * 300}]}
    rows = ReportMetricRow.from_event(event)
    assert [(r.name, r.value, r.subject) for r in rows] == [
        ("lines.code", 100.0, "src/a.c"), ("files", 3.0, None), ("x" * 255, 1.0, None)]
    store = SqlReportStore(db_url)
    store.append({**event, "git": {"branch": "main"}})
    assert _metrics(store, project) == [
        ("c", "loc", "loc", "cloc", "main", "files", 3.0, None),
        ("c", "loc", "loc", "cloc", "main", "lines.code", 100.0, "src/a.c"),
        ("c", "loc", "loc", "cloc", "main", "x" * 255, 1.0, None),
    ]


def test_event_without_metrics_flattens_numeric_data(db_url, project):
    store = SqlReportStore(db_url)
    event = ev(project, testcases=CASES)  # suites (a list) are details, not metrics
    event["data"]["flaky"] = True  # booleans are not metrics
    store.append(event)
    store.append(event)  # idempotent
    assert [(r[5], r[6]) for r in _metrics(store, project)] == [
        ("duration_sec", 0.5), ("tests.error", 0.0), ("tests.failed", 0.0), ("tests.passed", 8.0),
        ("tests.skipped", 0.0), ("tests.total", 8.0)]


def test_blocked_events_produce_no_metric_rows(db_url, project):
    blocked = ev(project, kind="blocked")
    blocked["metrics"] = [{"name": "n", "value": 1}]
    assert ReportMetricRow.from_event(blocked) == []
    store = SqlReportStore(db_url)
    store.append(blocked)
    assert _metrics(store, project) == []


def test_metrics_are_backfilled_for_events_stored_before_the_table(tmp_path):
    from sqlmodel import Session, SQLModel

    url = f"sqlite:///{tmp_path / 'old.db'}"
    old = SqlReportStore(url)
    SQLModel.metadata.create_all(old.engine, tables=[ReportEventRow.__table__])
    custom = {**ev("p", component="c"), "report_type": "loc", "data": {"lines": 7},
              "metrics": [{"name": "lines", "value": 7, "subject": "a.c"}]}
    with Session(old.engine) as session:
        for event in (ev("p"), ev("p", kind="blocked"), custom):
            session.add(ReportEventRow.from_event(event))
        session.commit()
    store = SqlReportStore(url)
    store.create_schema()
    rows = _metrics(store, "p")
    assert len(rows) == 7 and ("c", "c-unit-tests", "loc", "junit", None, "lines", 7.0, "a.c") in rows
    store.create_schema()  # running again does not duplicate
    assert len(_metrics(store, "p")) == 7
