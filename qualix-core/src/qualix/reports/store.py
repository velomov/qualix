"""Storage for report events (the history): JSON file or SQL database (SQLModel).

An *event* is the envelope the engine builds per parsed report (see ``docs/EVENTS.md``):
``event_id, timestamp, project, component, module, report_type, tool, schema_version, data``
plus optional ``task``, ``run_id``, ``git``, ``raw_reports`` and ``metrics``. Every backend stores and returns events unchanged, so
consumers (the Confluence publisher, the audit) behave identically whichever backend is used.

The SQL backend additionally projects each event onto typed columns and its detail entries onto
fact tables keyed by ``event_id``:

* ``report_test_cases``   - every test case of a ``unit_test`` event.
* ``report_findings``     - every finding of a ``static_analysis`` event (any analyzer).
* ``report_code_metrics`` - every function/file of a ``complexity`` event (any metrics tool).
* ``report_build_diagnostics`` - every compiler diagnostic of a ``build_diagnostics`` event (any
  compiler: gcc, clang, rustc, ...).
* ``report_build_artifacts`` - the size of every binary of a ``build_diagnostics`` event.
* ``report_dependency_nodes`` / ``report_dependency_edges`` - the modules and links of a
  ``dependencies`` event (any dependency-graph source).
* ``report_metrics``      - the numbers of every event of any report type (``event.metrics``, else
  every numeric value of ``data`` by dotted path), so report types added by plugins are queryable.

and creates these views for BI tools (Tableau, Power BI, Grafana):

* ``report_events_flat`` - one row per event, no JSON, coverage percentages computed.
* ``component_daily``    - one row per project/component/UTC day of tests and coverage, using the
  dashboard's rules: the last event of each module that day wins (whatever its type) and nothing
  is carried forward from another day.
* ``report_metrics_flat`` - one row per number per event, with the event's context columns.
* ``test_cases_flat``    - one row per test case per event, with its duration and the event's
  project/component/module/day/git columns.
* ``findings_flat`` / ``code_metrics_flat`` - one row per finding / measured entity, with the
  event's context columns.
* ``analysis_events_flat``     - one row per static-analysis/complexity event with its totals.
* ``component_analysis_daily`` - one row per project/component/UTC day of analysis results, same
  "last event of each module that day" rule as ``component_daily``.
* ``file_analysis_daily`` / ``function_analysis_daily`` / ``findings_daily`` - the same daily
  snapshot per file, per function (with the findings inside it) and per finding (with its
  enclosing function), linked by ``component_key`` / ``file_key`` / ``function_key``.
* ``build_diagnostics_flat`` / ``build_artifacts_flat`` / ``dependency_nodes_flat`` /
  ``dependency_edges_flat`` - one row per compiler diagnostic / binary / module / link, with the
  event's context columns.
* ``build_diagnostics_latest`` / ``build_diagnostics_daily`` - the diagnostics of the newest build
  of each component, and of its last build of each UTC day (one build per day, for trends).
* ``dependency_nodes_latest`` / ``dependency_links_latest`` - the latest dependency graph of each
  component: one row per module (``module_key``, ``dependents_count``, ``dependencies_count``)
  and every link seen from both ends (``direction`` depends_on / used_by), related on
  ``module_key``.

See ``docs/ANALYSIS_DATA_MODEL.md`` for the Power BI model.

The same code runs on PostgreSQL, MariaDB/MySQL and SQLite; only the URL changes, e.g.
``postgresql+psycopg://user:pass@host/qualix`` or ``mysql+pymysql://user:pass@host/qualix``.
"""

from __future__ import annotations

import json
import os
import tempfile
from abc import ABC, abstractmethod
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Union

from sqlalchemy import (
    JSON,
    URL,
    BigInteger,
    Column,
    DateTime,
    Index,
    create_engine,
    inspect,
    make_url,
    text,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.engine import Engine
from sqlmodel import Field, Session, SQLModel, col, select

SCHEMA_VERSION = "2.0"


class ReportStoreError(RuntimeError):
    """Raised when a store cannot be read or written safely."""


def _utc(value: str) -> datetime:
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ReportStoreError(f"Event timestamp without timezone: {value}")
    return stamp.astimezone(timezone.utc)


# Microsecond precision everywhere: "last event of the day wins" must not tie within a second.
_TIMESTAMP = DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb")


class ReportEventRow(SQLModel, table=True):
    """One aggregated report event. Typed columns for querying; ``payload`` is the exact event."""

    __tablename__ = "report_events"
    __table_args__ = (
        Index("ix_report_events_component_day", "project", "component", "report_day"),
        Index("ix_report_events_reported_at", "reported_at"),
    )

    event_id: str = Field(primary_key=True, max_length=64)
    reported_at: datetime = Field(sa_column=Column(_TIMESTAMP, nullable=False))  # naive UTC
    report_day: date = Field(nullable=False)  # UTC date of reported_at
    project: str = Field(max_length=255)
    component: str = Field(max_length=255)
    module: str = Field(max_length=255)
    report_type: str = Field(max_length=32)  # unit_test, coverage, ..., blocked or a plugin type
    tool: Optional[str] = Field(default=None, max_length=64)

    tests_total: Optional[int] = None
    tests_passed: Optional[int] = None
    tests_failed: Optional[int] = None
    tests_skipped: Optional[int] = None
    tests_error: Optional[int] = None
    duration_sec: Optional[float] = None

    lines_total: Optional[int] = None
    lines_covered: Optional[int] = None
    branches_total: Optional[int] = None
    branches_covered: Optional[int] = None
    functions_total: Optional[int] = None
    functions_covered: Optional[int] = None

    blocked_report_type: Optional[str] = Field(default=None, max_length=32)
    blocked_by: Optional[str] = Field(default=None, max_length=1024)  # comma-separated

    git_branch: Optional[str] = Field(default=None, max_length=255)
    git_commit: Optional[str] = Field(default=None, max_length=64)
    git_describe: Optional[str] = Field(default=None, max_length=255)
    git_dirty: Optional[bool] = None

    payload: Dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))

    @classmethod
    def from_event(cls, event: Dict[str, Any]) -> ReportEventRow:
        stamp = _utc(event["timestamp"])
        data = event.get("data") or {}
        tests = data.get("tests") or {}
        counts = data.get("counts") or {}
        git = event.get("git") or {}
        return cls(
            event_id=event["event_id"],
            reported_at=stamp.replace(tzinfo=None),
            report_day=stamp.date(),
            project=event["project"],
            component=event["component"],
            module=event["module"],
            report_type=event["report_type"],
            tool=event.get("tool"),
            tests_total=tests.get("total"),
            tests_passed=tests.get("passed"),
            tests_failed=tests.get("failed"),
            tests_skipped=tests.get("skipped"),
            tests_error=tests.get("error"),
            duration_sec=data.get("duration_sec"),
            lines_total=counts.get("lines_total"),
            lines_covered=counts.get("lines_covered"),
            branches_total=counts.get("branches_total"),
            branches_covered=counts.get("branches_covered"),
            functions_total=counts.get("functions_total"),
            functions_covered=counts.get("functions_covered"),
            blocked_report_type=data.get("blocked_report_type"),
            blocked_by=",".join(data.get("blocked_by") or []) or None,
            git_branch=git.get("branch"),
            git_commit=git.get("commit"),
            git_describe=git.get("describe"),
            git_dirty=git.get("dirty"),
            payload=event,
        )


def _clip(value: Any, limit: int) -> str:
    # MariaDB/MySQL in strict mode reject over-long strings instead of truncating them.
    return str(value or "")[:limit]


class ReportTestCaseRow(SQLModel, table=True):
    """One test case of a unit-test event (``data.suites[].testcases[]``), for per-test queries."""

    __tablename__ = "report_test_cases"

    id: Optional[int] = Field(default=None, primary_key=True)
    event_id: str = Field(foreign_key="report_events.event_id", index=True, max_length=64)
    suite: str = Field(max_length=255)
    name: str = Field(max_length=1024)
    classname: str = Field(max_length=1024)
    status: Optional[str] = Field(default=None, max_length=32)
    duration_sec: Optional[float] = None

    @classmethod
    def from_event(cls, event: Dict[str, Any]) -> List[ReportTestCaseRow]:
        """Rows for every test case in the event; none for other report types or older events
        written before per-test entries existed."""
        if event.get("report_type") != "unit_test":
            return []
        rows = []
        for suite in (event.get("data") or {}).get("suites") or []:
            for case in suite.get("testcases") or []:
                duration = case.get("duration_sec")
                rows.append(
                    cls(
                        event_id=event["event_id"],
                        suite=_clip(suite.get("name"), 255),
                        name=_clip(case.get("name"), 1024),
                        classname=_clip(case.get("classname"), 1024),
                        status=_clip(case.get("status"), 32) or None,
                        duration_sec=float(duration) if duration is not None else None,
                    )
                )
        return rows


def _int(value: Any) -> Optional[int]:
    return int(value) if value is not None else None


class ReportFindingRow(SQLModel, table=True):
    """One static-analysis finding of a ``static_analysis`` event (``data.findings[]``).

    Tool-independent: every analyzer (cppcheck, SARIF producers, ...) is normalized onto these
    columns by ``qualix.reports.analysis``. ``severity`` is error | warning | note; the tool's own
    wording is in ``tool_severity``. ``fingerprint`` identifies the same finding across runs."""

    __tablename__ = "report_findings"
    __table_args__ = (Index("ix_report_findings_fingerprint", "fingerprint"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    event_id: str = Field(foreign_key="report_events.event_id", index=True, max_length=64)
    tool: str = Field(max_length=64)
    rule_id: str = Field(max_length=255)
    severity: str = Field(max_length=16)
    tool_severity: Optional[str] = Field(default=None, max_length=32)
    category: Optional[str] = Field(default=None, max_length=64)
    file: Optional[str] = Field(default=None, max_length=1024)
    line_no: Optional[int] = None
    column_no: Optional[int] = None
    symbol: Optional[str] = Field(default=None, max_length=255)
    cwe: Optional[int] = None
    message: str = Field(max_length=2048)
    fingerprint: Optional[str] = Field(default=None, max_length=64)

    @classmethod
    def from_event(cls, event: Dict[str, Any]) -> List[ReportFindingRow]:
        if event.get("report_type") != "static_analysis":
            return []
        return [
            cls(
                event_id=event["event_id"],
                tool=_clip(item.get("tool") or event.get("tool"), 64),
                rule_id=_clip(item.get("rule_id"), 255),
                severity=_clip(item.get("severity"), 16),
                tool_severity=_clip(item.get("tool_severity"), 32) or None,
                category=_clip(item.get("category"), 64) or None,
                file=_clip(item.get("file"), 1024) or None,
                line_no=_int(item.get("line")),
                column_no=_int(item.get("column")),
                symbol=_clip(item.get("symbol"), 255) or None,
                cwe=_int(item.get("cwe")),
                message=_clip(item.get("message"), 2048),
                fingerprint=_clip(item.get("fingerprint"), 64) or None,
            )
            for item in (event.get("data") or {}).get("findings") or []
        ]


class ReportCodeMetricRow(SQLModel, table=True):
    """Metrics of one function or file of a ``complexity`` event (``data.files[]`` and
    ``data.functions[]``). Metrics a tool does not compute stay NULL."""

    __tablename__ = "report_code_metrics"

    id: Optional[int] = Field(default=None, primary_key=True)
    event_id: str = Field(foreign_key="report_events.event_id", index=True, max_length=64)
    tool: str = Field(max_length=64)
    entity_kind: str = Field(max_length=16)  # function | file
    file: str = Field(max_length=1024)
    name: Optional[str] = Field(default=None, max_length=512)
    long_name: Optional[str] = Field(default=None, max_length=1024)
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    cyclomatic_complexity: Optional[int] = None
    cognitive_complexity: Optional[int] = None
    nloc: Optional[int] = None
    token_count: Optional[int] = None
    parameter_count: Optional[int] = None
    max_nesting_depth: Optional[int] = None
    over_threshold: bool = False

    @classmethod
    def from_event(cls, event: Dict[str, Any]) -> List[ReportCodeMetricRow]:
        if event.get("report_type") != "complexity":
            return []
        data = event.get("data") or {}
        return [
            cls(
                event_id=event["event_id"],
                tool=_clip(item.get("tool") or event.get("tool"), 64),
                entity_kind=_clip(item.get("entity_kind"), 16),
                file=_clip(item.get("file"), 1024),
                name=_clip(item.get("name"), 512) or None,
                long_name=_clip(item.get("long_name"), 1024) or None,
                start_line=_int(item.get("start_line")),
                end_line=_int(item.get("end_line")),
                cyclomatic_complexity=_int(item.get("cyclomatic_complexity")),
                cognitive_complexity=_int(item.get("cognitive_complexity")),
                nloc=_int(item.get("nloc")),
                token_count=_int(item.get("token_count")),
                parameter_count=_int(item.get("parameter_count")),
                max_nesting_depth=_int(item.get("max_nesting_depth")),
                over_threshold=bool(item.get("over_threshold")),
            )
            for item in (data.get("files") or []) + (data.get("functions") or [])
        ]


class ReportCoverageRow(SQLModel, table=True):
    """Coverage of one file or function of a ``coverage`` event (``data.files[]`` and
    ``data.functions[]``). Tool-independent: gcovr today, any coverage tool tomorrow."""

    __tablename__ = "report_coverage"

    id: Optional[int] = Field(default=None, primary_key=True)
    event_id: str = Field(foreign_key="report_events.event_id", index=True, max_length=64)
    entity_kind: str = Field(max_length=16)  # function | file
    file: str = Field(max_length=1024)
    name: Optional[str] = Field(default=None, max_length=1024)
    start_line: Optional[int] = None
    execution_count: Optional[int] = None
    lines_total: Optional[int] = None
    lines_covered: Optional[int] = None
    branches_total: Optional[int] = None
    branches_covered: Optional[int] = None
    functions_total: Optional[int] = None
    functions_covered: Optional[int] = None

    @classmethod
    def from_event(cls, event: Dict[str, Any]) -> List[ReportCoverageRow]:
        if event.get("report_type") != "coverage":
            return []
        data = event.get("data") or {}
        rows = []
        for kind, items in (("file", data.get("files")), ("function", data.get("functions"))):
            for item in items or []:
                rows.append(
                    cls(
                        event_id=event["event_id"],
                        entity_kind=kind,
                        file=_clip(item.get("file"), 1024),
                        name=_clip(item.get("name"), 1024) or None,
                        start_line=_int(item.get("start_line")),
                        execution_count=_int(item.get("execution_count")),
                        lines_total=_int(item.get("lines_total")),
                        lines_covered=_int(item.get("lines_covered")),
                        branches_total=_int(item.get("branches_total")),
                        branches_covered=_int(item.get("branches_covered")),
                        functions_total=_int(item.get("functions_total")),
                        functions_covered=_int(item.get("functions_covered")),
                    )
                )
        return rows


class ReportBuildDiagnosticRow(SQLModel, table=True):
    """One compiler diagnostic of a ``build_diagnostics`` event (``data.diagnostics[]``).

    Tool-independent (gcc, clang, rustc, ...; see ``qualix.reports.build``). ``severity`` is
    error | warning | note; the compiler's wording is in ``tool_severity``. ``rule_id`` is the
    warning option / lint / error code. ``occurrences`` counts the translation units of the same
    ``build_target`` reporting it (diagnostics in headers)."""

    __tablename__ = "report_build_diagnostics"
    __table_args__ = (Index("ix_report_build_diagnostics_fingerprint", "fingerprint"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    event_id: str = Field(foreign_key="report_events.event_id", index=True, max_length=64)
    tool: str = Field(max_length=64)
    severity: str = Field(max_length=16)
    tool_severity: Optional[str] = Field(default=None, max_length=32)
    rule_id: Optional[str] = Field(default=None, max_length=255)
    build_target: Optional[str] = Field(default=None, max_length=255)
    file: Optional[str] = Field(default=None, max_length=1024)
    line_no: Optional[int] = None
    column_no: Optional[int] = None
    message: str = Field(max_length=2048)
    occurrences: int = 1
    fingerprint: Optional[str] = Field(default=None, max_length=64)

    @classmethod
    def from_event(cls, event: Dict[str, Any]) -> List[ReportBuildDiagnosticRow]:
        if event.get("report_type") != "build_diagnostics":
            return []
        return [
            cls(
                event_id=event["event_id"],
                tool=_clip(item.get("tool") or event.get("tool"), 64),
                severity=_clip(item.get("severity"), 16),
                tool_severity=_clip(item.get("tool_severity"), 32) or None,
                rule_id=_clip(item.get("rule_id"), 255) or None,
                build_target=_clip(item.get("build_target"), 255) or None,
                file=_clip(item.get("file"), 1024) or None,
                line_no=_int(item.get("line")),
                column_no=_int(item.get("column")),
                message=_clip(item.get("message"), 2048),
                occurrences=_int(item.get("occurrences")) or 1,
                fingerprint=_clip(item.get("fingerprint"), 64) or None,
            )
            for item in (event.get("data") or {}).get("diagnostics") or []
        ]


class ReportBuildArtifactRow(SQLModel, table=True):
    """Size of one built binary of a ``build_diagnostics`` event (``data.artifacts[]``), in bytes.
    Sizes the measuring tool does not report are NULL; per-section sizes stay in the payload."""

    __tablename__ = "report_build_artifacts"

    id: Optional[int] = Field(default=None, primary_key=True)
    event_id: str = Field(foreign_key="report_events.event_id", index=True, max_length=64)
    tool: str = Field(max_length=64)
    name: str = Field(max_length=255)
    file_size: Optional[int] = Field(default=None, sa_column=Column(BigInteger))
    stripped_size: Optional[int] = Field(default=None, sa_column=Column(BigInteger))
    text_size: Optional[int] = Field(default=None, sa_column=Column(BigInteger))
    data_size: Optional[int] = Field(default=None, sa_column=Column(BigInteger))
    bss_size: Optional[int] = Field(default=None, sa_column=Column(BigInteger))

    @classmethod
    def from_event(cls, event: Dict[str, Any]) -> List[ReportBuildArtifactRow]:
        if event.get("report_type") != "build_diagnostics":
            return []
        return [
            cls(
                event_id=event["event_id"],
                tool=_clip(item.get("tool") or event.get("tool"), 64),
                name=_clip(item.get("name"), 255),
                file_size=_int(item.get("file_size")),
                stripped_size=_int(item.get("stripped_size")),
                text_size=_int(item.get("text_size")),
                data_size=_int(item.get("data_size")),
                bss_size=_int(item.get("bss_size")),
            )
            for item in (event.get("data") or {}).get("artifacts") or []
        ]


class ReportDependencyNodeRow(SQLModel, table=True):
    """One module of a ``dependencies`` event (``data.nodes[]``): its normalized ``kind``
    (executable, static_library, interface_library, external, ...) and direct fan-in/fan-out."""

    __tablename__ = "report_dependency_nodes"

    id: Optional[int] = Field(default=None, primary_key=True)
    event_id: str = Field(foreign_key="report_events.event_id", index=True, max_length=64)
    tool: str = Field(max_length=64)
    name: str = Field(max_length=512)
    kind: str = Field(max_length=32)
    tool_kind: Optional[str] = Field(default=None, max_length=64)
    fan_in: int = 0
    fan_out: int = 0

    @classmethod
    def from_event(cls, event: Dict[str, Any]) -> List[ReportDependencyNodeRow]:
        if event.get("report_type") != "dependencies":
            return []
        return [
            cls(
                event_id=event["event_id"],
                tool=_clip(item.get("tool") or event.get("tool"), 64),
                name=_clip(item.get("name"), 512),
                kind=_clip(item.get("kind"), 32),
                tool_kind=_clip(item.get("tool_kind"), 64) or None,
                fan_in=_int(item.get("fan_in")) or 0,
                fan_out=_int(item.get("fan_out")) or 0,
            )
            for item in (event.get("data") or {}).get("nodes") or []
        ]


class ReportDependencyEdgeRow(SQLModel, table=True):
    """One link of a ``dependencies`` event (``data.edges[]``): ``source`` depends on ``target``
    with ``scope`` public | private | interface | unknown."""

    __tablename__ = "report_dependency_edges"

    id: Optional[int] = Field(default=None, primary_key=True)
    event_id: str = Field(foreign_key="report_events.event_id", index=True, max_length=64)
    tool: str = Field(max_length=64)
    source: str = Field(max_length=512)
    target: str = Field(max_length=512)
    scope: str = Field(max_length=16)
    tool_scope: Optional[str] = Field(default=None, max_length=64)

    @classmethod
    def from_event(cls, event: Dict[str, Any]) -> List[ReportDependencyEdgeRow]:
        if event.get("report_type") != "dependencies":
            return []
        return [
            cls(
                event_id=event["event_id"],
                tool=_clip(item.get("tool") or event.get("tool"), 64),
                source=_clip(item.get("source"), 512),
                target=_clip(item.get("target"), 512),
                scope=_clip(item.get("scope"), 16),
                tool_scope=_clip(item.get("tool_scope"), 64) or None,
            )
            for item in (event.get("data") or {}).get("edges") or []
        ]


def flatten_metrics(data: Any, prefix: str = "") -> List[Dict[str, Any]]:
    """Every numeric value of ``data`` by its dotted path (lists are details, not metrics)."""
    metrics: List[Dict[str, Any]] = []
    if isinstance(data, dict):
        for key, value in data.items():
            name = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)):
                metrics.append({"name": name, "value": float(value), "subject": None})
            elif isinstance(value, dict):
                metrics.extend(flatten_metrics(value, name))
    return metrics


class ReportMetricRow(SQLModel, table=True):
    """Generic numbers of any event (``event.metrics``, else every numeric value of ``data``), so
    report types added by plugins reach SQL/BI tools without a schema change."""

    __tablename__ = "report_metrics"
    __table_args__ = (Index("ix_report_metrics_name", "name"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    event_id: str = Field(foreign_key="report_events.event_id", index=True, max_length=64)
    name: str = Field(max_length=255)
    value: float
    subject: Optional[str] = Field(default=None, max_length=1024)

    @classmethod
    def from_event(cls, event: Dict[str, Any]) -> List[ReportMetricRow]:
        if event.get("report_type") == "blocked":
            return []
        metrics = event.get("metrics")
        if metrics is None:
            metrics = flatten_metrics(event.get("data") or {})
        rows = []
        for metric in metrics:
            try:
                value = float(metric["value"])
            except (KeyError, TypeError, ValueError):
                continue
            rows.append(
                cls(
                    event_id=event["event_id"],
                    name=_clip(metric.get("name"), 255),
                    value=value,
                    subject=_clip(metric.get("subject"), 1024) or None,
                )
            )
        return rows


# Detail tables projected from each event's payload (inserted after its report_events row), and
# the report type whose events feed each one (None: every type but blocked).
# (Typed Any: SQLModel table classes gain __table__, columns and from_event dynamically.)
DETAIL_REPORT_TYPES: Dict[Any, Optional[str]] = {
    ReportMetricRow: None,
    ReportTestCaseRow: "unit_test",
    ReportFindingRow: "static_analysis",
    ReportCodeMetricRow: "complexity",
    ReportCoverageRow: "coverage",
    ReportBuildDiagnosticRow: "build_diagnostics",
    ReportBuildArtifactRow: "build_diagnostics",
    ReportDependencyNodeRow: "dependencies",
    ReportDependencyEdgeRow: "dependencies",
}
DETAIL_ROWS = tuple(DETAIL_REPORT_TYPES)


def _ms(seconds: str) -> str:
    # Milliseconds for BI tools. The DECIMAL cast also drops the noise single-precision FLOAT
    # columns add on MariaDB/MySQL (0.00645664 is stored as 0.006456640083...).
    return f"CAST({seconds} * 1000 AS DECIMAL(18, 6))"


def _pct(covered: str, total: str) -> str:
    # 100E0 (not 100.0): on MariaDB/MySQL a decimal literal makes the division DECIMAL, rounded to
    # 4-5 decimals; an exponent literal makes it DOUBLE. PostgreSQL/SQLite keep full precision.
    return f"CASE WHEN {total} > 0 THEN 100E0 * {covered} / {total} END"


# Portable SQL (PostgreSQL, MariaDB >= 10.2, MySQL >= 8, SQLite >= 3.25).
FLAT_VIEW = f"""
SELECT event_id, reported_at, report_day, project, component, module, report_type, tool,
       tests_total, tests_passed, tests_failed, tests_skipped, tests_error, duration_sec,
       {_ms("duration_sec")} AS duration_ms,
       lines_total, lines_covered, branches_total, branches_covered,
       functions_total, functions_covered,
       {_pct("lines_covered", "lines_total")} AS lines_pct,
       {_pct("branches_covered", "branches_total")} AS branches_pct,
       {_pct("functions_covered", "functions_total")} AS functions_pct,
       blocked_report_type, blocked_by, git_branch, git_commit, git_describe, git_dirty
FROM report_events
"""

DAILY_VIEW = f"""
WITH ranked AS (
    SELECT e.*, ROW_NUMBER() OVER (
        PARTITION BY project, component, report_day, module
        ORDER BY reported_at DESC, event_id DESC
    ) AS rn
    FROM report_events e
    WHERE report_type IN ('unit_test', 'coverage')
       OR (report_type = 'blocked' AND COALESCE(blocked_report_type, 'unit_test') IN ('unit_test', 'coverage'))
), latest AS (
    SELECT * FROM ranked WHERE rn = 1
), daily AS (
    SELECT project, component, report_day,
           COALESCE(SUM(CASE WHEN report_type = 'unit_test' THEN tests_total END), 0) AS tests_total,
           COALESCE(SUM(CASE WHEN report_type = 'unit_test' THEN tests_passed END), 0) AS tests_passed,
           COALESCE(SUM(CASE WHEN report_type = 'unit_test' THEN tests_failed END), 0) AS tests_failed,
           COALESCE(SUM(CASE WHEN report_type = 'unit_test' THEN tests_skipped END), 0) AS tests_skipped,
           COALESCE(SUM(CASE WHEN report_type = 'unit_test' THEN tests_error END), 0) AS tests_error,
           SUM(CASE WHEN report_type = 'coverage' THEN lines_total END) AS lines_total,
           SUM(CASE WHEN report_type = 'coverage' THEN lines_covered END) AS lines_covered,
           SUM(CASE WHEN report_type = 'coverage' THEN branches_total END) AS branches_total,
           SUM(CASE WHEN report_type = 'coverage' THEN branches_covered END) AS branches_covered,
           SUM(CASE WHEN report_type = 'coverage' THEN functions_total END) AS functions_total,
           SUM(CASE WHEN report_type = 'coverage' THEN functions_covered END) AS functions_covered,
           SUM(CASE WHEN report_type = 'blocked' THEN 1 ELSE 0 END) AS blocked_modules,
           MAX(reported_at) AS last_reported_at
    FROM latest
    GROUP BY project, component, report_day
)
SELECT project, component, report_day,
       CASE
           WHEN blocked_modules > 0 AND tests_total = 0 THEN 'BLOCKED'
           WHEN tests_failed > 0 OR tests_error > 0 THEN 'FAILED'
           WHEN tests_total > 0 AND tests_passed = tests_total THEN 'PASSED'
           WHEN tests_passed > 0 THEN 'PARTIAL'
           ELSE 'NOT RUN'
       END AS status,
       tests_total, tests_passed, tests_failed, tests_skipped, tests_error,
       {_pct("tests_passed", "tests_total")} AS pass_rate,
       lines_total, lines_covered, branches_total, branches_covered,
       functions_total, functions_covered,
       {_pct("lines_covered", "lines_total")} AS lines_pct,
       {_pct("branches_covered", "branches_total")} AS branches_pct,
       {_pct("functions_covered", "functions_total")} AS functions_pct,
       blocked_modules, last_reported_at
FROM daily
"""

TEST_CASES_VIEW = f"""
SELECT t.id AS test_case_id, t.event_id, e.reported_at, e.report_day, e.project, e.component,
       e.module, e.tool, t.suite, t.name, t.classname, t.status, t.duration_sec,
       {_ms("t.duration_sec")} AS duration_ms,
       e.git_branch, e.git_commit, e.git_describe, e.git_dirty
FROM report_test_cases t
JOIN report_events e ON e.event_id = t.event_id
"""

_EVENT_CONTEXT = """e.reported_at, e.report_day, e.project, e.component, e.module,
       e.git_branch, e.git_commit, e.git_describe, e.git_dirty"""

METRICS_VIEW = f"""
SELECT m.id AS metric_row_id, m.event_id, {_EVENT_CONTEXT},
       e.report_type, e.tool, m.name, m.value, m.subject
FROM report_metrics m
JOIN report_events e ON e.event_id = m.event_id
"""

FINDINGS_VIEW = f"""
SELECT f.id AS finding_id, f.event_id, {_EVENT_CONTEXT},
       f.tool, f.rule_id, f.severity, f.tool_severity, f.category, f.file, f.line_no, f.column_no,
       f.symbol, f.cwe, f.message, f.fingerprint
FROM report_findings f
JOIN report_events e ON e.event_id = f.event_id
"""

CODE_METRICS_VIEW = f"""
SELECT m.id AS metric_id, m.event_id, {_EVENT_CONTEXT},
       m.tool, m.entity_kind, m.file, m.name, m.long_name, m.start_line, m.end_line,
       m.cyclomatic_complexity, m.cognitive_complexity, m.nloc, m.token_count, m.parameter_count,
       m.max_nesting_depth, m.over_threshold
FROM report_code_metrics m
JOIN report_events e ON e.event_id = m.event_id
"""

BUILD_DIAGNOSTICS_VIEW = f"""
SELECT d.id AS diagnostic_id, d.event_id, {_EVENT_CONTEXT},
       d.tool, d.severity, d.tool_severity, d.rule_id, d.build_target, d.file, d.line_no,
       d.column_no, d.message, d.occurrences, d.fingerprint
FROM report_build_diagnostics d
JOIN report_events e ON e.event_id = d.event_id
"""

BUILD_ARTIFACTS_VIEW = f"""
SELECT a.id AS artifact_id, a.event_id, {_EVENT_CONTEXT},
       a.tool, a.name, a.file_size, a.stripped_size, a.text_size, a.data_size, a.bss_size
FROM report_build_artifacts a
JOIN report_events e ON e.event_id = a.event_id
"""

DEPENDENCY_NODES_VIEW = f"""
SELECT n.id AS node_id, n.event_id, {_EVENT_CONTEXT},
       n.tool, n.name, n.kind, n.tool_kind, n.fan_in, n.fan_out
FROM report_dependency_nodes n
JOIN report_events e ON e.event_id = n.event_id
"""

DEPENDENCY_EDGES_VIEW = f"""
SELECT x.id AS edge_id, x.event_id, {_EVENT_CONTEXT},
       x.tool, x.source, x.target, x.scope, x.tool_scope
FROM report_dependency_edges x
JOIN report_events e ON e.event_id = x.event_id
"""


# Each qualix run stores the complete diagnostics of a build, so summing build_diagnostics_flat over
# several runs counts the same warnings again. build_diagnostics_latest keeps only the newest event
# of each project/component/module, build_diagnostics_daily the last event of each of them per UTC
# day (for trends: one build per day).
def _last_build_diagnostics_events(partition: str) -> str:
    return f"""
    SELECT event_id FROM (
        SELECT event_id, ROW_NUMBER() OVER (
                   PARTITION BY {partition}
                   ORDER BY reported_at DESC, event_id DESC
               ) AS rn
        FROM report_events
        WHERE report_type = 'build_diagnostics'
    ) ranked WHERE rn = 1
"""


def _build_diagnostics_last_view(partition: str) -> str:
    return f"""
WITH last_events AS ({_last_build_diagnostics_events(partition)})
SELECT d.id AS diagnostic_id, d.event_id, {_EVENT_CONTEXT},
       d.tool, d.severity, d.tool_severity, d.rule_id, d.build_target, d.file, d.line_no,
       d.column_no, d.message, d.occurrences, d.fingerprint
FROM report_build_diagnostics d
JOIN last_events l ON l.event_id = d.event_id
JOIN report_events e ON e.event_id = d.event_id
"""


BUILD_DIAGNOSTICS_LATEST_VIEW = _build_diagnostics_last_view("project, component, module")
BUILD_DIAGNOSTICS_DAILY_VIEW = _build_diagnostics_last_view(
    "project, component, module, report_day"
)


# Latest dependency graph of each project/component/module (action), shaped for BI tools.
# dependency_nodes_latest: one row per module with its direct dependents (fan_in) and dependencies
# (fan_out). dependency_links_latest: every link twice, once from each end ("depends_on" from the
# source, "used_by" from the target), so a single relationship on module_key lists both the
# dependencies and the dependents of the selected module.
_LATEST_DEPENDENCIES = """
    SELECT event_id FROM (
        SELECT event_id, ROW_NUMBER() OVER (
                   PARTITION BY project, component, module
                   ORDER BY reported_at DESC, event_id DESC
               ) AS rn
        FROM report_events
        WHERE report_type = 'dependencies'
    ) ranked WHERE rn = 1
"""


def _dependency_nodes_latest_view(dialect: str) -> str:
    return f"""
WITH latest AS ({_LATEST_DEPENDENCIES})
SELECT {_key(dialect, "n.event_id", "n.name")} AS module_key,
       n.id AS node_id, n.event_id, {_EVENT_CONTEXT},
       n.tool, n.name, n.kind, n.tool_kind,
       n.fan_in AS dependents_count, n.fan_out AS dependencies_count
FROM report_dependency_nodes n
JOIN latest l ON l.event_id = n.event_id
JOIN report_events e ON e.event_id = n.event_id
"""


def _dependency_links_latest_view(dialect: str) -> str:
    return f"""
WITH latest AS ({_LATEST_DEPENDENCIES}),
links AS (
    SELECT event_id, source AS module_name, target AS linked_name, 'depends_on' AS direction, scope
    FROM report_dependency_edges
    UNION ALL
    SELECT event_id, target AS module_name, source AS linked_name, 'used_by' AS direction, scope
    FROM report_dependency_edges
)
SELECT {_key(dialect, "k.event_id", "k.module_name")} AS module_key,
       {_key(dialect, "k.event_id", "k.linked_name")} AS linked_module_key,
       k.event_id, {_EVENT_CONTEXT},
       k.module_name, k.direction, k.linked_name, n.kind AS linked_kind, k.scope
FROM links k
JOIN latest l ON l.event_id = k.event_id
JOIN report_events e ON e.event_id = k.event_id
LEFT JOIN report_dependency_nodes n ON n.event_id = k.event_id AND n.name = k.linked_name
"""


# Per-event totals of the analysis detail tables (CTE bodies shared by the analysis views; views
# are not built on other views so each can be replaced independently).
_FINDING_TOTALS = """
    SELECT event_id, COUNT(*) AS findings_total,
           SUM(CASE WHEN severity = 'error' THEN 1 ELSE 0 END) AS findings_error,
           SUM(CASE WHEN severity = 'warning' THEN 1 ELSE 0 END) AS findings_warning,
           SUM(CASE WHEN severity = 'note' THEN 1 ELSE 0 END) AS findings_note,
           COUNT(DISTINCT file) AS files_with_findings
    FROM report_findings GROUP BY event_id
"""

_METRIC_TOTALS = """
    SELECT event_id,
           SUM(CASE WHEN entity_kind = 'file' THEN 1 ELSE 0 END) AS files_total,
           SUM(CASE WHEN entity_kind = 'function' THEN 1 ELSE 0 END) AS functions_total,
           COALESCE(SUM(CASE WHEN entity_kind = 'file' THEN nloc END),
                    SUM(CASE WHEN entity_kind = 'function' THEN nloc END)) AS nloc_total,
           SUM(CASE WHEN entity_kind = 'function' THEN cyclomatic_complexity END) AS ccn_total,
           MAX(CASE WHEN entity_kind = 'function' THEN cyclomatic_complexity END) AS ccn_max,
           SUM(CASE WHEN entity_kind = 'function' AND over_threshold THEN 1 ELSE 0 END)
               AS functions_over_threshold
    FROM report_code_metrics GROUP BY event_id
"""

_ANALYSIS_EVENTS = """
    SELECT e.event_id, e.reported_at, e.report_day, e.project, e.component, e.module,
           e.report_type, e.tool,
           CASE WHEN e.report_type = 'static_analysis' THEN COALESCE(f.findings_total, 0) END AS findings_total,
           CASE WHEN e.report_type = 'static_analysis' THEN COALESCE(f.findings_error, 0) END AS findings_error,
           CASE WHEN e.report_type = 'static_analysis' THEN COALESCE(f.findings_warning, 0) END AS findings_warning,
           CASE WHEN e.report_type = 'static_analysis' THEN COALESCE(f.findings_note, 0) END AS findings_note,
           CASE WHEN e.report_type = 'static_analysis' THEN COALESCE(f.files_with_findings, 0) END AS files_with_findings,
           CASE WHEN e.report_type = 'complexity' THEN COALESCE(m.files_total, 0) END AS files_total,
           CASE WHEN e.report_type = 'complexity' THEN COALESCE(m.functions_total, 0) END AS functions_total,
           m.nloc_total, m.ccn_total, m.ccn_max,
           CASE WHEN m.functions_total > 0 THEN 1E0 * m.ccn_total / m.functions_total END AS ccn_avg,
           CASE WHEN e.report_type = 'complexity' THEN COALESCE(m.functions_over_threshold, 0) END
               AS functions_over_threshold,
           e.blocked_report_type, e.blocked_by,
           e.git_branch, e.git_commit, e.git_describe, e.git_dirty
    FROM report_events e
    LEFT JOIN f ON f.event_id = e.event_id
    LEFT JOIN m ON m.event_id = e.event_id
    WHERE e.report_type IN ('static_analysis', 'complexity')
       OR (e.report_type = 'blocked' AND e.blocked_report_type IN ('static_analysis', 'complexity'))
"""

ANALYSIS_EVENTS_VIEW = f"""
WITH f AS ({_FINDING_TOTALS}), m AS ({_METRIC_TOTALS})
{_ANALYSIS_EVENTS}
"""

# Same rule as component_daily: the last event of each module that day wins, nothing is carried
# forward from another day. findings_per_kloc combines the day's static-analysis and complexity
# modules of the component (findings / non-comment lines of code * 1000). Coverage comes from the
# coverage events' totals, so it is available for days before per-file coverage was stored.
COMPONENT_ANALYSIS_DAILY_VIEW = f"""
WITH f AS ({_FINDING_TOTALS}), m AS ({_METRIC_TOTALS}), a AS ({_ANALYSIS_EVENTS}),
ranked AS (
    SELECT a.*, ROW_NUMBER() OVER (
        PARTITION BY project, component, report_day, module
        ORDER BY reported_at DESC, event_id DESC
    ) AS rn
    FROM a
), latest AS (
    SELECT * FROM ranked WHERE rn = 1
), daily AS (
    SELECT project, component, report_day,
           SUM(CASE WHEN report_type = 'static_analysis' THEN 1 ELSE 0 END) AS static_analysis_modules,
           SUM(CASE WHEN report_type = 'complexity' THEN 1 ELSE 0 END) AS complexity_modules,
           SUM(CASE WHEN report_type = 'blocked' THEN 1 ELSE 0 END) AS blocked_modules,
           SUM(findings_total) AS findings_total,
           SUM(findings_error) AS findings_error,
           SUM(findings_warning) AS findings_warning,
           SUM(findings_note) AS findings_note,
           SUM(files_total) AS files_total,
           SUM(functions_total) AS functions_total,
           SUM(nloc_total) AS nloc_total,
           SUM(ccn_total) AS ccn_total,
           MAX(ccn_max) AS ccn_max,
           SUM(functions_over_threshold) AS functions_over_threshold,
           MAX(reported_at) AS last_reported_at
    FROM latest
    GROUP BY project, component, report_day
), cov_ranked AS (
    SELECT project, component, module, report_day, reported_at, report_type,
           lines_total, lines_covered, branches_total, branches_covered,
           functions_total, functions_covered,
           ROW_NUMBER() OVER (
               PARTITION BY project, component, report_day, module
               ORDER BY reported_at DESC, event_id DESC
           ) AS rn
    FROM report_events
    WHERE report_type = 'coverage' OR (report_type = 'blocked' AND blocked_report_type = 'coverage')
), cov AS (
    SELECT project, component, report_day,
           SUM(CASE WHEN report_type = 'coverage' THEN 1 ELSE 0 END) AS coverage_modules,
           SUM(lines_total) AS coverage_lines_total,
           SUM(lines_covered) AS coverage_lines_covered,
           SUM(branches_total) AS coverage_branches_total,
           SUM(branches_covered) AS coverage_branches_covered,
           SUM(functions_total) AS coverage_functions_total,
           SUM(functions_covered) AS coverage_functions_covered,
           MAX(reported_at) AS last_reported_at
    FROM cov_ranked WHERE rn = 1
    GROUP BY project, component, report_day
), k AS (
    SELECT project, component, report_day FROM daily
    UNION
    SELECT project, component, report_day FROM cov
)
SELECT k.project, k.component, k.report_day,
       CASE
           WHEN COALESCE(d.static_analysis_modules, 0) + COALESCE(d.complexity_modules, 0) = 0
                AND COALESCE(d.blocked_modules, 0) > 0 THEN 'BLOCKED'
           WHEN COALESCE(d.static_analysis_modules, 0) + COALESCE(d.complexity_modules, 0) = 0
                THEN 'NOT RUN'
           WHEN d.findings_error > 0 THEN 'ERRORS'
           WHEN d.findings_warning > 0 OR d.functions_over_threshold > 0 THEN 'WARNINGS'
           WHEN d.findings_note > 0 THEN 'NOTES'
           ELSE 'CLEAN'
       END AS analysis_status,
       COALESCE(d.static_analysis_modules, 0) AS static_analysis_modules,
       COALESCE(d.complexity_modules, 0) AS complexity_modules,
       COALESCE(d.blocked_modules, 0) AS blocked_modules,
       d.findings_total, d.findings_error, d.findings_warning, d.findings_note,
       d.files_total, d.functions_total, d.nloc_total, d.ccn_max,
       CASE WHEN d.functions_total > 0 THEN 1E0 * d.ccn_total / d.functions_total END AS ccn_avg,
       d.functions_over_threshold,
       CASE WHEN d.nloc_total > 0 AND d.findings_total IS NOT NULL
            THEN 1000E0 * d.findings_total / d.nloc_total END AS findings_per_kloc,
       CASE WHEN c.last_reported_at IS NULL OR d.last_reported_at >= c.last_reported_at
            THEN COALESCE(d.last_reported_at, c.last_reported_at)
            ELSE c.last_reported_at END AS last_reported_at,
       {{component_key}} AS component_key,
       COALESCE(c.coverage_modules, 0) AS coverage_modules,
       c.coverage_lines_total, c.coverage_lines_covered,
       {_pct("c.coverage_lines_covered", "c.coverage_lines_total")} AS line_coverage_pct,
       c.coverage_branches_total, c.coverage_branches_covered,
       {_pct("c.coverage_branches_covered", "c.coverage_branches_total")} AS branch_coverage_pct,
       c.coverage_functions_total, c.coverage_functions_covered,
       {_pct("c.coverage_functions_covered", "c.coverage_functions_total")} AS function_coverage_pct
FROM k
LEFT JOIN daily d ON d.project = k.project AND d.component = k.component AND d.report_day = k.report_day
LEFT JOIN cov c ON c.project = k.project AND c.component = k.component AND c.report_day = k.report_day
"""

COVERAGE_VIEW = f"""
SELECT c.id AS coverage_id, c.event_id, {_EVENT_CONTEXT}, e.tool,
       c.entity_kind, c.file, c.name, c.start_line, c.execution_count,
       c.lines_total, c.lines_covered, {_pct("c.lines_covered", "c.lines_total")} AS line_coverage_pct,
       c.branches_total, c.branches_covered,
       {_pct("c.branches_covered", "c.branches_total")} AS branch_coverage_pct,
       c.functions_total, c.functions_covered,
       {_pct("c.functions_covered", "c.functions_total")} AS function_coverage_pct
FROM report_coverage c
JOIN report_events e ON e.event_id = c.event_id
"""


# --------------------------------------------------------------------------- drill-down views
#
# component_analysis_daily -> file_analysis_daily -> function_analysis_daily -> findings_daily,
# one snapshot per project/component/UTC day (last event of each module that day, as above).
# Single-column keys let BI tools relate the levels directly:
#   component_key = project|component|day
#   file_key      = project|component|day|file          file_id     = project|component|file
#   function_key  = file_key|function|start_line        function_id = project|component|file|function
# The *_id columns are stable across days (for trends); the *_key columns identify one snapshot row.


def _key(dialect: str, *parts: str) -> str:
    """Portable string key: CONCAT_WS on MariaDB/MySQL/PostgreSQL, || on SQLite (no CONCAT_WS
    before 3.44)."""
    if dialect == "sqlite":
        return " || '|' || ".join(f"COALESCE(CAST({part} AS TEXT), '')" for part in parts)
    return f"CONCAT_WS('|', {', '.join(parts)})"


def _latest(*report_types: str) -> str:
    """Last event of each module per project/component/day among ``report_types``, blocked runs
    included (a blocked latest run hides that day's earlier results, as in component_daily)."""
    types = ", ".join(f"'{report_type}'" for report_type in report_types)
    return f"""
    SELECT event_id, reported_at, project, component, module, report_day, report_type FROM (
        SELECT event_id, reported_at, project, component, module, report_day, report_type,
               ROW_NUMBER() OVER (
                   PARTITION BY project, component, report_day, module
                   ORDER BY reported_at DESC, event_id DESC
               ) AS rn
        FROM report_events
        WHERE report_type IN ({types})
           OR (report_type = 'blocked' AND blocked_report_type IN ({types}))
    ) ranked WHERE rn = 1
"""


_LATEST_ANALYSIS = _latest("static_analysis", "complexity")
_LATEST_COVERAGE = _latest("coverage")

_COVERAGE_COLUMNS = (
    "coverage_lines_total",
    "coverage_lines_covered",
    "coverage_branches_total",
    "coverage_branches_covered",
)


def _coverage_columns(t: str, functions: bool = False) -> str:
    """Coverage totals and percentages of source ``t`` (appended after existing view columns)."""
    columns = [
        f"{t}.coverage_lines_total",
        f"{t}.coverage_lines_covered",
        f"{_pct(t + '.coverage_lines_covered', t + '.coverage_lines_total')} AS line_coverage_pct",
        f"{t}.coverage_branches_total",
        f"{t}.coverage_branches_covered",
        f"{_pct(t + '.coverage_branches_covered', t + '.coverage_branches_total')} AS branch_coverage_pct",
    ]
    if functions:
        columns += [
            f"{t}.coverage_functions_total",
            f"{t}.coverage_functions_covered",
            f"{_pct(t + '.coverage_functions_covered', t + '.coverage_functions_total')}"
            " AS function_coverage_pct",
        ]
    return ",\n       ".join(columns)


def _crap(ccn: str, t: str) -> str:
    """CRAP score (Change Risk Anti-Patterns): ccn^2 * (1 - coverage)^3 + ccn, line coverage."""
    uncovered = f"(1 - 1E0 * {t}.coverage_lines_covered / {t}.coverage_lines_total)"
    return (
        f"CASE WHEN {ccn} IS NOT NULL AND {t}.coverage_lines_total > 0 "
        f"THEN {ccn} * {ccn} * {uncovered} * {uncovered} * {uncovered} + {ccn} END"
    )


_COVERAGE_FUNCTIONS = """
    SELECT c.id AS coverage_id, cle.event_id, cle.project, cle.component, cle.module,
           cle.report_day, c.file, c.name, c.start_line, c.execution_count,
           c.lines_total, c.lines_covered, c.branches_total, c.branches_covered
    FROM cle JOIN report_coverage c ON c.event_id = cle.event_id
    WHERE c.entity_kind = 'function'
"""

# Components/days with a static-analysis result: findings are 0 there, NULL (not measured) elsewhere.
_STATIC_DAYS = (
    "SELECT DISTINCT project, component, report_day FROM le WHERE report_type = 'static_analysis'"
)

_DAY_JOIN = "{a}.project = {b}.project AND {a}.component = {b}.component AND {a}.report_day = {b}.report_day"

_FUNCTIONS = """
    SELECT m.id AS metric_id, le.event_id, le.project, le.component, le.module, le.report_day,
           m.tool, m.file, m.name, m.long_name, m.start_line, m.end_line,
           m.cyclomatic_complexity, m.cognitive_complexity, m.nloc, m.token_count,
           m.parameter_count, m.max_nesting_depth, m.over_threshold
    FROM le JOIN report_code_metrics m ON m.event_id = le.event_id
    WHERE m.entity_kind = 'function'
"""

_FINDINGS = """
    SELECT f.id AS finding_id, le.event_id, le.reported_at, le.project, le.component, le.module,
           le.report_day, f.tool, f.rule_id, f.severity, f.tool_severity, f.category, f.file,
           f.line_no, f.column_no, f.symbol, f.cwe, f.message, f.fingerprint
    FROM le JOIN report_findings f ON f.event_id = le.event_id
"""

# Each finding is attributed to the innermost function of the same component/day/file whose line
# range contains it, whatever tool produced the finding or the metrics.
_LOCATED = f"""
    SELECT finding_id, metric_id FROM (
        SELECT sf.finding_id, fn.metric_id,
               ROW_NUMBER() OVER (
                   PARTITION BY sf.finding_id
                   ORDER BY fn.end_line - fn.start_line, fn.start_line DESC
               ) AS rn
        FROM sf JOIN fn ON {_DAY_JOIN.format(a="fn", b="sf")} AND fn.file = sf.file
         AND sf.line_no BETWEEN fn.start_line AND fn.end_line
    ) candidates WHERE rn = 1
"""

_SEVERITY_COUNTS = """COUNT(*) AS findings_total,
           SUM(CASE WHEN {t}.severity = 'error' THEN 1 ELSE 0 END) AS findings_error,
           SUM(CASE WHEN {t}.severity = 'warning' THEN 1 ELSE 0 END) AS findings_warning,
           SUM(CASE WHEN {t}.severity = 'note' THEN 1 ELSE 0 END) AS findings_note"""


def _measured(source: str) -> str:
    """Finding counts that are 0 on analysed days and NULL when the day had no static analysis."""
    return ",\n       ".join(
        f"CASE WHEN sa.project IS NOT NULL THEN COALESCE({source}.{column}, 0) END AS {column}"
        for column in ("findings_total", "findings_error", "findings_warning", "findings_note")
    )


def _file_view(dialect: str) -> str:
    return f"""
WITH le AS ({_LATEST_ANALYSIS}), sa AS ({_STATIC_DAYS}), cle AS ({_LATEST_COVERAGE}),
fm AS (
    SELECT le.project, le.component, le.report_day, m.file,
           SUM(CASE WHEN m.entity_kind = 'file' THEN m.nloc END) AS nloc,
           SUM(CASE WHEN m.entity_kind = 'function' THEN 1 ELSE 0 END) AS functions_total,
           SUM(CASE WHEN m.entity_kind = 'function' THEN m.cyclomatic_complexity END) AS ccn_total,
           MAX(CASE WHEN m.entity_kind = 'function' THEN m.cyclomatic_complexity END) AS ccn_max,
           SUM(CASE WHEN m.entity_kind = 'function' AND m.over_threshold THEN 1 ELSE 0 END)
               AS functions_over_threshold
    FROM le JOIN report_code_metrics m ON m.event_id = le.event_id
    GROUP BY le.project, le.component, le.report_day, m.file
), ff AS (
    SELECT le.project, le.component, le.report_day, f.file, {_SEVERITY_COUNTS.format(t="f")}
    FROM le JOIN report_findings f ON f.event_id = le.event_id
    WHERE f.file IS NOT NULL
    GROUP BY le.project, le.component, le.report_day, f.file
), fcov AS (
    SELECT cle.project, cle.component, cle.report_day, c.file,
           SUM(c.lines_total) AS coverage_lines_total,
           SUM(c.lines_covered) AS coverage_lines_covered,
           SUM(c.branches_total) AS coverage_branches_total,
           SUM(c.branches_covered) AS coverage_branches_covered,
           SUM(c.functions_total) AS coverage_functions_total,
           SUM(c.functions_covered) AS coverage_functions_covered
    FROM cle JOIN report_coverage c ON c.event_id = cle.event_id
    WHERE c.entity_kind = 'file'
    GROUP BY cle.project, cle.component, cle.report_day, c.file
), k AS (
    SELECT project, component, report_day, file FROM fm
    UNION
    SELECT project, component, report_day, file FROM ff
    UNION
    SELECT project, component, report_day, file FROM fcov
)
SELECT {_key(dialect, "k.project", "k.component", "k.report_day", "k.file")} AS file_key,
       {_key(dialect, "k.project", "k.component", "k.file")} AS file_id,
       {_key(dialect, "k.project", "k.component", "k.report_day")} AS component_key,
       k.project, k.component, k.report_day, k.file,
       fm.nloc, fm.functions_total, fm.ccn_total, fm.ccn_max,
       CASE WHEN fm.functions_total > 0 THEN 1E0 * fm.ccn_total / fm.functions_total END AS ccn_avg,
       fm.functions_over_threshold,
       {_measured("ff")},
       CASE WHEN sa.project IS NOT NULL AND fm.nloc > 0
            THEN 1000E0 * COALESCE(ff.findings_total, 0) / fm.nloc END AS findings_per_kloc,
       {_coverage_columns("fcov", functions=True)}
FROM k
LEFT JOIN fm ON {_DAY_JOIN.format(a="fm", b="k")} AND fm.file = k.file
LEFT JOIN ff ON {_DAY_JOIN.format(a="ff", b="k")} AND ff.file = k.file
LEFT JOIN fcov ON {_DAY_JOIN.format(a="fcov", b="k")} AND fcov.file = k.file
LEFT JOIN sa ON {_DAY_JOIN.format(a="sa", b="k")}
"""


def _function_id(dialect: str, t: str) -> str:
    return _key(
        dialect, f"{t}.project", f"{t}.component", f"{t}.file", f"COALESCE({t}.long_name, {t}.name)"
    )


def _function_key(dialect: str, t: str) -> str:
    return _key(
        dialect,
        f"{t}.project",
        f"{t}.component",
        f"{t}.report_day",
        f"{t}.file",
        f"COALESCE({t}.long_name, {t}.name)",
        f"{t}.start_line",
    )


def _function_view(dialect: str) -> str:
    # Coverage functions are attributed to the innermost measured function containing their start
    # line (several gcov functions, e.g. template instances, can fall into one). Coverage functions
    # no complexity tool measured are listed too, with NULL metrics.
    return f"""
WITH le AS ({_LATEST_ANALYSIS}), sa AS ({_STATIC_DAYS}), cle AS ({_LATEST_COVERAGE}),
fn AS ({_FUNCTIONS}), sf AS ({_FINDINGS}), loc AS ({_LOCATED}),
fc AS (
    SELECT loc.metric_id, {_SEVERITY_COUNTS.format(t="sf")}
    FROM loc JOIN sf ON sf.finding_id = loc.finding_id
    GROUP BY loc.metric_id
), cf AS ({_COVERAGE_FUNCTIONS}),
cloc AS (
    SELECT coverage_id, metric_id FROM (
        SELECT cf.coverage_id, fn.metric_id,
               ROW_NUMBER() OVER (
                   PARTITION BY cf.coverage_id
                   ORDER BY fn.end_line - fn.start_line, fn.start_line DESC
               ) AS rn
        FROM cf JOIN fn ON {_DAY_JOIN.format(a="fn", b="cf")} AND fn.file = cf.file
         AND cf.start_line BETWEEN fn.start_line AND fn.end_line
    ) candidates WHERE rn = 1
), fcv AS (
    SELECT cloc.metric_id,
           SUM(cf.execution_count) AS execution_count,
           SUM(cf.lines_total) AS coverage_lines_total,
           SUM(cf.lines_covered) AS coverage_lines_covered,
           SUM(cf.branches_total) AS coverage_branches_total,
           SUM(cf.branches_covered) AS coverage_branches_covered
    FROM cloc JOIN cf ON cf.coverage_id = cloc.coverage_id
    GROUP BY cloc.metric_id
)
SELECT {_function_key(dialect, "fn")} AS function_key,
       {_function_id(dialect, "fn")} AS function_id,
       {_key(dialect, "fn.project", "fn.component", "fn.report_day", "fn.file")} AS file_key,
       {_key(dialect, "fn.project", "fn.component", "fn.file")} AS file_id,
       {_key(dialect, "fn.project", "fn.component", "fn.report_day")} AS component_key,
       fn.metric_id, fn.event_id, fn.project, fn.component, fn.module, fn.report_day, fn.tool,
       fn.file, fn.name, fn.long_name, fn.start_line, fn.end_line,
       fn.cyclomatic_complexity, fn.cognitive_complexity, fn.nloc, fn.token_count,
       fn.parameter_count, fn.max_nesting_depth, fn.over_threshold,
       {_measured("fc")},
       fcv.execution_count,
       {_coverage_columns("fcv")},
       {_crap("fn.cyclomatic_complexity", "fcv")} AS crap_score
FROM fn
LEFT JOIN fc ON fc.metric_id = fn.metric_id
LEFT JOIN fcv ON fcv.metric_id = fn.metric_id
LEFT JOIN sa ON {_DAY_JOIN.format(a="sa", b="fn")}
UNION ALL
SELECT {_key(dialect, "cf.project", "cf.component", "cf.report_day", "cf.file", "cf.name", "cf.start_line")},
       {_key(dialect, "cf.project", "cf.component", "cf.file", "cf.name")},
       {_key(dialect, "cf.project", "cf.component", "cf.report_day", "cf.file")},
       {_key(dialect, "cf.project", "cf.component", "cf.file")},
       {_key(dialect, "cf.project", "cf.component", "cf.report_day")},
       NULL, cf.event_id, cf.project, cf.component, cf.module, cf.report_day, NULL,
       cf.file, cf.name, NULL, cf.start_line, NULL,
       NULL, NULL, NULL, NULL,
       NULL, NULL, NULL,
       NULL, NULL, NULL, NULL,
       cf.execution_count,
       cf.lines_total, cf.lines_covered, {_pct("cf.lines_covered", "cf.lines_total")},
       cf.branches_total, cf.branches_covered, {_pct("cf.branches_covered", "cf.branches_total")},
       NULL
FROM cf
WHERE cf.coverage_id NOT IN (SELECT coverage_id FROM cloc)
"""


def _findings_view(dialect: str) -> str:
    return f"""
WITH le AS ({_LATEST_ANALYSIS}), fn AS ({_FUNCTIONS}), sf AS ({_FINDINGS}), loc AS ({_LOCATED})
SELECT sf.finding_id,
       CASE WHEN sf.file IS NOT NULL
            THEN {_key(dialect, "sf.project", "sf.component", "sf.report_day", "sf.file")} END AS file_key,
       CASE WHEN sf.file IS NOT NULL
            THEN {_key(dialect, "sf.project", "sf.component", "sf.file")} END AS file_id,
       CASE WHEN fn.metric_id IS NOT NULL THEN {_function_key(dialect, "fn")} END AS function_key,
       CASE WHEN fn.metric_id IS NOT NULL THEN {_function_id(dialect, "fn")} END AS function_id,
       {_key(dialect, "sf.project", "sf.component", "sf.report_day")} AS component_key,
       sf.event_id, sf.reported_at, sf.project, sf.component, sf.module, sf.report_day,
       sf.tool, sf.rule_id, sf.severity, sf.tool_severity, sf.category, sf.file, sf.line_no,
       sf.column_no, fn.name AS function_name, fn.start_line AS function_start_line,
       sf.symbol, sf.cwe, sf.message, sf.fingerprint
FROM sf
LEFT JOIN loc ON loc.finding_id = sf.finding_id
LEFT JOIN fn ON fn.metric_id = loc.metric_id
"""


def build_views(dialect: str) -> Dict[str, str]:
    """View name -> SELECT body for ``dialect`` (only the key expressions differ)."""
    return {
        "report_events_flat": FLAT_VIEW,
        "component_daily": DAILY_VIEW,
        "test_cases_flat": TEST_CASES_VIEW,
        "report_metrics_flat": METRICS_VIEW,
        "findings_flat": FINDINGS_VIEW,
        "code_metrics_flat": CODE_METRICS_VIEW,
        "analysis_events_flat": ANALYSIS_EVENTS_VIEW,
        "coverage_flat": COVERAGE_VIEW,
        "component_analysis_daily": COMPONENT_ANALYSIS_DAILY_VIEW.replace(
            "{component_key}", _key(dialect, "k.project", "k.component", "k.report_day")
        ),
        "file_analysis_daily": _file_view(dialect),
        "function_analysis_daily": _function_view(dialect),
        "findings_daily": _findings_view(dialect),
        "build_diagnostics_flat": BUILD_DIAGNOSTICS_VIEW,
        "build_diagnostics_latest": BUILD_DIAGNOSTICS_LATEST_VIEW,
        "build_diagnostics_daily": BUILD_DIAGNOSTICS_DAILY_VIEW,
        "build_artifacts_flat": BUILD_ARTIFACTS_VIEW,
        "dependency_nodes_flat": DEPENDENCY_NODES_VIEW,
        "dependency_edges_flat": DEPENDENCY_EDGES_VIEW,
        "dependency_nodes_latest": _dependency_nodes_latest_view(dialect),
        "dependency_links_latest": _dependency_links_latest_view(dialect),
    }


class ReportStore(ABC):
    @abstractmethod
    def append(self, event: Dict[str, Any]) -> None:
        """Store one event. Re-storing an identical event is a no-op; a different one with the
        same ``event_id`` is an error."""

    @abstractmethod
    def load(self, project: str) -> List[Dict[str, Any]]:
        """All events of ``project``, oldest first."""

    @property
    @abstractmethod
    def raw_reports_root(self) -> Path:
        """Directory that relative ``raw_reports[].path`` values resolve against."""


class JsonReportStore(ReportStore):
    """The original ``aggregated_reports.json`` format: ``{schema_version, project, reports}``."""

    def __init__(self, path: str, raw_reports_root: Optional[str] = None) -> None:
        self.path = Path(path)
        self._raw_root = Path(raw_reports_root) if raw_reports_root else self.path.resolve().parent

    @property
    def raw_reports_root(self) -> Path:
        return self._raw_root

    def _read(self) -> Optional[Dict[str, Any]]:
        if not self.path.exists():
            return None
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            # Never silently start over: that would drop the whole history on the next write.
            raise ReportStoreError(f"Cannot read report file {self.path}: {exc}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("reports"), list):
            raise ReportStoreError(f"Report file {self.path} is not a {{reports: [...]}} object")
        return payload

    def append(self, event: Dict[str, Any]) -> None:
        payload = self._read() or {
            "schema_version": SCHEMA_VERSION,
            "project": event["project"],
            "reports": [],
        }
        for existing in payload["reports"]:
            if existing.get("event_id") == event["event_id"]:
                if existing != event:
                    raise ReportStoreError(f"Conflicting duplicate event_id: {event['event_id']}")
                return
        payload["reports"].append(event)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Atomic replace: a crash mid-write leaves the previous file intact.
        handle, temporary = tempfile.mkstemp(
            dir=self.path.parent, prefix=self.path.name, suffix=".tmp"
        )
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, indent=2)
            os.replace(temporary, self.path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def load(self, project: str) -> List[Dict[str, Any]]:
        payload = self._read()
        if payload is None:
            raise ReportStoreError(f"Report file not found: {self.path}")
        if payload.get("project") != project:
            raise ReportStoreError("Report file project does not match configured project")
        return list(payload["reports"])


class SqlReportStore(ReportStore):
    """SQLModel-backed store; creates the table and views on first use."""

    def __init__(
        self,
        url: Union[str, URL],
        raw_reports_root: Optional[str] = None,
        engine: Optional[Engine] = None,
    ):
        url = make_url(url)
        # Keep only a password-free form around (it ends up in messages and logs).
        self.url = url.render_as_string(hide_password=True)
        self.engine = engine or create_engine(url, pool_pre_ping=True)
        self._raw_root = Path(raw_reports_root) if raw_reports_root else Path.cwd()
        self._schema_ready = False  # created on first use, so constructing never connects

    @property
    def raw_reports_root(self) -> Path:
        return self._raw_root

    def _ensure_schema(self) -> None:
        if not self._schema_ready:
            self.create_schema()
            self._schema_ready = True

    def create_schema(self) -> None:
        inspector = inspect(self.engine)
        new_detail_tables = [
            row for row in DETAIL_ROWS if not inspector.has_table(row.__tablename__)
        ]
        names = [ReportEventRow.__tablename__] + [row.__tablename__ for row in DETAIL_ROWS]
        SQLModel.metadata.create_all(
            self.engine, tables=[SQLModel.metadata.tables[name] for name in names]
        )
        dialect = self.engine.dialect.name
        with self.engine.begin() as connection:
            for name, body in build_views(dialect).items():
                if dialect == "sqlite":
                    connection.execute(text(f"DROP VIEW IF EXISTS {name}"))
                    connection.execute(text(f"CREATE VIEW {name} AS {body}"))
                else:
                    connection.execute(text(f"CREATE OR REPLACE VIEW {name} AS {body}"))
        for row_class in new_detail_tables:
            self._backfill(row_class)

    def _backfill(self, row_class: Any) -> None:
        """Fill a detail table from events stored before it existed (only events whose payload
        carries the matching entries produce rows)."""
        with Session(self.engine) as session:
            already = select(row_class.event_id)
            events = session.exec(
                select(ReportEventRow)
                .where(
                    ReportEventRow.report_type == DETAIL_REPORT_TYPES[row_class]
                    if DETAIL_REPORT_TYPES[row_class] is not None
                    else ReportEventRow.report_type != "blocked"
                )
                .where(col(ReportEventRow.event_id).not_in(already))
            ).all()
            for row in events:
                session.add_all(row_class.from_event(row.payload))
            session.commit()

    def append(self, event: Dict[str, Any]) -> None:
        self.append_many([event])

    def append_many(self, events: Iterable[Dict[str, Any]]) -> int:
        """Insert events not yet stored; returns how many were inserted."""
        self._ensure_schema()
        inserted = 0
        with Session(self.engine) as session:
            for event in events:
                existing = session.get(ReportEventRow, event["event_id"])
                if existing is not None:
                    if existing.payload != event:
                        raise ReportStoreError(
                            f"Conflicting duplicate event_id: {event['event_id']}"
                        )
                    continue
                session.add(ReportEventRow.from_event(event))
                session.flush()  # parent row first: the detail tables reference it
                for row_class in DETAIL_ROWS:
                    session.add_all(row_class.from_event(event))
                inserted += 1
            session.commit()
        return inserted

    def load(self, project: str) -> List[Dict[str, Any]]:
        self._ensure_schema()
        with Session(self.engine) as session:
            rows = session.exec(
                select(ReportEventRow)
                .where(ReportEventRow.project == project)
                .order_by(col(ReportEventRow.reported_at), col(ReportEventRow.event_id))
            ).all()
            return [row.payload for row in rows]


def is_database_url(target: str) -> bool:
    return "://" in target


PASSWORD_ENV = "QUALIX_REPORT_DB_PASSWORD"


def open_store(target: str, raw_reports_root: Optional[str] = None) -> ReportStore:
    """A JSON file path or a SQLAlchemy URL. ``${VAR}`` in the target is expanded from the
    environment, so credentials can stay out of configuration files.

    A database URL without a password takes it from ``QUALIX_REPORT_DB_PASSWORD``; it is inserted
    with proper quoting, so passwords containing ``@ : / #`` need no manual URL-encoding."""
    expanded = os.path.expandvars(target)
    if "${" in expanded:
        raise ReportStoreError(f"Unset environment variable in report store target: {target}")
    if is_database_url(expanded):
        url = make_url(expanded)
        password = os.environ.get(PASSWORD_ENV)
        if url.password is None and password:
            url = url.set(password=password)
        return SqlReportStore(url, raw_reports_root)
    return JsonReportStore(expanded, raw_reports_root)
