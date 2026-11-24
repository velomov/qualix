"""lizard complexity metrics as ``complexity`` events.

``python -m qualix_lizard`` runs lizard (as a task command) and writes a JSON report; the
``lizard`` parser converts it to the shared complexity records.
"""

import json
from pathlib import Path
from typing import Any, Dict, List

from qualix.api import MetricsParser
from qualix.api.records import COMPLEXITY, make_code_metrics, make_run

DEFAULT_REPORT = "lizard-metrics.json"
REPORT_FORMAT = "qualix-lizard-report"
REPORT_FORMAT_VERSION = 1

_FILE_FIELDS = ("nloc", "token_count", "cyclomatic_complexity")
_FUNCTION_FIELDS = (
    "name",
    "long_name",
    "start_line",
    "end_line",
    "cyclomatic_complexity",
    "nloc",
    "token_count",
    "parameter_count",
)


def analyze(paths: List[str], exclude: List[str], languages: List[str]) -> Dict[str, Any]:
    """Run lizard and return the report document."""
    import lizard
    from lizard_ext import version

    files = []
    for info in lizard.analyze(paths, exclude_pattern=exclude, threads=1, lans=languages or None):
        files.append(
            {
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
            }
        )
    files.sort(key=lambda item: item["file"])
    return {
        "format": REPORT_FORMAT,
        "format_version": REPORT_FORMAT_VERSION,
        "tool": {"name": "lizard", "version": version},
        "files": files,
    }


def parse_lizard_report(path: str) -> List[Dict[str, Any]]:
    """Shared records (run, file and function metrics) from a lizard report written by
    ``python -m qualix_lizard``."""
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
        records.append(
            make_code_metrics(
                "lizard", "file", file, **{key: item.get(key) for key in _FILE_FIELDS}
            )
        )
        for function in item.get("functions") or []:
            records.append(
                make_code_metrics(
                    "lizard",
                    "function",
                    file,
                    **{key: function.get(key) for key in _FUNCTION_FIELDS},
                )
            )
    return records


class LizardParser(MetricsParser):
    """Reads the report written by ``python -m qualix_lizard`` (lizard runs as a command)."""

    name = "lizard"
    description = "lizard metrics written by 'python -m qualix_lizard'"
    title = "lizard complexity"
    category = "analysis"
    icon = "chart-dots"
    docs_url = "https://github.com/terryyin/lizard"
    examples = [
        {
            "with": "lizard",
            "files": "${out}/lizard.json",
            "thresholds": {"cyclomatic_complexity": 15},
        }
    ]
    default_files = [DEFAULT_REPORT]

    def parse_report(self, path: str, options) -> List[Dict[str, Any]]:
        return parse_lizard_report(path)
