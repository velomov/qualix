"""Configuration for native Confluence reporting."""

from typing import List, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

_HINTS = {
    "server_url": {
        "format": "uri",
        "x-ui-group": "Connection",
        "x-ui-order": 1,
        "x-ui-placeholder": "https://example.atlassian.net/wiki",
    },
    "space_key": {"x-ui-group": "Connection", "x-ui-order": 2},
    "parent_page_id": {"x-ui-group": "Connection", "x-ui-order": 3},
    "server_user": {
        "x-ui-group": "Connection",
        "x-ui-order": 4,
        "description": "Account e-mail (default: $CONFLUENCE_USER)",
    },
    "api_token": {
        "x-ui-group": "Connection",
        "x-ui-order": 5,
        "description": "Use ${env:CONFLUENCE_API_TOKEN}; never stored in clear",
    },
    "page_title": {"x-ui-group": "Pages"},
    "components": {"x-ui-group": "Pages", "x-ui-widget": "tags", "x-ui-options-from": "components"},
    "full_width": {"x-ui-group": "Pages"},
    "upload_raw_reports": {"x-ui-group": "Pages"},
    "preview": {"x-ui-group": "Behaviour"},
    "timeout": {"x-ui-group": "Behaviour", "x-ui-advanced": True},
    "retries": {"x-ui-group": "Behaviour", "x-ui-advanced": True},
    "ca_bundle": {"format": "path", "x-ui-group": "Behaviour", "x-ui-advanced": True},
    "output_directory": {"format": "path", "x-ui-group": "Behaviour", "x-ui-advanced": True},
    "user_env": {"x-ui-group": "Behaviour", "x-ui-advanced": True},
    "token_env": {"x-ui-group": "Behaviour", "x-ui-advanced": True},
    "project": {"x-ui-group": "Source", "x-ui-advanced": True},
    "report_file": {"format": "path", "x-ui-group": "Source", "x-ui-advanced": True},
    "report_store_url": {"x-ui-group": "Source", "x-ui-advanced": True},
    "raw_reports_directory": {"format": "path", "x-ui-group": "Source", "x-ui-advanced": True},
}


def _ui_hints(schema: dict) -> None:
    for name, hints in _HINTS.items():
        if name in schema.get("properties", {}):
            schema["properties"][name].update(hints)


class ConfluencePublishConfig(BaseModel):
    model_config = ConfigDict(
        extra="forbid", hide_input_in_errors=True, json_schema_extra=_ui_hints
    )

    report_file: Optional[str] = Field(
        default=None, min_length=1, description="Aggregated reports JSON file"
    )
    report_store_url: Optional[str] = Field(
        default=None,
        min_length=1,
        description="SQLAlchemy URL of the report database (${VAR} expanded); replaces report_file",
    )
    raw_reports_directory: Optional[str] = Field(
        default=None,
        min_length=1,
        description="Base directory of raw report snapshots (default: the report file's directory)",
    )
    project: str = Field(min_length=1, description="Project identifier in the report file")
    server_url: str = Field(description="HTTPS Confluence base URL, including /wiki")
    space_key: str = Field(min_length=1)
    parent_page_id: str = Field(pattern=r"^[0-9]+$")
    page_title: str = Field(default="Qualix test dashboard", min_length=1, max_length=200)
    components: List[str] = Field(
        default_factory=list, description="Include components with no reports as NOT RUN"
    )
    user_env: str = Field(default="CONFLUENCE_USER", min_length=1)
    token_env: str = Field(default="CONFLUENCE_API_TOKEN", min_length=1)
    server_user: Optional[str] = Field(default=None, exclude=True, repr=False)
    api_token: Optional[SecretStr] = Field(default=None, exclude=True, repr=False)
    ca_bundle: Optional[str] = Field(default=None, description="Optional trusted CA bundle path")
    timeout: int = Field(default=60, ge=1, description="Timeout in seconds for each HTTP request")
    retries: int = Field(
        default=3,
        ge=0,
        le=10,
        description="Retries of a request after a transient network error or HTTP 429/502/503/504",
    )
    preview: bool = Field(default=False, description="Write storage XML without network access")
    full_width: bool = Field(default=True, description="Use full-width Confluence pages")
    upload_raw_reports: bool = Field(
        default=True, description="Attach archived raw reports inside a collapsed section"
    )
    output_directory: str = Field(default="confluence-report", min_length=1)

    @field_validator("server_url")
    @classmethod
    def https_server(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("server_url must be HTTPS without credentials, query or fragment")
        return value.rstrip("/")

    @model_validator(mode="after")
    def one_report_source(self):
        if bool(self.report_file) == bool(self.report_store_url):
            raise ValueError("Configure exactly one of report_file or report_store_url")
        if self.report_store_url and self.upload_raw_reports and not self.raw_reports_directory:
            raise ValueError("raw_reports_directory is required with report_store_url")
        return self

    @field_validator("components")
    @classmethod
    def unique_components(cls, values: List[str]) -> List[str]:
        if any(not value.strip() for value in values) or len(set(values)) != len(values):
            raise ValueError("components must contain unique nonempty names")
        return values
