"""Tool-independent model for build results: compiler diagnostics and module dependencies.

Same contract as ``qualix.reports.analysis``: each tool has its own extension (``qualix_gcc``,
``qualix_graphviz``, a future ``qualix_clang`` / ``qualix_rustc`` / ``qualix_cmake_fileapi`` ...)
that converts its tool's output into the records below. Everything after that is shared: path
normalization, deduplication, fingerprints, the event summary, the database rows and the views.

Report types and records (key ``record_type``):

* ``build_diagnostics`` - ``analysis_run`` + ``build_diagnostic`` records -> table
  ``report_build_diagnostics`` (one row per distinct diagnostic and build target), plus optional
  ``build_artifact`` records -> table ``report_build_artifacts`` (size of each built binary).
* ``dependencies`` - ``analysis_run`` + ``dependency_node`` / ``dependency_edge`` records -> tables
  ``report_dependency_nodes`` (with fan-in / fan-out) and ``report_dependency_edges``.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from typing import Any, Dict, Iterable, List, Literal, Mapping, Optional, Sequence, Tuple, Type

from pydantic import BaseModel, ConfigDict, Field

from qualix.reports.analysis import (
    RUN,
    SEVERITIES,
    _validated,
    normalize_path,
    source_root_for,
    tools_used,
)

BUILD_DIAGNOSTICS = "build_diagnostics"
DEPENDENCIES = "dependencies"
BUILD_REPORT_TYPES = (BUILD_DIAGNOSTICS, DEPENDENCIES)

BUILD_DIAGNOSTIC = "build_diagnostic"
BUILD_ARTIFACT = "build_artifact"
DEPENDENCY_NODE = "dependency_node"
DEPENDENCY_EDGE = "dependency_edge"

NODE_KINDS = (
    "executable",
    "static_library",
    "shared_library",
    "module_library",
    "interface_library",
    "object_library",
    "external",
    "custom",
    "unknown",
)
EDGE_SCOPES = ("public", "private", "interface", "unknown")


# --------------------------------------------------------------------------- models


class BuildDiagnostic(BaseModel):
    """One compiler diagnostic, independent of the compiler that produced it."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1, description="Lower-case compiler name: gcc, clang, rustc, ...")
    severity: Literal["error", "warning", "note"]
    tool_severity: Optional[str] = Field(default=None, description="Kind as the tool named it")
    rule_id: Optional[str] = Field(
        default=None,
        description="Warning option / lint / error code, e.g. -Wunused-function, E0308",
    )
    message: str = ""
    file: Optional[str] = Field(default=None, description="Repository-relative path when possible")
    line: Optional[int] = Field(default=None, ge=1)
    column: Optional[int] = Field(default=None, ge=1)
    build_target: Optional[str] = Field(
        default=None, description="Build unit that compiled it: CMake target, crate, ..."
    )
    occurrences: int = Field(
        default=1, ge=1, description="Translation units of that target reporting it (headers)"
    )
    fingerprint: Optional[str] = None


class BuildArtifact(BaseModel):
    """Size of one built binary (executable, library, firmware image), independent of the tool
    that measured it. Sizes are bytes; a size the tool does not report stays None."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1, description="Tool that measured it, e.g. binutils-size")
    name: str = Field(min_length=1, description="Artifact name, e.g. the executable's file name")
    file_size: Optional[int] = Field(default=None, ge=0, description="File size as built")
    stripped_size: Optional[int] = Field(
        default=None, ge=0, description="File size without symbols/debug info (on-target size)"
    )
    text_size: Optional[int] = Field(default=None, ge=0, description="Code + read-only data")
    data_size: Optional[int] = Field(default=None, ge=0, description="Initialized data")
    bss_size: Optional[int] = Field(default=None, ge=0, description="Zero-initialized data")
    sections: Optional[Dict[str, int]] = Field(
        default=None, description="Size of each section (event payload only, not a column)"
    )


class DependencyNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1)
    name: str = Field(min_length=1, description="Module / target / package name")
    kind: str = Field(description=f"Normalized: {', '.join(NODE_KINDS)}")
    tool_kind: Optional[str] = Field(default=None, description="Kind as the tool encoded it")
    fan_out: int = Field(default=0, ge=0, description="Direct dependencies")
    fan_in: int = Field(default=0, ge=0, description="Direct dependents")


class DependencyEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1)
    source: str = Field(min_length=1, description="Depending module")
    target: str = Field(min_length=1, description="Module it depends on")
    scope: str = Field(description=f"Normalized: {', '.join(EDGE_SCOPES)}")
    tool_scope: Optional[str] = Field(default=None, description="Scope as the tool encoded it")


# --------------------------------------------------------------------------- record builders


def make_build_run(
    report_type: str, tool: str, version: Optional[str], source_file: Optional[str], **extra: Any
) -> Dict[str, Any]:
    """Run record (same ``analysis_run`` shape as analysis runs). ``source_file`` is the report
    the runner snapshots; it may be None (e.g. a clean build leaves no diagnostics file)."""
    if report_type not in BUILD_REPORT_TYPES:
        raise ValueError(f"Unknown build report type: {report_type}")
    record = {
        "record_type": RUN,
        "report_type": report_type,
        "tool": tool.lower(),
        "tool_version": version,
    }
    if source_file:
        record["source_file"] = str(source_file)
    record.update({key: value for key, value in extra.items() if value is not None})
    return record


def normalize_compiler_severity(tool_severity: Optional[str]) -> str:
    """``error`` for errors (incl. fatal errors, ICEs, "sorry, unimplemented"), ``warning`` for
    warnings (incl. pedantic), else ``note``."""
    value = (tool_severity or "").strip().lower()
    if "error" in value or value.startswith(("sorry", "ice", "internal")):
        return "error"
    if "warning" in value:
        return "warning"
    return "note"


def _positive(value: Any) -> Optional[int]:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def make_build_diagnostic(
    tool: str,
    message: str,
    tool_severity: Optional[str] = None,
    severity: Optional[str] = None,
    rule_id: Optional[str] = None,
    file: Optional[str] = None,
    line: Any = None,
    column: Any = None,
    build_target: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "record_type": BUILD_DIAGNOSTIC,
        "tool": tool.lower(),
        "severity": severity
        if severity in SEVERITIES
        else normalize_compiler_severity(tool_severity),
        "tool_severity": tool_severity,
        "rule_id": rule_id or None,
        "message": message or "",
        "file": file or None,
        "line": _positive(line),
        "column": _positive(column),
        "build_target": build_target or None,
    }


def make_build_artifact(
    tool: str,
    name: str,
    file_size: Any = None,
    stripped_size: Any = None,
    text_size: Any = None,
    data_size: Any = None,
    bss_size: Any = None,
    sections: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    def size(value: Any) -> Optional[int]:
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    return {
        "record_type": BUILD_ARTIFACT,
        "tool": tool.lower(),
        "name": name,
        "file_size": size(file_size),
        "stripped_size": size(stripped_size),
        "text_size": size(text_size),
        "data_size": size(data_size),
        "bss_size": size(bss_size),
        "sections": {str(k): int(v) for k, v in sections.items()} if sections else None,
    }


def make_dependency_node(
    tool: str, name: str, kind: Optional[str], tool_kind: Optional[str] = None
) -> Dict[str, Any]:
    return {
        "record_type": DEPENDENCY_NODE,
        "tool": tool.lower(),
        "name": name,
        "kind": kind if kind in NODE_KINDS else "unknown",
        "tool_kind": tool_kind,
    }


def make_dependency_edge(
    tool: str, source: str, target: str, scope: Optional[str], tool_scope: Optional[str] = None
) -> Dict[str, Any]:
    return {
        "record_type": DEPENDENCY_EDGE,
        "tool": tool.lower(),
        "source": source,
        "target": target,
        "scope": scope if scope in EDGE_SCOPES else "unknown",
        "tool_scope": tool_scope,
    }


# --------------------------------------------------------------------------- normalization


def apply_path_map(path: Optional[str], path_map: Optional[Mapping[str, str]]) -> Optional[str]:
    """Rewrite the longest matching prefix, like GCC's ``-ffile-prefix-map=old=new``. Used to map
    paths of a copy (e.g. a Yocto WORKDIR) back onto the repository."""
    if not path or not path_map:
        return path
    for old in sorted(path_map, key=len, reverse=True):
        prefix = old.rstrip("/")
        if path == prefix or path.startswith(prefix + "/"):
            return path_map[old].rstrip("/") + path[len(prefix) :]
    return path


def finalize_build_diagnostics(
    records: Iterable[Dict[str, Any]],
    base_dir: str,
    source_root: Optional[str] = None,
    path_map: Optional[Mapping[str, str]] = None,
    exclude_rules: Iterable[str] = (),
) -> List[Dict[str, Any]]:
    """Map and normalize paths, drop excluded rules, merge duplicates and fingerprint.

    A diagnostic in a header is reported by every translation unit including it: identical
    diagnostics of the same build target become one row whose ``occurrences`` counts them.
    """
    root = source_root_for(base_dir, source_root)
    excluded = set(exclude_rules)
    runs: List[Dict[str, Any]] = []
    artifacts: Dict[str, Dict[str, Any]] = {}
    merged: Dict[Tuple, Dict[str, Any]] = {}
    for record in records:
        kind = record.get("record_type")
        if kind == RUN:
            runs.append(record)
            continue
        if kind == BUILD_ARTIFACT:
            artifact = _validated(BuildArtifact, record)
            artifacts[artifact["name"]] = artifact  # the last report of an artifact wins
            continue
        if kind != BUILD_DIAGNOSTIC:
            raise ValueError(f"Unexpected record in build-diagnostics results: {kind}")
        if record.get("rule_id") in excluded:
            continue
        file = normalize_path(apply_path_map(record.get("file"), path_map), base_dir, root)
        diagnostic = _validated(BuildDiagnostic, {**record, "file": file})
        key = tuple(
            diagnostic[k]
            for k in (
                "tool",
                "build_target",
                "severity",
                "rule_id",
                "file",
                "line",
                "column",
                "message",
            )
        )
        if key in merged:
            merged[key]["occurrences"] += 1
        else:
            merged[key] = diagnostic
    diagnostics = sorted(
        merged.values(),
        key=lambda d: (
            d["file"] or "",
            d["line"] or 0,
            d["column"] or 0,
            d["rule_id"] or "",
            d["build_target"] or "",
        ),
    )
    _fingerprint(diagnostics, ("tool", "build_target", "rule_id", "file", "message"))
    return (
        runs
        + [{"record_type": BUILD_DIAGNOSTIC, **d} for d in diagnostics]
        + [{"record_type": BUILD_ARTIFACT, **a} for _, a in sorted(artifacts.items())]
    )


def _fingerprint(items: List[Dict[str, Any]], fields: Sequence[str]) -> None:
    """Line-independent identity (see ``qualix.reports.analysis._fingerprint``)."""
    occurrences: Counter = Counter()
    for item in items:
        if item.get("fingerprint"):
            continue
        base = "\x1f".join(str(item.get(key) or "") for key in fields)
        occurrences[base] += 1
        digest = hashlib.sha256(f"{base}\x1f{occurrences[base]}".encode()).hexdigest()
        item["fingerprint"] = digest[:32]


def finalize_dependencies(records: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Validate nodes and edges, drop duplicate edges, add nodes only referenced by edges and
    compute each node's fan-in / fan-out."""
    runs: List[Dict[str, Any]] = []
    nodes: Dict[str, Dict[str, Any]] = {}
    edges: Dict[Tuple, Dict[str, Any]] = {}
    for record in records:
        kind = record.get("record_type")
        if kind == RUN:
            runs.append(record)
        elif kind == DEPENDENCY_NODE:
            node = _validated(DependencyNode, record)
            nodes.setdefault(node["name"], node)
        elif kind == DEPENDENCY_EDGE:
            edge = _validated(DependencyEdge, record)
            edges.setdefault((edge["source"], edge["target"], edge["scope"]), edge)
        else:
            raise ValueError(f"Unexpected record in dependency results: {kind}")
    for edge in edges.values():
        for name in (edge["source"], edge["target"]):
            if name not in nodes:
                nodes[name] = _validated(
                    DependencyNode, make_dependency_node(edge["tool"], name, "unknown")
                )
    fan_out = Counter(source for source, _ in {(e["source"], e["target"]) for e in edges.values()})
    fan_in = Counter(target for _, target in {(e["source"], e["target"]) for e in edges.values()})
    for name, node in nodes.items():
        node["fan_out"], node["fan_in"] = fan_out[name], fan_in[name]
    return (
        runs
        + [
            {"record_type": DEPENDENCY_NODE, **n}
            for n in sorted(nodes.values(), key=lambda n: n["name"])
        ]
        + [
            {"record_type": DEPENDENCY_EDGE, **e}
            for e in sorted(edges.values(), key=lambda e: (e["source"], e["target"]))
        ]
    )


# --------------------------------------------------------------------------- event summaries


def _pick(model: Type[BaseModel], record: Mapping[str, Any]) -> Dict[str, Any]:
    return {key: record.get(key) for key in model.model_fields}


def summarize_build_diagnostics(results: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    diagnostics = [
        _pick(BuildDiagnostic, r) for r in results if r.get("record_type") == BUILD_DIAGNOSTIC
    ]
    by_severity = Counter(d["severity"] for d in diagnostics)
    by_target = Counter(d["build_target"] or "(unknown)" for d in diagnostics)
    artifacts = [_pick(BuildArtifact, r) for r in results if r.get("record_type") == BUILD_ARTIFACT]
    return {
        "tools": tools_used(results),
        "diagnostics_summary": {
            "total": len(diagnostics),
            **{level: by_severity.get(level, 0) for level in SEVERITIES},
        },
        "by_rule": dict(Counter(d["rule_id"] or "(none)" for d in diagnostics).most_common()),
        "by_build_target": dict(sorted(by_target.items())),
        "files_with_diagnostics": len({d["file"] for d in diagnostics if d["file"]}),
        # Numbers by artifact name, so they also reach the generic report_metrics table
        # (e.g. artifact_sizes.rsp.stripped_size) for trends.
        "artifact_sizes": {
            a["name"]: {
                key: a[key]
                for key in ("file_size", "stripped_size", "text_size", "data_size", "bss_size")
                if a[key] is not None
            }
            for a in artifacts
        },
        "diagnostics": diagnostics,
        "artifacts": artifacts,
    }


def summarize_dependencies(results: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    nodes = [_pick(DependencyNode, r) for r in results if r.get("record_type") == DEPENDENCY_NODE]
    edges = [_pick(DependencyEdge, r) for r in results if r.get("record_type") == DEPENDENCY_EDGE]
    return {
        "tools": tools_used(results),
        "dependency_summary": {
            "nodes": len(nodes),
            "edges": len(edges),
            "by_kind": dict(sorted(Counter(n["kind"] for n in nodes).items())),
            "by_scope": dict(sorted(Counter(e["scope"] for e in edges).items())),
            "max_fan_in": max((n["fan_in"] for n in nodes), default=0),
            "max_fan_out": max((n["fan_out"] for n in nodes), default=0),
        },
        "nodes": nodes,
        "edges": edges,
    }


SUMMARIZERS = {
    BUILD_DIAGNOSTICS: summarize_build_diagnostics,
    DEPENDENCIES: summarize_dependencies,
}
