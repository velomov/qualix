"""Configuration models for Qualix using Pydantic."""

from enum import Enum
from typing import Any, Dict, List, Mapping, Optional, Union

from pydantic import BaseModel, Field, PrivateAttr, validator


class DatabaseType(str, Enum):
    """Supported database types."""
    SQLITE = "sqlite"
    POSTGRESQL = "postgresql"
    MYSQL = "mysql"
    MONGODB = "mongodb"


class DatabaseConfig(BaseModel):
    """Database configuration."""

    type: DatabaseType = Field(
        default=DatabaseType.SQLITE,
        description="Database type"
    )
    connection_string: str = Field(
        default="sqlite:///qualix.db",
        description="Database connection string"
    )
    username: Optional[str] = Field(
        default=None,
        description="Database username"
    )
    password: Optional[str] = Field(
        default=None,
        description="Database password"
    )
    timeout: int = Field(
        default=30,
        description="Connection timeout in seconds"
    )

    class Config:
        """Pydantic config."""
        use_enum_values = True


class TestExecutionConfig(BaseModel):
    """Configuration for running tests with custom commands."""

    command: str = Field(
        description="Shell command to execute (e.g., 'make test', 'pytest', 'cmake --build . --target test')"
    )
    working_directory: str = Field(
        default=".",
        description="Working directory to run command in"
    )
    output_directory: str = Field(
        default="test-results",
        description="Directory where output files are written"
    )
    report_pattern: str = Field(
        default="*.xml",
        description="Glob pattern to match result files (e.g., '*.xml' for JUnit, 'coverage.json' for gcov)"
    )
    timeout: int = Field(
        default=3600,
        description="Timeout in seconds"
    )
    environment: Dict[str, str] = Field(
        default_factory=dict,
        description="Environment variables to set"
    )


class ExtensionConfig(BaseModel):
    """Base configuration for extensions (replaces plugins)."""

    name: str = Field(
        description="Extension name (e.g., 'junit', 'gcov')"
    )
    enabled: bool = Field(
        default=True,
        description="Whether extension is enabled"
    )
    config: Dict[str, Any] = Field(
        default_factory=dict,
        description="Extension-specific configuration"
    )


class JunitExtensionConfig(ExtensionConfig):
    """JUnit extension configuration."""

    name: str = Field(
        default="junit",
        description="Extension name"
    )


class CoverageExtensionConfig(ExtensionConfig):
    """Coverage/gcov extension configuration."""

    name: str = Field(
        default="gcov",
        description="Extension name"
    )

# Backward compatibility for legacy plugin configs
PluginConfig = ExtensionConfig
JunitPluginConfig = JunitExtensionConfig
CoveragePluginConfig = CoverageExtensionConfig


class ActionConfig(BaseModel):
    """Configuration for a single action (test run, coverage, etc)."""

    _extension_settings: Mapping[str, Any] = PrivateAttr(default_factory=dict)

    name: str = Field(
        description="Action name/identifier (e.g., 'unit-tests-module-a', 'integration-tests')"
    )
    extension: Optional[str] = Field(
        default=None,
        description="Extension to use for this action (e.g., 'junit', 'gcov')"
    )
    enabled: bool = Field(
        default=True,
        description="Whether this action is enabled"
    )
    config: Dict[str, Any] = Field(
        description="Extension-specific configuration (command, working_directory, output_directory, etc.)"
    )
    depends: List[str] = Field(
        default_factory=list,
        description="List of action names that must execute before this action"
    )
    tags: List[str] = Field(
        default_factory=list,
        description="Tags for filtering (e.g., ['unit', 'fast'], ['integration', 'slow'])"
    )
    metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Additional metadata for this action"
    )

    # Legacy compatibility - keep for backward compatibility with old action format
    plugin: Optional[str] = Field(
        default=None,
        description="[DEPRECATED] Use 'extension' instead. Action type matching extension name"
    )
    type: Optional[str] = Field(
        default=None,
        description="[DEPRECATED] Use 'extension' instead. Action type matching extension name"
    )
    command: Optional[str] = Field(
        default=None,
        description="[DEPRECATED] Use 'config' dict instead. Shell command to execute"
    )
    working_directory: Optional[str] = Field(
        default=None,
        description="[DEPRECATED] Use 'config' dict instead. Working directory for command execution"
    )
    output_directory: Optional[str] = Field(
        default=None,
        description="[DEPRECATED] Use 'config' dict instead. Directory where output files are written"
    )
    report_pattern: Optional[str] = Field(
        default=None,
        description="[DEPRECATED] Use 'config' dict instead. Glob pattern to match result files"
    )
    timeout: Optional[int] = Field(
        default=None,
        description="[DEPRECATED] Use 'config' dict instead. Timeout in seconds for command execution"
    )
    environment: Optional[Dict[str, str]] = Field(
        default=None,
        description="[DEPRECATED] Use 'config' dict instead. Environment variables to set for this action"
    )

    @validator("name")
    def validate_name(cls, v):
        """Validate action name."""
        if not v or len(v) < 1:
            raise ValueError("Action name cannot be empty")
        return v

    @validator("extension", always=True)
    def validate_extension_or_legacy(cls, v, values):
        """Ensure an extension name is available, supporting legacy fields."""
        if v:
            return v
        # Legacy fallback order: plugin -> type
        if values.get("plugin"):
            return values["plugin"]
        if values.get("type"):
            return values["type"]
        raise ValueError("Either 'extension' or legacy 'plugin'/'type' must be specified")

    @validator("config", always=True)
    def build_config_from_legacy(cls, v, values):
        """Build config dict from legacy fields if needed."""
        if v is not None:
            return v
        
        # Build from legacy fields
        config = {}
        legacy_fields = [
            'command', 'working_directory', 'output_directory',
            'report_pattern', 'timeout', 'environment'
        ]
        for field in legacy_fields:
            if field in values and values[field] is not None:
                config[field] = values[field]
        
        if not config:
            raise ValueError("'config' must be provided with plugin-specific settings")
        return config


class SubprojectConfig(BaseModel):
    """Configuration for a subproject/module/component."""

    name: str = Field(
        description="Subproject/module/component name (unique identifier)"
    )
    description: Optional[str] = Field(
        default=None,
        description="Subproject description"
    )
    actions: List[ActionConfig] = Field(
        default_factory=list,
        description="List of actions to execute for this subproject"
    )
    metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Additional metadata for this subproject"
    )
    parallel: bool = Field(
        default=True,
        description="May run at the same time as other subprojects (qualix run --jobs N). "
        "Set to false for subprojects that need the others to finish first, e.g. publishing."
    )

    @validator("name")
    def validate_name(cls, v):
        """Validate subproject name."""
        if not v or len(v) < 1:
            raise ValueError("Subproject name cannot be empty")
        return v


class RepositoryConfig(BaseModel):
    """Complete repository configuration."""

    repository: str = Field(
        description="Repository name/identifier"
    )
    description: Optional[str] = Field(
        default=None,
        description="Repository description"
    )
    version: str = Field(
        default="1.0",
        description="Configuration version"
    )
    extension_config_file: Optional[str] = Field(
        default=None,
        description="Trusted Python extension configuration, relative to the JSON file"
    )
    database: DatabaseConfig = Field(
        default_factory=DatabaseConfig,
        description="Database configuration"
    )
    # Extensions to attempt to load at runtime (e.g., installed via pip)
    extensions: List[str] = Field(
        default_factory=list,
        description="List of extension module names to load (e.g., ['junit', 'gcov'])"
    )
    results_output_file: Optional[str] = Field(
        default=None,
        description="Default path to write parsed results JSON for all actions"
    )
    results_json: Optional[str] = Field(
        default=None,
        description="[DEPRECATED] Legacy alias for results_output_file"
    )
    jobs: int = Field(
        default=1,
        ge=1,
        description="Subprojects run at the same time by 'qualix run' (overridden by --jobs)"
    )
    # Legacy fields for backward compatibility
    plugins: List[Union[PluginConfig, JunitPluginConfig, CoveragePluginConfig]] = Field(
        default_factory=list,
        description="[DEPRECATED] Legacy list of enabled plugins. Use 'subprojects' instead."
    )
    actions: List[ActionConfig] = Field(
        default_factory=list,
        description="[DEPRECATED] Legacy list of configured actions. Use 'subprojects' instead."
    )
    # New subproject-based structure
    subprojects: Dict[str, SubprojectConfig] = Field(
        default_factory=dict,
        description="Dictionary of subprojects, keyed by module/component name"
    )
    tags: Dict[str, str] = Field(
        default_factory=dict,
        description="Metadata tags"
    )

    class Config:
        """Pydantic config."""
        use_enum_values = True

    @validator("repository")
    def validate_repository_name(cls, v):
        """Validate repository name."""
        if not v or len(v) < 1:
            raise ValueError("Repository name cannot be empty")
        return v

    @validator("results_output_file", always=True)
    def coalesce_results_file(cls, v, values):
        """Honor legacy header-level alias results_json."""
        if v:
            return v
        return values.get("results_json")

    @validator("subprojects", always=True)
    def ensure_subproject_names_match_keys(cls, v):
        """Ensure subproject names match their dictionary keys."""
        for key, subproject in v.items():
            if subproject.name != key:
                raise ValueError(
                    f"Subproject key '{key}' must match subproject name '{subproject.name}'"
                )
        return v


class QualixConfig(BaseModel):
    """Aggregated configuration from all sources."""

    repository: RepositoryConfig
    merged_at: str = Field(
        description="Timestamp when config was merged/created"
    )

    class Config:
        """Pydantic config."""
        use_enum_values = True
