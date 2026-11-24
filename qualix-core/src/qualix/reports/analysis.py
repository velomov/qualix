"""Tool-independent model for static-analysis findings and code metrics.

Each analyzer has its own extension (``qualix_cppcheck``, ``qualix_lizard``, a future
``qualix_clang`` ...) that knows its tool's report format. This module is the contract they share:
an extension converts its tool's report into the records below, and everything after that is
common: path normalization, fingerprints, thresholds, the event summary, the database rows and the
BI views. Two analyzers therefore land in the same ``report_findings`` / ``report_code_metrics``
tables with the same semantics, and dashboards do not change when a tool is added.

Records returned by an analysis action's ``parse_results`` (key ``record_type``):

* ``analysis_run`` - one per parsed report: tool name/version and ``source_file`` (the report the
  runner snapshots). Always present, so a clean run (zero findings) is still recorded.
* ``finding``      - one static-analysis finding, fields of ``Finding``.
* ``code_metrics`` - metrics of one function or one file, fields of ``CodeMetrics``.

The runner turns the records of one action into one report event (``report_type``
``static_analysis`` or ``complexity``) whose ``data`` comes from ``summarize_findings`` /
``summarize_metrics``; the SQL store projects ``data.findings`` / ``data.files`` +
``data.functions``
onto the ``report_findings`` / ``report_code_metrics`` tables.
"""

from __future__ import annotations

import hashlib
import os
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Literal, Mapping, Optional, Sequence, Type

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from qualix.utils.git import git_toplevel

STATIC_ANALYSIS = "static_analysis"
COMPLEXITY = "complexity"
ANALYSIS_REPORT_TYPES = (STATIC_ANALYSIS, COMPLEXITY)

RUN = "analysis_run"
FINDING = "finding"
CODE_METRICS = "code_metrics"

# SARIF result levels. Tool-specific severities are kept verbatim in ``tool_severity``.
SEVERITIES = ("error", "warning", "note")
_SEVERITY_MAP = {
    "error": "error",
    "fatal": "error",
    "critical": "error",
    "blocker": "error",
    "high": "error",
    "warning": "warning",
    "major": "warning",
    "medium": "warning",
}

METRIC_NAMES = (
    "cyclomatic_complexity",
    "cognitive_complexity",
    "nloc",
    "token_count",
    "parameter_count",
    "max_nesting_depth",
)
DEFAULT_THRESHOLDS = {"cyclomatic_complexity": 15}


def normalize_severity(tool_severity: Optional[str]) -> str:
    """Map a tool's severity onto ``error | warning | note``.

    Anything that is not clearly an error or a warning (style, performance, portability,
    information, low, minor, ...) is a ``note``; the original value stays in ``tool_severity``.
    """
    return _SEVERITY_MAP.get((tool_severity or "").strip().lower(), "note")


class Finding(BaseModel):
    """One static-analysis finding, independent of the tool that produced it."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1, description="Lower-case tool name, e.g. cppcheck, clang-tidy")
    rule_id: str = Field(min_length=1, description="Tool rule/checker id")
    severity: Literal["error", "warning", "note"]
    tool_severity: Optional[str] = Field(default=None, description="Severity as the tool named it")
    category: Optional[str] = Field(default=None, description="Rule family, e.g. style, bugprone")
    message: str = ""
    file: Optional[str] = Field(default=None, description="Repository-relative path when possible")
    line: Optional[int] = Field(default=None, ge=1)
    column: Optional[int] = Field(default=None, ge=1)
    symbol: Optional[str] = Field(
        default=None, description="Function/variable the finding is about"
    )
    cwe: Optional[int] = Field(default=None, ge=1)
    fingerprint: Optional[str] = Field(
        default=None, description="Stable across runs while the finding exists (line-independent)"
    )


class CodeMetrics(BaseModel):
    """Metrics of one function or one file. Metrics a tool does not compute stay None."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1)
    entity_kind: Literal["function", "file"]
    file: str = Field(min_length=1)
    name: Optional[str] = Field(default=None, description="Function name (None for files)")
    long_name: Optional[str] = Field(default=None, description="Signature, when the tool gives one")
    start_line: Optional[int] = Field(default=None, ge=0)
    end_line: Optional[int] = Field(default=None, ge=0)
    cyclomatic_complexity: Optional[int] = Field(default=None, ge=0)
    cognitive_complexity: Optional[int] = Field(default=None, ge=0)
    nloc: Optional[int] = Field(default=None, ge=0)
    token_count: Optional[int] = Field(default=None, ge=0)
    parameter_count: Optional[int] = Field(default=None, ge=0)
    max_nesting_depth: Optional[int] = Field(default=None, ge=0)
    over_threshold: bool = False


# --------------------------------------------------------------------------- record builders


def make_run(
    report_type: str, tool: str, version: Optional[str], source_file: str, **extra: Any
) -> Dict[str, Any]:
    if report_type not in ANALYSIS_REPORT_TYPES:
        raise ValueError(f"Unknown analysis report type: {report_type}")
    record = {
        "record_type": RUN,
        "report_type": report_type,
        "tool": tool.lower(),
        "tool_version": version,
        "source_file": str(source_file),
    }
    record.update({key: value for key, value in extra.items() if value is not None})
    return record


def _positive(value: Any) -> Optional[int]:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None  # tools use 0 for "no line/column"


def make_finding(
    tool: str,
    rule_id: str,
    message: str,
    tool_severity: Optional[str] = None,
    severity: Optional[str] = None,
    file: Optional[str] = None,
    line: Any = None,
    column: Any = None,
    symbol: Optional[str] = None,
    cwe: Any = None,
    category: Optional[str] = None,
) -> Dict[str, Any]:
    """A ``finding`` record. ``severity`` defaults to ``normalize_severity(tool_severity)``."""
    return {
        "record_type": FINDING,
        "tool": tool.lower(),
        "rule_id": rule_id,
        "severity": severity if severity in SEVERITIES else normalize_severity(tool_severity),
        "tool_severity": tool_severity,
        "category": category,
        "message": message or "",
        "file": file or None,
        "line": _positive(line),
        "column": _positive(column),
        "symbol": symbol or None,
        "cwe": _positive(cwe),
    }


def make_code_metrics(tool: str, entity_kind: str, file: str, **metrics: Any) -> Dict[str, Any]:
    record = {
        "record_type": CODE_METRICS,
        "tool": tool.lower(),
        "entity_kind": entity_kind,
        "file": file,
    }
    record.update(metrics)
    return record


# --------------------------------------------------------------------------- normalization


def source_root_for(base_dir: str, source_root: Optional[str] = None) -> str:
    """Directory that stored paths are made relative to: ``source_root`` if configured, else the
    git work tree of ``base_dir``, else ``base_dir``. Repository-relative paths keep fingerprints
    and BI filters identical across machines and checkouts."""
    if source_root:
        return os.path.realpath(source_root)
    return os.path.realpath(git_toplevel(base_dir) or base_dir)


def normalize_path(path: Optional[str], base_dir: str, root: str) -> Optional[str]:
    if not path:
        return None
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = Path(base_dir) / candidate
    real = Path(os.path.realpath(candidate))
    try:
        return real.relative_to(root).as_posix()
    except ValueError:
        return real.as_posix()


def _validated(model: type, record: Mapping[str, Any]) -> Dict[str, Any]:
    fields = {key: value for key, value in record.items() if key != "record_type"}
    try:
        return model(**fields).model_dump()
    except ValidationError as exc:
        raise ValueError(f"Invalid {record.get('record_type')} record {fields}: {exc}") from exc


def finalize_findings(
    records: Iterable[Dict[str, Any]],
    base_dir: str,
    source_root: Optional[str] = None,
    exclude_rules: Iterable[str] = (),
) -> List[Dict[str, Any]]:
    """Normalize paths, drop excluded rules, validate and fingerprint the finding records."""
    root = source_root_for(base_dir, source_root)
    excluded = set(exclude_rules)
    runs: List[Dict[str, Any]] = []
    findings: List[Dict[str, Any]] = []
    for record in records:
        kind = record.get("record_type")
        if kind == RUN:
            runs.append(record)
        elif kind == FINDING:
            if record.get("rule_id") in excluded:
                continue
            finding = _validated(
                Finding, {**record, "file": normalize_path(record.get("file"), base_dir, root)}
            )
            findings.append(finding)
        else:
            raise ValueError(f"Unexpected record in static-analysis results: {kind}")
    findings.sort(key=lambda f: (f["file"] or "", f["line"] or 0, f["column"] or 0, f["rule_id"]))
    _fingerprint(findings)
    return runs + [{"record_type": FINDING, **finding} for finding in findings]


def _fingerprint(findings: List[Dict[str, Any]]) -> None:
    """Line-independent identity: tool, rule, file, symbol and message, plus the occurrence index
    among identical findings in that file. Editing code above a finding keeps its fingerprint, so
    BI tools can tell new findings from fixed ones between two runs."""
    occurrences: Counter = Counter()
    for finding in findings:
        if finding.get("fingerprint"):
            continue
        base = "\x1f".join(
            str(finding.get(key) or "") for key in ("tool", "rule_id", "file", "symbol", "message")
        )
        occurrences[base] += 1
        digest = hashlib.sha256(f"{base}\x1f{occurrences[base]}".encode()).hexdigest()
        finding["fingerprint"] = digest[:32]


def finalize_metrics(
    records: Iterable[Dict[str, Any]],
    base_dir: str,
    source_root: Optional[str] = None,
    thresholds: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Normalize paths, validate the metrics records and flag functions above ``thresholds``."""
    limits = dict(DEFAULT_THRESHOLDS if thresholds is None else thresholds)
    unknown = sorted(set(limits) - set(METRIC_NAMES))
    if unknown:
        raise ValueError(f"Unknown threshold metric(s) {unknown}; valid: {list(METRIC_NAMES)}")
    root = source_root_for(base_dir, source_root)
    runs: List[Dict[str, Any]] = []
    metrics: List[Dict[str, Any]] = []
    for record in records:
        kind = record.get("record_type")
        if kind == RUN:
            runs.append({**record, "thresholds": limits})
        elif kind == CODE_METRICS:
            entity = {**record, "file": normalize_path(record.get("file"), base_dir, root)}
            if entity.get("entity_kind") == "function":
                entity["over_threshold"] = any(
                    entity.get(metric) is not None and entity[metric] > limit
                    for metric, limit in limits.items()
                )
            metrics.append(_validated(CodeMetrics, entity))
        else:
            raise ValueError(f"Unexpected record in code-metrics results: {kind}")
    metrics.sort(key=lambda m: (m["file"], m["entity_kind"] != "file", m["start_line"] or 0))
    return runs + [{"record_type": CODE_METRICS, **metric} for metric in metrics]


# --------------------------------------------------------------------------- event summaries


def _pick(model: Type[BaseModel], record: Mapping[str, Any]) -> Dict[str, Any]:
    # The runner adds action metadata (tags, git, ...) to every record; keep only model fields.
    return {key: record.get(key) for key in model.model_fields}


def _tools(results: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    seen: Dict[tuple, Dict[str, Any]] = {}
    for record in results:
        if record.get("record_type") == RUN:
            key = (record.get("tool"), record.get("tool_version"))
            seen.setdefault(key, {"name": key[0], "version": key[1]})
    return list(seen.values())


# Public name for other report modules (``qualix.reports.build``).
tools_used = _tools


def event_tool(data: Mapping[str, Any], fallback: str) -> str:
    """The event's ``tool`` column: the single tool behind it, else ``fallback``."""
    names = {tool["name"] for tool in data.get("tools") or [] if tool.get("name")}
    return names.pop() if len(names) == 1 else fallback


def summarize_findings(results: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    findings = [_pick(Finding, r) for r in results if r.get("record_type") == FINDING]
    by_severity = Counter(f["severity"] for f in findings)
    return {
        "tools": _tools(results),
        "findings_summary": {
            "total": len(findings),
            **{level: by_severity.get(level, 0) for level in SEVERITIES},
        },
        "by_category": dict(
            sorted(Counter(f["category"] or "uncategorized" for f in findings).items())
        ),
        "files_with_findings": len({f["file"] for f in findings if f["file"]}),
        "findings": findings,
    }


def summarize_metrics(results: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    entities = [_pick(CodeMetrics, r) for r in results if r.get("record_type") == CODE_METRICS]
    files = [e for e in entities if e["entity_kind"] == "file"]
    functions = [e for e in entities if e["entity_kind"] == "function"]
    ccn = [f["cyclomatic_complexity"] for f in functions if f["cyclomatic_complexity"] is not None]
    file_nloc = [f["nloc"] for f in files if f["nloc"] is not None]
    thresholds = next(
        (
            r["thresholds"]
            for r in results
            if r.get("record_type") == RUN and r.get("thresholds") is not None
        ),
        None,
    )
    return {
        "tools": _tools(results),
        "thresholds": thresholds,
        "summary": {
            "files": len(files) or len({f["file"] for f in functions}),
            "functions": len(functions),
            "nloc_total": sum(file_nloc) if file_nloc else sum(f["nloc"] or 0 for f in functions),
            "ccn_total": sum(ccn),
            "ccn_avg": round(sum(ccn) / len(ccn), 2) if ccn else None,
            "ccn_max": max(ccn) if ccn else None,
            "functions_over_threshold": sum(1 for f in functions if f["over_threshold"]),
        },
        "files": files,
        "functions": functions,
    }


SUMMARIZERS = {STATIC_ANALYSIS: summarize_findings, COMPLEXITY: summarize_metrics}
