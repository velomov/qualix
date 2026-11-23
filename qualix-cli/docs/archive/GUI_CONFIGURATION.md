# Qualix Interactive GUI Configuration

This document describes the interactive PyQt-based GUI for configuring Qualix projects with runtime extension discovery.

## Overview

The Qualix GUI configuration system provides:

- **Visual editing** of Qualix configuration files
- **Runtime extension discovery** - installed extensions automatically appear in the GUI
- **Schema-driven validation** - uses Pydantic models from extensions for type-safe configuration
- **Dynamic action configuration** - each extension's actions become configurable with proper validation

## Key Features

### 1. Extension Auto-Discovery

When you install an extension package (e.g., `pip install qualix-junit`), it automatically becomes available in the GUI if it exports `EXTENSION_METADATA`.

### 2. Pydantic-Based Validation

All configuration is validated using Pydantic models:
- Type checking (strings, integers, booleans, dicts, lists)
- Constraints (min/max values, string patterns, required fields)
- Custom validators
- Auto-generated help text from field descriptions

### 3. No Core Changes Required

Adding a new extension with GUI support requires:
- Creating Pydantic models for action configurations
- Exporting `EXTENSION_METADATA` from the extension package
- **Zero changes to Qualix core code**

## Architecture

```
┌─────────────────────────────────────────┐
│   Qualix GUI (config_editor.py)         │
│   - PyQt5 interface                     │
│   - Tab-based configuration             │
│   - JSON preview/edit                   │
└────────────┬────────────────────────────┘
             │
             ├─> Schema Builder (schema_builder.py)
             │   - Extension discovery
             │   - Metadata aggregation
             │   - JSON schema generation
             │
             └─> Extension Packages
                 │
                 ├─> qualix_junit
                 │   └─> config_models.py
                 │       - JunitParseConfig
                 │       - JunitRunConfig
                 │       - EXTENSION_METADATA
                 │
                 ├─> qualix_gcov
                 │   └─> config_models.py
                 │       - GcovParseConfig
                 │       - GcovGenerateConfig
                 │       - EXTENSION_METADATA
                 │
                 └─> qualix_custom
                     └─> config_models.py
                         - CustomShellConfig
                         - CustomPythonConfig
                         - EXTENSION_METADATA
```

## Extension Integration Guide

### Step 1: Create Configuration Models

Create `config_models.py` in your extension:

```python
from typing import Dict
from pydantic import BaseModel, Field


class MyActionConfig(BaseModel):
    """Configuration for my:action."""
    
    model_config = {
        "json_schema_extra": {
            "title": "My Action Configuration",
            "description": "Description of what this action does"
        }
    }
    
    command: str = Field(
        description="Command to execute"
    )
    working_directory: str = Field(
        default=".",
        description="Working directory"
    )
    timeout: int = Field(
        default=3600,
        description="Timeout in seconds",
        ge=1,  # Greater than or equal to 1
        le=86400  # Less than or equal to 24 hours
    )
    environment: Dict[str, str] = Field(
        default_factory=dict,
        description="Environment variables"
    )
```

### Step 2: Define Extension Metadata

In the same file, add:

```python
EXTENSION_METADATA = {
    "name": "my_extension",
    "display_name": "My Extension",
    "description": "What this extension does",
    "actions": {
        "action1": {
            "display_name": "Action 1",
            "description": "What action1 does",
            "config_model": MyActionConfig
        },
        "action2": {
            "display_name": "Action 2",
            "description": "What action2 does",
            "config_model": MyAction2Config
        }
    }
}
```

### Step 3: Export from `__init__.py`

```python
from .config_models import (
    MyActionConfig,
    MyAction2Config,
    EXTENSION_METADATA
)

__all__ = [
    "setup",
    # ... other exports ...
    "MyActionConfig",
    "MyAction2Config",
    "EXTENSION_METADATA"
]
```

### Step 4: Install and Use

```bash
# Install your extension
pip install -e .

# Launch GUI - your extension appears automatically!
qualix configure --config myproject.json
```

## Configuration Models Best Practices

### Field Types

Use appropriate Pydantic field types:

```python
from typing import Dict, List, Optional
from pydantic import BaseModel, Field

class Config(BaseModel):
    # Required string
    name: str = Field(description="Name of the component")
    
    # Optional string with default
    description: Optional[str] = Field(
        default=None,
        description="Optional description"
    )
    
    # Integer with constraints
    timeout: int = Field(
        default=3600,
        description="Timeout in seconds",
        ge=1,  # >= 1
        le=86400  # <= 24 hours
    )
    
    # Boolean
    enabled: bool = Field(
        default=True,
        description="Whether action is enabled"
    )
    
    # List of strings
    tags: List[str] = Field(
        default_factory=list,
        description="Tags for filtering"
    )
    
    # Dictionary
    environment: Dict[str, str] = Field(
        default_factory=dict,
        description="Environment variables"
    )
```

### Descriptions

Write clear, helpful descriptions:

```python
✓ Good:
    command: str = Field(
        description="Shell command to execute (e.g., 'make test', 'pytest tests/')"
    )

✗ Bad:
    command: str = Field(description="The command")
```

### Defaults

Provide sensible defaults:

```python
class Config(BaseModel):
    working_directory: str = Field(
        default=".",
        description="Working directory"
    )
    timeout: int = Field(
        default=3600,  # 1 hour
        description="Timeout in seconds"
    )
    capture_output: bool = Field(
        default=True,
        description="Capture stdout/stderr"
    )
```

### Validation

Add custom validators for complex logic:

```python
from pydantic import BaseModel, Field, field_validator

class Config(BaseModel):
    port: int = Field(
        default=8080,
        description="Server port"
    )
    
    @field_validator('port')
    @classmethod
    def validate_port(cls, v):
        if not (1024 <= v <= 65535):
            raise ValueError("Port must be between 1024 and 65535")
        return v
```

## Using the GUI

### Command Line

```bash
# Create new configuration
qualix configure --config my-project.json

# Edit existing configuration
qualix configure --config existing-config.json
```

### From Python

```python
from qualix.gui.config_editor import launch_config_editor

# Launch editor
config = launch_config_editor("my-project.json")

if config:
    print(f"Saved configuration for: {config['repository']}")
    print(f"Enabled extensions: {config['extensions']}")
```

### GUI Tabs

1. **Repository**: Project name, description, version
2. **Database**: Database type and connection settings
3. **Extensions**: Check boxes to enable/disable installed extensions
4. **Subprojects & Actions**: Configure actions organized by module
5. **JSON Preview**: Direct JSON editing with validation

## Example: Complete Extension

Here's a complete example for a hypothetical "Docker" extension:

### `config_models.py`

```python
from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class DockerBuildConfig(BaseModel):
    """Configuration for docker:build action."""
    
    model_config = {
        "json_schema_extra": {
            "title": "Docker Build Configuration",
            "description": "Build Docker images"
        }
    }
    
    dockerfile: str = Field(
        default="Dockerfile",
        description="Path to Dockerfile"
    )
    context: str = Field(
        default=".",
        description="Build context directory"
    )
    image_name: str = Field(
        description="Name for the built image (e.g., 'myapp:latest')"
    )
    build_args: Dict[str, str] = Field(
        default_factory=dict,
        description="Build arguments to pass to docker build"
    )
    no_cache: bool = Field(
        default=False,
        description="Do not use cache when building"
    )


class DockerRunConfig(BaseModel):
    """Configuration for docker:run action."""
    
    model_config = {
        "json_schema_extra": {
            "title": "Docker Run Configuration",
            "description": "Run commands in Docker containers"
        }
    }
    
    image: str = Field(
        description="Docker image to use (e.g., 'python:3.11', 'ubuntu:22.04')"
    )
    command: str = Field(
        description="Command to run inside container"
    )
    volumes: Dict[str, str] = Field(
        default_factory=dict,
        description="Volume mounts (host_path: container_path)"
    )
    environment: Dict[str, str] = Field(
        default_factory=dict,
        description="Environment variables"
    )
    working_directory: str = Field(
        default="/workspace",
        description="Working directory inside container"
    )
    remove_after: bool = Field(
        default=True,
        description="Remove container after execution"
    )


EXTENSION_METADATA = {
    "name": "docker",
    "display_name": "Docker Integration",
    "description": "Build and run Docker containers",
    "actions": {
        "build": {
            "display_name": "Build Image",
            "description": "Build Docker images from Dockerfile",
            "config_model": DockerBuildConfig
        },
        "run": {
            "display_name": "Run Container",
            "description": "Execute commands in Docker containers",
            "config_model": DockerRunConfig
        }
    }
}
```

### `__init__.py`

```python
from qualix.plugins.base import get_extension_registry
from .docker_actions import DockerBuildAction, DockerRunAction
from .config_models import (
    DockerBuildConfig,
    DockerRunConfig,
    EXTENSION_METADATA
)


def setup(registry=None):
    """Register Docker extension."""
    registry = registry or get_extension_registry()
    
    registry.register_action("docker", "build", DockerBuildAction)
    registry.register_action("docker", "run", DockerRunAction)
    
    return {"version": "1.0.0"}


__all__ = [
    "setup",
    "DockerBuildAction",
    "DockerRunAction",
    "DockerBuildConfig",
    "DockerRunConfig",
    "EXTENSION_METADATA"
]
```

After installing this extension (`pip install qualix-docker`), it would automatically appear in the GUI with proper forms for configuring build and run actions!

## Troubleshooting

### Extension Not Appearing in GUI

1. Check that `EXTENSION_METADATA` is exported in `__init__.py`:
   ```python
   from .config_models import EXTENSION_METADATA
   
   __all__ = ["EXTENSION_METADATA", ...]
   ```

2. Verify the extension is installed:
   ```bash
   pip list | grep qualix
   ```

3. Check for import errors:
   ```python
   python -c "import qualix_myext; print(qualix_myext.EXTENSION_METADATA)"
   ```

### Validation Errors

- Ensure all required fields have descriptions
- Check that default values match field types
- Use `model_config` (not `class Config`) for Pydantic V2

### GUI Won't Launch

- Install GUI dependencies:
  ```bash
  pip install qualix[gui]
  # or
  pip install PyQt5 qtpy
  ```

## Future Enhancements

Potential future improvements:

- Visual action editor with drag-and-drop
- Dependency graph visualization for action depends
- Configuration templates/presets
- Import/export action configurations
- Diff viewer for configuration changes
- Integration with git for version control

## Summary

The Qualix GUI configuration system provides a powerful, extensible way to configure projects:

✓ **No core changes needed** - extensions are self-describing  
✓ **Type-safe configuration** - Pydantic validation  
✓ **Runtime discovery** - install extension → appears in GUI  
✓ **User-friendly** - clear forms, help text, validation messages  
✓ **Developer-friendly** - simple API, clear patterns

By combining Pydantic models with PyQt, Qualix provides a professional configuration experience that scales with your needs.
