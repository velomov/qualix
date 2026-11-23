"""Pydantic schemas for code coverage reports (gcov-compatible, generic)."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from .common_schema import SourceType


class CoverageRunStatus(str, Enum):
    completed = "completed"  # coverage produced successfully
    partial = "partial"  # coverage incomplete (e.g., missing files/modules)
    failed = "failed"  # tool failed to produce coverage
    infra_error = "infra_error"  # blocked by infra/build/runtime issues
    timeout = "timeout"
    unknown = "unknown"


class CoverageReportRun(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique coverage run identifier")
    build_id: uuid.UUID = Field(description="FK to build header")
    report_id: Optional[uuid.UUID] = Field(default=None, description="FK to container report")
    report_schema_id: Optional[uuid.UUID] = Field(
        default=None, description="Optional FK to registered report schema"
    )
    tool: str = Field(default="gcov", description="Coverage tool name (gcov, lcov, etc.)")
    tool_version: Optional[str] = Field(default=None, description="Coverage tool version")
    source_type: SourceType = Field(default=SourceType.gcov, description="Normalized source type")
    source_uri: Optional[str] = Field(default=None, description="Where the raw coverage report came from")
    schema_version: Optional[str] = Field(default=None, description="Version of the ingested schema")
    run_status: CoverageRunStatus = Field(
        default=CoverageRunStatus.completed, description="Execution outcome of the coverage run"
    )
    line_percent: Optional[float] = Field(default=None, description="Overall line coverage percent (0-100)")
    branch_percent: Optional[float] = Field(default=None, description="Overall branch coverage percent (0-100)")
    function_percent: Optional[float] = Field(
        default=None, description="Overall function coverage percent (0-100)"
    )
    lines_total: Optional[int] = Field(default=None, description="Total executable lines")
    lines_covered: Optional[int] = Field(default=None, description="Covered executable lines")
    branches_total: Optional[int] = Field(default=None, description="Total branches")
    branches_covered: Optional[int] = Field(default=None, description="Covered branches")
    functions_total: Optional[int] = Field(default=None, description="Total functions")
    functions_covered: Optional[int] = Field(default=None, description="Covered functions")
    started_at: Optional[datetime] = Field(default=None, description="Coverage collection start")
    finished_at: Optional[datetime] = Field(default=None, description="Coverage collection end")
    duration_sec: Optional[float] = Field(default=None, description="Duration in seconds")
    created_at: Optional[datetime] = Field(default=None, description="Record creation time")


class CoverageReportFile(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique file coverage identifier")
    coverage_run_id: uuid.UUID = Field(description="FK to coverage run")
    file_path: str = Field(description="Repo-relative file path")
    line_percent: Optional[float] = Field(default=None, description="Line coverage percent (0-100)")
    branch_percent: Optional[float] = Field(default=None, description="Branch coverage percent (0-100)")
    function_percent: Optional[float] = Field(default=None, description="Function coverage percent (0-100)")
    lines_total: Optional[int] = Field(default=None, description="Executable lines in file")
    lines_covered: Optional[int] = Field(default=None, description="Covered lines in file")
    branches_total: Optional[int] = Field(default=None, description="Branches in file")
    branches_covered: Optional[int] = Field(default=None, description="Covered branches in file")
    functions_total: Optional[int] = Field(default=None, description="Functions in file")
    functions_covered: Optional[int] = Field(default=None, description="Covered functions in file")
    language: Optional[str] = Field(default=None, description="Optional language hint")


class CoverageReportFunction(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique function coverage identifier")
    coverage_file_id: uuid.UUID = Field(description="FK to coverage file")
    name: str = Field(description="Function name")
    line_start: Optional[int] = Field(default=None, description="Start line of function")
    line_end: Optional[int] = Field(default=None, description="End line of function")
    exec_count: Optional[int] = Field(default=None, description="Execution count")
    is_inlined: Optional[bool] = Field(default=None, description="Function is inlined")


class CoverageReportLine(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique line coverage identifier")
    coverage_file_id: uuid.UUID = Field(description="FK to coverage file")
    line_number: int = Field(description="Line number in file")
    exec_count: Optional[int] = Field(default=None, description="Execution count for this line")
    is_branch: Optional[bool] = Field(default=None, description="Line contains a branch")
    branches_total: Optional[int] = Field(default=None, description="Number of branches on line")
    branches_covered: Optional[int] = Field(default=None, description="Covered branches on line")
