# Qualix

Qualix is a CLI-based quality and testing management tool that orchestrates testing workflows and aggregates test results, coverage reports, and other quality metrics into a centralized database.

## Features

- **Plugin Architecture**: Extensible system for adding new testing and quality analysis tools
- **Multi-Format Support**: Built-in parsers for JUnit XML and gcov JSON formats
- **Multi-Database Support**: SQL databases (PostgreSQL, MySQL, SQLite) via SQLAlchemy and NoSQL (MongoDB)
- **Configuration-Driven**: JSON-based configuration for repository-specific testing workflows
- **Custom Command Execution**: Run arbitrary shell commands with configurable working directories and output paths
- **Filtering**: Run specific subsets of configured tests
- **Aggregation**: Pydantic-based configuration aggregation from multiple plugins

## Installation

```bash
pip install -e .
```

### Development Installation

```bash
pip install -e ".[dev,docs]"
```

## Quick Start

### Basic Configuration

Create a `qualix.json` file in your repository:

```json
{
  "repository": "my-repo",
  "database": {
    "type": "sqlite",
    "connection_string": "sqlite:///qualix.db"
  },
  "plugins": [
    {
      "name": "junit",
      "config": {
        "test_command": "make test",
        "working_directory": ".",
        "output_directory": "test-results",
        "report_pattern": "*.xml"
      }
    },
    {
      "name": "coverage",
      "config": {
        "coverage_command": "make coverage",
        "working_directory": ".",
        "output_directory": "coverage",
        "report_pattern": "coverage.json"
      }
    }
  ]
}
```

### Running Tests

```bash
# Run all configured tests
qualix run --config qualix.json

# Run specific plugin
qualix run --config qualix.json --plugin junit

# Publish results
qualix publish --config qualix.json
```

## Architecture

### Core Components

- **CLI**: Typer-based command interface
- **Configuration**: Pydantic models for validation and aggregation
- **Database**: Abstract layer for SQL and NoSQL backends
- **Plugins**: Pluggable architecture for test orchestration and result parsing
- **Parsers**: Built-in parsers for common formats (JUnit, gcov)

### Plugin System

Plugins can:
- Execute custom test commands
- Parse test results and coverage reports
- Publish data to configured databases
- Provide filter capabilities

## Documentation

See [docs/](docs/) for detailed documentation.

## Contributing

See CONTRIBUTING.md for guidelines.

## License

MIT
