"""Pydantic configuration models for the cppcheck extension (used by the GUI)."""

from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class CppcheckParseConfig(BaseModel):
    model_config = ConfigDict(json_schema_extra={
        "title": "cppcheck",
        "description": "Run cppcheck (optional) and load its --xml --xml-version=2 report",
    })

    command: Optional[str] = Field(
        default=None, description="cppcheck command run before parsing (optional)"
    )
    working_directory: str = Field(
        default=".", description="Where cppcheck runs; relative paths in the report resolve here"
    )
    output_directory: str = Field(description="Directory containing the XML report(s)")
    report_pattern: str = Field(default="cppcheck.xml", description="Glob for cppcheck XML reports")
    source_root: Optional[str] = Field(
        default=None, description="Stored file paths are relative to it (default: git work tree)"
    )
    exclude_rules: List[str] = Field(
        default_factory=list,
        description="cppcheck ids to drop, e.g. normalCheckLevelMaxBranches, checkersReport",
    )
    timeout: int = Field(default=3600, ge=1, description="Command timeout in seconds")
    environment: Dict[str, str] = Field(default_factory=dict)
    append_report_file: Optional[str] = Field(default=None, description="Aggregated JSON report")
    report_store_url: Optional[str] = Field(default=None, description="Report database URL")
    raw_reports_directory: Optional[str] = Field(default=None, description="Raw report snapshots")


EXTENSION_METADATA = {
    "name": "cppcheck",
    "display_name": "cppcheck",
    "description": "cppcheck static analysis findings (shared report_findings table)",
    "actions": {
        "parse": {
            "display_name": "Run/parse cppcheck",
            "description": "Run cppcheck (optional) and load its XML v2 report",
            "config_model": CppcheckParseConfig,
        },
    },
}
