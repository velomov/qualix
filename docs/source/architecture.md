# Qualix Architecture

## Overview

Qualix is built with a modular, plugin-based architecture that allows for extensibility and flexibility in testing workflows.

## Core Components

### CLI Layer (`cli.py`)
- Built with Typer framework
- Provides command interface for users
- Handles user input and output formatting

### Configuration (`core/config.py`)
- Pydantic-based configuration models
- Supports multiple database backends
- Plugin configuration aggregation
- Validation and type checking

### Database Layer (`db/`)
- Abstract database interface
- SQL implementation via SQLAlchemy
- NoSQL implementation via PyMongo
- Context-managed connections

### Plugin System (`plugins/`)
- Base plugin class with common interface
- Plugin registry for discovery and instantiation
- Built-in parsers for JUnit and gcov formats
- Extensible for custom plugins

### Result Parsers (`plugins/parsers/`)
- JUnit XML parser for test results
- gcov JSON parser for coverage data
- Extensible parser architecture

## Data Flow

```
User Input
    ↓
CLI Command (Typer)
    ↓
Load Configuration (JSON)
    ↓
Initialize Database Connection
    ↓
Instantiate Plugins
    ↓
Execute Plugin Commands
    ↓
Parse Results
    ↓
Store in Database
    ↓
User Output
```

## Plugin Interface

All plugins implement the following interface:

- `plugin_type`: Identify plugin type
- `validate_config()`: Validate plugin configuration
- `execute()`: Run test/analysis command
- `parse_results()`: Parse command output
- `publish_results()`: Store results in database

## Configuration Structure

```json
{
  "repository": "project-name",
  "database": {
    "type": "sqlite|postgresql|mongodb",
    "connection_string": "..."
  },
  "plugins": [
    {
      "name": "junit",
      "enabled": true,
      "config": {
        "command": "pytest",
        "output_directory": "test-results",
        "report_pattern": "*.xml"
      }
    }
  ]
}
```

## Database Support

### SQL Databases (SQLAlchemy)
- SQLite (file-based, default)
- PostgreSQL
- MySQL
- Any SQLAlchemy-supported database

### NoSQL Databases
- MongoDB (document-based)

## Extensibility

### Adding Custom Plugins

1. Create a class inheriting from `Plugin`
2. Implement required methods
3. Register in plugin registry
4. Reference in configuration

### Adding Custom Parsers

1. Create parser inheriting from `Plugin`
2. Implement `parse_results()` method
3. Return list of dictionaries for storage

## Security Considerations

- Configuration files should not contain sensitive credentials
- Use environment variables or secure vaults for passwords
- Database connections should use appropriate authentication
- Results may contain sensitive test data
