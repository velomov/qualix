"""Confluence report selection, storage rendering, publishing and action integration."""

import copy
import hashlib
import json
from unittest.mock import Mock
from urllib.error import HTTPError, URLError
from xml.etree import ElementTree

import pytest
import qualix_confluence
from qualix_confluence import ConfluencePublishAction
from qualix_confluence.attachments import collect_reports
from qualix_confluence.config_models import ConfluencePublishConfig
from qualix_confluence.publisher import (
    AttachmentRedirect,
    ConfluenceClient,
    NoRedirect,
    normalized_storage,
)
from qualix_confluence.render import ARROWS, coverage_value, history, metrics, summary, value_badge
from qualix_confluence.reports import ReportEvent, load_reports
from typer.testing import CliRunner

from qualix import cli
from qualix.core.config import ActionConfig
from qualix.core.runner import ActionRunner
from qualix.plugins.base import ExtensionRegistry


def event(day="2026-11-10", kind="unit_test", component="controller", module="tests", **data):
    return {
        "event_id": f"{day}-{kind}-{component}-{module}",
        "timestamp": day + "T12:00:00Z",
        "project": "demo",
        "component": component,
        "module": module,
        "report_type": kind,
        "data": data
        or {"tests": {"total": 10, "passed": 10, "failed": 0, "skipped": 0, "error": 0}},
    }


def coverage(day="2026-11-10", total=10, covered=8, **kwargs):
    return event(
        day,
        kind="coverage",
        module="coverage",
        counts={"lines_total": total, "lines_covered": covered},
        **kwargs,
    )


def models(*events):
    return [ReportEvent.model_validate(item) for item in events]


def report_file(tmp_path, events):
    path = tmp_path / "reports.json"
    path.write_text(json.dumps({"schema_version": "2.0", "project": "demo", "reports": events}))
    return path


def config(tmp_path, **overrides):
    return {
        "report_file": str(tmp_path / "reports.json"),
        "project": "demo",
        "server_url": "https://example.atlassian.net/wiki",
        "space_key": "QA",
        "parent_page_id": "123",
        "output_directory": str(tmp_path / "preview"),
        **overrides,
    }


@pytest.mark.parametrize(
    "counts, expected",
    [
        ((0, 0, 0, 0, 0), "NOT RUN"),
        ((10, 10, 0, 0, 0), "PASSED"),
        ((10, 9, 1, 0, 0), "FAILED"),
        ((10, 9, 0, 0, 1), "FAILED"),
        ((10, 9, 0, 1, 0), "PARTIAL"),
        ((10, 0, 0, 10, 0), "NOT RUN"),
    ],
)
def test_status_rules(counts, expected):
    tests = dict(zip(("total", "passed", "failed", "skipped", "error"), counts))
    result = metrics(models(event(tests=tests)))
    assert result["status"] == expected


def test_coverage_only_is_not_a_passing_test_run():
    result = metrics(models(coverage(total=100, covered=0)))
    assert result["status"] == "NOT RUN"
    assert result["lines"] == 0
    assert metrics(models(coverage(total=0, covered=0)))["lines"] is None


def test_weighted_coverage_and_no_old_module_carry_forward():
    first = coverage(total=10, covered=10)
    second = coverage(total=90, covered=0)
    second["module"] = "other"
    assert metrics(models(first, second))["lines"] == 10
    second["timestamp"] = "2026-11-11T12:00:00Z"
    assert metrics(models(first, second))["lines"] == 0


def test_latest_per_module_daily_and_utc_dates():
    earlier = event()
    later = event(tests={"total": 2, "passed": 1, "failed": 1, "skipped": 0, "error": 0})
    later["event_id"] = "later"
    later["timestamp"] = "2026-11-11T00:30:00+02:00"
    other = event(module="other")
    result = metrics(models(later, other, earlier))
    assert result["total"] == 12
    assert result["failed"] == 1
    assert result["unit_test_timestamp"].startswith("2026-11-10T22:30:")


def test_daily_history_and_arrows_without_synthetic_dates():
    events = models(
        event("2026-11-09"),
        event("2026-11-10"),
        event(
            "2026-11-11",
            tests={
                "total": 10,
                "passed": 8,
                "failed": 2,
                "skipped": 0,
                "error": 0,
            },
        ),
        coverage("2026-11-09", covered=5),
        coverage("2026-11-10", covered=8),
        coverage("2026-11-11", covered=7),
    )
    body = history("demo", "controller", events)
    assert coverage_value(80) + " " + ARROWS["up"] in body
    assert coverage_value(70) + " " + ARROWS["down"] in body
    assert value_badge("100.00%", "Green") + " " + ARROWS["equal"] in body
    assert value_badge("80.00%", "Red") + " " + ARROWS["down"] in body
    assert body.index("2026-11-09") < body.index("2026-11-10") < body.index("2026-11-11")
    ElementTree.fromstring('<root xmlns:ac="urn:ac" xmlns:ri="urn:ri">' + body + "</root>")


def test_summary_shows_utc_dates_without_times():
    tests = event()
    tests["timestamp"] = "2026-11-11T00:30:00+02:00"
    body = summary("demo", {"controller": models(tests, coverage("2026-11-09"))}, {})
    assert "<td>2026-11-10</td>" in body
    assert "2026-11-09" not in body
    assert "T22:30" not in body
    assert "T12:00" not in body
    missing = summary("demo", {"controller": []}, {})
    assert "<td>No data</td>" in missing


def test_summary_groups_metrics_in_six_columns():
    tests = {
        "total": 10, "passed": 6, "failed": 1, "error": 1, "skipped": 2,
    }
    counts = {
        "lines_total": 100, "lines_covered": 90,
        "branches_total": 100, "branches_covered": 80,
        "functions_total": 100, "functions_covered": 70,
    }
    body = summary(
        "demo",
        {"controller": models(
            event(tests=tests), event(kind="coverage", module="coverage", counts=counts)
        )},
        {},
    )
    root = ElementTree.fromstring(
        '<root xmlns:ac="urn:ac" xmlns:ri="urn:ri">' + body + "</root>"
    )
    header, row = root.findall("./table/tbody/tr")
    assert [cell.text for cell in header] == [
        "Component", "Overall", "Test Results", "Coverage Results", "Source (git)",
        "Last Report Date",
    ]
    assert len(row) == 6
    assert [p.text for p in row[2].findall("p")] == [
        "Passed / Total: ", "Failures + Errors: ", "Skipped: ",
    ]
    assert [p.text for p in row[3].findall("p")] == ["Line: ", "Branch: ", "Function: "]
    assert [cell.text for cell in row[2].findall(".//{urn:ac}parameter")
            if cell.get("{urn:ac}name") == "title"] == ["6 / 10", "2", "2"]
    assert [cell.text for cell in row[3].findall(".//{urn:ac}parameter")
            if cell.get("{urn:ac}name") == "title"] == ["90.00%", "80.00%", "70.00%"]
    assert row[5].text == "2026-11-10"


@pytest.mark.parametrize("events", [
    models(event("2026-11-09"), coverage("2026-11-11")),
    models(event("2026-11-11")),
    models(coverage("2026-11-11")),
])
def test_summary_single_date_uses_latest_available_execution(events):
    body = summary("demo", {"controller": events}, {})
    assert "<td>2026-11-11</td>" in body
    assert "2026-11-09" not in body


def test_missing_day_metric_breaks_trend_and_escapes_text():
    body = history(
        "demo",
        "<script>&",
        models(
            coverage("2026-11-09"),
            event("2026-11-10"),
            coverage("2026-11-11"),
        ),
    )
    assert "&lt;script&gt;&amp;" in body
    line_row = body.split("<td>Line coverage</td>", 1)[1].split("</tr>", 1)[0]
    assert line_row == (
        f"<td>{coverage_value(80)}</td><td>{coverage_value(None)}</td>"
        f"<td>{coverage_value(80)}</td>"
    )
    assert "No reports available" in history("demo", "none", [])
    body = summary("demo", {"<script>]]>": []}, {"<script>]]>": 'a"b'})
    assert 'ri:content-title="a&quot;b"' in body
    ElementTree.fromstring('<root xmlns:ac="urn:ac" xmlns:ri="urn:ri">' + body + "</root>")


def test_daily_last_event_wins_and_identical_duplicates_deduplicate(tmp_path):
    first = event()
    second = copy.deepcopy(first)
    second["event_id"] = "second"
    second["timestamp"] = "2026-11-10T13:00:00Z"
    second["data"]["tests"].update(passed=8, failed=2)
    path = report_file(tmp_path, [second, first, first])
    loaded = load_reports(str(path), "demo")
    assert len(loaded) == 2
    assert metrics(loaded)["passed"] == 8
    body = history("demo", "controller", loaded)
    assert body.count("<th>2026-11-10</th>") == 1


@pytest.mark.parametrize(
    "value, color",
    [
        (None, "Grey"),
        (0, "Red"),
        (74.99, "Red"),
        (75, "Yellow"),
        (89.99, "Yellow"),
        (90, "Green"),
        (100, "Green"),
    ],
)
def test_gcovr_color_boundaries(value, color):
    text = "No data" if value is None else f"{value:.2f}%"
    assert coverage_value(value) == value_badge(text, color)


@pytest.mark.parametrize(
    "counts, color",
    [
        ((10, 10, 0, 0, 0), "Green"),
        ((10, 9, 1, 0, 0), "Red"),
        ((10, 9, 0, 1, 0), "Red"),
        ((10, 0, 0, 10, 0), "Red"),
        ((0, 0, 0, 0, 0), "Grey"),
    ],
)
def test_test_values_colored_consistently_in_summary_and_history(counts, color):
    tests = dict(zip(("total", "passed", "failed", "skipped", "error"), counts))
    events = models(event(tests=tests), coverage(total=100, covered=75))
    expected = value_badge(f'{tests["passed"]} / {tests["total"]}', color)
    for body in (
        summary("demo", {"controller": events}, {}),
        history("demo", "controller", events),
    ):
        assert expected in body
        assert coverage_value(75) in body
        assert coverage_value(None) in body


@pytest.mark.parametrize("invalid", ["project", "timestamp", "counts", "duplicate", "type"])
def test_invalid_reports_fail_explicitly(tmp_path, invalid):
    first = event()
    events = [first]
    if invalid == "project":
        first["project"] = "other"
    elif invalid == "timestamp":
        first["timestamp"] = "2026-11-10T12:00:00"
    elif invalid == "counts":
        first["data"]["tests"]["passed"] = 20
    elif invalid == "duplicate":
        other = copy.deepcopy(first)
        other["module"] = "other"
        events.append(other)
    else:
        first["report_type"] = "unknown"
    with pytest.raises(ValueError):
        load_reports(str(report_file(tmp_path, events)), "demo")


@pytest.mark.parametrize(
    "url", ["http://example.org", "https://user:token@example.org", "https://example.org?q=x"]
)
def test_https_without_credentials_required(tmp_path, url):
    with pytest.raises(ValueError):
        ConfluencePublishConfig.model_validate(config(tmp_path, server_url=url))


def test_preview_needs_no_credentials_or_network(tmp_path, monkeypatch):
    report_file(tmp_path, [event(), coverage()])
    monkeypatch.delenv("CONFLUENCE_USER", raising=False)
    monkeypatch.delenv("CONFLUENCE_API_TOKEN", raising=False)
    client = Mock(side_effect=AssertionError("Preview contacted Confluence"))
    monkeypatch.setattr(qualix_confluence, "ConfluenceClient", client)
    action = ConfluencePublishAction(
        "publish", config(tmp_path, preview=True, components=["missing"])
    )
    result = action.execute(".", ".")
    assert result["preview"]
    files = list((tmp_path / "preview").glob("*.storage.xml"))
    assert len(files) == 3
    assert any("NOT RUN" in path.read_text() for path in files)


def test_native_runner_executes_publisher_and_surfaces_errors(tmp_path, monkeypatch):
    report_file(tmp_path, [event()])
    registry = ExtensionRegistry()
    qualix_confluence.setup(registry)
    runner = ActionRunner()
    runner.registry = registry
    action = ActionConfig(
        name="publish", extension="confluence:publish", config=config(tmp_path, preview=True)
    )
    assert runner.run_action(action, "demo")["execution"]["preview"]
    action.config["preview"] = False
    monkeypatch.delenv("CONFLUENCE_USER", raising=False)
    assert runner.run_action(action, "demo")["status"] == "error"
    action.config["command"] = "must-not-run"
    monkeypatch.setattr(runner, "_execute_command", Mock(side_effect=AssertionError("shell ran")))
    assert runner.run_action(action, "demo")["status"] == "error"


def test_existing_shell_and_parse_actions_keep_execution_behavior(tmp_path, monkeypatch):
    import qualix_custom
    import qualix_junit

    registry = ExtensionRegistry()
    qualix_custom.setup(registry)
    qualix_junit.setup(registry)
    runner = ActionRunner()
    runner.registry = registry
    execute = Mock(return_value={"status": "success", "returncode": 0})
    monkeypatch.setattr(runner, "_execute_command", execute)
    shell = ActionConfig(
        name="build",
        extension="custom:shell",
        config={"command": "build", "working_directory": str(tmp_path)},
    )
    assert runner.run_action(shell, "demo")["status"] == "success"
    execute.assert_called_once_with(shell)
    parse = ActionConfig(
        name="parse",
        extension="junit:parse",
        config={"output_directory": str(tmp_path), "report_pattern": "*.xml"},
    )
    assert runner.run_action(parse, "demo")["execution"]["status"] == "parse-only"
    execute.assert_called_once()


def test_cli_publish_failure_is_nonzero(tmp_path, monkeypatch):
    report_file(tmp_path, [event()])
    monkeypatch.delenv("CONFLUENCE_USER", raising=False)
    payload = {
        "repository": "demo",
        "extensions": ["qualix_confluence"],
        "database": {"type": "sqlite", "connection_string": "sqlite:///:memory:"},
        "subprojects": {
            "reports": {
                "name": "reports",
                "actions": [
                    {
                        "name": "publish",
                        "extension": "confluence:publish",
                        "config": config(tmp_path),
                    }
                ],
            }
        },
    }
    path = tmp_path / "qualix.json"
    path.write_text(json.dumps(payload))
    result = CliRunner().invoke(cli.app, ["run", "--config", str(path)])
    assert result.exit_code == 1
    assert "Set CONFLUENCE_USER" in result.output


def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFLUENCE_USER", "test-user")
    monkeypatch.setenv("CONFLUENCE_API_TOKEN", "test-token")
    return ConfluenceClient(ConfluencePublishConfig.model_validate(config(tmp_path)))


def test_client_creation_update_and_unchanged(tmp_path, monkeypatch):
    api = client(tmp_path, monkeypatch)
    stored = {}
    writes = []

    def request(method, path, payload=None):
        if method == "GET" and path.startswith("/rest/api/content?"):
            return {"results": list(stored.values())}
        if method in ("POST", "PUT"):
            writes.append(method)
            page = copy.deepcopy(payload)
            page["id"] = "456"
            page.setdefault("version", {"number": 1})
            page.setdefault("ancestors", [{"id": "123"}])
            stored["page"] = page
            return page
        return stored["page"]

    monkeypatch.setattr(api, "request", request)
    first = api.store("Dashboard", "<p>First</p>", "123")
    assert first["operation"] == "created"
    assert stored["page"]["metadata"]["properties"]["content-appearance-published"] == {
        "value": "full-width"
    }
    assert api.store("Dashboard", "<p>First</p>", "123")["operation"] == "unchanged"
    updated = api.store("Dashboard", "<p>Second</p>", "123")
    assert updated["version"] == 2
    assert writes == ["POST", "PUT"]
    stored["page"]["metadata"]["properties"].pop("content-appearance-draft")
    assert api.store("Dashboard", "<p>Second</p>", "123")["operation"] == "updated"
    assert writes == ["POST", "PUT", "PUT"]
    api.config.full_width = False
    assert api.store("Dashboard", "<p>Second</p>", "123")["operation"] == "updated"
    assert stored["page"]["metadata"]["properties"]["content-appearance-published"] == {
        "value": "fixed-width"
    }
    assert api.store("Dashboard", "<p>Second</p>", "123")["operation"] == "unchanged"
    stored["page"]["ancestors"] = [{"id": "other"}]
    with pytest.raises(ValueError, match="unmanaged or relocated"):
        api.store("Dashboard", "<p>Second</p>", "123")


def test_width_readback_mismatch_fails(tmp_path, monkeypatch):
    api = client(tmp_path, monkeypatch)
    saved = {}

    def request(method, path, payload=None):
        if path.startswith("/rest/api/content?"):
            return {"results": []}
        if method == "POST":
            saved.update(copy.deepcopy(payload), id="456", version={"number": 1})
            saved["metadata"]["properties"].pop("content-appearance-published")
        return saved

    monkeypatch.setattr(api, "request", request)
    with pytest.raises(RuntimeError, match="read-back verification failed"):
        api.store("Dashboard", "<p>Report</p>", "123")


def test_client_refuses_unmanaged_page(tmp_path, monkeypatch):
    api = client(tmp_path, monkeypatch)
    monkeypatch.setattr(
        api,
        "request",
        Mock(
            return_value={
                "results": [
                    {
                        "body": {"storage": {"value": "<p>Someone else's content</p>"}},
                        "ancestors": [{"id": "123"}],
                    }
                ]
            }
        ),
    )
    with pytest.raises(ValueError, match="unmanaged"):
        api.store("Dashboard", "<p>Report</p>", "123")


def test_storage_normalization_ignores_only_server_generated_differences():
    original = (
        '<ac:structured-macro ac:name="status" ac:schema-version="1">'
        '<ac:parameter ac:name="title">PASSED</ac:parameter>'
        '<ac:parameter ac:name="colour">Green</ac:parameter></ac:structured-macro>'
        '<ac:link><ri:page ri:content-title="History" /></ac:link>'
    )
    saved = (
        '<ac:structured-macro ac:name="status" ac:schema-version="1" ac:macro-id="abc">'
        '<ac:parameter ac:name="colour">Green</ac:parameter>'
        '<ac:parameter ac:name="title">PASSED</ac:parameter></ac:structured-macro>'
        '<ac:link><ri:page ri:content-title="History" ri:version-at-save="2" /></ac:link>'
    )
    assert normalized_storage(original) == normalized_storage(saved)
    assert normalized_storage(original) != normalized_storage(saved.replace("PASSED", "FAILED"))
    assert normalized_storage(original) != normalized_storage(saved.replace("History", "Other"))
    assert normalized_storage("<p>&uarr; &nbsp; &lt; &amp;</p>") == normalized_storage(
        "<p>\u2191 \u00a0 &lt; &amp;</p>"
    )
    with pytest.raises(ValueError, match="Unknown entity"):
        normalized_storage("<p>&not_a_known_entity;</p>".replace("_", ""))


@pytest.mark.parametrize("code", [401, 403, 409, 429, 500])
def test_http_errors_explicit_and_credentials_not_in_message(tmp_path, monkeypatch, code):
    api = client(tmp_path, monkeypatch)
    api.opener = Mock()
    api.opener.open.side_effect = HTTPError("https://example.org", code, "test-token", {}, None)
    with pytest.raises(RuntimeError, match=f"HTTP {code}") as error:
        api.request("POST", "/rest/api/content", {})
    assert "test-token" not in str(error.value)


def test_network_and_redirect_errors(tmp_path, monkeypatch):
    api = client(tmp_path, monkeypatch)
    api.opener = Mock()
    api.opener.open.side_effect = URLError("test-token")
    with pytest.raises(RuntimeError, match="trusted CA"):
        api.request("GET", "/rest/api/content")
    with pytest.raises(ValueError, match="redirected"):
        NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.example")


def test_plain_python_credentials_resolve_without_environment_mutation(tmp_path, monkeypatch):
    import base64

    monkeypatch.delenv("CONFLUENCE_USER", raising=False)
    monkeypatch.delenv("CONFLUENCE_API_TOKEN", raising=False)
    action = ConfluencePublishAction("publish", config(tmp_path))
    action.extension_settings = {
        "confluence_server_user": "test-user",
        "confluence_api_token": "plain-test-token",
        "unrelated_setting": "ignored",
    }
    resolved = action.resolved_config()
    api = ConfluenceClient(resolved)
    assert api.authorization == "Basic " + base64.b64encode(b"test-user:plain-test-token").decode()
    assert "plain-test-token" not in repr(resolved)
    assert "plain-test-token" not in resolved.model_dump_json()
    action.extension_settings = {"confluence_api_token": {"invalid": "plain-test-token"}}
    with pytest.raises(ValueError) as error:
        action.resolved_config()
    assert "plain-test-token" not in str(error.value)


def test_hierarchy_and_publish_receipts(tmp_path, monkeypatch):
    report_file(tmp_path, [event(), coverage()])
    calls = []

    class FakeClient:
        def __init__(self, config):
            pass

        def check_parent(self):
            pass

        def store(self, title, body, parent):
            calls.append((title, body, parent))
            return {"id": "456" if len(calls) == 1 else "789", "url": "https://example.org"}

        def attach(self, page_id, attachment):
            attached.append((page_id, attachment["filename"]))
            return {"id": "1", "operation": "created"}

    attached = []
    monkeypatch.setattr(qualix_confluence, "ConfluenceClient", FakeClient)
    result = ConfluencePublishAction("publish", config(tmp_path)).execute(".", ".")
    assert result["status"] == "success"
    assert calls[0][2] == "123"
    assert calls[1][2] == "456"
    assert 'ri:content-title="Qualix test dashboard - controller"' in calls[0][1]
    assert len(json.loads((tmp_path / "preview/publication.json").read_text())["pages"]) == 2
    # Each page embeds exactly the charts uploaded to it: tests overview and component status on
    # the dashboard, then the component's evolution chart.
    assert [page for page, _ in attached] == ["456", "456", "789"]
    assert attached[0][1].startswith("overview-") and attached[1][1].startswith("status-")
    assert attached[2][1].startswith("evolution-")
    assert all(name.endswith(".png") for _, name in attached)
    for page, name in attached:
        assert f'ri:filename="{name}"' in calls[0 if page == "456" else 1][1]


def archived_event(tmp_path, content=b"<testsuites>full report</testsuites>", **kwargs):
    source = tmp_path / "unit_tests.xml"
    source.write_bytes(content)
    item = event(**kwargs)
    item["raw_reports"] = [{
        "path": source.name,
        "name": "unit_tests.xml",
        "sha256": hashlib.sha256(content).hexdigest(),
    }]
    return item


@pytest.mark.parametrize("kind", ["junit", "gcov"])
def test_runner_archives_exact_source_reports_and_preserves_history(tmp_path, kind):
    import qualix_gcov
    import qualix_junit

    registry = ExtensionRegistry()
    qualix_junit.setup(registry)
    qualix_gcov.setup(registry)
    runner = ActionRunner()
    runner.registry = registry
    if kind == "junit":
        name = "unit_tests.xml"
        content = (
            b'<testsuite name="s"><testcase name="t">'
            b'<system-out>raw output</system-out></testcase></testsuite>'
        )
    else:
        name = "coverage.json"
        content = b'{"files": [{"file": "src/file.c", "lines": [{"line_number": 1, "count": 5}]}]}'
    source = tmp_path / name
    source.write_bytes(content)
    aggregate = tmp_path / "reports.json"
    action = ActionConfig(name="parse", extension=kind + ":parse", config={
        "output_directory": str(tmp_path),
        "report_pattern": name,
        "append_report_file": str(aggregate),
    })
    assert runner.run_action(action, "demo", "controller")["status"] == "success"
    item = json.loads(aggregate.read_text())["reports"][0]
    snapshot = tmp_path / item["raw_reports"][0]["path"]
    assert snapshot.read_bytes() == content
    source.write_bytes(b"overwritten by next build")
    attachments = collect_reports(load_reports(str(aggregate), "demo"), str(aggregate))
    assert attachments[0]["content"] == content
    assert attachments[0]["sha256"] == hashlib.sha256(content).hexdigest()


def test_preview_expands_raw_downloads_without_network_or_inline_content(tmp_path, monkeypatch):
    content = b"<testsuites>PRIVATE RAW OUTPUT</testsuites>"
    item = archived_event(tmp_path, content, module='module <&"')
    report_file(tmp_path, [item, coverage()])
    monkeypatch.setattr(qualix_confluence, "ConfluenceClient", Mock(side_effect=AssertionError))
    result = ConfluencePublishAction("publish", config(tmp_path, preview=True)).execute(".", ".")
    assert result["preview"]
    bodies = [
        path.read_text() for path in (tmp_path / "preview").glob("*.storage.xml")
        if path.name != "summary.storage.xml"
    ]
    assert len(bodies) == 1
    body = bodies[0]
    assert 'ac:name="expand"' in body
    assert 'ri:attachment ri:filename=' in body
    assert "module &lt;&amp;&quot;" in body
    assert "2026-11-10T12:00:00+00:00" in body
    assert "PRIVATE RAW OUTPUT" not in body
    assert "Raw reports" not in (tmp_path / "preview/summary.storage.xml").read_text()
    ElementTree.fromstring('<root xmlns:ac="urn:ac" xmlns:ri="urn:ri">' + body + "</root>")


@pytest.mark.parametrize("failure", ["missing", "corrupt", "format"])
def test_snapshot_errors_fail_before_network(tmp_path, monkeypatch, failure):
    item = archived_event(tmp_path)
    source = tmp_path / "unit_tests.xml"
    if failure == "missing":
        source.unlink()
    elif failure == "corrupt":
        source.write_bytes(b"tampered")
    else:
        item["raw_reports"][0]["name"] = "not-a-report.txt"
    report_file(tmp_path, [item])
    api = Mock()
    monkeypatch.setattr(qualix_confluence, "ConfluenceClient", api)
    with pytest.raises((ValueError, FileNotFoundError)):
        ConfluencePublishAction("publish", config(tmp_path)).execute(".", ".")
    api.assert_not_called()
    assert ConfluencePublishAction(
        "publish", config(tmp_path, preview=True, upload_raw_reports=False)
    ).execute(".", ".")["preview"]


def test_attachment_multipart_integrity_and_idempotence(tmp_path, monkeypatch):
    from email.parser import BytesParser
    from email.policy import default

    content = b"<testsuites>\r\nraw & output\r\n</testsuites>"
    item = archived_event(tmp_path, content)
    attachment = collect_reports(models(item), str(tmp_path / "reports.json"))[0]
    api = client(tmp_path, monkeypatch)
    uploads = []
    saved = []

    def request(method, path, payload=None, **options):
        if options.get("binary"):
            return content
        if method == "POST":
            uploads.append((payload, options))
            saved.append({
                "id": "999",
                "title": attachment["filename"],
                "_links": {"download": "/wiki/download/attachments/789/report.xml"},
            })
        return {"results": saved}

    monkeypatch.setattr(api, "request", request)
    assert api.attach("789", attachment)["operation"] == "created"
    assert api.attach("789", attachment)["operation"] == "unchanged"
    assert len(uploads) == 1
    payload, options = uploads[0]
    assert options["headers"]["X-Atlassian-Token"] == "nocheck"
    message = BytesParser(policy=default).parsebytes(
        ("Content-Type: " + options["headers"]["Content-Type"] + "\r\n\r\n").encode() + payload
    )
    file_part = list(message.iter_parts())[1]
    assert file_part.get_filename() == attachment["filename"]
    assert file_part.get_payload(decode=True) == content


@pytest.mark.parametrize("failure", ["checksum", "upload", "unsafe-download"])
def test_attachment_failures_are_explicit(tmp_path, monkeypatch, failure):
    item = archived_event(tmp_path)
    attachment = collect_reports(models(item), str(tmp_path / "reports.json"))[0]
    api = client(tmp_path, monkeypatch)
    saved = []

    def request(method, path, payload=None, **options):
        if options.get("binary"):
            return b"wrong bytes"
        if method == "POST":
            if failure == "upload":
                raise RuntimeError("HTTP 403")
            saved.append({
                "id": "999",
                "title": attachment["filename"],
                "_links": {"download": (
                    "https://other.example/file" if failure == "unsafe-download"
                    else "/download/attachments/789/report.xml"
                )},
            })
        return {"results": saved}

    monkeypatch.setattr(api, "request", request)
    with pytest.raises((RuntimeError, ValueError), match="checksum|HTTP 403|unsafe"):
        api.attach("789", attachment)


def test_publish_attaches_on_component_page_and_records_receipts(tmp_path, monkeypatch):
    report_file(tmp_path, [archived_event(tmp_path)])
    api = Mock()
    api.store.side_effect = [
        {"id": "456", "url": "https://example.org"},
        {"id": "789", "url": "https://example.org"},
    ]
    api.attach.return_value = {"id": "999", "operation": "created"}
    monkeypatch.setattr(qualix_confluence, "ConfluenceClient", Mock(return_value=api))
    result = ConfluencePublishAction("publish", config(tmp_path)).execute(".", ".")
    # Overview chart on the dashboard, then the component's chart and raw report.
    assert [call.args[0] for call in api.attach.call_args_list] == ["456", "456", "789", "789"]
    names = [call.args[1]["filename"] for call in api.attach.call_args_list]
    assert names[0].startswith("overview-") and names[1].startswith("status-")
    assert names[2].endswith(".png") and names[3].endswith(".xml")
    assert result["pages"][0]["attachments"] == [{"id": "999", "operation": "created"}] * 2
    assert result["pages"][1]["attachments"][1]["id"] == "999"
    receipt = json.loads((tmp_path / "preview/publication.json").read_text())
    assert receipt["pages"][1]["attachments"] == [{"id": "999", "operation": "created"}] * 2


def test_distinct_executions_keep_distinct_attachment_names(tmp_path):
    item = archived_event(tmp_path)
    later = copy.deepcopy(item)
    later["timestamp"] = "2026-11-10T13:00:00Z"
    later["event_id"] = "later"
    attachments = collect_reports(models(item, later), str(tmp_path / "reports.json"))
    assert len({attachment["filename"] for attachment in attachments}) == 2
    assert attachments[0]["timestamp"] > attachments[1]["timestamp"]


def test_download_redirect_drops_credentials_and_requires_https():
    from urllib.request import Request

    original = Request(
        "https://example.atlassian.net/wiki/download/file",
        headers={"Authorization": "Basic private", "Accept": "*/*"},
    )
    redirect = AttachmentRedirect()
    request = redirect.redirect_request(
        original, None, 302, "", {}, "https://media.example/signed-file?token=example"
    )
    assert request.full_url == "https://media.example/signed-file?token=example"
    assert not request.has_header("Authorization")
    assert original.has_header("Authorization")
    for url in ("http://media.example/file", "https://user:password@media.example/file"):
        with pytest.raises(ValueError, match="unsafe URL"):
            redirect.redirect_request(original, None, 302, "", {}, url)


def test_request_uploads_bytes_and_downloads_binary_without_json_conversion(tmp_path, monkeypatch):
    from io import BytesIO

    api = client(tmp_path, monkeypatch)
    api.opener = Mock()
    api.opener.open.return_value = BytesIO(b'{"results": []}')
    payload = b"--multipart\r\n\x00\xff"
    api.request("POST", "/rest/api/content/789/child/attachment", payload, headers={
        "Content-Type": "multipart/form-data; boundary=example",
        "X-Atlassian-Token": "nocheck",
    })
    request = api.opener.open.call_args.args[0]
    assert request.data == payload
    assert request.get_header("Content-type") == "multipart/form-data; boundary=example"
    assert request.get_header("X-atlassian-token") == "nocheck"
    api.download_opener = Mock()
    api.download_opener.open.return_value = BytesIO(payload)
    assert api.request("GET", "/download/file.xml", binary=True) == payload
    request = api.download_opener.open.call_args.args[0]
    assert request.has_header("Authorization")
    assert request.get_header("Accept") == "*/*"


def git(branch="develop", commit="a" * 40, dirty=False):
    return {"branch": branch, "commit": commit, "describe": None, "commit_date": None, "dirty": dirty}


def with_git(item, **kwargs):
    return {**item, "git": git(**kwargs)}


def test_summary_and_history_report_source_revision():
    events = models(
        with_git(event("2026-11-11"), branch="develop", commit="1" * 40),
        with_git(coverage("2026-11-11"), branch="develop", commit="1" * 40),
        with_git(event("2026-11-12"), branch="bugfix/x", commit="2" * 40, dirty=True),
        coverage("2026-11-12"),
    )
    body = summary("demo", {"link": events}, {})
    assert "<code>bugfix/x</code>" in body
    assert "<code>222222222222</code> " + value_badge("dirty", "Yellow") in body
    assert "develop" not in body  # only the latest day's revision is summarized

    page = history("demo", "link", events)
    root = ElementTree.fromstring('<root xmlns:ac="urn:ac" xmlns:ri="urn:ri">' + page + "</root>")
    rows = root.findall("./table/tbody/tr")
    assert [cell.text for cell in rows[1]][:1] == ["Branch"]
    assert [cell.text for cell in rows[2]][:1] == ["Commit"]
    assert "<code>develop</code>" in page
    assert value_badge("bugfix/x", "Yellow") in page  # branch changed since previous day


def test_events_without_git_still_load_and_render_no_data():
    events = models(event("2026-11-11"))
    assert events[0].git is None
    assert value_badge("No data", "Grey") in summary("demo", {"c": events}, {})


def test_invalid_git_commit_rejected():
    with pytest.raises(ValueError):
        ReportEvent.model_validate(with_git(event(), commit="not-a-sha"))


def test_runner_records_git_revision_of_source(tmp_path):
    import subprocess
    import qualix_junit

    repo = tmp_path / "repo"
    repo.mkdir()
    run = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)
    run("init", "-q", "-b", "feature/abc")
    (repo / "f.c").write_text("int x;")
    run("add", "f.c")
    run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "init")
    (repo / "untracked.o").write_text("build output")
    sha = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()

    registry = ExtensionRegistry()
    qualix_junit.setup(registry)
    runner = ActionRunner()
    runner.registry = registry
    (tmp_path / "unit_tests.xml").write_text('<testsuite name="s"><testcase name="t"/></testsuite>')
    aggregate = tmp_path / "reports.json"
    action = ActionConfig(name="parse", extension="junit:parse", config={
        "source_directory": str(repo),
        "output_directory": str(tmp_path),
        "report_pattern": "unit_tests.xml",
        "append_report_file": str(aggregate),
    })
    assert runner.run_action(action, "demo", "controller")["status"] == "success"
    item = json.loads(aggregate.read_text())["reports"][0]
    assert item["git"]["branch"] == "feature/abc"
    assert item["git"]["commit"] == sha
    assert item["git"]["dirty"] is False  # untracked files do not count
    assert load_reports(str(aggregate), "demo")[0].git.commit == sha


def test_runner_omits_git_outside_a_repository(tmp_path):
    from qualix.utils.git import collect_git_info

    assert collect_git_info(str(tmp_path)) is None
    assert collect_git_info(str(tmp_path / "missing")) is None


def test_no_carry_forward_across_report_types():
    # Tests ran today but coverage did not: coverage must not come from yesterday.
    result = metrics(models(coverage("2026-11-11", covered=8), event("2026-11-12")))
    assert result["total"] == 10
    assert result["lines"] is None
    # Coverage today but no tests today: yesterday's tests must not be reused.
    result = metrics(models(event("2026-11-11"), coverage("2026-11-12", covered=8)))
    assert result["status"] == "NOT RUN"
    assert result["total"] == 0
    assert result["lines"] == 80


def _runner_with_all_extensions():
    import qualix_custom
    import qualix_gcov
    import qualix_junit

    registry = ExtensionRegistry()
    for ext in (qualix_custom, qualix_junit, qualix_gcov):
        ext.setup(registry)
    runner = ActionRunner()
    runner.registry = registry
    return runner


def test_failed_build_blocks_dependents_and_stale_reports_are_not_parsed(tmp_path):
    runner = _runner_with_all_extensions()
    # Leftover from a previous branch: a stale JUnit report and stale coverage in the output dirs.
    (tmp_path / "unit_tests.xml").write_text(
        '<testsuite name="s" tests="8" skipped="8">'
        + '<testcase name="t"><skipped message="Unable to find executable"/></testcase>' * 8
        + "</testsuite>"
    )
    (tmp_path / "coverage.json").write_text('{"files": []}')
    aggregate = tmp_path / "reports.json"
    common = {"working_directory": str(tmp_path), "output_directory": str(tmp_path),
              "append_report_file": str(aggregate)}
    build = ActionConfig(name="link-build", extension="custom:shell",
                         config={**common, "command": "exit 1"})
    tests = ActionConfig(name="link-unit-tests", extension="junit:parse", depends=["link-build"],
                         config={**common, "command": "true", "report_pattern": "unit_tests.xml"},
                         metadata={"component": "link"})
    cov = ActionConfig(name="link-coverage", extension="gcov:parse", depends=["link-unit-tests"],
                       config={**common, "report_pattern": "coverage.json"},
                       metadata={"component": "link"})

    assert runner.run_action(build, "demo", "link")["status"] == "failed"
    result = runner.run_action(tests, "demo", "link")
    assert result["status"] == "skipped" and result["blocked_by"] == ["link-build"]
    assert runner.run_action(cov, "demo", "link")["blocked_by"] == ["link-unit-tests"]

    reports = json.loads(aggregate.read_text())["reports"]
    assert [r["report_type"] for r in reports] == ["blocked", "blocked"]
    assert [r["data"]["blocked_report_type"] for r in reports] == ["unit_test", "coverage"]
    events = load_reports(str(aggregate), "demo")
    value = metrics(events)
    assert value["status"] == "BLOCKED" and value["total"] == 0 and value["lines"] is None
    body = summary("demo", {"link": events}, {})
    assert value_badge("BLOCKED", "Red") in body and "<code>link-build</code>" in body
    page = history("demo", "link", events)
    assert value_badge("BLOCKED", "Red") in page
    ElementTree.fromstring('<root xmlns:ac="urn:ac" xmlns:ri="urn:ri">' + page + "</root>")


def test_blocked_day_does_not_fall_back_to_previous_day():
    events = models(event("2026-11-11", component="link"), {
        **event("2026-11-12", kind="blocked", component="link"),
        "data": {"blocked_report_type": "unit_test", "blocked_by": ["link-build"]},
    })
    value = metrics(events)
    assert value["status"] == "BLOCKED" and value["total"] == 0


def test_dependency_not_run_in_session_does_not_block(tmp_path):
    runner = _runner_with_all_extensions()
    (tmp_path / "unit_tests.xml").write_text('<testsuite name="s"><testcase name="t"/></testsuite>')
    tests = ActionConfig(name="tests", extension="junit:parse", depends=["build"],
                         config={"output_directory": str(tmp_path), "report_pattern": "unit_tests.xml"})
    assert runner.run_action(tests, "demo", "c")["status"] == "success"


def test_failing_test_command_with_results_is_still_reported(tmp_path):
    runner = _runner_with_all_extensions()
    (tmp_path / "unit_tests.xml").write_text(
        '<testsuite name="s"><testcase name="t"><failure message="boom"/></testcase></testsuite>'
    )
    tests = ActionConfig(name="tests", extension="junit:parse", config={
        "command": "exit 8", "working_directory": str(tmp_path),
        "output_directory": str(tmp_path), "report_pattern": "unit_tests.xml"})
    result = runner.run_action(tests, "demo", "c")
    assert result["status"] == "success" and result["results_count"] == 1


def test_later_blocked_run_supersedes_earlier_result_of_same_module():
    stale = event("2026-11-12", component="link", module="link-unit-tests",
                  tests={"total": 8, "passed": 0, "failed": 0, "skipped": 8, "error": 0})
    blocked = {**event("2026-11-12", kind="blocked", component="link", module="link-unit-tests"),
               "timestamp": "2026-11-12T15:00:00Z",
               "data": {"blocked_report_type": "unit_test", "blocked_by": ["link-build"]}}
    assert metrics(models(stale, blocked))["status"] == "BLOCKED"
    rerun = {**stale, "event_id": "rerun", "timestamp": "2026-11-12T16:00:00Z",
             "data": {"tests": {"total": 8, "passed": 8, "failed": 0, "skipped": 0, "error": 0}}}
    assert metrics(models(stale, blocked, rerun))["status"] == "PASSED"


def test_history_embeds_evolution_chart_and_chart_is_deterministic():
    from qualix_confluence.chart import _markers, evolution_png
    from qualix_confluence.render import daily

    events = models(event("2026-11-11"), coverage("2026-11-11"), event("2026-11-12"))
    days, snapshots = daily(events)
    png = evolution_png("controller", [d.isoformat() for d in days], snapshots)
    assert png.startswith(b"\x89PNG") and png == evolution_png(
        "controller", [d.isoformat() for d in days], snapshots)
    page = history("demo", "controller", events, "evolution-abc.png")
    root = ElementTree.fromstring('<root xmlns:ac="urn:ac" xmlns:ri="urn:ri">' + page + "</root>")
    assert root.find(".//{urn:ri}attachment").get("{urn:ri}filename") == "evolution-abc.png"
    assert page.index("evolution-abc.png") < page.index("<table>")
    assert "ac:image" not in history("demo", "controller", events)

    nan = float("nan")
    assert _markers([1.0, 2.0]) == [0, 1]
    dense = [1.0] * 20
    dense[13] = dense[15] = nan
    assert _markers(dense) == [14]


def test_preview_writes_chart_png_next_to_page(tmp_path, monkeypatch):
    report_file(tmp_path, [event(), coverage()])
    action = ConfluencePublishAction("publish", config(tmp_path, preview=True))
    action.extension_settings = {}
    assert action.execute(str(tmp_path), str(tmp_path))["preview"] is True
    pngs = list((tmp_path / "preview").glob("*.png"))
    assert len(pngs) == 3 and all(png.read_bytes().startswith(b"\x89PNG") for png in pngs)
    assert {"summary.png", "status.png"} <= {png.name for png in pngs}
    page = (tmp_path / "preview/summary.storage.xml").read_text()
    assert page.index("overview-") < page.index("status-") < page.index("<table>")


def test_no_chart_when_nothing_is_plottable(tmp_path):
    blocked = {**event(kind="blocked"),
               "data": {"blocked_report_type": "unit_test", "blocked_by": ["build"]}}
    report_file(tmp_path, [blocked])
    action = ConfluencePublishAction("publish", config(tmp_path, preview=True))
    action.extension_settings = {}
    action.execute(str(tmp_path), str(tmp_path))
    # Only the component-status chart has something to show (one blocked component).
    assert [png.name for png in (tmp_path / "preview").glob("*.png")] == ["status.png"]
    assert all("ac:image" not in page.read_text()
               for page in (tmp_path / "preview").glob("*.storage.xml")
               if page.name != "summary.storage.xml")
    summary_page = (tmp_path / "preview/summary.storage.xml").read_text()
    assert "status-" in summary_page and "overview-" not in summary_page


def test_chart_markup_survives_confluence_save_normalization():
    from qualix_confluence.publisher import normalized_storage
    from qualix_confluence.render import chart_image

    sent = chart_image("evolution-abc.png", "controller")
    # What Confluence Cloud returns after saving (it drops ac:alt; may add version-at-save).
    saved = ('<p><ac:image ac:width="900"><ri:attachment ri:filename="evolution-abc.png" '
             'ri:version-at-save="1" /></ac:image></p>')
    assert "ac:alt" not in sent
    assert normalized_storage(sent) == normalized_storage(saved)


def test_overview_sums_latest_execution_and_daily_trend_across_components():
    from qualix_confluence.chart import dashboard_png
    from qualix_confluence.render import overview

    failing = {"tests": {"total": 4, "passed": 1, "failed": 1, "skipped": 1, "error": 1}}
    components = {
        "controller": models(event("2026-11-10"), event("2026-11-11", **failing)),
        "modem": models(event("2026-11-10", component="modem", **failing)),
        "empty": [],
    }
    latest, days, totals = overview(components)
    # Latest execution = each component's latest results, as in the summary table.
    assert latest == {"total": 8, "passed": 2, "failed": 2, "error": 2, "skipped": 2}
    # A day sums only the components that reported it: no carry-forward of modem to 11-11.
    assert days == ["2026-11-10", "2026-11-11"]
    assert [day["total"] for day in totals] == [14, 4]
    png = dashboard_png(latest, days, totals)
    assert png.startswith(b"\x89PNG") and png == dashboard_png(latest, days, totals)
    assert dashboard_png(latest, days[:1], totals[:1]).startswith(b"\x89PNG")  # single day

    assert overview({"controller": models(coverage())}) is None
    body = summary("demo", components, {}, "overview-abc.png")
    assert body.index('ri:filename="overview-abc.png"') < body.index("<table>")
    assert "ac:image" not in summary("demo", components, {})


def test_status_overview_counts_components_per_status_without_carry_forward():
    from qualix_confluence.chart import status_png
    from qualix_confluence.render import status_overview

    failing = {"tests": {"total": 2, "passed": 1, "failed": 1, "skipped": 0, "error": 0}}
    blocked = {**event("2026-11-11", kind="blocked", component="link"),
               "data": {"blocked_report_type": "unit_test", "blocked_by": ["build"]}}
    components = {
        "controller": models(event("2026-11-10"), event("2026-11-11", **failing)),
        "modem": models(event("2026-11-10", component="modem")),
        "link": models(blocked),
        "never": [],
    }
    latest, days, totals = status_overview(components)
    assert latest == {"PASSED": 1, "FAILED": 1, "BLOCKED": 1, "NOT RUN": 1, "PARTIAL": 0,
                      "total": 4}
    assert days == ["2026-11-10", "2026-11-11"]
    # Every component is counted each day; one without reports that day is NOT RUN.
    assert totals[0] == {"PASSED": 2, "FAILED": 0, "BLOCKED": 0, "NOT RUN": 2, "PARTIAL": 0,
                         "total": 4}
    assert totals[1] == {"PASSED": 0, "FAILED": 1, "BLOCKED": 1, "NOT RUN": 2, "PARTIAL": 0,
                         "total": 4}
    png = status_png(latest, days, totals)
    assert png.startswith(b"\x89PNG") and png == status_png(latest, days, totals)
    assert status_overview({"never": []}) is None
    body = summary("demo", components, {}, None, "status-abc.png")
    assert body.index('ri:filename="status-abc.png"') < body.index("<table>")
