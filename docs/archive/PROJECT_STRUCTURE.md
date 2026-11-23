# Qualix - Project Structure Overview

## Complete Directory Layout

```
qualix/
├── src/qualix/                 # Main package source code
│   ├── __init__.py             # Package initialization
│   ├── cli.py                  # Main CLI application (Typer-based)
│   ├── version.py              # Version information
│   ├── exceptions.py           # Custom exceptions
│   │
│   ├── commands/               # CLI command modules (extensible)
│   │   └── __init__.py
│   │
│   ├── core/                   # Core configuration and models
│   │   ├── __init__.py
│   │   └── config.py           # Pydantic configuration models
│   │                            #   - DatabaseConfig
│   │                            #   - TestExecutionConfig
│   │                            #   - PluginConfig
│   │                            #   - RepositoryConfig
│   │                            #   - QualixConfig
│   │
│   ├── db/                     # Database abstraction layer
│   │   ├── __init__.py
│   │   ├── abstract.py         # DatabaseConnection base class
│   │   ├── sql.py              # SQLAlchemy implementation
│   │   │                        #   SQLite, PostgreSQL, MySQL
│   │   ├── mongodb.py          # MongoDB implementation
│   │   └── manager.py          # DatabaseManager factory
│   │
│   ├── plugins/                # Plugin system
│   │   ├── __init__.py
│   │   ├── base.py             # Plugin base class
│   │   │                        # - Plugin abstract class
│   │   │                        # - PluginRegistry
│   │   │                        # - get_plugin_registry()
│   │   │
│   │   └── parsers/            # Result parsers
│   │       ├── __init__.py
│   │       ├── junit.py        # JUnit XML parser
│   │       │                    #   Parses test results
│   │       │                    #   Returns: test cases, suites, status
│   │       └── gcov.py         # gcov JSON parser
│   │                            #   Parses coverage data
│   │                            #   Returns: file coverage, line rates
│   │
│   ├── services/               # Business logic services
│   │   └── __init__.py
│   │
│   └── utils/                  # Utility functions
│       ├── __init__.py
│       └── utils.py            # Helper functions
│                                #   - load_config()
│                                #   - save_config()
│                                #   - create_output_dir()
│
├── tests/                      # Test suite
│   ├── __init__.py
│   └── test_config.py          # Configuration tests
│                                # - TestConfiguration
│                                # - TestJunitParser
│
├── docs/                       # Documentation
│   ├── Makefile                # Sphinx build automation
│   ├── make.bat                # Windows build script
│   ├── source/
│   │   ├── conf.py             # Sphinx configuration
│   │   ├── index.rst           # Documentation index
│   │   ├── architecture.md     # Architecture documentation
│   │   └── guide.md            # User guide
│   └── build/                  # Generated documentation
│       └── html/               # HTML output
│
├── examples/                   # Example configurations
│   ├── qualix-sample.json      # Basic SQLite example
│   ├── qualix-mongodb.json     # MongoDB example
│   └── qualix-postgresql.json  # PostgreSQL example
│
├── Makefile                    # Development tasks
├── pyproject.toml              # Project metadata & dependencies
├── requirements.txt            # Runtime dependencies
├── README.md                   # Project README
├── LICENSE                     # MIT License
├── CONTRIBUTING.md             # Contribution guidelines
├── EXAMPLES.md                 # Detailed examples
└── .gitignore                  # Git ignore rules
```

## Key Components

### CLI Module (`cli.py`)
- **Command: run** - Execute configured tests/quality checks
- **Command: query** - Query results from database
- **Command: validate** - Validate configuration files
- **Command: list-plugins** - List available plugins

### Configuration System (`core/config.py`)
Pydantic models for:
- Database configuration (SQLite, PostgreSQL, MySQL, MongoDB)
- Test execution parameters
- Plugin configuration
- Repository-level settings

### Database Layer (`db/`)
**Abstract Interface:**
- `insert()` / `insert_many()`
- `find()` / `find_one()`
- `update()` / `delete()`
- `aggregate()` / `create_indexes()`

**Implementations:**
- **SQL**: SQLAlchemy wrapper for SQL databases
- **MongoDB**: PyMongo-based MongoDB client

### Plugin System (`plugins/`)
**Base Plugin Class:**
- `plugin_type` - Plugin identifier
- `validate_config()` - Configuration validation
- `execute()` - Run command/logic
- `parse_results()` - Parse output files
- `publish_results()` - Save to database

**Built-in Parsers:**
- **JUnit**: XML test result parsing
- **gcov**: JSON code coverage parsing

### Utility Functions (`utils/`)
- Configuration I/O
- Directory creation
- File operations

## Data Flow

```
User Command
    ↓
CLI Typer App (cli.py)
    ↓
Load Configuration (core/config.py)
    ↓
Validate Pydantic Model
    ↓
Create DB Connection (db/manager.py)
    ↓
For Each Plugin:
    ├─ Instantiate Plugin (plugins/base.py)
    ├─ Validate Config
    ├─ Execute Command (subprocess)
    ├─ Parse Results (plugins/parsers/*.py)
    ├─ Publish to DB (db/*.py)
    └─ Return Results
    ↓
Display Results (CLI Table)
```

## Extensibility Points

### 1. Custom Plugins
Inherit from `Plugin` class and implement interface
```python
class CustomPlugin(Plugin):
    @property
    def plugin_type(self) -> str:
        return "custom"
    
    def validate_config(self) -> bool: ...
    def execute(self, ...) -> Dict: ...
    def parse_results(self, ...) -> List: ...
```

### 2. Custom Parsers
Specialized plugins for parsing custom formats

### 3. Database Backends
Implement `DatabaseConnection` abstract class

### 4. Additional Commands
Add methods to CLI app or create command modules

## Dependencies

### Core
- **typer** - CLI framework
- **pydantic** - Configuration validation
- **rich** - Terminal output formatting

### Database
- **sqlalchemy** - SQL database abstraction
- **pymongo** - MongoDB driver

### Development
- **pytest** - Testing framework
- **black** - Code formatter
- **isort** - Import sorter
- **flake8** - Linter
- **mypy** - Type checker

### Documentation
- **sphinx** - Documentation generator
- **sphinx-rtd-theme** - ReadTheDocs theme

## Configuration Examples

### Minimal
```json
{
  "repository": "my-project",
  "plugins": [{
    "name": "junit",
    "config": {
      "command": "pytest",
      "output_directory": "results",
      "report_pattern": "*.xml"
    }
  }]
}
```

### Complete
```json
{
  "repository": "my-project",
  "database": {
    "type": "postgresql",
    "connection_string": "postgresql://user:pass@host/db"
  },
  "plugins": [
    {
      "name": "junit",
      "enabled": true,
      "config": {
        "command": "pytest --junit-xml=results.xml",
        "working_directory": ".",
        "output_directory": ".",
        "report_pattern": "results.xml",
        "timeout": 600,
        "environment": {"PYTHONUNBUFFERED": "1"}
      }
    }
  ],
  "tags": {"team": "qa"}
}
```

## Installation & Setup

### Development
```bash
cd qualix
pip install -e ".[dev,docs]"
make install-dev
```

### Usage
```bash
qualix validate --config qualix.json
qualix run --config qualix.json
qualix query --config qualix.json --collection my-project_junit
```

## Testing

```bash
pytest                           # Run all tests
pytest --cov=qualix             # With coverage
make lint                        # Code quality checks
make format                      # Auto-format code
```

## Documentation

```bash
cd docs
make html                        # Build HTML docs
open build/html/index.html       # View docs
```

## Future Enhancement Areas

1. **More Parsers**: Coverage.py, Cobertura, SonarQube, etc.
2. **Web UI**: Dashboard for viewing results
3. **Notifications**: Email, Slack, webhooks
4. **Report Generation**: PDF, HTML reports
5. **Metrics Dashboard**: Trend analysis
6. **Custom Rules**: Pass/fail criteria
7. **Result Comparison**: Historical analysis
8. **Distributed Execution**: Run tests on multiple machines
