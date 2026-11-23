"""Pydantic configuration models for gcov extension."""

from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class GcovParseConfig(BaseModel):
    """Configuration for gcov:parse action."""
    
    output_directory: str = Field(
        description="Directory containing gcov JSON coverage files"
    )
    report_pattern: str = Field(
        default="coverage.json",
        description="Glob pattern for coverage files (e.g., 'coverage.json', 'cov_*.json')"
    )
    coverage_root: Optional[str] = Field(
        default=None,
        description="Directory gcovr paths are relative to (its --root); default: working_directory"
    )
    source_root: Optional[str] = Field(
        default=None,
        description="Stored file paths are relative to it (default: git work tree)"
    )
    
    class Config:
        json_schema_extra = {
            "title": "Gcov Parse Configuration",
            "description": "Parse existing gcov/gcovr coverage reports"
        }


class GcovGenerateConfig(BaseModel):
    """Configuration for gcov:generate action."""
    
    command: str = Field(
        description="Command to generate coverage (e.g., 'gcovr -r . --json coverage.json')"
    )
    working_directory: str = Field(
        default=".",
        description="Working directory to execute command in"
    )
    output_directory: str = Field(
        description="Directory where coverage files will be written"
    )
    report_pattern: str = Field(
        default="coverage.json",
        description="Glob pattern for coverage files"
    )
    timeout: int = Field(
        default=3600,
        description="Command timeout in seconds",
        ge=1
    )
    
    class Config:
        json_schema_extra = {
            "title": "Gcov Generate Configuration",
            "description": "Generate coverage reports from .gcda/.gcno files"
        }


class GcovReportConfig(BaseModel):
    """Configuration for gcov:report action."""
    
    command: str = Field(
        description="Command to generate HTML/XML reports (e.g., 'gcovr -r . --html coverage.html')"
    )
    working_directory: str = Field(
        default=".",
        description="Working directory to execute command in"
    )
    output_directory: str = Field(
        description="Directory where report files will be written"
    )
    report_format: str = Field(
        default="html",
        description="Report format (html, xml, cobertura, sonarqube)"
    )
    timeout: int = Field(
        default=3600,
        description="Command timeout in seconds",
        ge=1
    )
    
    class Config:
        json_schema_extra = {
            "title": "Gcov Report Configuration",
            "description": "Generate coverage reports in various formats"
        }


# Extension metadata for GUI
EXTENSION_METADATA = {
    "name": "gcov",
    "display_name": "Code Coverage (gcov/gcovr)",
    "description": "Process and analyze code coverage data from gcov/gcovr",
    "actions": {
        "parse": {
            "display_name": "Parse Coverage",
            "description": "Parse existing coverage JSON files",
            "config_model": GcovParseConfig
        },
        "generate": {
            "display_name": "Generate Coverage",
            "description": "Generate coverage reports from gcda/gcno files",
            "config_model": GcovGenerateConfig
        },
        "report": {
            "display_name": "Coverage Report",
            "description": "Generate coverage reports in various formats",
            "config_model": GcovReportConfig
        }
    }
}
