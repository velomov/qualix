"""Pydantic schemas for test/xUnit-style reports (JUnit-compatible, generic)."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from .common_schema import SourceType


class TestType(str, Enum):
    unit = "unit-test"
    integration = "integration-test"
    component = "component-test"
    contract = "contract-test"
    e2e = "e2e-test"
    ui = "ui-test"
    performance = "performance-test"
    load = "load-test"
    soak = "soak-test"
    security = "security-test"
    acceptance = "acceptance-test"
    regression = "regression-test"
    smoke = "smoke-test"
    sanity = "sanity-test"
    platform = "platform-test"


# Useful for UI pickers; users may still supply a custom string in test_type.
PREDEFINED_TEST_TYPES: List[str] = [t.value for t in TestType]


class TestStatus(str, Enum):
    passed = "passed"
    failed = "failed"
    skipped = "skipped"
    error = "error"
    xfailed = "xfailed"
    xpassed = "xpassed"
    flaky = "flaky"


class RunStatus(str, Enum):
    completed = "completed"  # tests executed to completion
    canceled = "canceled"  # intentionally stopped
    infra_error = "infra_error"  # blocked by infra/build/runtime issues
    collection_failed = "collection_failed"  # tests could not be discovered/collected
    timeout = "timeout"  # run exceeded allotted time
    unknown = "unknown"


class TestReportRun(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique run identifier")
    build_id: uuid.UUID = Field(description="FK to common build header")
    report_id: Optional[uuid.UUID] = Field(default=None, description="FK to container report")
    report_schema_id: Optional[uuid.UUID] = Field(
        default=None, description="Optional FK to registered report schema"
    )
    tool: str = Field(default="junit", description="Producer of the report (junit, pytest, mocha)")
    tool_version: Optional[str] = Field(default=None, description="Version of the test tool")
    source_type: SourceType = Field(default=SourceType.junit, description="Normalized source type")
    source_uri: Optional[str] = Field(default=None, description="Where the raw report was fetched from")
    schema_version: Optional[str] = Field(default=None, description="Version of the ingested schema")
    test_type: Optional[str] = Field(
        default=None,
        description="Kind of test (use TestType values when possible; free-form allowed)",
    )
    run_status: RunStatus = Field(
        default=RunStatus.completed, description="Execution outcome of the test run"
    )
    infra_failure_reason: Optional[str] = Field(
        default=None, description="Short reason when run_status indicates infra/collection issues"
    )
    infra_failure_detail: Optional[str] = Field(
        default=None, description="Extended detail/log snippet for infra/collection failure"
    )
    total: int = Field(description="Total test cases reported")
    passed: int = Field(description="Number of passed tests")
    failed: int = Field(description="Number of failed tests")
    skipped: int = Field(description="Number of skipped tests")
    errored: int = Field(description="Number of errored tests")
    xfailed: int = Field(default=0, description="Expected failures")
    xpassed: int = Field(default=0, description="Unexpected passes of expected-fail tests")
    flaky: int = Field(default=0, description="Count of flaky detections (if provided)")
    duration_sec: Optional[float] = Field(default=None, description="Wall-clock duration in seconds")
    started_at: Optional[datetime] = Field(default=None, description="Run start timestamp")
    finished_at: Optional[datetime] = Field(default=None, description="Run end timestamp")
    properties: Dict[str, str] = Field(default_factory=dict, description="Runner-provided metadata")
    created_at: Optional[datetime] = Field(default=None, description="Record creation time")


class TestReportSuite(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique suite identifier")
    test_run_id: uuid.UUID = Field(description="FK to parent test run")
    name: str = Field(description="Suite name")
    package: Optional[str] = Field(default=None, description="Language/package namespace")
    file_path: Optional[str] = Field(default=None, description="Path to suite file if known")
    tests: int = Field(description="Total test cases in suite")
    failures: int = Field(description="Failed cases in suite")
    errors: int = Field(description="Errored cases in suite")
    skipped: int = Field(description="Skipped cases in suite")
    xfailed: int = Field(default=0, description="Expected failures in suite")
    xpassed: int = Field(default=0, description="Unexpected passes in suite")
    flaky: int = Field(default=0, description="Flaky detections in suite")
    duration_sec: Optional[float] = Field(default=None, description="Suite duration in seconds")
    properties: Dict[str, str] = Field(default_factory=dict, description="Suite-level metadata")
    system_out: Optional[str] = Field(default=None, description="Suite stdout")
    system_err: Optional[str] = Field(default=None, description="Suite stderr")


class FailureDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    type: Optional[str] = Field(default=None, description="Failure/exception type")
    message: Optional[str] = Field(default=None, description="Short failure message")
    detail: Optional[str] = Field(default=None, description="Full failure detail/stack trace")


class TestReportCase(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique test case identifier")
    test_suite_id: uuid.UUID = Field(description="FK to parent test suite")
    test_run_id: uuid.UUID = Field(description="FK to parent test run")
    name: str = Field(description="Test case name")
    class_name: Optional[str] = Field(default=None, description="Class/fixture name if applicable")
    file_path: Optional[str] = Field(default=None, description="Source file path of the test")
    line: Optional[int] = Field(default=None, description="Line number in source file")
    status: TestStatus = Field(description="Outcome of the test case")
    duration_sec: Optional[float] = Field(default=None, description="Duration in seconds")
    failure: Optional[FailureDetail] = Field(default=None, description="Failure details if not passed")
    stdout: Optional[str] = Field(default=None, description="Captured stdout")
    stderr: Optional[str] = Field(default=None, description="Captured stderr")
    retries: int = Field(default=0, description="Number of retries attempted")
    tags: List[str] = Field(default_factory=list, description="Free-form labels for the case")
    properties: Dict[str, str] = Field(default_factory=dict, description="Case-level metadata")
