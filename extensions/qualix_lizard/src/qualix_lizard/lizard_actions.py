"""lizard complexity analysis as ``complexity`` events.

lizard runs in-process; its results are written to a JSON report (kept by the runner as the raw
report snapshot) and then converted to the shared ``qualix.reports.analysis`` records.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import Field

from qualix.api import Options, Parser
from qualix.plugins.analysis import MetricsParseAction
from qualix.reports.analysis import COMPLEXITY, finalize_metrics, make_code_metrics, make_run

DEFAULT_REPORT = "lizard-metrics.json"
REPORT_FORMAT = "qualix-lizard-report"
REPORT_FORMAT_VERSION = 1

_FILE_FIELDS = ("nloc", "token_count", "cyclomatic_complexity")
_FUNCTION_FIELDS = (
    "name", "long_name", "start_line", "end_line", "cyclomatic_complexity", "nloc", "token_count",
    "parameter_count",
)


def analyze(paths: List[str], exclude: List[str], languages: List[str]) -> Dict[str, Any]:
    """Run lizard and return the report document."""
    import lizard
    from lizard_ext import version

    files = []
    for info in lizard.analyze(paths, exclude_pattern=exclude, threads=1, lans=languages or None):
        files.append({
            "file": info.filename,
            "nloc": info.nloc,
            "token_count": info.token_count,
            "cyclomatic_complexity": info.CCN,
            "functions": [
                {
                    "name": function.name,
                    "long_name": function.long_name,
                    "start_line": function.start_line,
                    "end_line": function.end_line,
                    "cyclomatic_complexity": function.cyclomatic_complexity,
                    "nloc": function.nloc,
                    "token_count": function.token_count,
                    "parameter_count": function.parameter_count,
                    # Nesting depth needs lizard's nesting extension (it is 0 otherwise), so it
                    # is not reported rather than stored as a misleading 0.
                }
                for function in info.function_list
            ],
        })
    files.sort(key=lambda item: item["file"])
    return {
        "format": REPORT_FORMAT,
        "format_version": REPORT_FORMAT_VERSION,
        "tool": {"name": "lizard", "version": version},
        "files": files,
    }


def parse_lizard_report(path: str) -> List[Dict[str, Any]]:
    """Shared records (run, file and function metrics) from a lizard report written by
    ``LizardAnalyzeAction``."""
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read lizard report {path}: {exc}") from exc
    if not isinstance(document, dict) or document.get("format") != REPORT_FORMAT:
        raise ValueError(f"{path} is not a {REPORT_FORMAT} file")
    if document.get("format_version") != REPORT_FORMAT_VERSION:
        raise ValueError(f"Unsupported {REPORT_FORMAT} version in {path}")
    files = document.get("files") or []
    version = (document.get("tool") or {}).get("version")
    records = [make_run(COMPLEXITY, "lizard", version, path, files_analyzed=len(files))]
    for item in files:
        file = item.get("file")
        records.append(make_code_metrics(
            "lizard", "file", file, **{key: item.get(key) for key in _FILE_FIELDS}
        ))
        for function in item.get("functions") or []:
            records.append(make_code_metrics(
                "lizard", "function", file, **{key: function.get(key) for key in _FUNCTION_FIELDS}
            ))
    return records


class LizardAnalyzeAction(MetricsParseAction):
    """``lizard:analyze`` - measure cyclomatic complexity, NLOC, tokens and parameters.

    Config: ``paths`` (relative to ``working_directory``), ``exclude`` (fnmatch patterns on full
    paths, e.g. ``*/tests/*``), ``languages`` (lizard names, e.g. ``cpp``), ``thresholds``,
    ``report_name``. No ``command``: lizard runs inside Qualix.
    """

    execute_on_run = True

    @property
    def plugin_type(self) -> str:
        return "lizard:analyze"

    def validate_config(self) -> bool:
        paths = self.config.get("paths", ["."])
        return bool(self.config.get("output_directory")) and isinstance(paths, list) and bool(paths)

    def _report_path(self, output_dir: str) -> Path:
        directory = self.config.get("output_directory") or output_dir
        return Path(directory) / (self.config.get("report_name") or DEFAULT_REPORT)

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        try:
            import lizard  # noqa: F401
        except ImportError:
            return {"status": "error", "error": "lizard is not installed (pip install lizard)"}
        base = Path(working_dir)
        paths = [str(base / path) for path in self.config.get("paths", ["."])]
        missing = [path for path in paths if not Path(path).exists()]
        if missing:
            return {"status": "error", "error": f"Paths not found: {', '.join(missing)}"}
        document = analyze(
            paths, list(self.config.get("exclude") or []), list(self.config.get("languages") or [])
        )
        report = self._report_path(output_dir)
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(document, indent=1), encoding="utf-8")
        return {
            "status": "success",
            "report": str(report),
            "files": len(document["files"]),
            "timestamp": datetime.utcnow().isoformat(),
        }

    def report_files(self, output_dir: str) -> List[str]:
        path = self._report_path(output_dir)
        if not path.exists():
            raise FileNotFoundError(f"lizard report not found: {path}")
        return [str(path)]

    def parse_report(self, path: str) -> List[Dict[str, Any]]:
        return parse_lizard_report(path)


class LizardOptions(Options):
    thresholds: Dict[str, int] = Field(
        default_factory=lambda: {"cyclomatic_complexity": 15},
        description="Functions above any limit are flagged over_threshold "
                    "(cyclomatic_complexity, nloc, token_count, parameter_count)",
    )
    source_root: Optional[str] = Field(
        default=None, description="Stored paths are relative to it (default: the git work tree)"
    )


class LizardParser(Parser):
    """Reads the report written by ``python -m qualix_lizard``."""

    name = "lizard"
    report_type = COMPLEXITY
    description = "lizard metrics written by 'python -m qualix_lizard'"
    Options = LizardOptions
    default_files = [DEFAULT_REPORT]

    def parse(self, files, options: LizardOptions, ctx):
        records: List[Dict[str, Any]] = []
        for path in files:
            records.extend(parse_lizard_report(str(path)))
        return finalize_metrics(records, base_dir=str(ctx.cwd), source_root=options.source_root,
                                thresholds=options.thresholds)
