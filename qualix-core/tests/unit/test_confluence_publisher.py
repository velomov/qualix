"""Confluence DashboardPublisher: preview output, page hierarchy, attachments and receipts
(Confluence client replaced by fakes; no network)."""

import json
import uuid
from unittest.mock import Mock
from xml.etree import ElementTree

import pytest

import qualix_confluence
from qualix_confluence import DashboardPublisher
from qualix_confluence.config_models import ConfluencePublishConfig
from tests.unit.test_confluence_render import archived_event, config, coverage, event, report_file


def publish(settings, progress=None):
    return DashboardPublisher(ConfluencePublishConfig.model_validate(settings), progress).publish()


def test_preview_needs_no_credentials_or_network(tmp_path, monkeypatch):
    report_file(tmp_path, [event(), coverage()])
    monkeypatch.delenv("CONFLUENCE_USER", raising=False)
    monkeypatch.delenv("CONFLUENCE_API_TOKEN", raising=False)
    client = Mock(side_effect=AssertionError("Preview contacted Confluence"))
    monkeypatch.setattr(qualix_confluence, "ConfluenceClient", client)
    result = publish(config(tmp_path, preview=True, components=["missing"]))
    assert result["preview"]
    files = list((tmp_path / "preview").glob("*.storage.xml"))
    assert len(files) == 3
    assert any("NOT RUN" in path.read_text() for path in files)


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
    result = publish(config(tmp_path))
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


def test_preview_expands_raw_downloads_without_network_or_inline_content(tmp_path, monkeypatch):
    content = b"<testsuites>PRIVATE RAW OUTPUT</testsuites>"
    item = archived_event(tmp_path, content, module='module <&"')
    report_file(tmp_path, [item, coverage()])
    monkeypatch.setattr(qualix_confluence, "ConfluenceClient", Mock(side_effect=AssertionError))
    result = publish(config(tmp_path, preview=True))
    assert result["preview"]
    bodies = [
        path.read_text()
        for path in (tmp_path / "preview").glob("*.storage.xml")
        if path.name != "summary.storage.xml"
    ]
    assert len(bodies) == 1
    body = bodies[0]
    assert 'ac:name="expand"' in body
    assert "ri:attachment ri:filename=" in body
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
        publish(config(tmp_path))
    api.assert_not_called()
    assert publish(config(tmp_path, preview=True, upload_raw_reports=False))["preview"]


def test_publish_attaches_on_component_page_and_records_receipts(tmp_path, monkeypatch):
    report_file(tmp_path, [archived_event(tmp_path)])
    api = Mock()
    api.store.side_effect = [
        {"id": "456", "url": "https://example.org"},
        {"id": "789", "url": "https://example.org"},
    ]
    api.attach.return_value = {"id": "999", "operation": "created"}
    monkeypatch.setattr(qualix_confluence, "ConfluenceClient", Mock(return_value=api))
    result = publish(config(tmp_path))
    # Overview chart on the dashboard, then the component's chart and raw report.
    assert [call.args[0] for call in api.attach.call_args_list] == ["456", "456", "789", "789"]
    names = [call.args[1]["filename"] for call in api.attach.call_args_list]
    assert names[0].startswith("overview-") and names[1].startswith("status-")
    assert names[2].endswith(".png") and names[3].endswith(".xml")
    assert result["pages"][0]["attachments"] == [{"id": "999", "operation": "created"}] * 2
    assert result["pages"][1]["attachments"][1]["id"] == "999"
    receipt = json.loads((tmp_path / "preview/publication.json").read_text())
    assert receipt["pages"][1]["attachments"] == [{"id": "999", "operation": "created"}] * 2


def test_preview_writes_chart_png_next_to_page(tmp_path, monkeypatch):
    report_file(tmp_path, [event(), coverage()])
    settings = config(tmp_path, preview=True)
    assert publish(settings)["preview"] is True
    pngs = list((tmp_path / "preview").glob("*.png"))
    assert len(pngs) == 3 and all(png.read_bytes().startswith(b"\x89PNG") for png in pngs)
    assert {"summary.png", "status.png"} <= {png.name for png in pngs}
    page = (tmp_path / "preview/summary.storage.xml").read_text()
    assert page.index("overview-") < page.index("status-") < page.index("<table>")


def test_no_chart_when_nothing_is_plottable(tmp_path):
    blocked = {
        **event(kind="blocked"),
        "data": {"blocked_report_type": "unit_test", "blocked_by": ["build"]},
    }
    report_file(tmp_path, [blocked])
    settings = config(tmp_path, preview=True)
    publish(settings)
    # Only the component-status chart has something to show (one blocked component).
    assert [png.name for png in (tmp_path / "preview").glob("*.png")] == ["status.png"]
    assert all(
        "ac:image" not in page.read_text()
        for page in (tmp_path / "preview").glob("*.storage.xml")
        if page.name != "summary.storage.xml"
    )
    summary_page = (tmp_path / "preview/summary.storage.xml").read_text()
    assert "status-" in summary_page and "overview-" not in summary_page


def test_progress_messages_are_reported(tmp_path, monkeypatch):
    report_file(tmp_path, [event(), coverage()])
    messages = []
    publish(config(tmp_path, preview=True), messages.append)
    assert messages and "1 component page(s) rendered" in messages[0]

    report_file(tmp_path, [event()])
    calls = []

    class FakeClient:
        def __init__(self, config):
            pass

        def check_parent(self):
            pass

        def store(self, title, body, parent):
            calls.append(title)
            return {"id": str(100 + len(calls))}

        def attach(self, page_id, attachment):
            return {"id": "1"}

    monkeypatch.setattr(qualix_confluence, "ConfluenceClient", FakeClient)
    messages.clear()
    publish(config(tmp_path), messages.append)
    assert messages[1:] == ["dashboard page published", "page 1/1 published: controller"]


def store_event(project, day="2026-11-11", kind="unit_test", git=None):
    item = {
        "event_id": uuid.uuid4().hex,
        "timestamp": f"{day}T12:00:00.000000Z",
        "project": project,
        "component": "link",
        "module": "link-" + kind,
        "report_type": kind,
        "tool": "junit",
        "schema_version": "1.0",
        "raw_reports": [],
    }
    if kind == "unit_test":
        item["data"] = {
            "tests": {"total": 8, "passed": 8, "failed": 0, "skipped": 0, "error": 0},
            "duration_sec": 0.5,
        }
    elif kind == "coverage":
        item["data"] = {
            "summary": {},
            "counts": {
                "lines_total": 100,
                "lines_covered": 85,
                "branches_total": 50,
                "branches_covered": 30,
                "functions_total": 20,
                "functions_covered": 19,
            },
        }
    else:
        item["data"] = {"blocked_report_type": "unit_test", "blocked_by": ["link-build"]}
    if git:
        item["git"] = git
    return item


def test_publisher_renders_identically_from_json_and_database(tmp_path):
    from qualix.reports.store import SqlReportStore

    project = "demo"
    db_url = f"sqlite:///{tmp_path / 'reports.db'}"
    events = [
        store_event(
            project,
            git={
                "branch": "b",
                "commit": "c" * 40,
                "describe": None,
                "commit_date": None,
                "dirty": True,
            },
        ),
        store_event(project, kind="coverage"),
        store_event(project, day="2026-11-12", kind="blocked"),
    ]
    aggregate = tmp_path / "reports.json"
    aggregate.write_text(
        json.dumps({"schema_version": "2.0", "project": project, "reports": events})
    )
    SqlReportStore(db_url).append_many(events)
    common = {
        "project": project,
        "server_url": "https://example.atlassian.net/wiki",
        "space_key": "QA",
        "parent_page_id": "1",
        "preview": True,
    }
    outputs = {}
    for name, source in (
        ("json", {"report_file": str(aggregate)}),
        ("db", {"report_store_url": db_url, "raw_reports_directory": str(tmp_path)}),
    ):
        publish({**common, **source, "output_directory": str(tmp_path / name)})
        outputs[name] = {p.name: p.read_bytes() for p in (tmp_path / name).iterdir()}
    assert outputs["json"] == outputs["db"] and len(outputs["db"]) >= 3


def test_unknown_report_types_are_ignored_by_the_dashboard(tmp_path):
    from qualix.reports.store import SqlReportStore

    custom = {**store_event("demo"), "report_type": "loc", "module": "loc", "data": {"lines": 7}}
    blocked_custom = {
        **store_event("demo", kind="blocked"),
        "data": {"blocked_report_type": "loc", "blocked_by": ["x"]},
    }
    events = [store_event("demo"), custom, blocked_custom]
    report_file(tmp_path, events)
    publish(config(tmp_path, preview=True))
    db_url = f"sqlite:///{tmp_path / 'reports.db'}"
    SqlReportStore(db_url).append_many(events)
    publish(
        config(
            tmp_path,
            preview=True,
            report_file=None,
            report_store_url=db_url,
            raw_reports_directory=str(tmp_path),
            output_directory=str(tmp_path / "db"),
        )
    )
    assert (tmp_path / "preview/summary.storage.xml").read_bytes() == (
        tmp_path / "db/summary.storage.xml"
    ).read_bytes()
    assert "BLOCKED" not in (tmp_path / "db/summary.storage.xml").read_text()


def test_publisher_requires_exactly_one_source():
    base = {
        "project": "p",
        "server_url": "https://example.atlassian.net/wiki",
        "space_key": "Q",
        "parent_page_id": "1",
    }
    with pytest.raises(ValueError):
        ConfluencePublishConfig.model_validate(base)
    with pytest.raises(ValueError):
        ConfluencePublishConfig.model_validate(
            {**base, "report_file": "a", "report_store_url": "b://"}
        )


def test_credentials_in_config_resolve_without_environment_and_stay_hidden(tmp_path, monkeypatch):
    import base64

    from qualix_confluence.publisher import ConfluenceClient

    monkeypatch.delenv("CONFLUENCE_USER", raising=False)
    monkeypatch.delenv("CONFLUENCE_API_TOKEN", raising=False)
    resolved = ConfluencePublishConfig.model_validate(
        config(tmp_path, server_user="test-user", api_token="plain-test-token")
    )
    api = ConfluenceClient(resolved)
    assert api.authorization == "Basic " + base64.b64encode(b"test-user:plain-test-token").decode()
    assert "plain-test-token" not in repr(resolved)
    assert "plain-test-token" not in resolved.model_dump_json()
    with pytest.raises(ValueError) as error:
        ConfluencePublishConfig.model_validate(
            config(tmp_path, api_token={"invalid": "plain-test-token"})
        )
    assert "plain-test-token" not in str(error.value)


def retrying_client(tmp_path, outcomes, **settings):
    from qualix_confluence.publisher import ConfluenceClient

    client = ConfluenceClient(
        ConfluencePublishConfig.model_validate(
            config(tmp_path, server_user="test-user", api_token="test-token", **settings)
        )
    )
    client.opener = Mock()
    client.opener.open.side_effect = outcomes
    client.sleep = Mock()
    return client


def http_error(code, retry_after=None):
    from email.message import Message
    from urllib.error import HTTPError

    headers = Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return HTTPError("https://example.invalid", code, "error", headers, None)


def ok():
    import io

    return io.BytesIO(b'{"ok": true}')


def test_transient_failures_are_retried_with_backoff(tmp_path):
    from urllib.error import URLError

    client = retrying_client(
        tmp_path, [URLError(ConnectionRefusedError("refused")), http_error(429, "7"), ok()]
    )
    assert client.request("POST", "/rest/api/content", {}) == {"ok": True}
    assert [call.args[0] for call in client.sleep.call_args_list] == [1.0, 7.0]


@pytest.mark.parametrize(
    "failure", [TimeoutError("timed out"), ConnectionResetError("reset"), "502", "504"]
)
def test_failures_after_sending_are_retried_only_for_reads(tmp_path, failure):
    error = http_error(int(failure)) if isinstance(failure, str) else failure
    client = retrying_client(tmp_path, [error, ok()])
    assert client.request("GET", "/rest/api/content/1") == {"ok": True}
    client = retrying_client(tmp_path, [error, ok()])
    with pytest.raises(RuntimeError):
        client.request("PUT", "/rest/api/content/1", {})
    assert client.opener.open.call_count == 1


def test_connection_error_names_the_reason_once_retries_are_exhausted(tmp_path):
    from urllib.error import URLError

    client = retrying_client(
        tmp_path, [URLError("[Errno -3] Temporary failure in name resolution")] * 3, retries=2
    )
    with pytest.raises(RuntimeError) as error:
        client.request("GET", "/rest/api/content/1?expand=version")
    message = str(error.value)
    assert "GET /rest/api/content/1: [Errno -3] Temporary failure in name resolution" in message
    assert "after 3 attempts" in message
    assert "expand" not in message
    assert [call.args[0] for call in client.sleep.call_args_list] == [1.0, 2.0]


def test_permanent_http_errors_are_not_retried(tmp_path):
    client = retrying_client(tmp_path, [http_error(409), ok()])
    with pytest.raises(RuntimeError, match="returned HTTP 409; check"):
        client.request("PUT", "/rest/api/content/1", {})
    client.sleep.assert_not_called()
