# Qualix Subproject Configuration Guide

## Overview

Qualix now supports a hierarchical configuration model that allows organizing actions by subprojects, modules, or components. This provides better organization for multi-module projects and enables dependency management between actions.

## Configuration Structure

### New Subproject-Based Configuration (v2.0)

```json
{
    "repository": "project-name",
    "description": "Project description",
    "version": "2.0",
    "database": { ... },
    "subprojects": {
        "module-name": {
            "name": "module-name",
            "description": "Module description",
            "actions": [
                {
                    "name": "action-name",
                    "plugin": "plugin-type",
                    "enabled": true,
                    "config": {
                        "command": "...",
                        "working_directory": "...",
                        "output_directory": "...",
                        "report_pattern": "...",
                        "timeout": 3600
                    },
                    "depends": ["other-action-name"],
                    "tags": ["tag1", "tag2"],
                    "metadata": {}
                }
            ]
        }
    }
}
```

### Key Features

#### 1. Subprojects

Each subproject represents a module, component, or logical grouping of actions:

- **Unique identifier**: Each subproject has a unique name used as the dictionary key
- **Description**: Optional description for documentation
- **Actions list**: All actions belonging to this subproject
- **Metadata**: Additional custom metadata

#### 2. Actions

Actions within subprojects define individual tasks:

- **name**: Unique action identifier (used for filtering and dependencies)
- **plugin**: The plugin to use (e.g., "junit", "gcov", "custom")
- **enabled**: Whether the action should run (default: true)
- **config**: Plugin-specific configuration dict containing:
  - `command`: Shell command to execute
  - `working_directory`: Where to run the command
  - `output_directory`: Where results are saved
  - `report_pattern`: Glob pattern for result files
  - `timeout`: Execution timeout in seconds
  - `environment`: Optional environment variables
- **depends**: List of action names that must run before this action (dependency chain)
- **tags**: Tags for filtering (e.g., ["unit", "fast"], ["integration", "slow"])
- **metadata**: Custom metadata for tracking and reporting

#### 3. Dependencies (Draft Feature)

The `depends` field allows specifying action dependencies:

```json
{
    "name": "coverage",
    "depends": ["build", "unit-tests"],
    "..."
}
```

**Current Status**: The dependency field is parsed and validated but execution ordering based on dependencies is not yet implemented. Actions currently execute in the order they appear in the configuration.

**Planned**: Future versions will:
- Execute actions in dependency order
- Pass outputs from dependent actions
- Skip dependent actions if prerequisites fail
- Support parallel execution of independent actions

## Usage Examples

### Running All Actions in All Subprojects

```bash
qualix run --config qualix.json
```

### Running Specific Actions by Name

```bash
qualix run --action unit-tests --action integration-tests
```

### Filtering by Tags

```bash
qualix run --tag fast
qualix run --tag test --tag slow
```

### Dry Run (Preview Without Execution)

```bash
qualix run --dry-run
```

## Migration Guide

### From Legacy Plugin-Based Config

**Old Format:**
```json
{
    "repository": "my-project",
    "plugins": [
        {
            "name": "junit",
            "enabled": true,
            "config": {
                "command": "make test",
                "working_directory": ".",
                "output_directory": "test-results",
                "report_pattern": "*.xml"
            }
        }
    ]
}
```

**New Format:**
```json
{
    "repository": "my-project",
    "subprojects": {
        "main": {
            "name": "main",
            "actions": [
                {
                    "name": "unit-tests",
                    "plugin": "junit",
                    "enabled": true,
                    "config": {
                        "command": "make test",
                        "working_directory": ".",
                        "output_directory": "test-results",
                        "report_pattern": "*.xml"
                    },
                    "depends": []
                }
            ]
        }
    }
}
```

### From Action-Based Config (v1.x)

**Old Format:**
```json
{
    "actions": [
        {
            "name": "test",
            "type": "junit",
            "command": "...",
            "working_directory": "...",
            "...": "..."
        }
    ]
}
```

**New Format:**
```json
{
    "subprojects": {
        "default": {
            "name": "default",
            "actions": [
                {
                    "name": "test",
                    "plugin": "junit",
                    "config": {
                        "command": "...",
                        "working_directory": "...",
                        "...": "..."
                    }
                }
            ]
        }
    }
}
```

## Backward Compatibility

Qualix maintains backward compatibility with older configuration formats:

1. **Subproject-based** (v2.0+): Uses `subprojects` field
2. **Action-based** (v1.x): Uses `actions` field
3. **Plugin-based** (legacy): Uses `plugins` field

The system automatically detects which format is in use and processes accordingly.

## Real-World Example

See [`examples/qualix-subprojects.json`](examples/qualix-subprojects.json) for a complete example with multiple modules, dependencies, and various plugins.

## Plugin Configuration

Each plugin expects specific configuration fields in the `config` dictionary:

### JUnit Plugin
```json
{
    "command": "pytest --junitxml=results.xml",
    "working_directory": "./tests",
    "output_directory": "./test-results",
    "report_pattern": "*.xml",
    "timeout": 600
}
```

### Gcov Plugin
```json
{
    "command": "make coverage",
    "working_directory": "./src",
    "output_directory": "./coverage",
    "report_pattern": "coverage.json",
    "timeout": 3600
}
```

## Database Organization

Results from subproject-based configurations are stored with enhanced context:

- Collection name pattern: `{repository}_{subproject}_{plugin}`
- Each result includes:
  - `action_name`: The action that produced the result
  - `subproject`: The subproject/module name
  - `repository`: The repository name
  - `tags`: Tags from the action
  - Additional metadata from the action

## Future Enhancements

1. **Dependency Resolution**: Automatic execution ordering based on `depends`
2. **Output Passing**: Dependent actions can consume outputs from prerequisites
3. **Parallel Execution**: Independent actions run concurrently
4. **Failure Handling**: Skip dependent actions when prerequisites fail
5. **Cross-Subproject Dependencies**: Actions can depend on actions in other subprojects
