"""Confluence dashboard: report selection, storage rendering, charts, storage normalization and
the REST client (HTTP mocked)."""

import copy
import hashlib
import json
from unittest.mock import Mock
from urllib.error import HTTPError, URLError
from xml.etree import ElementTree

import pytest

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
        "total": 10,
        "passed": 6,
        "failed": 1,
        "error": 1,
        "skipped": 2,
    }
    counts = {
        "lines_total": 100,
        "lines_covered": 90,
        "branches_total": 100,
        "branches_covered": 80,
        "functions_total": 100,
        "functions_covered": 70,
    }
    body = summary(
        "demo",
        {
            "controller": models(
                event(tests=tests), event(kind="coverage", module="coverage", counts=counts)
            )
        },
        {},
    )
    root = ElementTree.fromstring('<root xmlns:ac="urn:ac" xmlns:ri="urn:ri">' + body + "</root>")
    header, row = root.findall("./table/tbody/tr")
    assert [cell.text for cell in header] == [
        "Component",
        "Overall",
        "Test Results",
        "Coverage Results",
        "Source (git)",
        "Last Report Date",
    ]
    assert len(row) == 6
    assert [p.text for p in row[2].findall("p")] == [
        "Passed / Total: ",
        "Failures + Errors: ",
        "Skipped: ",
    ]
    assert [p.text for p in row[3].findall("p")] == ["Line: ", "Branch: ", "Function: "]
    assert [
        cell.text
        for cell in row[2].findall(".//{urn:ac}parameter")
        if cell.get("{urn:ac}name") == "title"
    ] == ["6 / 10", "2", "2"]
    assert [
        cell.text
        for cell in row[3].findall(".//{urn:ac}parameter")
        if cell.get("{urn:ac}name") == "title"
    ] == ["90.00%", "80.00%", "70.00%"]
    assert row[5].text == "2026-11-10"


@pytest.mark.parametrize(
    "events",
    [
        models(event("2026-11-09"), coverage("2026-11-11")),
        models(event("2026-11-11")),
        models(coverage("2026-11-11")),
    ],
)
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
        f"<td>{coverage_value(80)}</td><td>{coverage_value(None)}</td><td>{coverage_value(80)}</td>"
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
    expected = value_badge(f"{tests['passed']} / {tests['total']}", color)
    for body in (
        summary("demo", {"controller": events}, {}),
        history("demo", "controller", events),
    ):
        assert expected in body
        assert coverage_value(75) in body
        assert coverage_value(None) in body


@pytest.mark.parametrize("invalid", ["project", "timestamp", "counts", "duplicate"])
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
    with pytest.raises(ValueError):
        load_reports(str(report_file(tmp_path, events)), "demo")


def test_unknown_report_types_are_skipped_not_rejected(tmp_path):
    # Report types the dashboard does not render (plugins, static analysis...) share the history.
    unknown = {**event(), "event_id": "x", "report_type": "unknown", "data": {"anything": 1}}
    loaded = load_reports(str(report_file(tmp_path, [unknown, event()])), "demo")
    assert [item.report_type for item in loaded] == ["unit_test"]


@pytest.mark.parametrize(
    "url", ["http://example.org", "https://user:token@example.org", "https://example.org?q=x"]
)
def test_https_without_credentials_required(tmp_path, url):
    with pytest.raises(ValueError):
        ConfluencePublishConfig.model_validate(config(tmp_path, server_url=url))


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


def archived_event(tmp_path, content=b"<testsuites>full report</testsuites>", **kwargs):
    source = tmp_path / "unit_tests.xml"
    source.write_bytes(content)
    item = event(**kwargs)
    item["raw_reports"] = [
        {
            "path": source.name,
            "name": "unit_tests.xml",
            "sha256": hashlib.sha256(content).hexdigest(),
        }
    ]
    return item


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
            saved.append(
                {
                    "id": "999",
                    "title": attachment["filename"],
                    "_links": {"download": "/wiki/download/attachments/789/report.xml"},
                }
            )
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
            saved.append(
                {
                    "id": "999",
                    "title": attachment["filename"],
                    "_links": {
                        "download": (
                            "https://other.example/file"
                            if failure == "unsafe-download"
                            else "/download/attachments/789/report.xml"
                        )
                    },
                }
            )
        return {"results": saved}

    monkeypatch.setattr(api, "request", request)
    with pytest.raises((RuntimeError, ValueError), match="checksum|HTTP 403|unsafe"):
        api.attach("789", attachment)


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
    api.request(
        "POST",
        "/rest/api/content/789/child/attachment",
        payload,
        headers={
            "Content-Type": "multipart/form-data; boundary=example",
            "X-Atlassian-Token": "nocheck",
        },
    )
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
    return {
        "branch": branch,
        "commit": commit,
        "describe": None,
        "commit_date": None,
        "dirty": dirty,
    }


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


def test_git_info_is_omitted_outside_a_repository(tmp_path):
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


def test_blocked_day_does_not_fall_back_to_previous_day():
    events = models(
        event("2026-11-11", component="link"),
        {
            **event("2026-11-12", kind="blocked", component="link"),
            "data": {"blocked_report_type": "unit_test", "blocked_by": ["link-build"]},
        },
    )
    value = metrics(events)
    assert value["status"] == "BLOCKED" and value["total"] == 0


def test_later_blocked_run_supersedes_earlier_result_of_same_module():
    stale = event(
        "2026-11-12",
        component="link",
        module="link-unit-tests",
        tests={"total": 8, "passed": 0, "failed": 0, "skipped": 8, "error": 0},
    )
    blocked = {
        **event("2026-11-12", kind="blocked", component="link", module="link-unit-tests"),
        "timestamp": "2026-11-12T15:00:00Z",
        "data": {"blocked_report_type": "unit_test", "blocked_by": ["link-build"]},
    }
    assert metrics(models(stale, blocked))["status"] == "BLOCKED"
    rerun = {
        **stale,
        "event_id": "rerun",
        "timestamp": "2026-11-12T16:00:00Z",
        "data": {"tests": {"total": 8, "passed": 8, "failed": 0, "skipped": 0, "error": 0}},
    }
    assert metrics(models(stale, blocked, rerun))["status"] == "PASSED"


def test_history_embeds_evolution_chart_and_chart_is_deterministic():
    from qualix_confluence.chart import _markers, evolution_png
    from qualix_confluence.render import daily

    events = models(event("2026-11-11"), coverage("2026-11-11"), event("2026-11-12"))
    days, snapshots = daily(events)
    png = evolution_png("controller", [d.isoformat() for d in days], snapshots)
    assert png.startswith(b"\x89PNG") and png == evolution_png(
        "controller", [d.isoformat() for d in days], snapshots
    )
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


def test_chart_markup_survives_confluence_save_normalization():
    from qualix_confluence.publisher import normalized_storage
    from qualix_confluence.render import chart_image

    sent = chart_image("evolution-abc.png", "controller")
    # What Confluence Cloud returns after saving (it drops ac:alt; may add version-at-save).
    saved = (
        '<p><ac:image ac:width="900"><ri:attachment ri:filename="evolution-abc.png" '
        'ri:version-at-save="1" /></ac:image></p>'
    )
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
    blocked = {
        **event("2026-11-11", kind="blocked", component="link"),
        "data": {"blocked_report_type": "unit_test", "blocked_by": ["build"]},
    }
    components = {
        "controller": models(event("2026-11-10"), event("2026-11-11", **failing)),
        "modem": models(event("2026-11-10", component="modem")),
        "link": models(blocked),
        "never": [],
    }
    latest, days, totals = status_overview(components)
    assert latest == {
        "PASSED": 1,
        "FAILED": 1,
        "BLOCKED": 1,
        "NOT RUN": 1,
        "PARTIAL": 0,
        "total": 4,
    }
    assert days == ["2026-11-10", "2026-11-11"]
    # Every component is counted each day; one without reports that day is NOT RUN.
    assert totals[0] == {
        "PASSED": 2,
        "FAILED": 0,
        "BLOCKED": 0,
        "NOT RUN": 2,
        "PARTIAL": 0,
        "total": 4,
    }
    assert totals[1] == {
        "PASSED": 0,
        "FAILED": 1,
        "BLOCKED": 1,
        "NOT RUN": 2,
        "PARTIAL": 0,
        "total": 4,
    }
    png = status_png(latest, days, totals)
    assert png.startswith(b"\x89PNG") and png == status_png(latest, days, totals)
    assert status_overview({"never": []}) is None
    body = summary("demo", components, {}, None, "status-abc.png")
    assert body.index('ri:filename="status-abc.png"') < body.index("<table>")
