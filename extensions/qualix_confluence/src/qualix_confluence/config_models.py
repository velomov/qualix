"""Configuration for native Confluence reporting."""

from typing import List, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator


class ConfluencePublishConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    report_file: Optional[str] = Field(
        default=None, min_length=1, description="Aggregated reports JSON file"
    )
    report_store_url: Optional[str] = Field(
        default=None, min_length=1,
        description="SQLAlchemy URL of the report database (${VAR} expanded); replaces report_file",
    )
    raw_reports_directory: Optional[str] = Field(
        default=None, min_length=1,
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


EXTENSION_METADATA = {
    "name": "confluence",
    "display_name": "Confluence reports",
    "description": "Publish native status dashboards and daily component history",
    "actions": {
        "publish": {
            "display_name": "Publish dashboard",
            "description": "Publish aggregated reports as native Confluence pages",
            "config_model": ConfluencePublishConfig,
        }
    },
}
