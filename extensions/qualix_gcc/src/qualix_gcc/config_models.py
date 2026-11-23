"""Pydantic configuration models for the GCC extension (used by the GUI)."""

from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class GccParseConfig(BaseModel):
    model_config = ConfigDict(json_schema_extra={
        "title": "GCC diagnostics",
        "description": "Load GCC -fdiagnostics-format=json files as build diagnostics",
    })

    command: Optional[str] = Field(default=None, description="Build command run before parsing (optional)")
    working_directory: str = Field(
        default=".", description="Relative paths in the diagnostics resolve here"
    )
    output_directory: str = Field(description="Build directory containing the JSON files")
    report_pattern: str = Field(default="**/*.diag.json", description="Glob below output_directory")
    target_pattern: Optional[str] = Field(
        default=r"CMakeFiles/([^/]+)\.dir/",
        description="Regex on each file's path; group 1 is the build target (empty: none)",
    )
    path_map: Dict[str, str] = Field(
        default_factory=dict,
        description="{old_prefix: new_prefix} applied to source paths, e.g. a Yocto WORKDIR -> repo",
    )
    source_root: Optional[str] = Field(
        default=None, description="Stored file paths are relative to it (default: git work tree)"
    )
    exclude_rules: List[str] = Field(default_factory=list, description="Warning options to drop")
    tool_version: Optional[str] = Field(default=None, description="GCC version (not in its JSON)")
    timeout: int = Field(default=3600, ge=1, description="Command timeout in seconds")
    environment: Dict[str, str] = Field(default_factory=dict)
    append_report_file: Optional[str] = Field(default=None, description="Aggregated JSON report")
    report_store_url: Optional[str] = Field(default=None, description="Report database URL")
    raw_reports_directory: Optional[str] = Field(default=None, description="Raw report snapshots")


EXTENSION_METADATA = {
    "name": "gcc",
    "display_name": "GCC",
    "description": "GCC compiler diagnostics (shared report_build_diagnostics table)",
    "actions": {
        "parse": {
            "display_name": "Parse GCC diagnostics",
            "description": "Load -fdiagnostics-format=json files",
            "config_model": GccParseConfig,
        },
    },
}
