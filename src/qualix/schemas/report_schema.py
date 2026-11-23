"""Pydantic container schemas for reports (test and coverage)."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from .common_schema import SourceType
from .coverage_report_schema import (
    CoverageReportFile,
    CoverageReportFunction,
    CoverageReportLine,
    CoverageReportRun,
)
from .test_report_schema import TestReportCase, TestReportRun, TestReportSuite


class ReportStatus(str, Enum):
    pending = "pending"
    in_progress = "in_progress"
    completed = "completed"
    failed = "failed"
    partial = "partial"


class Report(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique report identifier")
    build_id: uuid.UUID = Field(description="FK to build header")
    report_type: SourceType = Field(description="Type of report (test, gcov, junit, other)")
    report_schema_id: Optional[uuid.UUID] = Field(
        default=None, description="FK to stored report schema definition"
    )
    test_run_id: Optional[uuid.UUID] = Field(default=None, description="FK to test run if applicable")
    coverage_run_id: Optional[uuid.UUID] = Field(
        default=None, description="FK to coverage run if applicable"
    )
    status: ReportStatus = Field(default=ReportStatus.pending, description="Lifecycle status")
    started_at: Optional[datetime] = Field(default=None, description="Processing start time")
    finished_at: Optional[datetime] = Field(default=None, description="Processing end time")
    duration_sec: Optional[float] = Field(default=None, description="Processing duration seconds")
    summary_json: Optional[str] = Field(
        default=None,
        description="Optional summary blob (e.g., counts) for quick access without joins",
    )
    created_at: Optional[datetime] = Field(default=None, description="Record creation time")


class ReportPayload(BaseModel):
    """
    Full report payload suitable for JSON export/import.

    Contains the container report plus the associated test or coverage entities.
    Only the relevant sections need to be populated depending on report_type.
    """

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    report: Report

    # Test reporting data (populate when report_type is test/junit/etc.)
    test_run: Optional[TestReportRun] = None
    test_suites: List[TestReportSuite] = Field(default_factory=list)
    test_cases: List[TestReportCase] = Field(default_factory=list)

    # Coverage reporting data (populate when report_type is gcov/coverage)
    coverage_run: Optional[CoverageReportRun] = None
    coverage_files: List[CoverageReportFile] = Field(default_factory=list)
    coverage_functions: List[CoverageReportFunction] = Field(default_factory=list)
    coverage_lines: List[CoverageReportLine] = Field(default_factory=list)

