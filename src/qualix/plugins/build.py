"""Base classes for actions that load build results (compiler diagnostics, module dependencies).

Each tool extension (``qualix_gcc``, ``qualix_graphviz``, a future ``qualix_clang``,
``qualix_rustc``, ...) subclasses one of these and implements only ``parse_report(path)`` for its
own format, returning records built with ``qualix.reports.build.make_*``. Report lookup, path
mapping and normalization, deduplication and fingerprints are shared, so every tool lands in the
same tables with the same semantics.

Common action configuration (see ``qualix.plugins.analysis``): ``command``, ``working_directory``,
``output_directory``, ``report_pattern``, ``source_root``. Build diagnostics also take
``path_map`` ({old_prefix: new_prefix}, e.g. a Yocto WORKDIR -> the repository) and
``exclude_rules``.
"""

import glob
from pathlib import Path
from typing import Any, Dict, List

from qualix.plugins.analysis import AnalysisParseAction
from qualix.reports.build import (
    BUILD_DIAGNOSTICS,
    DEPENDENCIES,
    finalize_build_diagnostics,
    finalize_dependencies,
    make_build_run,
)


class BuildDiagnosticsParseAction(AnalysisParseAction):
    """Compiler diagnostics -> ``build_diagnostics`` report events.

    Compilers usually only write a diagnostics file for translation units that produced
    diagnostics, so no matching file means a clean build (recorded with zero diagnostics). A
    missing ``output_directory`` is an error: the build did not run or the path is wrong.
    """

    report_type = BUILD_DIAGNOSTICS
    tool_name = ""

    def report_files(self, output_dir: str) -> List[str]:
        directory = Path(self.config.get("output_directory") or output_dir)
        if not directory.is_dir():
            raise FileNotFoundError(f"Build directory not found: {directory}")
        pattern = self.config.get("report_pattern") or self.default_report_pattern
        if not pattern:
            raise ValueError(f"{self.plugin_type}: report_pattern is required")
        return sorted(glob.glob(str(directory / pattern), recursive=True))

    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        files = self.report_files(output_dir)
        records: List[Dict[str, Any]] = []
        for path in files:
            records.extend(self.parse_report(path))
        if not files:
            records.append(make_build_run(
                BUILD_DIAGNOSTICS, self.tool_name or self.plugin_type.split(":")[0], None, None,
                files_parsed=0,
            ))
        return self.finalize(records)

    def finalize(self, records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return finalize_build_diagnostics(
            records,
            base_dir=self.base_directory,
            source_root=self.config.get("source_root"),
            path_map=self.config.get("path_map"),
            exclude_rules=self.config.get("exclude_rules") or (),
        )


class DependencyGraphParseAction(AnalysisParseAction):
    """Module dependency graph -> ``dependencies`` report events."""

    report_type = DEPENDENCIES

    def finalize(self, records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return finalize_dependencies(records)
