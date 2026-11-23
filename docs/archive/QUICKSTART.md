# Qualix Quick Start

## 30-Second Setup

### 1. Install

```bash
cd /home/dev/wkspace/qualix
pip install -e .
```

### 2. Create Configuration

Create `my-qualix.json`:

```json
{
  "repository": "my-project",
  "database": {
    "type": "sqlite",
    "connection_string": "sqlite:///qualix.db"
  },
  "plugins": [
    {
      "name": "junit",
      "enabled": true,
      "config": {
        "command": "pytest --junit-xml=results.xml",
        "working_directory": ".",
        "output_directory": ".",
        "report_pattern": "results.xml"
      }
    }
  ]
}
```

### 3. Validate

```bash
qualix validate --config my-qualix.json
```

### 4. Run

```bash
qualix run --config my-qualix.json
```

### 5. Query

```bash
qualix query --config my-qualix.json --collection my-project_junit
```

## What's Included

✅ **CLI Application** - Typer-based with 4 main commands
✅ **Configuration System** - Pydantic models with validation
✅ **Database Support** - SQL (SQLite/PostgreSQL/MySQL) + MongoDB
✅ **Plugin Architecture** - Extensible plugin system
✅ **Built-in Parsers** - JUnit XML and gcov JSON
✅ **Documentation** - Complete guides and examples
✅ **Examples** - 3 ready-to-use configuration templates
✅ **Tests** - Basic test suite with pytest

## Key Commands

```bash
# List available plugins
qualix list-plugins

# Validate configuration
qualix validate --config qualix.json

# Run all configured tests/checks
qualix run --config qualix.json

# Run specific plugin only
qualix run --config qualix.json --plugin junit

# Override output directory
qualix run --config qualix.json --output custom-output

# Query database results
qualix query --config qualix.json --collection my-project_junit --limit 50
```

## Directory Structure

```
qualix/
├── src/qualix/              # Main package
│   ├── cli.py               # CLI application
│   ├── core/                # Configuration models
│   ├── db/                  # Database layer
│   ├── plugins/             # Plugin system
│   │   └── parsers/         # Built-in parsers
│   └── utils/               # Utilities
├── examples/                # Example configs
├── docs/                    # Documentation
├── tests/                   # Test suite
└── Makefile                 # Development tasks
```

## Configuration Template

```json
{
  "repository": "project-name",
  "description": "Project description",
  "version": "1.0",
  "database": {
    "type": "sqlite|postgresql|mysql|mongodb",
    "connection_string": "...",
    "timeout": 30
  },
  "plugins": [
    {
      "name": "plugin-name",
      "enabled": true,
      "config": {
        "command": "your-command",
        "working_directory": ".",
        "output_directory": "output",
        "report_pattern": "*.xml",
        "timeout": 3600,
        "environment": {}
      }
    }
  ],
  "tags": {
    "key": "value"
  }
}
```

## Creating a Custom Plugin

```python
from qualix.plugins.base import Plugin, get_plugin_registry
from typing import Any, Dict, List

class MyPlugin(Plugin):
    @property
    def plugin_type(self) -> str:
        return "my_plugin"
    
    def validate_config(self) -> bool:
        return "command" in self.config
    
    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        # Run your command/logic
        return {"status": "success"}
    
    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        # Parse and return results
        return []

# Register plugin
registry = get_plugin_registry()
registry.register("my_plugin", MyPlugin)
```

## Development

```bash
# Install with dev dependencies
pip install -e ".[dev,docs]"

# Run tests
pytest

# Format code
black src/qualix
isort src/qualix

# Lint
flake8 src/qualix
mypy src/qualix

# Build docs
cd docs && make html
```

## Examples

### Run pytest with JUnit output
```json
{
  "command": "pytest --junit-xml=results.xml -v",
  "output_directory": ".",
  "report_pattern": "results.xml"
}
```

### Run make tests
```json
{
  "command": "make test",
  "output_directory": "build",
  "report_pattern": "test-results.xml"
}
```

### CMake with tests
```json
{
  "command": "cmake --build . --target test",
  "working_directory": "build",
  "output_directory": "test-results",
  "report_pattern": "*.xml"
}
```

### Code coverage with gcov
```json
{
  "command": "gcovr --json --output=coverage.json",
  "output_directory": ".",
  "report_pattern": "coverage.json"
}
```

## Next Steps

1. **Read** [PROJECT_STRUCTURE.md](PROJECT_STRUCTURE.md) for detailed architecture
2. **Explore** [examples/](examples/) for configuration templates
3. **Check** [CONTRIBUTING.md](CONTRIBUTING.md) to extend Qualix
4. **See** [EXAMPLES.md](EXAMPLES.md) for real-world use cases
5. **Review** [docs/](docs/) for full documentation

## Support

- Check [README.md](README.md) for full documentation
- See [EXAMPLES.md](EXAMPLES.md) for detailed examples
- Review [CONTRIBUTING.md](CONTRIBUTING.md) for development guide
