"""SQLAlchemy models for test/xUnit-style reports (JUnit-compatible, generic)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .common_model import Base, Build


class TestReportRun(Base):
    __tablename__ = "test_runs"
    __table_args__ = (
        CheckConstraint("total >= 0", name="ck_test_run_total_nonnegative"),
        CheckConstraint("passed >= 0", name="ck_test_run_passed_nonnegative"),
        CheckConstraint("failed >= 0", name="ck_test_run_failed_nonnegative"),
        CheckConstraint("skipped >= 0", name="ck_test_run_skipped_nonnegative"),
        CheckConstraint("errored >= 0", name="ck_test_run_errored_nonnegative"),
        CheckConstraint("xfailed >= 0", name="ck_test_run_xfailed_nonnegative"),
        CheckConstraint("xpassed >= 0", name="ck_test_run_xpassed_nonnegative"),
        CheckConstraint("flaky >= 0", name="ck_test_run_flaky_nonnegative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    build_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("builds.id", ondelete="CASCADE"))
    report_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("reports.id", ondelete="SET NULL"), nullable=True
    )
    report_schema_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    tool: Mapped[str] = mapped_column(String(64), default="junit")
    tool_version: Mapped[Optional[str]] = mapped_column(String(64))
    source_type: Mapped[str] = mapped_column(String(32), default="junit")
    source_uri: Mapped[Optional[str]] = mapped_column(String(1024))
    schema_version: Mapped[Optional[str]] = mapped_column(String(64))
    test_type: Mapped[Optional[str]] = mapped_column(String(64))
    run_status: Mapped[str] = mapped_column(String(32), default="completed")
    infra_failure_reason: Mapped[Optional[str]] = mapped_column(String(255))
    infra_failure_detail: Mapped[Optional[str]] = mapped_column(Text)
    total: Mapped[int] = mapped_column(Integer, nullable=False)
    passed: Mapped[int] = mapped_column(Integer, nullable=False)
    failed: Mapped[int] = mapped_column(Integer, nullable=False)
    skipped: Mapped[int] = mapped_column(Integer, nullable=False)
    errored: Mapped[int] = mapped_column(Integer, nullable=False)
    xfailed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    xpassed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    flaky: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_sec: Mapped[Optional[float]] = mapped_column(Float)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    properties: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    build: Mapped[Build] = relationship()
    report: Mapped[Optional["Report"]] = relationship(back_populates="test_run")
    suites: Mapped[List["TestReportSuite"]] = relationship(
        back_populates="test_run", cascade="all, delete-orphan"
    )


class TestReportSuite(Base):
    __tablename__ = "test_suites"
    __table_args__ = (
        CheckConstraint("tests >= 0", name="ck_test_suite_tests_nonnegative"),
        CheckConstraint("failures >= 0", name="ck_test_suite_failures_nonnegative"),
        CheckConstraint("errors >= 0", name="ck_test_suite_errors_nonnegative"),
        CheckConstraint("skipped >= 0", name="ck_test_suite_skipped_nonnegative"),
        CheckConstraint("xfailed >= 0", name="ck_test_suite_xfailed_nonnegative"),
        CheckConstraint("xpassed >= 0", name="ck_test_suite_xpassed_nonnegative"),
        CheckConstraint("flaky >= 0", name="ck_test_suite_flaky_nonnegative"),
        Index("ix_test_suite_run", "test_run_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    test_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("test_runs.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    package: Mapped[Optional[str]] = mapped_column(String(255))
    file_path: Mapped[Optional[str]] = mapped_column(String(512))
    tests: Mapped[int] = mapped_column(Integer, nullable=False)
    failures: Mapped[int] = mapped_column(Integer, nullable=False)
    errors: Mapped[int] = mapped_column(Integer, nullable=False)
    skipped: Mapped[int] = mapped_column(Integer, nullable=False)
    xfailed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    xpassed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    flaky: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_sec: Mapped[Optional[float]] = mapped_column(Float)
    properties: Mapped[dict] = mapped_column(JSONB, default=dict)
    system_out: Mapped[Optional[str]] = mapped_column(Text)
    system_err: Mapped[Optional[str]] = mapped_column(Text)

    test_run: Mapped[TestReportRun] = relationship(back_populates="suites")
    cases: Mapped[List["TestReportCase"]] = relationship(
        back_populates="test_suite", cascade="all, delete-orphan"
    )


class TestReportCase(Base):
    __tablename__ = "test_cases"
    __table_args__ = (
        CheckConstraint(
            "duration_sec IS NULL OR duration_sec >= 0", name="ck_test_case_duration_nonnegative"
        ),
        Index("ix_test_case_run", "test_run_id"),
        Index("ix_test_case_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    test_suite_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("test_suites.id", ondelete="CASCADE"), nullable=False
    )
    test_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("test_runs.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    class_name: Mapped[Optional[str]] = mapped_column(String(255))
    file_path: Mapped[Optional[str]] = mapped_column(String(512))
    line: Mapped[Optional[int]] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    duration_sec: Mapped[Optional[float]] = mapped_column(Float)
    failure_type: Mapped[Optional[str]] = mapped_column(String(255))
    failure_message: Mapped[Optional[str]] = mapped_column(Text)
    failure_detail: Mapped[Optional[str]] = mapped_column(Text)
    stdout: Mapped[Optional[str]] = mapped_column(Text)
    stderr: Mapped[Optional[str]] = mapped_column(Text)
    retries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tags: Mapped[Optional[list]] = mapped_column(JSONB, default=list)
    properties: Mapped[dict] = mapped_column(JSONB, default=dict)

    test_suite: Mapped[TestReportSuite] = relationship(back_populates="cases")
    test_run: Mapped[TestReportRun] = relationship()
