"""SQLAlchemy container model for reports (links test and coverage runs)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .common_model import Base, Build
from .coverage_report_model import CoverageReportRun
from .test_report_model import TestReportRun


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        Index("ix_report_build", "build_id"),
        Index("ix_report_type", "report_type"),
        CheckConstraint("duration_sec IS NULL OR duration_sec >= 0", name="ck_report_duration_nonnegative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    build_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("builds.id", ondelete="CASCADE"))
    report_type: Mapped[str] = mapped_column(String(32), nullable=False)
    report_schema_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    test_run_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("test_runs.id", ondelete="CASCADE"), nullable=True
    )
    coverage_run_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("coverage_runs.id", ondelete="CASCADE"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    duration_sec: Mapped[Optional[float]] = mapped_column(Float)
    summary_json: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    build: Mapped[Build] = relationship()
    test_run: Mapped[Optional[TestReportRun]] = relationship(back_populates="report")
    coverage_run: Mapped[Optional[CoverageReportRun]] = relationship(back_populates="report")
