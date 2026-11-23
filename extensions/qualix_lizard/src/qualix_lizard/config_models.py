"""Pydantic configuration models for the lizard extension (used by the GUI)."""

from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class LizardAnalyzeConfig(BaseModel):
    model_config = ConfigDict(json_schema_extra={
        "title": "lizard",
        "description": "Measure cyclomatic complexity, NLOC and parameters with lizard",
    })

    working_directory: str = Field(default=".", description="Base for 'paths'")
    paths: List[str] = Field(default_factory=lambda: ["."], description="Sources to analyze")
    exclude: List[str] = Field(default_factory=list, description="fnmatch patterns, e.g. */tests/*")
    languages: List[str] = Field(default_factory=list, description="lizard languages, e.g. cpp")
    output_directory: str = Field(description="Where the lizard report is written")
    report_name: str = Field(default="lizard-metrics.json", description="Report file name")
    source_root: Optional[str] = Field(
        default=None, description="Stored file paths are relative to it (default: git work tree)"
    )
    thresholds: Dict[str, int] = Field(
        default_factory=lambda: {"cyclomatic_complexity": 15},
        description="Functions above any limit are flagged over_threshold "
                    "(cyclomatic_complexity, nloc, token_count, parameter_count)",
    )
    append_report_file: Optional[str] = Field(default=None, description="Aggregated JSON report")
    report_store_url: Optional[str] = Field(default=None, description="Report database URL")
    raw_reports_directory: Optional[str] = Field(default=None, description="Raw report snapshots")


EXTENSION_METADATA = {
    "name": "lizard",
    "display_name": "lizard",
    "description": "lizard complexity metrics (shared report_code_metrics table)",
    "actions": {
        "analyze": {
            "display_name": "Analyze complexity",
            "description": "Measure functions and files with lizard",
            "config_model": LizardAnalyzeConfig,
        },
    },
}
