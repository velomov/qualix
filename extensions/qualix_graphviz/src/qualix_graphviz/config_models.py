"""Pydantic configuration models for the Graphviz extension (used by the GUI)."""

from typing import Dict, Optional

from pydantic import BaseModel, ConfigDict, Field


class GraphvizParseConfig(BaseModel):
    model_config = ConfigDict(json_schema_extra={
        "title": "Graphviz dependencies",
        "description": "Load a DOT dependency graph (e.g. cmake --graphviz) as module dependencies",
    })

    command: Optional[str] = Field(default=None, description="Command run before parsing (optional)")
    working_directory: str = Field(default=".", description="Where the command runs")
    output_directory: str = Field(description="Directory containing the DOT file")
    report_pattern: str = Field(default="*.dot", description="Glob below output_directory")
    tool: str = Field(default="cmake-graphviz", description="Producer name stored in the tables")
    node_kinds: Optional[Dict[str, str]] = Field(
        default=None,
        description="{shape: kind}; default: cmake --graphviz shapes (egg = executable, ...)",
    )
    edge_scopes: Optional[Dict[str, str]] = Field(
        default=None,
        description="{style: scope}; default: cmake --graphviz (dotted = private, dashed = interface)",
    )
    timeout: int = Field(default=3600, ge=1, description="Command timeout in seconds")
    environment: Dict[str, str] = Field(default_factory=dict)
    append_report_file: Optional[str] = Field(default=None, description="Aggregated JSON report")
    report_store_url: Optional[str] = Field(default=None, description="Report database URL")
    raw_reports_directory: Optional[str] = Field(default=None, description="Raw report snapshots")


EXTENSION_METADATA = {
    "name": "graphviz",
    "display_name": "Graphviz",
    "description": "Module dependencies from DOT graphs (shared report_dependency_* tables)",
    "actions": {
        "parse": {
            "display_name": "Parse DOT dependency graph",
            "description": "Load a DOT file such as the output of cmake --graphviz",
            "config_model": GraphvizParseConfig,
        },
    },
}
