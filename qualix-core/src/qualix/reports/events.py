"""The event: the contract between parsers, sinks, stores and dashboards.

One event is produced per parsed report (or per blocked reporting task). Its schema is published
with ``qualix schema --events``; see docs/EVENTS.md.

Versions (``schema_version``):

* 1.0 - envelope, ``data``, optional ``git`` and ``raw_reports``.
* 1.1 - adds ``task``, ``run_id`` and the optional ``metrics`` list. Readers accept both.

The JSON history file has its own format version (``{"schema_version": "2.0", "project",
"reports": [events]}``), independent of the event version.
"""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

EVENT_SCHEMA_VERSION = "1.1"


class GitInfo(BaseModel):
    model_config = ConfigDict(extra="allow")

    branch: Optional[str] = Field(default=None, description="None when HEAD is detached")
    commit: str = Field(description="Full commit hash")
    describe: Optional[str] = None
    commit_date: Optional[str] = None
    dirty: Optional[bool] = Field(default=None, description="Tracked files modified")


class RawReport(BaseModel):
    path: str = Field(description="Snapshot path, relative to the archive directory")
    name: str = Field(description="Original file name")
    sha256: str


class Metric(BaseModel):
    name: str = Field(description="Dotted name, e.g. 'tests.failed'")
    value: float
    subject: Optional[str] = Field(default=None, description="What it measures (file, suite...)")


class Event(BaseModel):
    """A report event (JSON object)."""

    model_config = ConfigDict(extra="allow", title="Qualix event")

    event_id: str = Field(description="UUID; storing the same event twice is a no-op")
    timestamp: str = Field(description="UTC, ISO 8601 with a trailing Z")
    project: str
    component: str = Field(description="metadata.component, else the task's component")
    module: str = Field(description="metadata.module, else the task's name")
    report_type: str = Field(
        description="unit_test, coverage, static_analysis, complexity, build_diagnostics, "
        "dependencies, blocked, or a type added by a plugin"
    )
    tool: str = Field(description="Producer, e.g. junit, cppcheck")
    schema_version: str = Field(description="Event format version (1.0, 1.1)")
    data: Dict[str, Any] = Field(description="Summary built by the report type")
    task: Optional[str] = Field(default=None, description="Task id (1.1+)")
    run_id: Optional[str] = Field(default=None, description="Run that produced it (1.1+)")
    git: Optional[GitInfo] = None
    raw_reports: List[RawReport] = Field(default_factory=list)
    metrics: Optional[List[Metric]] = Field(
        default=None,
        description="Numbers for the generic report_metrics table (1.1+); when absent, every "
        "numeric value of data is used",
    )
