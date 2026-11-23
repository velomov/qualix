"""Pydantic configuration models for JUnit extension."""

from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class JunitParseConfig(BaseModel):
    """Configuration for junit:parse action."""
    
    model_config = {
        "json_schema_extra": {
            "title": "JUnit Parse Configuration",
            "description": "Parse existing JUnit XML test results"
        }
    }
    
    output_directory: str = Field(
        description="Directory containing JUnit XML files"
    )
    report_pattern: str = Field(
        default="*.xml",
        description="Glob pattern for JUnit XML files (e.g., '*.xml', 'test-results/*.xml')"
    )


class JunitRunConfig(BaseModel):
    """Configuration for junit:run action."""
    
    model_config = {
        "json_schema_extra": {
            "title": "JUnit Run Configuration",
            "description": "Execute tests and parse JUnit XML results"
        }
    }
    
    command: str = Field(
        description="Command to execute tests (e.g., 'mvn test', 'gradle test', './run_tests.sh')"
    )
    working_directory: str = Field(
        default=".",
        description="Working directory to execute command in"
    )
    output_directory: str = Field(
        description="Directory where JUnit XML files will be written"
    )
    report_pattern: str = Field(
        default="*.xml",
        description="Glob pattern for JUnit XML files"
    )
    timeout: int = Field(
        default=3600,
        description="Command timeout in seconds",
        ge=1
    )
    environment: Dict[str, str] = Field(
        default_factory=dict,
        description="Environment variables for test execution"
    )


class JunitValidateConfig(BaseModel):
    """Configuration for junit:validate action."""
    
    model_config = {
        "json_schema_extra": {
            "title": "JUnit Validate Configuration",
            "description": "Validate JUnit XML files without parsing results"
        }
    }
    
    output_directory: str = Field(
        description="Directory containing JUnit XML files to validate"
    )
    report_pattern: str = Field(
        default="*.xml",
        description="Glob pattern for JUnit XML files"
    )
    fail_on_invalid: bool = Field(
        default=False,
        description="Fail the action if any XML files are invalid"
    )


# Extension metadata for GUI
EXTENSION_METADATA = {
    "name": "junit",
    "display_name": "JUnit Test Results",
    "description": "Parse and process JUnit XML test results",
    "actions": {
        "parse": {
            "display_name": "Parse Results",
            "description": "Parse existing JUnit XML files",
            "config_model": JunitParseConfig
        },
        "run": {
            "display_name": "Run Tests",
            "description": "Execute tests and parse results",
            "config_model": JunitRunConfig
        },
        "validate": {
            "display_name": "Validate XML",
            "description": "Validate JUnit XML files",
            "config_model": JunitValidateConfig
        }
    }
}
