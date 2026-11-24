"""The `confluence` sink in engine runs (preview mode: pages written to disk, no network), the
`qualix publish` CLI, and the run behaviour the dashboard relies on (raw-report archives, git
revisions, blocked tasks)."""

import hashlib
import json
import subprocess
from xml.etree import ElementTree

import pytest

from qualix.engine import Reporter, Runner, RunOptions, open_project, open_sinks, select, session
from qualix_confluence.attachments import collect_reports
from qualix_confluence.render import history, metrics, summary, value_badge
from qualix_confluence.reports import load_reports

JUNIT = '<testsuite name="s"><testcase name="t"/></testsuite>'


def dashboard_config(workspace, *, when="run", preview=True, extra_tasks=None, **sink):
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
                    **sink,
                },
            },
            "tasks": {
                "tests": {
                    "metadata": {"component": "controller"},
                    "parse": {"with": "junit", "files": "unit_tests.xml"},
                },
                **(extra_tasks or {}),
            },
        }
    )


def pages(workspace):
    directory = workspace.root / "pages"
    return sorted(p.name for p in directory.iterdir()) if directory.exists() else []


class Recorder(Reporter):
    def __init__(self):
        self.messages = []

    def sink_message(self, name, message):
        self.messages.append((name, message))


def run_with_progress(path, publish_only=False, selectors=()):
    project, app = open_project(path)
    reporter = Recorder()
    runner = Runner(project, app, {}, reporter)
    runner.sinks = open_sinks(
        project, app, runner.run_id, publish_only=publish_only, log=reporter.sink_message
    )
    outcomes = [] if publish_only else runner.run(select(project, selectors), RunOptions())
    assert runner.close_sinks() == []
    return outcomes, reporter.messages


def test_run_publishes_preview_pages_and_reports_progress(workspace):
    path = dashboard_config(workspace)
    outcomes, messages = run_with_progress(path)
    assert [o.status for o in outcomes] == ["success"]
    written = pages(workspace)
    assert "summary.storage.xml" in written and "summary.png" in written
    assert len([n for n in written if n.endswith(".storage.xml")]) == 2  # dashboard + component
    body = (workspace.root / "pages/summary.storage.xml").read_text()
    assert "controller" in body and value_badge("PASSED", "Green") in body
    assert messages and messages[0][0] == "dashboard" and "page(s) rendered" in messages[0][1]


def test_run_without_events_does_not_publish_unless_publish_only(workspace):
    path = dashboard_config(workspace, extra_tasks={"noop": {"run": "true"}})
    workspace.run(path, ["noop"])  # a task, but no event
    assert pages(workspace) == []
    workspace.run(path, ["tests"])
    assert "summary.storage.xml" in pages(workspace)
    (workspace.root / "pages" / "summary.storage.xml").unlink()
    _, messages = run_with_progress(path, publish_only=True)  # RunContext.publish_only
    assert "summary.storage.xml" in pages(workspace) and messages


def test_manual_sink_publishes_only_on_request(workspace):
    path = dashboard_config(workspace, when="manual")
    _, outcomes, _ = workspace.run(path)
    assert outcomes["tests"].status == "success" and workspace.events()
    assert pages(workspace) == []
    project, app = open_project(path)
    reporter = Recorder()
    assert session.publish(project, app, reporter) == []  # what 'qualix publish' calls
    assert "summary.storage.xml" in pages(workspace)
    assert any("page(s) rendered" in message for _sink, message in reporter.messages)


def test_publish_reports_sink_failures(workspace, monkeypatch):
    monkeypatch.delenv("CONFLUENCE_USER", raising=False)
    monkeypatch.delenv("CONFLUENCE_API_TOKEN", raising=False)
    path = dashboard_config(workspace, preview=False)
    workspace.run(path, sinks=["history"])
    project, app = open_project(path)
    problems = session.publish(project, app, Recorder(), ["dashboard"])
    assert len(problems) == 1 and "Set CONFLUENCE_USER" in problems[0]


def test_unknown_report_types_in_history_are_ignored(workspace):
    path = dashboard_config(workspace)
    workspace.run(path)
    history_file = workspace.root / "history.json"
    content = json.loads(history_file.read_text())
    custom = {
        **content["reports"][0],
        "event_id": "loc-1",
        "report_type": "loc",
        "tool": "cloc",
        "module": "loc",
        "data": {"files": 3, "lines": {"code": 120}},
    }
    content["reports"].append(custom)
    history_file.write_text(json.dumps(content))
    before = (workspace.root / "pages/summary.storage.xml").read_text()
    _, messages = run_with_progress(path, publish_only=True)
    assert (workspace.root / "pages/summary.storage.xml").read_text() == before
    assert messages


@pytest.mark.parametrize("kind", ["junit", "gcov"])
def test_run_archives_exact_source_reports_and_preserves_history(workspace, kind):
    if kind == "junit":
        name = "unit_tests.xml"
        content = (
            b'<testsuite name="s"><testcase name="t">'
            b"<system-out>raw output</system-out></testcase></testsuite>"
        )
    else:
        name = "coverage.json"
        content = b'{"files": [{"file": "src/file.c", "lines": [{"line_number": 1, "count": 5}]}]}'
    source = workspace.root / name
    source.write_bytes(content)
    path = workspace.config(
        {
            "plugins": ["qualix_" + kind],
            "archive_dir": "archive",
            "sinks": {"history": {"use": "store", "target": "history.json"}},
            "tasks": {
                "parse": {
                    "metadata": {"component": "controller"},
                    "parse": {"with": kind, "files": name},
                }
            },
        }
    )
    _, outcomes, _ = workspace.run(path)
    assert outcomes["parse"].status == "success"
    item = workspace.events()[0]
    snapshot = workspace.root / "archive" / item["raw_reports"][0]["path"]
    assert snapshot.read_bytes() == content
    source.write_bytes(b"overwritten by next build")
    attachments = collect_reports(
        load_reports(str(workspace.root / "history.json"), "demo"),
        str(workspace.root / "history.json"),
        str(workspace.root / "archive"),
    )
    assert attachments[0]["content"] == content
    assert attachments[0]["sha256"] == hashlib.sha256(content).hexdigest()


def test_run_records_git_revision_of_source(workspace):
    repo = workspace.root / "repo"
    repo.mkdir()

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    git("init", "-q", "-b", "feature/abc")
    (repo / "f.c").write_text("int x;")
    git("add", "f.c")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "init")
    (repo / "untracked.o").write_text("build output")
    sha = git("rev-parse", "HEAD")
    (workspace.root / "unit_tests.xml").write_text(JUNIT)
    path = workspace.config(
        {
            "plugins": ["qualix_junit"],
            "archive_dir": "archive",
            "sinks": {"history": {"use": "store", "target": "history.json"}},
            "tasks": {
                "parse": {
                    "source_dir": "repo",
                    "metadata": {"component": "controller"},
                    "parse": {"with": "junit", "files": "unit_tests.xml"},
                }
            },
        }
    )
    workspace.run(path)
    item = workspace.events()[0]
    assert item["git"]["branch"] == "feature/abc"
    assert item["git"]["commit"] == sha
    assert item["git"]["dirty"] is False  # untracked files do not count
    assert load_reports(str(workspace.root / "history.json"), "demo")[0].git.commit == sha


def test_failed_build_blocks_dependents_and_stale_reports_are_not_parsed(workspace):
    # Leftover from a previous branch: a stale JUnit report and stale coverage in the output dir.
    (workspace.root / "unit_tests.xml").write_text(
        '<testsuite name="s" tests="8" skipped="8">'
        + '<testcase name="t"><skipped message="Unable to find executable"/></testcase>' * 8
        + "</testsuite>"
    )
    (workspace.root / "coverage.json").write_text('{"files": []}')
    link = {"component": "link"}
    path = workspace.config(
        {
            "plugins": ["qualix_junit", "qualix_gcov"],
            "archive_dir": "archive",
            "sinks": {"history": {"use": "store", "target": "history.json"}},
            "tasks": {
                "link-build": {"run": "exit 1", "metadata": link},
                "link-unit-tests": {
                    "run": "true",
                    "needs": ["link-build"],
                    "metadata": link,
                    "parse": {"with": "junit", "files": "unit_tests.xml"},
                },
                "link-coverage": {
                    "needs": ["link-unit-tests"],
                    "metadata": link,
                    "parse": {"with": "gcov", "files": "coverage.json"},
                },
            },
        }
    )
    _, outcomes, _ = workspace.run(path)
    assert outcomes["link-build"].status == "failed"
    assert outcomes["link-unit-tests"].status == "blocked"
    assert outcomes["link-coverage"].status == "blocked"
    reports = workspace.events()
    assert [r["report_type"] for r in reports] == ["blocked", "blocked"]
    assert [r["data"]["blocked_report_type"] for r in reports] == ["unit_test", "coverage"]
    assert [r["data"]["blocked_by"] for r in reports] == [["link-build"], ["link-unit-tests"]]
    events = load_reports(str(workspace.root / "history.json"), "demo")
    value = metrics(events)
    assert value["status"] == "BLOCKED" and value["total"] == 0 and value["lines"] is None
    body = summary("demo", {"link": events}, {})
    assert value_badge("BLOCKED", "Red") in body and "<code>link-build</code>" in body
    page = history("demo", "link", events)
    assert value_badge("BLOCKED", "Red") in page
    ElementTree.fromstring('<root xmlns:ac="urn:ac" xmlns:ri="urn:ri">' + page + "</root>")


def test_failing_test_command_with_results(workspace):
    (workspace.root / "unit_tests.xml").write_text(
        '<testsuite name="s"><testcase name="t"><failure message="boom"/></testcase></testsuite>'
    )
    task = {"run": "exit 8", "parse": {"with": "junit", "files": "unit_tests.xml"}}
    path = workspace.config(
        {
            "plugins": ["qualix_junit"],
            "archive_dir": "archive",
            "sinks": {"history": {"use": "store", "target": "history.json"}},
            "tasks": {"strict": task, "lenient": {**task, "ok_exit_codes": "any"}},
        }
    )
    _, outcomes, _ = workspace.run(path)
    # New semantics: a non-zero exit fails the task unless ok_exit_codes says the reports decide.
    assert outcomes["strict"].status == "failed"
    assert outcomes["lenient"].status == "success" and outcomes["lenient"].records == 1
