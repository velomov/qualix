"""Built-in plugin: the standard report types and the generic sinks.

Loaded like any other plugin (it only uses ``qualix.api``); the engine itself knows no report type,
tool or destination by name.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

from pydantic import Field

from qualix.api import Event, Options, QualixApp, Record, ReportType, Sink, TaskOutcome, ui
from qualix.reports import analysis, build


def summarize_unit_tests(results: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Totals and per-suite test cases of JUnit-like records (``status``, ``suite``, ``time``)."""
    counts = dict.fromkeys(("passed", "failed", "skipped", "error"), 0)
    suites: Dict[str, Dict[str, Any]] = {}
    for r in results:
        status = r.get("status")
        if status in counts:
            counts[status] += 1
        suite_name = r.get("suite") or r.get("classname") or "unknown"
        suite = suites.setdefault(
            suite_name,
            {
                "name": suite_name,
                "tests": 0,
                "failures": 0,
                "errors": 0,
                "skipped": 0,
                "duration_sec": 0.0,
                "testcases": [],
            },
        )
        suite["tests"] += 1
        if status == "failed":
            suite["failures"] += 1
        elif status == "error":
            suite["errors"] += 1
        elif status == "skipped":
            suite["skipped"] += 1
        try:
            duration: Optional[float] = float(r.get("time", 0.0))
        except (TypeError, ValueError):
            duration = None
        if duration is not None:
            suite["duration_sec"] += duration
        suite["testcases"].append(
            {
                "name": r.get("test") or r.get("testcase") or "unknown",
                "classname": r.get("classname", ""),
                "status": status,
                "duration_sec": duration,
            }
        )
    return {
        "tests": {
            "total": len(results),
            "passed": counts["passed"],
            "failed": counts["failed"],
            "skipped": counts["skipped"],
            "error": counts["error"],
        },
        "duration_sec": round(sum(s["duration_sec"] for s in suites.values()), 3),
        "suites": list(suites.values()),
    }


def summarize_coverage(results: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Line/branch/function percentages of per-file coverage records.

    Accepts counts (``lines_covered``/``lines_total``) or rates with valid counts
    (``line_rate``/``lines_valid``), so any coverage tool parser can produce either shape.
    """
    totals = dict.fromkeys(("lc", "lt", "bc", "bt", "fc", "ft"), 0.0)

    def add(covered_key, total_key, covered, total, rate, valid):
        if covered is not None:
            totals[covered_key] += float(covered)
        elif rate is not None and valid is not None:
            totals[covered_key] += float(rate) * float(valid)
        if total is not None:
            totals[total_key] += float(total)
        elif valid is not None:
            totals[total_key] += float(valid)

    for r in results:
        add(
            "lc",
            "lt",
            r.get("lines_covered"),
            r.get("lines_total"),
            r.get("line_rate"),
            r.get("lines_valid"),
        )
        add(
            "bc",
            "bt",
            r.get("branches_covered"),
            r.get("branches_total"),
            r.get("branch_rate"),
            r.get("branches_valid"),
        )
        functions = r.get("functions_valid") or r.get("functions_total")
        add("fc", "ft", r.get("functions_covered"), functions, r.get("function_rate"), functions)

    def pct(covered: float, total: float) -> float:
        return round(covered / total * 100.0, 2) if total else 0.0

    summary: Dict[str, Any] = {
        "summary": {
            "line_percent": pct(totals["lc"], totals["lt"]),
            "branch_percent": pct(totals["bc"], totals["bt"]),
            "function_percent": pct(totals["fc"], totals["ft"]),
        },
        "counts": {
            "lines_total": int(totals["lt"]),
            "lines_covered": int(totals["lc"]),
            "branches_total": int(totals["bt"]),
            "branches_covered": int(totals["bc"]),
            "functions_total": int(totals["ft"]),
            "functions_covered": int(totals["fc"]),
        },
    }
    detailed = [r for r in results if r.get("coverage_path")]
    if detailed:
        keys = (
            "lines_total",
            "lines_covered",
            "branches_total",
            "branches_covered",
            "functions_total",
            "functions_covered",
        )
        summary["files"] = [
            {"file": r["coverage_path"], **{key: int(r.get(key) or 0) for key in keys}}
            for r in detailed
        ]
        summary["functions"] = [
            {"file": r["coverage_path"], **function}
            for r in detailed
            for function in r.get("coverage_functions") or []
        ]
    return summary


class FunctionReportType(ReportType):
    def __init__(self, name: str, summarize, tool=None, description: str = "") -> None:
        self.name = name  # type: ignore[misc]
        self.description = description  # type: ignore[misc]
        self._summarize = summarize
        self._tool = tool

    def summarize(self, records: Sequence[Record]) -> Dict[str, Any]:
        return self._summarize(records)

    def tool(self, data: Mapping[str, Any], default: str) -> str:
        return self._tool(data, default) if self._tool else default


# -- sinks ----------------------------------------------------------------------------------------


class StoreOptions(Options):
    target: str = Field(
        description="JSON file path (relative to the config file) or SQLAlchemy URL, "
        "e.g. 'reports/events.json' or '${env:QUALIX_REPORT_DB}'",
        json_schema_extra=ui(placeholder=".qualix/history.json"),
    )


class StoreSink(Sink):
    """Appends events to a report store (the history read by dashboards and BI tools)."""

    name = "store"
    description = "Report history: JSON file or SQL database (SQLite, PostgreSQL, MariaDB...)"
    title = "Report history"
    category = "publish"
    icon = "database"
    examples = [
        {"use": "store", "target": ".qualix/history.json"},
        {"use": "store", "target": "${env:QUALIX_REPORT_DB}"},
    ]
    Options = StoreOptions

    def __init__(self, options: StoreOptions, ctx) -> None:
        super().__init__(options, ctx)
        from qualix.reports.store import SqlReportStore, open_store

        self.store = open_store(options.target, str(ctx.archive_dir))
        if isinstance(self.store, SqlReportStore):
            # Connect now: an unreachable database fails the run before any task starts
            # instead of after the other sinks already stored the first event.
            self.store._ensure_schema()

    def write(self, event: Event, records: Sequence[Record]) -> None:
        self.store.append(event)


class RecordsOptions(Options):
    path: str = Field(
        description="JSON Lines file receiving every parsed record",
        json_schema_extra=ui(format="path"),
    )


class RecordsSink(Sink):
    """Dumps the full parsed records (one JSON line per event) for debugging or ad-hoc tools."""

    name = "records"
    description = "Full parsed records as JSON Lines"
    title = "Parsed records"
    category = "publish"
    icon = "file-text"
    examples = [{"use": "records", "path": ".qualix/records.jsonl"}]
    Options = RecordsOptions

    def __init__(self, options: RecordsOptions, ctx) -> None:
        super().__init__(options, ctx)
        self.path = Path(options.path)
        self._lock = threading.Lock()

    def write(self, event: Event, records: Sequence[Record]) -> None:
        line = {
            "event_id": event["event_id"],
            "task": event.get("task"),
            "report_type": event["report_type"],
            "records": list(records),
        }
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(line, default=str) + "\n")


class SummaryOptions(Options):
    path: str = Field(
        description="JSON file with the outcome of every task of the last run",
        json_schema_extra=ui(format="path"),
    )


class SummarySink(Sink):
    """Writes the run outcome (one entry per task), e.g. for CI annotations or quality gates."""

    name = "summary"
    description = "Outcome of every task of the run as JSON"
    title = "Run summary"
    category = "publish"
    icon = "list-check"
    examples = [{"use": "summary", "path": ".qualix/summary.json"}]
    Options = SummaryOptions

    def close(self, outcomes: Sequence[TaskOutcome]) -> None:
        path = Path(self.options.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "project": self.ctx.project,
                    "run_id": self.ctx.run_id,
                    "tasks": [vars(outcome) for outcome in outcomes],
                },
                indent=2,
            ),
            encoding="utf-8",
        )


def setup(app: QualixApp) -> Dict[str, Any]:
    app.add_report_type(
        FunctionReportType(
            "unit_test", summarize_unit_tests, description="Test cases and their status"
        )
    )
    app.add_report_type(
        FunctionReportType(
            "coverage", summarize_coverage, description="Line/branch/function coverage"
        )
    )
    for name, summarize in {**analysis.SUMMARIZERS, **build.SUMMARIZERS}.items():
        app.add_report_type(FunctionReportType(name, summarize, analysis.event_tool))
    app.add_sink(StoreSink)
    app.add_sink(RecordsSink)
    app.add_sink(SummarySink)
    return {"version": "1.0", "api_version": 1}
