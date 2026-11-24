"""Render Confluence Storage Format, using native status macros and tables."""

from html import escape
from typing import Dict, List, Optional

from .attachments import RawAttachment
from .reports import GitInfo, ReportEvent, metrics

ARROWS = {"up": "\u2191", "down": "\u2193", "equal": "\u2192"}
RANK = {"NOT RUN": 0, "BLOCKED": 0, "FAILED": 1, "PARTIAL": 2, "PASSED": 3}


def value_badge(text: str, color: str) -> str:
    return (
        '<ac:structured-macro ac:name="status" ac:schema-version="1">'
        f'<ac:parameter ac:name="title">{escape(text)}</ac:parameter>'
        f'<ac:parameter ac:name="colour">{color}</ac:parameter>'
        "</ac:structured-macro>"
    )


def badge(status: str) -> str:
    color = {
        "PASSED": "Green",
        "FAILED": "Red",
        "PARTIAL": "Yellow",
        "NOT RUN": "Grey",
        "BLOCKED": "Red",
    }[status]
    return value_badge(status, color)


def percentage(value: Optional[float]) -> str:
    return "No data" if value is None else f"{value:.2f}%"


def test_value(text: str, value: dict) -> str:
    if not value["total"]:
        return value_badge(text, "Grey")
    return value_badge(text, "Green" if value["passed"] == value["total"] else "Red")


def coverage_value(value: Optional[float]) -> str:
    if value is None:
        return value_badge("No data", "Grey")
    color = "Green" if value >= 90 else "Yellow" if value >= 75 else "Red"
    return value_badge(percentage(value), color)


def trend(current: Optional[float], previous: Optional[float]) -> str:
    if current is None or previous is None:
        return ""
    current, previous = round(current, 2), round(previous, 2)
    direction = "up" if current > previous else "down" if current < previous else "equal"
    return " " + ARROWS[direction]


def short_commit(git: GitInfo) -> str:
    text = f"<code>{escape(git.commit[:12])}</code>"
    if git.dirty:
        text += " " + value_badge("dirty", "Yellow")
    return text


def branch_name(git: GitInfo) -> str:
    return escape(git.branch) if git.branch else "(detached)"


def source(revisions: List[GitInfo]) -> str:
    if not revisions:
        return value_badge("No data", "Grey")
    return "".join(
        f"<p>Branch: <code>{branch_name(git)}</code></p><p>Commit: {short_commit(git)}</p>"
        for git in revisions
    )


def overall(value: dict) -> str:
    text = badge(value["status"])
    if value["status"] == "BLOCKED":
        text += (
            "<p>Blocked by: "
            + ", ".join(f"<code>{escape(dep)}</code>" for dep in value["blocked_by"])
            + "</p>"
        )
    return text


def table(headers: List[str], rows: List[List[str]]) -> str:
    head = "<tr>" + "".join(f"<th>{cell}</th>" for cell in headers) + "</tr>"
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return "<table><tbody>" + head + body + "</tbody></table>"


def notice(project: str) -> str:
    return f"<p>Project: <strong>{escape(project)}</strong></p>"


OUTCOME_KEYS = ("total", "passed", "failed", "error", "skipped")


def overview(components: Dict[str, List[ReportEvent]]) -> Optional[tuple]:
    """Test counts summed over all components: the latest execution and one total per report day.

    The latest execution is each component's latest results (as in the summary table). A day sums
    only the components that reported that day; nothing is carried forward. ``None`` when no
    component has test results.
    """
    latest = dict.fromkeys(OUTCOME_KEYS, 0)
    per_day: Dict = {}
    for events in components.values():
        value = metrics(events)
        for key in OUTCOME_KEYS:
            latest[key] += value[key]
        for day, snapshot in zip(*daily(events)):
            totals = per_day.setdefault(day, dict.fromkeys(OUTCOME_KEYS, 0))
            for key in OUTCOME_KEYS:
                totals[key] += snapshot[key]
    if not latest["total"]:
        return None
    days = sorted(day for day, totals in per_day.items() if totals["total"])
    return latest, [day.isoformat() for day in days], [per_day[day] for day in days]


def status_overview(components: Dict[str, List[ReportEvent]]) -> Optional[tuple]:
    """Components counted per overall status: the latest status and one count per report day.

    The latest status is the one in the summary table. On a day, every component is counted: one
    without reports that day is NOT RUN (no carry-forward). ``None`` when nothing was reported.
    """

    def counts(statuses: List[str]) -> dict:
        value = dict.fromkeys(RANK, 0)
        for status in statuses:
            value[status] += 1
        return {**value, "total": len(statuses)}

    days = sorted({event.timestamp.date() for events in components.values() for event in events})
    if not days:
        return None
    latest = counts([metrics(events)["status"] for events in components.values()])
    totals = [
        counts(
            [
                metrics([event for event in events if event.timestamp.date() == day])["status"]
                for events in components.values()
            ]
        )
        for day in days
    ]
    return latest, [day.isoformat() for day in days], totals


def summary(
    project: str,
    components: Dict[str, List[ReportEvent]],
    links: Dict[str, str],
    chart: Optional[str] = None,
    status_chart: Optional[str] = None,
) -> str:
    rows = []
    for component, events in sorted(components.items()):
        value = metrics(events)
        label = escape(component)
        if component in links:
            text = component.replace("]]>", "]]]]><![CDATA[>")
            label = (
                f'<ac:link><ri:page ri:content-title="{escape(links[component], quote=True)}" />'
                f"<ac:plain-text-link-body><![CDATA[{text}]]></ac:plain-text-link-body></ac:link>"
            )
        rows.append(
            [
                label,
                overall(value),
                "<p>Passed / Total: "
                + test_value(f"{value['passed']} / {value['total']}", value)
                + "</p><p>Failures + Errors: "
                + test_value(str(value["failed"] + value["error"]), value)
                + "</p><p>Skipped: "
                + test_value(str(value["skipped"]), value)
                + "</p>",
                "<p>Line: "
                + coverage_value(value["lines"])
                + "</p><p>Branch: "
                + coverage_value(value["branches"])
                + "</p><p>Function: "
                + coverage_value(value["functions"])
                + "</p>",
                source(value["revisions"]),
                max(event.timestamp for event in events).date().isoformat()
                if events
                else "No data",
            ]
        )
    return (
        "<h1>Latest component status</h1>"
        + notice(project)
        + (chart_image(chart) if chart else "")
        + (chart_image(status_chart) if status_chart else "")
        + table(
            [
                "Component",
                "Overall",
                "Test Results",
                "Coverage Results",
                "Source (git)",
                "Last Report Date",
            ],
            rows,
        )
    )


def source_rows(snapshots: List[dict]) -> List[List[str]]:
    """Branch and commit rows; a branch differing from the previous day is flagged in yellow."""
    branches, commits = ["Branch"], ["Commit"]
    previous = None
    for value in snapshots:
        revisions = value["revisions"]
        if not revisions:
            branches.append(value_badge("No data", "Grey"))
            commits.append(value_badge("No data", "Grey"))
            continue
        names = sorted({branch_name(git) for git in revisions})
        if previous is not None and names != previous:
            branches.append(" ".join(value_badge(name, "Yellow") for name in names))
        else:
            branches.append("<br />".join(f"<code>{name}</code>" for name in names))
        commits.append("<br />".join(short_commit(git) for git in revisions))
        previous = names
    return [branches, commits]


def daily(events: List[ReportEvent]) -> tuple:
    """Days that have reports (no synthetic dates) and the metrics snapshot of each."""
    days = sorted({event.timestamp.date() for event in events})
    snapshots = [
        metrics([event for event in events if event.timestamp.date() == day]) for day in days
    ]
    return days, snapshots


def chart_image(filename: str, component: str = "") -> str:
    # Only attributes Confluence keeps on save: it drops ac:alt, which would fail the publisher's
    # read-back verification. The daily table below is the chart's text alternative.
    return (
        '<p><ac:image ac:width="900">'
        f'<ri:attachment ri:filename="{escape(filename, quote=True)}" /></ac:image></p>'
    )


def history(
    project: str, component: str, events: List[ReportEvent], chart: Optional[str] = None
) -> str:
    days, snapshots = daily(events)
    rows = source_rows(snapshots)
    for key, title in (
        ("status", "Overall"),
        ("pass_rate", "Test pass rate"),
        ("counts", "Passed / Total"),
        ("failed", "Failed"),
        ("error", "Errors"),
        ("skipped", "Skipped"),
        ("lines", "Line coverage"),
        ("branches", "Branch coverage"),
        ("functions", "Function coverage"),
    ):
        cells = [title]
        previous = None
        for value in snapshots:
            current = None
            if key == "status":
                cell = overall(value)
                if value["total"]:
                    current = RANK[value["status"]]
            elif key == "counts":
                cell = test_value(f"{value['passed']} / {value['total']}", value)
            elif key in ("failed", "error", "skipped"):
                cell = test_value(str(value[key]) if value["total"] else "No data", value)
            else:
                current = value[key]
                cell = (
                    test_value(percentage(current), value)
                    if key == "pass_rate"
                    else coverage_value(current)
                )
            cells.append(cell + trend(current, previous))
            previous = current
        rows.append(cells)
    legend = ""
    body = f"<h1>{escape(component)}: daily evolution</h1>" + notice(project) + legend
    if not days:
        return body + "<p>No reports available.</p>" + badge("NOT RUN")
    if chart:
        body += chart_image(chart)
    return body + table(["Metric"] + [day.isoformat() for day in days], rows)


def raw_reports(attachments: List[RawAttachment]) -> str:
    rows = []
    for attachment in attachments:
        filename = escape(attachment["filename"], quote=True)
        link = (
            f'<ac:link><ri:attachment ri:filename="{filename}" />'
            f"<ac:link-body>{escape(attachment['label'])}</ac:link-body></ac:link>"
        )
        rows.append(
            [
                escape(attachment["module"]),
                escape(attachment["report_type"]),
                escape(attachment["timestamp"]),
                escape(attachment["commit"]) if attachment["commit"] else "",
                link,
            ]
        )
    if not rows:
        return ""
    return (
        '<ac:structured-macro ac:name="expand" ac:schema-version="1">'
        '<ac:parameter ac:name="title">Raw reports</ac:parameter>'
        "<ac:rich-text-body>"
        + table(["Module", "Report", "Execution (UTC)", "Commit", "Download"], rows)
        + "</ac:rich-text-body></ac:structured-macro>"
    )
