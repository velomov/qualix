# Qualix GUI Configuration Editor

Interactive PyQt-based configuration editor for Qualix projects.

## Features

- **Visual Configuration**: Edit Qualix configuration through a user-friendly GUI
- **Extension Discovery**: Automatically detects installed extensions and their actions
- **Schema-Driven**: Uses Pydantic models from extensions for type-safe configuration
- **Real-Time Validation**: Validates configuration as you edit
- **JSON Preview**: Direct JSON editing with syntax validation
- **Tab-Based Interface**: Organized sections for repository, database, extensions, and subprojects

## Installation

Install Qualix with GUI support:

```bash
pip install qualix[gui]
```

Or install dependencies separately:

```bash
pip install PyQt5 qtpy
```

## Usage

### Launch from Command Line

```bash
# Create or edit configuration interactively
qualix configure --config my-project.json

# Edit existing configuration
qualix configure --config qualix-test/qualix.json
```

### Use from Python

```python
from qualix.gui.config_editor import launch_config_editor

# Launch editor and get resulting configuration
config = launch_config_editor("qualix.json")

if config:
    print("Configuration saved:", config)
```

## Extension Integration

Extensions automatically become available in the GUI by:

1. **Installing the extension package**:
   ```bash
   pip install qualix-junit qualix-gcov qualix-custom
   ```

2. **Defining configuration models** in the extension:
   ```python
   # extension/config_models.py
   from pydantic import BaseModel, Field
   
   class MyActionConfig(BaseModel):
       command: str = Field(description="Command to execute")
       timeout: int = Field(default=3600, description="Timeout in seconds")
   
   EXTENSION_METADATA = {
       "name": "my_extension",
       "display_name": "My Extension",
       "description": "Extension description",
       "actions": {
           "run": {
               "display_name": "Run Tests",
               "description": "Execute tests",
               "config_model": MyActionConfig
           }
       }
   }
   ```

3. **Exporting metadata** from extension `__init__.py`:
   ```python
   from .config_models import EXTENSION_METADATA
   
   __all__ = ["EXTENSION_METADATA", ...]
   ```

The extension will automatically appear in the GUI with proper validation and help text.

## Architecture

### Schema Builder

The `schema_builder.py` module:
- Discovers installed extensions at runtime
- Extracts Pydantic models for each action
- Builds composite JSON schemas
- Provides extension metadata (display names, descriptions)

### Config Editor

The `config_editor.py` module:
- Provides PyQt5-based GUI
- Loads/saves JSON configuration files
- Validates configuration using Pydantic models
- Supports multiple tabs for different config sections
- Handles unsaved changes with prompts

### Extension Registry

Extensions register their configuration schemas:

```python
from qualix.gui.schema_builder import get_extension_schema_registry

registry = get_extension_schema_registry()
registry.register_extension("qualix_junit")  # Loads metadata from package

# Get action config model
model = registry.get_action_config_model("junit", "parse")
# Returns: JunitParseConfig (Pydantic model)
```

## Tab Organization

1. **Repository**: Project name, description, version
2. **Database**: Database type and connection settings
3. **Extensions**: Enable/disable installed extensions
4. **Subprojects & Actions**: Configure testing actions per module
5. **JSON Preview**: Direct JSON editing and validation

## Validation

Configuration is validated at multiple levels:

- **Field-level**: Type checking, constraints (min/max, patterns)
- **Model-level**: Pydantic validation for each action config
- **Schema-level**: Complete RepositoryConfig validation
- **JSON-level**: Syntax checking for manual JSON edits

## Example Extension Models

### JUnit Extension

```python
class JunitParseConfig(BaseModel):
    output_directory: str = Field(description="Directory containing JUnit XML files")
    report_pattern: str = Field(default="*.xml", description="Glob pattern for XML files")
```

### Gcov Extension

```python
class GcovGenerateConfig(BaseModel):
    command: str = Field(description="Command to generate coverage")
    working_directory: str = Field(default=".")
    output_directory: str = Field(description="Output directory")
    timeout: int = Field(default=3600, ge=1)
```

### Custom Extension

```python
class CustomShellConfig(BaseModel):
    command: str = Field(description="Shell command to execute")
    working_directory: str = Field(default=".")
    environment: Dict[str, str] = Field(default_factory=dict)
    timeout: int = Field(default=3600, ge=1)
```

## Development

To add GUI support to a new extension:

1. Create `config_models.py` with Pydantic models for each action
2. Define `EXTENSION_METADATA` dictionary with action metadata
3. Export metadata in `__init__.py`
4. The extension becomes immediately available in the GUI

No code changes required in Qualix core!

## Requirements

- Python >= 3.8
- PyQt5 >= 5.15.0 or PySide6 >= 6.0.0
- qtpy >= 2.0.0 (for Qt abstraction)
- Pydantic >= 2.0.0

## License

MIT License - see LICENSE file
