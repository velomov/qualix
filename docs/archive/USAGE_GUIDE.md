# Qualix Usage Guide

This guide provides comprehensive examples and patterns for using Qualix.

## Table of Contents

1. [Basic Setup](#basic-setup)
2. [Configuration](#configuration)
3. [Running Tests](#running-tests)
4. [Filtering Actions](#filtering-actions)
5. [Database Configuration](#database-configuration)
6. [Custom Plugins](#custom-plugins)
7. [CI/CD Integration](#cicd-integration)

## Basic Setup

### Installation

```bash
cd qualix
pip install -e .
```

### Verify Installation

```bash
qualix --help
qualix list-plugins
```

## Configuration

### Action-Based Configuration (Recommended)

Create a `qualix.json` file with action-based configuration:

```json
{
  "repository": "my-project",
  "database": {
    "type": "sqlite",
    "connection_string": "sqlite:///qualix.db"
  },
  "actions": [
    {
      "name": "unit-tests",
      "type": "junit",
      "command": "make test",
      "working_directory": ".",
      "output_directory": "test-results",
      "report_pattern": "**/*.xml",
      "tags": ["unit", "fast"]
    }
  ]
}
```

### Configuration Fields

#### Repository Section
- `repository`: Unique identifier for your project
- `description`: Optional project description
- `version`: Configuration schema version
- `tags`: Metadata tags for the entire repository

#### Database Section
- `type`: Database type (`sqlite`, `postgresql`, `mysql`, `mongodb`)
- `connection_string`: Database connection URI
- `timeout`: Connection timeout in seconds

#### Action Section
- `name`: **Required**. Unique action identifier
- `type`: **Required**. Plugin type (`junit`, `gcov`)
- `enabled`: Whether action is enabled (default: `true`)
- `command`: **Required**. Shell command to execute
- `working_directory`: Directory to run command in (default: `.`)
- `output_directory`: **Required**. Where to find result files
- `report_pattern`: **Required**. Glob pattern for result files
- `timeout`: Command timeout in seconds (default: 3600)
- `environment`: Environment variables to set
- `tags`: List of tags for filtering
- `metadata`: Additional custom metadata

## Running Tests

### Run All Actions

```bash
qualix run --config qualix.json
```

### Dry Run (Preview)

```bash
qualix run --config qualix.json --dry-run
```

### Validate Configuration

```bash
qualix validate --config qualix.json
```

## Filtering Actions

### Filter by Action Name

Run specific actions by name:

```bash
# Single action
qualix run --config qualix.json --action unit-tests-core

# Multiple actions
qualix run --config qualix.json --action unit-tests-core --action coverage-core
```

### Filter by Tags

Run actions with specific tags (OR logic):

```bash
# Run all actions tagged "fast"
qualix run --config qualix.json --tag fast

# Run actions tagged "unit" OR "integration"
qualix run --config qualix.json --tag unit --tag integration

# Combine tags and names
qualix run --config qualix.json --tag fast --action unit-tests-api
```

### Common Tag Patterns

- **By speed**: `fast`, `slow`
- **By type**: `unit`, `integration`, `e2e`, `coverage`
- **By component**: `core`, `api`, `ui`, `db`
- **By priority**: `high`, `medium`, `low`
- **By environment**: `local`, `ci`, `staging`

## Database Configuration

### SQLite (Development)

```json
{
  "database": {
    "type": "sqlite",
    "connection_string": "sqlite:///qualix.db"
  }
}
```

### PostgreSQL (Production)

```json
{
  "database": {
    "type": "postgresql",
    "connection_string": "postgresql://user:password@localhost:5432/qualix",
    "username": "qualix_user",
    "password": "secret",
    "timeout": 30
  }
}
```

### MongoDB (NoSQL)

```json
{
  "database": {
    "type": "mongodb",
    "connection_string": "mongodb://localhost:27017/qualix",
    "timeout": 30
  }
}
```

### MySQL

```json
{
  "database": {
    "type": "mysql",
    "connection_string": "mysql://user:password@localhost:3306/qualix"
  }
}
```

## Example Use Cases

### Multi-Module Project

```json
{
  "repository": "multi-module-app",
  "actions": [
    {
      "name": "tests-module-a",
      "type": "junit",
      "command": "cd module-a && make test",
      "output_directory": "module-a/test-results",
      "report_pattern": "*.xml",
      "tags": ["module-a", "unit"]
    },
    {
      "name": "tests-module-b",
      "type": "junit",
      "command": "cd module-b && make test",
      "output_directory": "module-b/test-results",
      "report_pattern": "*.xml",
      "tags": ["module-b", "unit"]
    }
  ]
}
```

Run only module-a tests:
```bash
qualix run --config qualix.json --action tests-module-a
```

### CMake Project

```json
{
  "repository": "cmake-project",
  "actions": [
    {
      "name": "unit-tests",
      "type": "junit",
      "command": "cmake --build build --target test",
      "working_directory": ".",
      "output_directory": "build/Testing",
      "report_pattern": "**/*.xml",
      "tags": ["unit"]
    },
    {
      "name": "coverage",
      "type": "gcov",
      "command": "cmake --build build --target coverage",
      "output_directory": "build/coverage",
      "report_pattern": "coverage.json",
      "tags": ["coverage"]
    }
  ]
}
```

### Python Project with pytest

```json
{
  "repository": "python-app",
  "actions": [
    {
      "name": "unit-tests",
      "type": "junit",
      "command": "pytest tests/unit --junitxml=test-results/junit.xml",
      "output_directory": "test-results",
      "report_pattern": "junit.xml",
      "tags": ["unit", "fast"]
    },
    {
      "name": "integration-tests",
      "type": "junit",
      "command": "pytest tests/integration --junitxml=test-results/integration.xml",
      "output_directory": "test-results",
      "report_pattern": "integration.xml",
      "tags": ["integration", "slow"]
    },
    {
      "name": "coverage",
      "type": "gcov",
      "command": "pytest --cov=src --cov-report=json",
      "output_directory": ".",
      "report_pattern": "coverage.json",
      "tags": ["coverage"]
    }
  ]
}
```

## Querying Results

### Query Database

```bash
qualix query --config qualix.json --collection my-project_junit --limit 20
```

## CI/CD Integration

### GitHub Actions Example

```yaml
name: Quality Checks

on: [push, pull_request]

jobs:
  quality:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v2

      - name: Setup Python
        uses: actions/setup-python@v2
        with:
          python-version: '3.10'

      - name: Install Qualix
        run: |
          # install Qualix from a clone of the repository (it is not on PyPI)

      - name: Run Fast Tests
        run: qualix run --config qualix.json --tag fast

      - name: Run All Tests (on main)
        if: github.ref == 'refs/heads/main'
        run: qualix run --config qualix.json
```

### GitLab CI Example

```yaml
quality:
  stage: test
  script:
    # install Qualix from a clone of the repository (it is not on PyPI)
    - qualix validate --config qualix.json
    - qualix run --config qualix.json --tag unit
  artifacts:
    when: always
    paths:
      - test-results/
      - coverage/
```

### Jenkins Example

```groovy
pipeline {
    agent any
    stages {
        stage('Quality Checks') {
            steps {
                // install Qualix from a clone of the repository (it is not on PyPI)
                sh 'qualix run --config qualix.json'
            }
        }
    }
}
```

## Advanced Patterns

### Environment-Specific Configuration

Use environment variables in commands:

```json
{
  "actions": [
    {
      "name": "tests",
      "command": "make test",
      "environment": {
        "TEST_ENV": "ci",
        "DATABASE_URL": "sqlite:///test.db"
      }
    }
  ]
}
```

### Conditional Execution

Use tags to create execution profiles:

```bash
# Quick checks (pre-commit)
qualix run --tag fast

# Full test suite (CI)
qualix run --tag unit --tag integration

# Coverage only
qualix run --tag coverage
```

### Custom Metadata

Add custom fields to track additional information:

```json
{
  "actions": [
    {
      "name": "unit-tests",
      "metadata": {
        "owner": "team-backend",
        "jira_ticket": "QUAL-123",
        "critical": true
      }
    }
  ]
}
```

## Troubleshooting

### Validate Configuration

```bash
qualix validate --config qualix.json
```

### Dry Run

```bash
qualix run --config qualix.json --dry-run
```

### Check Available Plugins

```bash
qualix list-plugins
```

### Common Issues

1. **Command not found**: Ensure working_directory is correct
2. **No results parsed**: Check report_pattern matches your output files
3. **Database connection failed**: Verify connection_string and database is running
4. **Timeout**: Increase timeout value in action configuration

## Best Practices

1. **Use tags extensively** for flexible filtering
2. **Keep actions focused** - one action per module/component
3. **Use descriptive names** - include component and test type
4. **Set appropriate timeouts** - avoid unnecessarily long waits
5. **Enable only active tests** - disable experimental or flaky tests
6. **Use metadata** for tracking ownership and priority
7. **Start with dry-run** when testing new configurations
8. **Use SQLite for development**, PostgreSQL/MongoDB for production

## See Also

- [Configuration Examples](../examples/)
- [Plugin Development Guide](plugin-development.md)
- [API Reference](api-reference.md)
