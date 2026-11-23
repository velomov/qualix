"""Pydantic schemas for common quality-reporting entities."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class SourceType(str, Enum):
    junit = "junit"
    gcov = "gcov"
    test = "test"  # generic test/xUnit ingestion
    other = "other"


class IngestionStatus(str, Enum):
    pending = "pending"
    success = "success"
    failed = "failed"


class TaggableEntity(str, Enum):
    project = "project"
    component = "component"
    build = "build"
    report = "report"


class Team(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique team identifier")
    name: str = Field(description="Team name")
    contact: Optional[str] = Field(
        default=None, description="Preferred contact (email, chat, owner)"
    )


class Tag(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique tag identifier")
    name: str = Field(description="Tag name (free-form)")


class Project(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique project identifier")
    name: str = Field(description="Human-friendly project name")
    slug: str = Field(description="URL/path-safe project slug")
    description: Optional[str] = Field(default=None, description="Project description")
    created_at: Optional[datetime] = Field(default=None, description="Project creation time")


class Component(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique component identifier")
    project_id: uuid.UUID = Field(description="FK to parent project")
    name: str = Field(description="Component/module name")
    path_hint: Optional[str] = Field(default=None, description="Repo-relative path for component")
    description: Optional[str] = Field(default=None, description="Component description")
    team_id: Optional[uuid.UUID] = Field(default=None, description="FK to owning team")
    release_version: Optional[str] = Field(
        default=None, description="Release version (from tag if not explicitly set)"
    )
    created_at: Optional[datetime] = Field(default=None, description="Component creation time")


class GitInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    describe: Optional[str] = Field(
        default=None, description="Output of git describe --always --tags --dirty"
    )
    revision: Optional[str] = Field(default=None, description="git rev-parse --verify HEAD")
    branch: Optional[str] = Field(default=None, description="git rev-parse --abbrev-ref HEAD")
    tag: Optional[str] = Field(default=None, description="Current tag if applicable")
    is_dirty: Optional[bool] = Field(default=None, description="Workspace had local changes")


class CIInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    system: str = Field(default="unknown", description="CI system name or unknown")
    job_id: str = Field(default="0", description="CI job/run identifier or 0 if none")
    job_url: Optional[str] = Field(default=None, description="Link to CI job")
    pipeline_id: Optional[str] = Field(default=None, description="CI pipeline identifier")
    pipeline_url: Optional[str] = Field(default=None, description="Link to CI pipeline")


class Build(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique build identifier")
    project_id: uuid.UUID = Field(description="FK to project")
    component_id: Optional[uuid.UUID] = Field(default=None, description="FK to component (monorepo)")
    build_number: Optional[str] = Field(default=None, description="CI/build number or label")
    build_url: Optional[str] = Field(default=None, description="Link to build or job page")
    initiated_by: Optional[str] = Field(default=None, description="User/bot that triggered build")
    ci: CIInfo = Field(default_factory=CIInfo, description="CI metadata block")
    git: GitInfo = Field(default_factory=GitInfo, description="Git metadata block")
    release_version: Optional[str] = Field(
        default=None, description="Release version, typically derived from tag"
    )
    started_at: Optional[datetime] = Field(default=None, description="Build start time")
    finished_at: Optional[datetime] = Field(default=None, description="Build end time")
    duration_sec: Optional[float] = Field(default=None, description="Build duration in seconds")
    created_at: Optional[datetime] = Field(default=None, description="Record creation time")


class ReportSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique schema identifier")
    name: str = Field(description="Schema name")
    report_type: SourceType = Field(description="Associated report/source type")
    version: str = Field(description="Semantic version of this schema definition")
    schema_version: str = Field(description="Version of the JSON Schema draft")
    schema_text: str = Field(description="Raw JSON Schema text for validation")
    pydantic_schema_json: Optional[str] = Field(
        default=None, description="Pydantic model schema JSON dump for this report type"
    )
    description: Optional[str] = Field(default=None, description="Schema description")
    created_at: Optional[datetime] = Field(default=None, description="Schema creation time")


class IngestionLog(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique ingestion log identifier")
    build_id: Optional[uuid.UUID] = Field(default=None, description="FK to build if known")
    report_schema_id: Optional[uuid.UUID] = Field(
        default=None, description="FK to schema used for this ingestion"
    )
    source_type: SourceType = Field(description="Type of content ingested (junit, gcov, test)")
    source_uri: Optional[str] = Field(default=None, description="Location of the ingested artifact")
    schema_version: Optional[str] = Field(default=None, description="Version of schema expected")
    schema_text: Optional[str] = Field(default=None, description="Inline schema text if provided")
    parser_version: Optional[str] = Field(default=None, description="Version of the parser/ingestor")
    status: IngestionStatus = Field(
        default=IngestionStatus.pending, description="Ingestion status (pending/success/failed)"
    )
    message: Optional[str] = Field(default=None, description="Human-readable status or error")
    started_at: Optional[datetime] = Field(default=None, description="Ingestion start time")
    finished_at: Optional[datetime] = Field(default=None, description="Ingestion end time")
    duration_sec: Optional[float] = Field(default=None, description="Ingestion duration in seconds")
    created_at: Optional[datetime] = Field(default=None, description="Record creation time")


class EntityTag(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: uuid.UUID = Field(default_factory=uuid.uuid4, description="Unique entity-tag link identifier")
    tag_id: uuid.UUID = Field(description="FK to tag")
    entity_type: TaggableEntity = Field(description="Type of entity being tagged")
    entity_id: uuid.UUID = Field(description="ID of the tagged entity")


class TaggedEntity(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    entity: TaggableEntity
    tags: List[Tag]
