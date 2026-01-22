# Contributing to Qualix

## Development Setup

### 1. Clone and Setup

```bash
cd qualix
pip install -e ".[dev,docs]"
```

### 2. Development Tools

- **Code formatting**: black
- **Import sorting**: isort
- **Linting**: flake8
- **Type checking**: mypy
- **Testing**: pytest

### 3. Code Quality Checks

```bash
# Format code
black src/qualix

# Sort imports
isort src/qualix

# Lint
flake8 src/qualix

# Type check
mypy src/qualix

# Run tests
pytest
```

## Creating a Custom Plugin

### 1. Create Plugin Class

```python
from qualix.plugins.base import Plugin
from typing import Any, Dict, List

class MyCustomPlugin(Plugin):
    @property
    def plugin_type(self) -> str:
        return "my_plugin"

    def validate_config(self) -> bool:
        # Validate required config keys
        return True

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        # Execute your command/logic
        return {"status": "success"}

    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        # Parse results from output_dir
        return []
```

### 2. Register Plugin

```python
from qualix.plugins.base import get_plugin_registry

registry = get_plugin_registry()
registry.register("my_plugin", MyCustomPlugin)
```

### 3. Use in Configuration

```json
{
  "plugins": [
    {
      "name": "my_plugin",
      "enabled": true,
      "config": {
        "command": "your-command",
        "output_directory": "output"
      }
    }
  ]
}
```

## Creating a Custom Parser

Parsers are plugins that focus on result parsing:

```python
from qualix.plugins.base import Plugin
from typing import Any, Dict, List
import glob
import json

class MyParser(Plugin):
    @property
    def plugin_type(self) -> str:
        return "my_parser"

    def validate_config(self) -> bool:
        return "report_pattern" in self.config

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        # Can be a no-op if only parsing
        return {"status": "skip"}

    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        pattern = self.config.get("report_pattern", "*.json")
        results = []

        for file in glob.glob(f"{output_dir}/{pattern}"):
            with open(file) as f:
                data = json.load(f)
                # Parse and transform data
                results.append({"type": "my_parser", "data": data})

        return results
```

## Project Structure

```
qualix/
├── src/qualix/
│   ├── __init__.py
│   ├── cli.py                 # Main CLI application
│   ├── commands/              # CLI commands
│   ├── core/
│   │   └── config.py          # Pydantic models
│   ├── db/
│   │   ├── abstract.py        # Database interface
│   │   ├── sql.py             # SQLAlchemy implementation
│   │   ├── mongodb.py         # MongoDB implementation
│   │   └── manager.py         # Database factory
│   ├── plugins/
│   │   ├── base.py            # Plugin base class
│   │   ├── parsers/
│   │   │   ├── junit.py       # JUnit parser
│   │   │   └── gcov.py        # gcov parser
│   ├── services/              # Business logic
│   └── utils/
│       └── utils.py           # Utilities
├── tests/                      # Test files
├── docs/
│   ├── source/
│   └── build/
├── examples/                   # Example configs
├── pyproject.toml
├── README.md
└── requirements.txt
```

## Testing

### Writing Tests

```python
import pytest
from qualix.plugins.parsers.junit import JunitParser

def test_junit_parser_valid_config():
    config = {
        "command": "pytest",
        "working_directory": ".",
        "output_directory": "results",
        "report_pattern": "*.xml"
    }
    parser = JunitParser("junit", config)
    assert parser.validate_config()

def test_junit_parser_execution(tmp_path):
    parser = JunitParser("junit", {...})
    result = parser.execute(".", str(tmp_path))
    assert result["status"] in ["success", "failed", "error"]
```

### Running Tests

```bash
# All tests
pytest

# Specific test
pytest tests/test_parser.py::test_junit_parser_valid_config

# With coverage
pytest --cov=qualix --cov-report=html
```

## Documentation

### Adding Documentation

1. Create `.md` or `.rst` file in `docs/source/`
2. Update navigation in appropriate index file
3. Build documentation:

```bash
cd docs
make html
open build/html/index.html
```

## Pull Request Process

1. Fork the repository
2. Create feature branch: `git checkout -b feature/my-feature`
3. Make changes with proper tests
4. Run quality checks:
   ```bash
   black src/qualix tests
   isort src/qualix tests
   flake8 src/qualix tests
   mypy src/qualix
   pytest
   ```
5. Commit and push
6. Submit pull request with description

## Code Style

### Python Style Guide

Follow PEP 8 with:
- Line length: 100 characters (enforced by black)
- Type hints for all functions
- Docstrings for all modules, classes, and functions

### Docstring Format

```python
def my_function(arg1: str, arg2: int) -> bool:
    """Short description.

    Longer description if needed.

    Args:
        arg1: Description of arg1
        arg2: Description of arg2

    Returns:
        Description of return value

    Raises:
        ValueError: When something goes wrong
    """
    pass
```

## Release Process

1. Update version in `src/qualix/__init__.py`
2. Update CHANGELOG
3. Tag release: `git tag v0.2.0`
4. Build and publish:
   ```bash
   python -m build
   python -m twine upload dist/*
   ```

## Support

For questions or issues:
- Open a GitHub issue
- Check existing issues first
- Provide minimal reproduction case
