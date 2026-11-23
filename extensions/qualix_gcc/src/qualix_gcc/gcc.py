"""GCC ``-fdiagnostics-format=json`` adapter (GCC 9+).

Each file holds the JSON array GCC writes for one compilation: diagnostics with ``kind``
(error, warning, note, fatal error, ...), ``message``, ``option`` (e.g. ``-Wunused-function``) and
``locations[].caret`` {file, line, column}. ``children`` are notes attached to their parent
diagnostic and are not stored separately.

The build target of each file is taken from its path with ``target_pattern`` (default: CMake's
``CMakeFiles/<target>.dir/`` layout).
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from qualix.plugins.build import BuildDiagnosticsParseAction
from qualix.reports.build import BUILD_DIAGNOSTICS, make_build_diagnostic, make_build_run

DEFAULT_REPORT_PATTERN = "**/*.diag.json"
DEFAULT_TARGET_PATTERN = r"CMakeFiles/([^/]+)\.dir/"


def build_target_of(path: str, target_pattern: Optional[str] = DEFAULT_TARGET_PATTERN) -> Optional[str]:
    if not target_pattern:
        return None
    match = re.search(target_pattern, Path(path).as_posix())
    return match.group(1) if match else None


def parse_gcc_json(
    path: str, target_pattern: Optional[str] = DEFAULT_TARGET_PATTERN, version: Optional[str] = None
) -> List[Dict[str, Any]]:
    try:
        content = Path(path).read_text(encoding="utf-8").strip()
        diagnostics = json.loads(content) if content else []
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read GCC diagnostics {path}: {exc}") from exc
    if not isinstance(diagnostics, list):
        raise ValueError(f"{path} is not a GCC -fdiagnostics-format=json array")

    target = build_target_of(path, target_pattern)
    records = [make_build_run(BUILD_DIAGNOSTICS, "gcc", version, path)]
    for diagnostic in diagnostics:
        if not isinstance(diagnostic, dict):
            raise ValueError(f"{path}: unexpected diagnostic entry {diagnostic!r}")
        caret = ((diagnostic.get("locations") or [{}])[0] or {}).get("caret") or {}
        records.append(make_build_diagnostic(
            tool="gcc",
            message=diagnostic.get("message") or "",
            tool_severity=diagnostic.get("kind"),
            rule_id=diagnostic.get("option"),
            file=caret.get("file"),
            line=caret.get("line"),
            column=caret.get("column"),
            build_target=target,
        ))
    return records


class GccParseAction(BuildDiagnosticsParseAction):
    """``gcc:parse`` - load GCC ``-fdiagnostics-format=json`` files (optionally running the
    build through ``command`` first) as ``build_diagnostics`` events."""

    default_report_pattern = DEFAULT_REPORT_PATTERN
    tool_name = "gcc"

    @property
    def plugin_type(self) -> str:
        return "gcc:parse"

    def parse_report(self, path: str) -> List[Dict[str, Any]]:
        pattern = self.config.get("target_pattern", DEFAULT_TARGET_PATTERN)
        return parse_gcc_json(path, pattern, self.config.get("tool_version"))
