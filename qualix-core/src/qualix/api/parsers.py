"""Base parsers for the shared data model: implement ``parse_report`` for one tool's format.

Locating files, path normalization, rule exclusion, deduplication, fingerprints and thresholds are
done here, so every tool lands in the same tables with the same semantics.
"""

from __future__ import annotations

import glob
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import Field

from qualix.api import Context, Options, Parser, ui
from qualix.reports import analysis, build


class ReportParser(Parser):
    """Calls ``parse_report`` for every file, then ``finalize`` on all records."""

    def parse_report(self, path: str, options: Any) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def finalize(
        self, records: List[Dict[str, Any]], options: Any, ctx: Context
    ) -> List[Dict[str, Any]]:
        return records

    def parse(self, files, options, ctx: Context) -> List[Dict[str, Any]]:
        records: List[Dict[str, Any]] = []
        for path in files:
            records.extend(self.parse_report(str(path), options))
        return self.finalize(records, options, ctx)


class FindingsOptions(Options):
    source_root: Optional[str] = Field(
        default=None,
        description="Stored paths are relative to it (default: the git work tree)",
        json_schema_extra=ui(format="path", group="Paths", advanced=True),
    )
    exclude_rules: List[str] = Field(
        default_factory=list, description="Rule ids to drop", json_schema_extra=ui(widget="tags")
    )


class FindingsParser(ReportParser):
    """Static-analysis findings (``records.make_run`` + ``records.make_finding``)."""

    report_type = analysis.STATIC_ANALYSIS
    Options = FindingsOptions

    def finalize(self, records, options, ctx):
        return analysis.finalize_findings(
            records,
            base_dir=str(ctx.cwd),
            source_root=options.source_root,
            exclude_rules=options.exclude_rules,
        )


class MetricsOptions(Options):
    source_root: Optional[str] = Field(
        default=None,
        description="Stored paths are relative to it (default: the git work tree)",
        json_schema_extra=ui(format="path", group="Paths", advanced=True),
    )
    thresholds: Dict[str, int] = Field(
        default_factory=lambda: dict(analysis.DEFAULT_THRESHOLDS),
        description="Functions above any limit are flagged over_threshold "
        "(cyclomatic_complexity, nloc, token_count, parameter_count)",
        json_schema_extra=ui(widget="keyvalue"),
    )


class MetricsParser(ReportParser):
    """Function/file metrics (``records.make_run`` + ``records.make_code_metrics``)."""

    report_type = analysis.COMPLEXITY
    Options = MetricsOptions

    def finalize(self, records, options, ctx):
        return analysis.finalize_metrics(
            records,
            base_dir=str(ctx.cwd),
            source_root=options.source_root,
            thresholds=options.thresholds,
        )


class BuildOptions(Options):
    source_root: Optional[str] = Field(
        default=None,
        description="Stored paths are relative to it (default: the git work tree)",
        json_schema_extra=ui(format="path", group="Paths", advanced=True),
    )
    path_map: Dict[str, str] = Field(
        default_factory=dict,
        description="{old_prefix: new_prefix} applied to paths, e.g. a Yocto WORKDIR -> the "
        "repository (longest prefix wins)",
        json_schema_extra=ui(widget="keyvalue", group="Paths"),
    )
    exclude_rules: List[str] = Field(
        default_factory=list,
        description="Warning options to drop",
        json_schema_extra=ui(widget="tags"),
    )
    size_reports: List[str] = Field(
        default_factory=list,
        description="Files with the size of the built binaries (globs, relative to the task's "
        "directory), stored with the diagnostics of the same build",
        json_schema_extra=ui(widget="tags", group="Paths"),
    )


class BuildDiagnosticsParser(ReportParser):
    """Compiler diagnostics. Compilers usually only write a file for translation units with
    diagnostics, so no file means a clean build; a missing directory is an error.

    With ``size_reports``, the size of the built binaries is read with ``parse_size_report``
    (format defined by the tool's plugin) and stored in the same event. A configured size report
    that does not exist is an error: the build did not produce it."""

    report_type = build.BUILD_DIAGNOSTICS
    Options = BuildOptions
    files_required = False
    tool_name = ""

    def parse(self, files, options, ctx: Context):
        for pattern in ctx.patterns:
            fixed = Path(pattern)
            while glob.has_magic(str(fixed)):
                fixed = fixed.parent
            directory = fixed.parent if str(fixed) == pattern else fixed
            if not directory.is_dir():
                raise FileNotFoundError(f"Build directory not found: {directory}")
        records: List[Dict[str, Any]] = []
        for path in files:
            records.extend(self.parse_report(str(path), options))
        if not files:
            records.append(
                build.make_build_run(
                    build.BUILD_DIAGNOSTICS, self.tool_name or self.name, None, None, files_parsed=0
                )
            )
        for pattern in options.size_reports:
            resolved = str(ctx.resolve(pattern))
            matches = sorted(glob.glob(resolved, recursive=True))
            if not matches:
                raise FileNotFoundError(f"Size report not found: {resolved}")
            for path in matches:
                records.extend(self.parse_size_report(path, options))
        return self.finalize(records, options, ctx)

    def parse_size_report(self, path: str, options: Any) -> List[Dict[str, Any]]:
        """``build_artifact`` records (``records.make_build_artifact``) from one size report."""
        raise NotImplementedError(f"{self.name}: size_reports are not supported by this parser")

    def finalize(self, records, options, ctx):
        return build.finalize_build_diagnostics(
            records,
            base_dir=str(ctx.cwd),
            source_root=options.source_root,
            path_map=options.path_map,
            exclude_rules=options.exclude_rules,
        )


class DependencyGraphParser(ReportParser):
    """Module dependency graphs (``records.make_dependency_node``/``make_dependency_edge``)."""

    report_type = build.DEPENDENCIES

    def finalize(self, records, options, ctx):
        return build.finalize_dependencies(records)
