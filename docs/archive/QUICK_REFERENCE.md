# Qualix v2.0 Quick Reference

## Subproject Configuration Template

```json
{
    "repository": "your-project-name",
    "description": "Project description",
    "version": "2.0",
    "database": {
        "type": "sqlite",
        "connection_string": "sqlite:///qualix.db"
    },
    "subprojects": {
        "component-name": {
            "name": "component-name",
            "description": "Component description",
            "actions": [
                {
                    "name": "unique-action-name",
                    "plugin": "junit|gcov|custom",
                    "enabled": true,
                    "config": {
                        "command": "command to run",
                        "working_directory": "/path/to/work/dir",
                        "output_directory": "/path/to/output",
                        "report_pattern": "*.xml|*.json",
                        "timeout": 3600,
                        "environment": {}
                    },
                    "depends": ["other-action-name"],
                    "tags": ["tag1", "tag2"],
                    "metadata": {}
                }
            ],
            "metadata": {}
        }
    },
    "tags": {}
}
```

## Action Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `name` | string | ✓ | Unique action identifier |
| `plugin` | string | ✓ | Plugin to use (junit, gcov, custom) |
| `enabled` | boolean | | Enable/disable action (default: true) |
| `config` | object | ✓ | Plugin-specific configuration |
| `depends` | array | | List of prerequisite action names |
| `tags` | array | | Tags for filtering |
| `metadata` | object | | Custom metadata |

## Config Object Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `command` | string | ✓ | Shell command to execute |
| `working_directory` | string | ✓ | Directory to run command in |
| `output_directory` | string | ✓ | Where results are saved |
| `report_pattern` | string | ✓ | Glob pattern for result files |
| `timeout` | integer | | Timeout in seconds (default: 3600) |
| `environment` | object | | Environment variables |

## Common CLI Commands

```bash
# Run all actions
qualix run

# Use specific config file
qualix run --config path/to/config.json

# Dry run (preview without execution)
qualix run --dry-run

# Run specific actions
qualix run --action action-name-1 --action action-name-2

# Filter by tags
qualix run --tag unit --tag fast

# Combine filters
qualix run --action coverage --tag libhop --dry-run
```

## Plugin Types

### JUnit (Test Results)
```json
{
    "plugin": "junit",
    "config": {
        "command": "pytest --junitxml=results.xml",
        "report_pattern": "*.xml"
    }
}
```

### Gcov (Code Coverage)
```json
{
    "plugin": "gcov",
    "config": {
        "command": "make coverage",
        "report_pattern": "coverage.json"
    }
}
```

### Custom (Generic)
```json
{
    "plugin": "custom",
    "config": {
        "command": "any shell command",
        "report_pattern": "*.log"
    }
}
```

## Dependency Examples

### Simple Chain
```json
{
    "actions": [
        {"name": "build", "depends": []},
        {"name": "test", "depends": ["build"]},
        {"name": "coverage", "depends": ["test"]}
    ]
}
```

### Multiple Dependencies
```json
{
    "actions": [
        {"name": "build-lib", "depends": []},
        {"name": "build-app", "depends": []},
        {"name": "integration-test", "depends": ["build-lib", "build-app"]}
    ]
}
```

## Tags Examples

```json
{
    "tags": ["unit", "fast"],        // Quick unit tests
    "tags": ["integration", "slow"], // Slower integration tests
    "tags": ["coverage", "quality"], // Coverage analysis
    "tags": ["build"],               // Build steps
    "tags": ["python", "pytest"]     // Technology-specific
}
```

## Migration Checklist

- [ ] Create `subprojects` section
- [ ] Move each plugin/action into a subproject
- [ ] Change `type` to `plugin` in actions
- [ ] Move action fields into `config` object
- [ ] Add `depends` arrays where needed
- [ ] Add meaningful `tags` for filtering
- [ ] Test with `--dry-run`
- [ ] Update version to "2.0"

## Common Patterns

### Multi-Module C++ Project
```
libcore (build, unit-test, coverage)
  ↓ depends
libutils (build, unit-test)
  ↓ depends
app (build, integration-test)
```

### Python Project
```
package (lint, unit-test, coverage)
  ↓ depends
integration-tests (api-test, ui-test)
```

### Microservices
```
service-a (build, unit-test, deploy)
service-b (build, unit-test, deploy)
  ↓ both depend
integration-suite (e2e-tests)
```
