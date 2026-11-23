"""Validate aggregate report events and select the latest metrics without stale carry-forward."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from qualix.reports.analysis import ANALYSIS_REPORT_TYPES
from qualix.reports.build import BUILD_REPORT_TYPES


class TestCounts(BaseModel):
    model_config = ConfigDict(strict=True)
    total: int = Field(ge=0)
    passed: int = Field(ge=0)
    failed: int = Field(ge=0)
    skipped: int = Field(ge=0)
    error: int = Field(ge=0)

    @model_validator(mode="after")
    def consistent(self):
        if self.total != self.passed + self.failed + self.skipped + self.error:
            raise ValueError("Test total must equal passed + failed + skipped + error")
        return self


class CoverageCounts(BaseModel):
    model_config = ConfigDict(strict=True)
    lines_total: int = Field(ge=0)
    lines_covered: int = Field(ge=0)
    branches_total: int = Field(default=0, ge=0)
    branches_covered: int = Field(default=0, ge=0)
    functions_total: int = Field(default=0, ge=0)
    functions_covered: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def consistent(self):
        for metric in ("lines", "branches", "functions"):
            if getattr(self, metric + "_covered") > getattr(self, metric + "_total"):
                raise ValueError(f"{metric}_covered exceeds {metric}_total")
        return self


class EventData(BaseModel):
    tests: Optional[TestCounts] = None
    counts: Optional[CoverageCounts] = None
    blocked_report_type: Optional[Literal["unit_test", "coverage"]] = None
    blocked_by: List[str] = Field(default_factory=list)


class RawReport(BaseModel):
    path: str = Field(min_length=1)
    name: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class GitInfo(BaseModel):
    model_config = ConfigDict(frozen=True)
    branch: Optional[str] = None
    commit: str = Field(pattern=r"^[0-9a-f]{7,64}$")
    describe: Optional[str] = None
    commit_date: Optional[datetime] = None
    dirty: Optional[bool] = None


class ReportEvent(BaseModel):
    event_id: str = Field(min_length=1)
    timestamp: datetime
    project: str = Field(min_length=1)
    component: str = Field(min_length=1)
    module: str = Field(min_length=1)
    report_type: Literal["unit_test", "coverage", "blocked"]
    data: EventData
    raw_reports: List[RawReport] = Field(default_factory=list)
    git: Optional[GitInfo] = None

    @model_validator(mode="after")
    def complete(self):
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("Report timestamps must include a timezone")
        self.timestamp = self.timestamp.astimezone(timezone.utc)
        if self.report_type == "unit_test" and self.data.tests is None:
            raise ValueError("Unit-test report is missing data.tests")
        if self.report_type == "coverage" and self.data.counts is None:
            raise ValueError("Coverage report is missing data.counts")
        if self.report_type == "blocked" and not self.data.blocked_by:
            raise ValueError("Blocked report is missing data.blocked_by")
        return self


class ReportFile(BaseModel):
    schema_version: Literal["2.0"]
    project: str
    reports: List[ReportEvent]


def rendered(item: dict) -> bool:
    """Whether the dashboard renders this raw event. Static-analysis, complexity and build
    (compiler diagnostics, dependencies) events share the store but are analysed in BI tools, so
    they are skipped here. Any other report type is
    kept, so a corrupt or unknown event still fails validation explicitly."""
    if not isinstance(item, dict):
        return True
    report_type = item.get("report_type")
    if report_type == "blocked":
        report_type = (item.get("data") or {}).get("blocked_report_type")
    return report_type not in ANALYSIS_REPORT_TYPES + BUILD_REPORT_TYPES


def load_reports(path: str, project: str) -> List[ReportEvent]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, dict) and isinstance(raw.get("reports"), list):
        raw = {**raw, "reports": [item for item in raw["reports"] if rendered(item)]}
    payload = ReportFile.model_validate(raw)
    if payload.project != project:
        raise ValueError("Report file project does not match configured project")
    return _validated(payload.reports, project)


def load_store(url: str, project: str) -> List[ReportEvent]:
    """Events of ``project`` from a report database (see ``qualix.reports.store``)."""
    from qualix.reports.store import SqlReportStore, is_database_url, open_store

    store = open_store(url)
    if not isinstance(store, SqlReportStore) or not is_database_url(store.url):
        raise ValueError("report_store_url must be a database URL")
    return _validated(
        [ReportEvent.model_validate(item) for item in store.load(project) if rendered(item)], project
    )


def _validated(events: List[ReportEvent], project: str) -> List[ReportEvent]:
    if any(event.project != project for event in events):
        raise ValueError("Report file project does not match configured project")
    unique: Dict[str, ReportEvent] = {}
    for event in events:
        previous = unique.get(event.event_id)
        if previous is not None and previous != event:
            raise ValueError(f"Conflicting duplicate event_id: {event.event_id}")
        unique[event.event_id] = event
    return list(unique.values())


def latest(events: List[ReportEvent], report_type: str) -> List[ReportEvent]:
    if not events:
        return []
    # Never combine today's results with stale results from an earlier date, whether from another
    # module or another report type: if today's run produced tests but no coverage (or the reverse),
    # the missing type is reported as "No data" instead of carrying the previous day forward.
    day = max(event.timestamp.date() for event in events)
    # The last event of each module that day wins whatever its type, so a later "blocked" run
    # supersedes an earlier (possibly stale) result of the same module, and vice versa.
    modules: Dict[str, ReportEvent] = {}
    for event in sorted(events, key=lambda item: (item.timestamp, item.event_id)):
        if event.timestamp.date() == day:
            modules[event.module] = event
    return [event for event in modules.values() if event.report_type == report_type]


def revisions(events: List[ReportEvent]) -> List[GitInfo]:
    """Distinct source revisions behind the latest test and coverage results, newest first."""
    selected = latest(events, "unit_test") + latest(events, "coverage") + latest(events, "blocked")
    found: List[GitInfo] = []
    for event in sorted(selected, key=lambda item: (item.timestamp, item.event_id), reverse=True):
        if event.git is not None and event.git not in found:
            found.append(event.git)
    return found


def metrics(events: List[ReportEvent]) -> dict:
    tests = [event.data.tests for event in latest(events, "unit_test")]
    counts = {
        key: sum(getattr(test, key) for test in tests if test is not None)
        for key in ("total", "passed", "failed", "error", "skipped")
    }
    blocked_events = latest(events, "blocked")
    blocked_modules = {event.module for event in blocked_events}
    # Report root causes only: a dependency that was itself blocked is not the reason.
    blocked = sorted({
        dep for event in blocked_events for dep in event.data.blocked_by
        if dep not in blocked_modules
    }) or sorted({dep for event in blocked_events for dep in event.data.blocked_by})
    status = "NOT RUN"
    if blocked and not counts["total"]:
        status = "BLOCKED"
    elif counts["failed"] or counts["error"]:
        status = "FAILED"
    elif counts["total"] and counts["passed"] == counts["total"]:
        status = "PASSED"
    elif counts["passed"]:
        status = "PARTIAL"
    result = {
        **counts,
        "revisions": revisions(events),
        "blocked_by": blocked,
        "status": status,
        "pass_rate": counts["passed"] / counts["total"] * 100 if counts["total"] else None,
    }
    coverage = [event.data.counts for event in latest(events, "coverage")]
    for metric in ("lines", "branches", "functions"):
        total = sum(getattr(item, metric + "_total") for item in coverage if item is not None)
        covered = sum(getattr(item, metric + "_covered") for item in coverage if item is not None)
        result[metric] = covered / total * 100 if total else None
    for report_type in ("unit_test", "coverage"):
        selected = latest(events, report_type)
        result[report_type + "_timestamp"] = (
            max(event.timestamp for event in selected).isoformat() if selected else "No data"
        )
    return result
