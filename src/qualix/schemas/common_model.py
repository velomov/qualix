"""SQLAlchemy models for common quality-reporting entities."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Team(Base):
    __tablename__ = "teams"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    contact: Mapped[Optional[str]] = mapped_column(String(255))

    components: Mapped[List["Component"]] = relationship(back_populates="team")


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    components: Mapped[List["Component"]] = relationship(back_populates="project")
    builds: Mapped[List["Build"]] = relationship(back_populates="project")


class Component(Base):
    __tablename__ = "components"
    __table_args__ = (
        Index("ux_component_project_name", "project_id", "name", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    path_hint: Mapped[Optional[str]] = mapped_column(String(512))
    description: Mapped[Optional[str]] = mapped_column(Text)
    team_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"))
    release_version: Mapped[Optional[str]] = mapped_column(String(128))
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    project: Mapped[Project] = relationship(back_populates="components")
    team: Mapped[Optional[Team]] = relationship(back_populates="components")
    builds: Mapped[List["Build"]] = relationship(back_populates="component")


class Build(Base):
    __tablename__ = "builds"
    __table_args__ = (
        Index("ix_build_commit_sha", "commit_sha"),
        CheckConstraint("duration_sec IS NULL OR duration_sec >= 0", name="ck_build_duration_nonnegative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    component_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("components.id", ondelete="SET NULL"), nullable=True
    )
    build_number: Mapped[Optional[str]] = mapped_column(String(128))
    build_url: Mapped[Optional[str]] = mapped_column(String(512))
    initiated_by: Mapped[Optional[str]] = mapped_column(String(255))
    ci_system: Mapped[str] = mapped_column(String(128), default="unknown")
    ci_job_id: Mapped[str] = mapped_column(String(128), default="0")
    ci_job_url: Mapped[Optional[str]] = mapped_column(String(512))
    ci_pipeline_id: Mapped[Optional[str]] = mapped_column(String(128))
    ci_pipeline_url: Mapped[Optional[str]] = mapped_column(String(512))
    git_describe: Mapped[Optional[str]] = mapped_column(String(255))
    commit_sha: Mapped[Optional[str]] = mapped_column(String(64))
    git_branch: Mapped[Optional[str]] = mapped_column(String(255))
    git_tag: Mapped[Optional[str]] = mapped_column(String(255))
    git_revision: Mapped[Optional[str]] = mapped_column(String(64))
    is_dirty: Mapped[Optional[bool]] = mapped_column(Boolean)
    release_version: Mapped[Optional[str]] = mapped_column(String(128))
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    duration_sec: Mapped[Optional[float]] = mapped_column(Float)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    project: Mapped[Project] = relationship(back_populates="builds")
    component: Mapped[Optional[Component]] = relationship(back_populates="builds")
    ingestion_logs: Mapped[List["IngestionLog"]] = relationship(back_populates="build")


class ReportSchema(Base):
    __tablename__ = "report_schemas"
    __table_args__ = (
        Index("ux_report_schema_name_version", "name", "version", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    report_type: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_text: Mapped[str] = mapped_column(Text, nullable=False)
    pydantic_schema_json: Mapped[Optional[str]] = mapped_column(Text)
    description: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    ingestion_logs: Mapped[List["IngestionLog"]] = relationship(back_populates="report_schema")


class IngestionLog(Base):
    __tablename__ = "ingestion_logs"
    __table_args__ = (
        CheckConstraint(
            "duration_sec IS NULL OR duration_sec >= 0", name="ck_ingestion_duration_nonnegative"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    build_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("builds.id", ondelete="CASCADE"), nullable=True
    )
    report_schema_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("report_schemas.id", ondelete="SET NULL"), nullable=True
    )
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_uri: Mapped[Optional[str]] = mapped_column(String(1024))
    schema_version: Mapped[Optional[str]] = mapped_column(String(64))
    schema_text: Mapped[Optional[str]] = mapped_column(Text)
    parser_version: Mapped[Optional[str]] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    message: Mapped[Optional[str]] = mapped_column(Text)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    duration_sec: Mapped[Optional[float]] = mapped_column(Float)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    build: Mapped[Optional[Build]] = relationship(back_populates="ingestion_logs")
    report_schema: Mapped[Optional[ReportSchema]] = relationship(back_populates="ingestion_logs")


class Tag(Base):
    __tablename__ = "tags"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)

    entity_links: Mapped[List["EntityTag"]] = relationship(back_populates="tag")


class EntityTag(Base):
    __tablename__ = "entity_tags"
    __table_args__ = (
        Index("ix_entity_tag_entity", "entity_type", "entity_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tag_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tags.id", ondelete="CASCADE"))
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    tag: Mapped[Tag] = relationship(back_populates="entity_links")
