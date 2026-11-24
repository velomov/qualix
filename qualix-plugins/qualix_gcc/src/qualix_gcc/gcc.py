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

from pydantic import Field

from qualix.api import BuildDiagnosticsParser, BuildOptions, ui
from qualix.api.records import BUILD_DIAGNOSTICS, make_build_diagnostic, make_build_run

DEFAULT_REPORT_PATTERN = "**/*.diag.json"
DEFAULT_TARGET_PATTERN = r"CMakeFiles/([^/]+)\.dir/"


def build_target_of(
    path: str, target_pattern: Optional[str] = DEFAULT_TARGET_PATTERN
) -> Optional[str]:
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
        records.append(
            make_build_diagnostic(
                tool="gcc",
                message=diagnostic.get("message") or "",
                tool_severity=diagnostic.get("kind"),
                rule_id=diagnostic.get("option"),
                file=caret.get("file"),
                line=caret.get("line"),
                column=caret.get("column"),
                build_target=target,
            )
        )
    return records


class GccOptions(BuildOptions):
    target_pattern: Optional[str] = Field(
        default=DEFAULT_TARGET_PATTERN,
        description="Regex on each file's path; group 1 is the build target (empty: none)",
        json_schema_extra=ui(format="regex", advanced=True),
    )
    tool_version: Optional[str] = Field(
        default=None,
        description="GCC version (not in its JSON)",
        json_schema_extra=ui(advanced=True),
    )


class GccParser(BuildDiagnosticsParser):
    """GCC ``-fdiagnostics-format=json`` files (one per compilation)."""

    name = "gcc"
    description = "GCC -fdiagnostics-format=json diagnostics"
    title = "GCC diagnostics"
    category = "build"
    icon = "hammer"
    examples = [{"with": "gcc", "files": "build/**/*.diag.json"}]
    tool_name = "gcc"
    Options = GccOptions
    default_files = [DEFAULT_REPORT_PATTERN]

    def parse_report(self, path: str, options: GccOptions) -> List[Dict[str, Any]]:
        return parse_gcc_json(path, options.target_pattern, options.tool_version)
