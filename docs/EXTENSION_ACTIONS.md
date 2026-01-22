# Extension Actions Guide

## Overview

Qualix extensions now support **multiple actions** per extension, similar to Sphinx directives. Each extension can register several action types, each with its own configuration schema and behavior.

## Action Naming Convention

Actions use **colon notation**: `extension:action`

Examples:
- `junit:parse` - Parse existing JUnit XML files
- `junit:run` - Execute tests and parse results
- `gcov:generate` - Generate coverage from gcda/gcno files
- `custom:shell` - Execute shell commands

## Available Extensions and Actions

### JUnit Extension (`qualix_junit`)

| Action | Purpose | Required Config | Optional Config |
|--------|---------|----------------|-----------------|
| `junit:parse` | Parse existing JUnit XML files | `output_directory`, `report_pattern` | - |
| `junit:run` | Execute tests and parse results | `command`, `working_directory`, `output_directory`, `report_pattern` | `timeout`, `environment` |
| `junit:validate` | Validate JUnit XML schema | `output_directory`, `report_pattern` | - |

**Example:**
```json
{
  "name": "parse-test-results",
  "extension": "junit:parse",
  "config": {
    "output_directory": "/path/to/test-results",
    "report_pattern": "*.xml"
  }
}
```

### Gcov Extension (`qualix_gcov`)

| Action | Purpose | Required Config | Optional Config |
|--------|---------|----------------|-----------------|
| `gcov:parse` | Parse existing gcov JSON reports | `output_directory`, `report_pattern` | - |
| `gcov:generate` | Generate coverage from gcda/gcno | `command`, `working_directory`, `output_directory` | `timeout`, `environment` |
| `gcov:report` | Create HTML/XML coverage reports | `command`, `working_directory`, `output_directory` | `format`, `timeout` |

**Example:**
```json
{
  "name": "generate-coverage",
  "extension": "gcov:generate",
  "config": {
    "command": "gcovr --json coverage.json",
    "working_directory": "/path/to/build",
    "output_directory": "/path/to/coverage"
  }
}
```

### Custom Extension (`qualix_custom`)

| Action | Purpose | Required Config | Optional Config |
|--------|---------|----------------|-----------------|
| `custom:shell` | Execute arbitrary shell commands | `command`, `working_directory` | `timeout`, `environment` |
| `custom:python` | Execute Python scripts | `script`, `working_directory` | `args`, `timeout` |
| `custom:docker` | Run commands in Docker containers | `image`, `command` | `working_directory`, `volumes`, `timeout` |

**Example:**
```json
{
  "name": "build-project",
  "extension": "custom:shell",
  "config": {
    "command": "make clean && make all",
    "working_directory": "/path/to/project",
    "timeout": 600,
    "environment": {
      "CC": "gcc",
      "CFLAGS": "-Wall -O2"
    }
  }
}
```

## Configuration Structure

### Full Configuration Example

```json
{
  "repository": "my-project",
  "version": "2.0",
  "extensions": ["qualix_junit", "qualix_gcov", "qualix_custom"],
  "subprojects": {
    "mylib": {
      "name": "mylib",
      "actions": [
        {
          "name": "build",
          "extension": "custom:shell",
          "config": {
            "command": "cmake --build .",
            "working_directory": "/path/to/build"
          },
          "tags": ["build"]
        },
        {
          "name": "run-tests",
          "extension": "junit:run",
          "config": {
            "command": "ctest",
            "working_directory": "/path/to/build",
            "output_directory": "/path/to/results",
            "report_pattern": "*.xml"
          },
          "depends": ["build"],
          "tags": ["test"]
        },
        {
          "name": "parse-coverage",
          "extension": "gcov:parse",
          "config": {
            "output_directory": "/path/to/coverage",
            "report_pattern": "coverage.json"
          },
          "depends": ["run-tests"],
          "tags": ["coverage"]
        }
      ]
    }
  }
}
```

## Action-Specific Configuration

Each action has its own configuration schema with specific required and optional fields:

### Parse Actions (No Execution)
Actions like `junit:parse` and `gcov:parse` only read existing files:
- **No `command` field needed**
- Require `output_directory` and `report_pattern`
- Return execution status: `skipped`

### Run/Generate Actions (With Execution)
Actions like `junit:run` and `gcov:generate` execute commands:
- **Require `command` field**
- Require `working_directory`
- Support `timeout` and `environment` variables
- Return execution status: `success`, `failed`, or `timeout`

### Validation Actions
Actions like `junit:validate` perform schema checks:
- No command execution
- Validate file format/schema
- Return validation results

## Backward Compatibility

The system maintains backward compatibility with single-action extensions:

```json
{
  "name": "old-style-action",
  "extension": "junit",  
  "config": { ... }
}
```

This automatically maps to the default behavior (usually equivalent to `junit:run`).

## Creating Custom Extension Actions

Extensions can register multiple actions in their `setup()` function:

```python
from qualix.plugins.base import get_extension_registry

def setup(registry=None):
    registry = registry or get_extension_registry()
    
    # Register multiple action handlers
    registry.register_action("myext", "parse", MyParseAction)
    registry.register_action("myext", "run", MyRunAction)
    registry.register_action("myext", "validate", MyValidateAction)
    
    return {"version": "1.0.0", "parallel_read_safe": True}
```

Each action class must:
1. Inherit from `Extension` base class
2. Implement `plugin_type`, `validate_config`, `execute`, and `parse_results` methods
3. Return appropriate action type in `plugin_type` (e.g., `"myext:parse"`)

## Benefits

1. **Fine-grained control**: Choose exactly what each action does
2. **Reusability**: Mix and match actions from different extensions
3. **Clear semantics**: Action names clearly indicate behavior
4. **Flexibility**: Same extension supports multiple workflows
5. **Efficiency**: Parse-only actions skip unnecessary execution
6. **Validation**: Dedicated validation actions ensure data quality

## Common Workflows

### Test Execution Pipeline
```
build (custom:shell) → run-tests (junit:run) → parse-results (junit:parse) → validate (junit:validate)
```

### Coverage Generation Pipeline
```
build (custom:shell) → run-tests (junit:run) → generate-coverage (gcov:generate) → parse-coverage (gcov:parse) → create-report (gcov:report)
```

### Validation-Only Pipeline
```
validate-junit (junit:validate) → parse-junit (junit:parse)
```

### Docker-Based Build
```
docker-build (custom:docker) → docker-test (custom:docker) → parse-results (junit:parse)
```
