"""Helpers building records of the shared, tool-independent data model.

Parsers return lists of these records; the engine stores them per report type in the same tables
whatever tool produced them::

    from qualix.api import records

    records.make_finding("eslint", rule_id="semi", message="Missing semicolon",
                         severity="warning", file="src/a.js", line=4)
"""

from qualix.reports.analysis import (
    COMPLEXITY,
    SEVERITIES,
    STATIC_ANALYSIS,
    event_tool,
    finalize_findings,
    finalize_metrics,
    make_code_metrics,
    make_finding,
    make_run,
    normalize_path,
    normalize_severity,
    source_root_for,
)
from qualix.reports.build import (
    BUILD_DIAGNOSTICS,
    DEPENDENCIES,
    apply_path_map,
    finalize_build_diagnostics,
    finalize_dependencies,
    make_build_artifact,
    make_build_diagnostic,
    make_build_run,
    make_dependency_edge,
    make_dependency_node,
    normalize_compiler_severity,
)

UNIT_TEST = "unit_test"
COVERAGE = "coverage"

__all__ = [
    "BUILD_DIAGNOSTICS",
    "COMPLEXITY",
    "COVERAGE",
    "DEPENDENCIES",
    "SEVERITIES",
    "STATIC_ANALYSIS",
    "UNIT_TEST",
    "apply_path_map",
    "event_tool",
    "finalize_build_diagnostics",
    "finalize_dependencies",
    "finalize_findings",
    "finalize_metrics",
    "make_build_artifact",
    "make_build_diagnostic",
    "make_build_run",
    "make_code_metrics",
    "make_dependency_edge",
    "make_dependency_node",
    "make_finding",
    "make_run",
    "normalize_compiler_severity",
    "normalize_path",
    "normalize_severity",
    "source_root_for",
]
