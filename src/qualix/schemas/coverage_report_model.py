"""SQLAlchemy models for coverage reports (gcov-compatible, generic)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .common_model import Base, Build


class CoverageReportRun(Base):
    __tablename__ = "coverage_runs"
    __table_args__ = (
        CheckConstraint(
            "line_percent IS NULL OR (line_percent >= 0 AND line_percent <= 100)",
            name="ck_cov_run_line_percent",
        ),
        CheckConstraint(
            "branch_percent IS NULL OR (branch_percent >= 0 AND branch_percent <= 100)",
            name="ck_cov_run_branch_percent",
        ),
        CheckConstraint(
            "function_percent IS NULL OR (function_percent >= 0 AND function_percent <= 100)",
            name="ck_cov_run_function_percent",
        ),
        CheckConstraint(
            "duration_sec IS NULL OR duration_sec >= 0", name="ck_cov_run_duration_nonnegative"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    build_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("builds.id", ondelete="CASCADE"))
    report_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("reports.id", ondelete="SET NULL"), nullable=True
    )
    report_schema_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    tool: Mapped[str] = mapped_column(String(64), default="gcov")
    tool_version: Mapped[Optional[str]] = mapped_column(String(64))
    source_type: Mapped[str] = mapped_column(String(32), default="gcov")
    source_uri: Mapped[Optional[str]] = mapped_column(String(1024))
    schema_version: Mapped[Optional[str]] = mapped_column(String(64))
    run_status: Mapped[str] = mapped_column(String(32), default="completed")
    line_percent: Mapped[Optional[float]] = mapped_column(Float)
    branch_percent: Mapped[Optional[float]] = mapped_column(Float)
    function_percent: Mapped[Optional[float]] = mapped_column(Float)
    lines_total: Mapped[Optional[int]] = mapped_column(Integer)
    lines_covered: Mapped[Optional[int]] = mapped_column(Integer)
    branches_total: Mapped[Optional[int]] = mapped_column(Integer)
    branches_covered: Mapped[Optional[int]] = mapped_column(Integer)
    functions_total: Mapped[Optional[int]] = mapped_column(Integer)
    functions_covered: Mapped[Optional[int]] = mapped_column(Integer)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    duration_sec: Mapped[Optional[float]] = mapped_column(Float)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    build: Mapped[Build] = relationship()
    report: Mapped[Optional["Report"]] = relationship(back_populates="coverage_run")
    files: Mapped[List["CoverageReportFile"]] = relationship(
        back_populates="coverage_run", cascade="all, delete-orphan"
    )


class CoverageReportFile(Base):
    __tablename__ = "coverage_files"
    __table_args__ = (
        CheckConstraint(
            "line_percent IS NULL OR (line_percent >= 0 AND line_percent <= 100)",
            name="ck_cov_file_line_percent",
        ),
        CheckConstraint(
            "branch_percent IS NULL OR (branch_percent >= 0 AND branch_percent <= 100)",
            name="ck_cov_file_branch_percent",
        ),
        CheckConstraint(
            "function_percent IS NULL OR (function_percent >= 0 AND function_percent <= 100)",
            name="ck_cov_file_function_percent",
        ),
        CheckConstraint("lines_total IS NULL OR lines_total >= 0", name="ck_cov_file_lines_total"),
        CheckConstraint(
            "lines_covered IS NULL OR lines_covered >= 0", name="ck_cov_file_lines_covered"
        ),
        CheckConstraint(
            "branches_total IS NULL OR branches_total >= 0", name="ck_cov_file_branches_total"
        ),
        CheckConstraint(
            "branches_covered IS NULL OR branches_covered >= 0",
            name="ck_cov_file_branches_covered",
        ),
        CheckConstraint(
            "functions_total IS NULL OR functions_total >= 0", name="ck_cov_file_functions_total"
        ),
        CheckConstraint(
            "functions_covered IS NULL OR functions_covered >= 0", name="ck_cov_file_functions_covered"
        ),
        Index("ux_cov_file_run_path", "coverage_run_id", "file_path", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    coverage_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("coverage_runs.id", ondelete="CASCADE"), nullable=False
    )
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    line_percent: Mapped[Optional[float]] = mapped_column(Float)
    branch_percent: Mapped[Optional[float]] = mapped_column(Float)
    function_percent: Mapped[Optional[float]] = mapped_column(Float)
    lines_total: Mapped[Optional[int]] = mapped_column(Integer)
    lines_covered: Mapped[Optional[int]] = mapped_column(Integer)
    branches_total: Mapped[Optional[int]] = mapped_column(Integer)
    branches_covered: Mapped[Optional[int]] = mapped_column(Integer)
    functions_total: Mapped[Optional[int]] = mapped_column(Integer)
    functions_covered: Mapped[Optional[int]] = mapped_column(Integer)
    language: Mapped[Optional[str]] = mapped_column(String(64))

    coverage_run: Mapped[CoverageReportRun] = relationship(back_populates="files")
    functions: Mapped[List["CoverageReportFunction"]] = relationship(
        back_populates="coverage_file", cascade="all, delete-orphan"
    )
    lines: Mapped[List["CoverageReportLine"]] = relationship(
        back_populates="coverage_file", cascade="all, delete-orphan"
    )


class CoverageReportFunction(Base):
    __tablename__ = "coverage_functions"
    __table_args__ = (
        CheckConstraint("line_start IS NULL OR line_start >= 0", name="ck_cov_func_line_start"),
        CheckConstraint("line_end IS NULL OR line_end >= 0", name="ck_cov_func_line_end"),
        CheckConstraint("exec_count IS NULL OR exec_count >= 0", name="ck_cov_func_exec_count"),
        Index("ix_cov_func_file", "coverage_file_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    coverage_file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("coverage_files.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    line_start: Mapped[Optional[int]] = mapped_column(Integer)
    line_end: Mapped[Optional[int]] = mapped_column(Integer)
    exec_count: Mapped[Optional[int]] = mapped_column(Integer)
    is_inlined: Mapped[Optional[bool]] = mapped_column()

    coverage_file: Mapped[CoverageReportFile] = relationship(back_populates="functions")


class CoverageReportLine(Base):
    __tablename__ = "coverage_lines"
    __table_args__ = (
        CheckConstraint("line_number >= 0", name="ck_cov_line_number_nonnegative"),
        CheckConstraint("exec_count IS NULL OR exec_count >= 0", name="ck_cov_line_exec_nonnegative"),
        CheckConstraint(
            "branches_total IS NULL OR branches_total >= 0", name="ck_cov_line_branches_total"
        ),
        CheckConstraint(
            "branches_covered IS NULL OR branches_covered >= 0", name="ck_cov_line_branches_covered"
        ),
        Index("ix_cov_line_file", "coverage_file_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    coverage_file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("coverage_files.id", ondelete="CASCADE"), nullable=False
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    exec_count: Mapped[Optional[int]] = mapped_column(Integer)
    is_branch: Mapped[Optional[bool]] = mapped_column()
    branches_total: Mapped[Optional[int]] = mapped_column(Integer)
    branches_covered: Mapped[Optional[int]] = mapped_column(Integer)

    coverage_file: Mapped[CoverageReportFile] = relationship(back_populates="lines")
