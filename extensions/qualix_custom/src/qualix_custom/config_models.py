"""Pydantic configuration models for custom extension."""

from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class CustomShellConfig(BaseModel):
    """Configuration for custom:shell action."""
    
    command: str = Field(
        description="Shell command to execute (e.g., 'make build', './deploy.sh')"
    )
    working_directory: str = Field(
        default=".",
        description="Working directory to execute command in"
    )
    output_directory: str = Field(
        default="output",
        description="Directory for command output artifacts"
    )
    timeout: int = Field(
        default=3600,
        description="Command timeout in seconds",
        ge=1
    )
    environment: Dict[str, str] = Field(
        default_factory=dict,
        description="Environment variables for command execution"
    )
    capture_output: bool = Field(
        default=True,
        description="Capture stdout/stderr from command"
    )
    
    class Config:
        json_schema_extra = {
            "title": "Custom Shell Configuration",
            "description": "Execute arbitrary shell commands"
        }


class CustomPythonConfig(BaseModel):
    """Configuration for custom:python action."""
    
    script: str = Field(
        description="Path to Python script to execute"
    )
    working_directory: str = Field(
        default=".",
        description="Working directory to execute script in"
    )
    output_directory: str = Field(
        default="output",
        description="Directory for script output artifacts"
    )
    args: List[str] = Field(
        default_factory=list,
        description="Command-line arguments to pass to the script"
    )
    timeout: int = Field(
        default=3600,
        description="Script timeout in seconds",
        ge=1
    )
    python_path: Optional[str] = Field(
        default=None,
        description="Optional custom Python interpreter path"
    )
    
    class Config:
        json_schema_extra = {
            "title": "Custom Python Configuration",
            "description": "Execute Python scripts"
        }


class CustomDockerConfig(BaseModel):
    """Configuration for custom:docker action."""
    
    image: str = Field(
        description="Docker image to use (e.g., 'ubuntu:22.04', 'python:3.11')"
    )
    command: str = Field(
        description="Command to execute inside container"
    )
    working_directory: str = Field(
        default="/workspace",
        description="Working directory inside container"
    )
    output_directory: str = Field(
        default="output",
        description="Directory for container output artifacts"
    )
    volumes: Dict[str, str] = Field(
        default_factory=dict,
        description="Volume mounts (host_path: container_path)"
    )
    environment: Dict[str, str] = Field(
        default_factory=dict,
        description="Environment variables for container"
    )
    timeout: int = Field(
        default=3600,
        description="Container execution timeout in seconds",
        ge=1
    )
    remove_container: bool = Field(
        default=True,
        description="Remove container after execution"
    )
    
    class Config:
        json_schema_extra = {
            "title": "Custom Docker Configuration",
            "description": "Execute commands in Docker containers"
        }


# Extension metadata for GUI
EXTENSION_METADATA = {
    "name": "custom",
    "display_name": "Custom Commands",
    "description": "Execute custom shell, Python, or Docker commands",
    "actions": {
        "shell": {
            "display_name": "Shell Command",
            "description": "Execute arbitrary shell commands",
            "config_model": CustomShellConfig
        },
        "python": {
            "display_name": "Python Script",
            "description": "Execute Python scripts",
            "config_model": CustomPythonConfig
        },
        "docker": {
            "display_name": "Docker Container",
            "description": "Execute commands in Docker containers",
            "config_model": CustomDockerConfig
        }
    }
}
