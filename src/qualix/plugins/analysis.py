"""Base classes for actions that load static-analysis and code-metrics reports.

Each analyzer extension (``qualix_cppcheck``, ``qualix_lizard``, a future ``qualix_clang``, ...)
subclasses ``FindingsParseAction`` or ``MetricsParseAction`` and implements only
``parse_report(path)`` for its own tool's format, returning records built with
``qualix.reports.analysis.make_*``. Locating report files, path normalization, rule exclusion,
fingerprints and thresholds are handled here, so every tool lands in the same tables with the same
semantics.

Common action configuration:

* ``command`` (optional)      - run by the runner before parsing (e.g. the analyzer itself).
* ``working_directory``       - where the command runs; relative paths in reports resolve here.
* ``output_directory``        - where reports are searched.
* ``report_pattern``          - glob below ``output_directory`` (``**`` allowed).
* ``source_root`` (optional)  - stored paths are relative to it (default: the git work tree).
* ``exclude_rules``           - findings only: rule ids to drop (e.g. tool-internal messages).
* ``thresholds``              - metrics only: ``{metric: max}``; functions above are flagged.
"""

import glob
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from qualix.plugins.base import Extension
from qualix.reports.analysis import (
    COMPLEXITY,
    STATIC_ANALYSIS,
    finalize_findings,
    finalize_metrics,
)


class AnalysisParseAction(Extension):
    """Finds report files and turns them into normalized records."""

    default_report_pattern = ""

    def validate_config(self) -> bool:
        return bool(self.config.get("output_directory"))

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        return {
            "status": "skipped",
            "message": f"{self.plugin_type} only parses reports",
            "timestamp": datetime.utcnow().isoformat(),
        }

    def parse_report(self, path: str) -> List[Dict[str, Any]]:
        """Records for one report file (see ``qualix.reports.analysis``)."""
        raise NotImplementedError

    def finalize(self, records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        raise NotImplementedError

    @property
    def base_directory(self) -> str:
        return str(self.config.get("working_directory") or ".")

    def report_files(self, output_dir: str) -> List[str]:
        directory = self.config.get("output_directory") or output_dir
        pattern = self.config.get("report_pattern") or self.default_report_pattern
        if not pattern:
            raise ValueError(f"{self.plugin_type}: report_pattern is required")
        files = sorted(glob.glob(str(Path(directory) / pattern), recursive=True))
        if not files:
            # A missing report must not look like a clean run: fail the action instead.
            raise FileNotFoundError(f"No report matching '{pattern}' in {directory}")
        return files

    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        records: List[Dict[str, Any]] = []
        for path in self.report_files(output_dir):
            records.extend(self.parse_report(path))
        return self.finalize(records)


class FindingsParseAction(AnalysisParseAction):
    """Static-analysis findings -> ``static_analysis`` report events."""

    report_type = STATIC_ANALYSIS

    def finalize(self, records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return finalize_findings(
            records,
            base_dir=self.base_directory,
            source_root=self.config.get("source_root"),
            exclude_rules=self.config.get("exclude_rules") or (),
        )


class MetricsParseAction(AnalysisParseAction):
    """Function/file metrics -> ``complexity`` report events."""

    report_type = COMPLEXITY

    def finalize(self, records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return finalize_metrics(
            records,
            base_dir=self.base_directory,
            source_root=self.config.get("source_root"),
            thresholds=self.config.get("thresholds"),
        )
