"""Commands working with sinks: refusing unreachable stores, import-reports, publish."""

import json
import uuid

from typer.testing import CliRunner

from qualix.reports.store import SqlReportStore
from qualix_cli import app as cli

JUNIT = '<testsuite name="s"><testcase name="t"/></testsuite>'


def invoke(*args):
    return CliRunner().invoke(cli.app, [str(a) for a in args])


def junit_config(workspace, target):
    (workspace.root / "junit.xml").write_text(JUNIT)
    return workspace.config(
        {
            "plugins": ["qualix_junit"],
            "sinks": {
                "history": {"use": "store", "target": "history.json"},
                "database": {"use": "store", "target": target},
            },
            "tasks": {"tests": {"parse": {"with": "junit", "files": "junit.xml"}}},
        }
    )


def dashboard_config(workspace, *, when="run", preview=True):
    (workspace.root / "unit_tests.xml").write_text(JUNIT)
    return workspace.config(
        {
            "plugins": ["qualix_junit", "qualix_confluence"],
            "archive_dir": "archive",
            "sinks": {
                "history": {"use": "store", "target": "history.json"},
                "dashboard": {
                    "use": "confluence",
                    "when": when,
                    "preview": preview,
                    "server_url": "https://example.atlassian.net/wiki",
                    "space_key": "QA",
                    "parent_page_id": "123",
                    "output_directory": "pages",
                },
            },
            "tasks": {
                "tests": {
                    "metadata": {"component": "controller"},
                    "parse": {"with": "junit", "files": "unit_tests.xml"},
                }
            },
        }
    )


def test_run_refuses_an_unreachable_database(workspace):
    path = junit_config(workspace, "mysql+pymysql://nobody:wrong@127.0.0.1:1/none")
    result = invoke("run", "-c", path)
    assert result.exit_code == 2 and "Cannot open sinks" in result.output
    assert not (workspace.root / "history.json").exists()


def test_import_reports_is_idempotent(tmp_path):
    db_url = f"sqlite:///{tmp_path / 'reports.db'}"
    project = f"p-{uuid.uuid4().hex[:6]}"

    def event(time, kind):
        data = (
            {"tests": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "error": 0}}
            if kind == "unit_test"
            else {"counts": {"lines_total": 2, "lines_covered": 1}}
        )
        return {
            "event_id": uuid.uuid4().hex,
            "timestamp": f"2026-11-11T{time}Z",
            "project": project,
            "component": "c",
            "module": "m-" + kind,
            "report_type": kind,
            "tool": "t",
            "schema_version": "1.0",
            "data": data,
            "raw_reports": [],
        }

    history = tmp_path / "reports.json"
    events = [event("10:00:00.000000", "unit_test"), event("10:00:01.000000", "coverage")]
    history.write_text(json.dumps({"schema_version": "2.0", "project": project, "reports": events}))
    args = ["import-reports", "--from", history, "--to", db_url, "--project", project]
    first, second = invoke(*args), invoke(*args)
    assert first.exit_code == 0 and "Imported 2 new" in first.output
    assert second.exit_code == 0 and "Imported 0 new" in second.output
    assert SqlReportStore(db_url).load(project) == events


def test_publish_runs_manual_sinks_and_shows_progress(workspace):
    path = dashboard_config(workspace, when="manual")
    assert invoke("run", "-c", path).exit_code == 0
    assert not (workspace.root / "pages").exists()  # manual: not at the end of the run
    result = invoke("publish", "--config", path)
    assert result.exit_code == 0, result.output
    assert (workspace.root / "pages" / "summary.storage.xml").exists()
    assert "page(s) rendered" in result.output


def test_publish_failure_is_nonzero(workspace, monkeypatch):
    monkeypatch.delenv("CONFLUENCE_USER", raising=False)
    monkeypatch.delenv("CONFLUENCE_API_TOKEN", raising=False)
    path = dashboard_config(workspace, preview=False)
    assert invoke("run", "-c", path, "--sink", "history").exit_code == 0
    result = invoke("publish", "dashboard", "--config", path)
    assert result.exit_code == 1 and "Set CONFLUENCE_USER" in result.output
