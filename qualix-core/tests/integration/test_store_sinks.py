"""Engine runs writing events through `store` sinks (JSON + SQL)."""

import pytest
from sqlalchemy import text

from qualix.engine import open_project, open_sinks
from qualix.reports.store import SqlReportStore


def junit_config(workspace, project, db_target):
    (workspace.root / "unit_tests.xml").write_text(
        '<testsuite name="s"><testcase name="t"/></testsuite>'
    )
    return workspace.config(
        {
            "project": project,
            "plugins": ["qualix_junit"],
            "archive_dir": "archive",
            "sinks": {
                "history": {"use": "store", "target": "history.json"},
                "db": {"use": "store", "target": db_target},
            },
            "tasks": {
                "tests": {
                    "metadata": {"component": "c"},
                    "parse": {"with": "junit", "files": "unit_tests.xml"},
                }
            },
        }
    )


def test_run_dual_writes_json_and_database(workspace, db_url, project):
    path = junit_config(workspace, project, db_url)
    _, outcomes, _ = workspace.run(path)
    assert outcomes["tests"].status == "success"
    from_json = workspace.events("history.json")
    assert len(from_json) == 1 and from_json[0]["component"] == "c"
    assert SqlReportStore(db_url).load(project) == from_json
    assert from_json[0]["raw_reports"][0]["path"].startswith("raw-reports/")
    with SqlReportStore(db_url).engine.connect() as connection:
        cases = connection.execute(
            text(
                "SELECT suite, name, status, duration_sec FROM test_cases_flat WHERE project = :p"
            ),
            {"p": project},
        ).all()
    assert [tuple(c) for c in cases] == [("s", "t", "passed", 0.0)]


def test_unreachable_database_stops_the_run_before_any_task(workspace):
    # A SQL store connects when sinks are opened: the run fails before any task runs, so the JSON
    # history and the database never diverge.
    path = junit_config(workspace, "demo", "mysql+pymysql://nobody:wrong@127.0.0.1:1/none")
    project, app = open_project(path)
    with pytest.raises(Exception) as caught:
        open_sinks(project, app, "run")
    assert "127.0.0.1" in str(caught.value) or "connect" in str(caught.value).lower()
    assert not (workspace.root / "history.json").exists()
