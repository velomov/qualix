# Qualix

Qualix is a CLI-based quality and testing management tool that orchestrates testing workflows and aggregates test results, coverage reports, and other quality metrics into a centralized database.

## Quick start

Qualix runs **tasks**: any command (make, cmake, cargo, pytest, npm, scripts, CI builds) plus the
report files it leaves behind. It never runs a test framework or analyzer itself, and it assumes
no build system or directory layout.

```toml
# qualix.toml
project = "acme"

[sinks.history]
use = "store"
target = ".qualix/history.json"          # or a SQL URL: "${env:QUALIX_REPORT_DB}"

[components.backend]
path = "services/backend"
tasks.test = { run = "pytest --junitxml=${out}/junit.xml", ok_exit_codes = [0, 1], parse = { with = "junit", files = "${out}/junit.xml" } }

[components.engine]
path = "engine"
tasks.build = { run = "cargo build" }
```

```bash
qualix init                # commented starter file
qualix check               # validate config, plugin options and sinks
qualix run --dry-run       # the plan, fully resolved
qualix run backend -j 4    # a component; selectors: comp:task, task name, globs ('*:test'), -t tag
qualix parse '*:test'      # re-read existing reports without re-running commands
qualix show backend:test   # one task after templates/variables/profiles
qualix plugins             # parsers, sinks, report types available
```

- [Configuration reference](docs/CONFIGURATION.md): templates, variables, profiles, includes and sinks
- [Writing plugins](docs/PLUGIN_API.md): parsers, report types and sinks with `qualix.api`
- [Polyglot example](examples/qualix.toml): CMake, Makefile, Python, Rust and parse-only components
- Existing `qualix.json` files (repository/subprojects) still run. Convert them with
  `qualix migrate qualix.json -o qualix.toml`.

The sections below describe the previous JSON format.

## Features

- **Plugin Architecture**: Extensible system for adding new testing and quality analysis tools
- **Multi-Format Support**: Built-in parsers for JUnit XML and gcov JSON formats
- **Static Analysis & Complexity**: cppcheck and lizard extensions writing into shared,
  tool-independent tables for BI tools ([data model](docs/ANALYSIS_DATA_MODEL.md))
- **Build Results**: GCC diagnostics and module dependency graphs (DOT, e.g. `cmake --graphviz`)
  in shared, tool-independent tables ([data model](docs/BUILD_DATA_MODEL.md))
- **Multi-Database Support**: SQL databases (PostgreSQL, MySQL, SQLite) via SQLAlchemy and NoSQL (MongoDB)
- **Configuration-Driven**: JSON-based configuration for repository-specific testing workflows
- **Custom Command Execution**: Run arbitrary shell commands with configurable working directories and output paths
- **Filtering**: Run specific subsets of configured tests
- **Aggregation**: Pydantic-based configuration aggregation from multiple plugins

## Installation

```bash
pip install -e .
```

For a non-editable installation, use `pip install .`. Both forms install the
core package and the bundled `qualix_junit`, `qualix_gcov`, `qualix_custom`,
`qualix_confluence`, `qualix_cppcheck`, `qualix_lizard`, `qualix_gcc` and `qualix_graphviz`
packages from `extensions/`. No separate plugin installation or `PYTHONPATH`
configuration is needed.

Verify the installation with:

```bash
qualix list-plugins
```

Extensions remain independent Python packages with their own `pyproject.toml`
files, ready to move into separate repositories later. While bundled, their
code is included in the Qualix distribution rather than installed as separate
pip distributions.

Installing an extension makes it available; workflows still select extensions
explicitly in their JSON configuration:

```json
{
  "extensions": ["qualix_junit", "qualix_gcov", "qualix_custom"]
}
```

For native Confluence status dashboards and daily component history, see the
[Confluence extension](extensions/qualix_confluence/README.md).

### Shared Python extension configuration

Workflows remain JSON-based. To opt into Sphinx-style shared settings, add
`"extension_config_file": "qualix_conf.py"` to your JSON. This path is resolved
relative to the JSON file, not the current directory. The file is executed as
Python, so use only trusted configuration files. No Python file is auto-discovered.
Run, validate, query and test-db commands all use this loader.

```python
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)

confluence_server_url = "https://example.atlassian.net/wiki"
confluence_space_key = "QA"
confluence_parent_page_id = "123456"
confluence_server_user = os.getenv("CONFLUENCE_USER")
confluence_api_token = os.getenv("CONFLUENCE_API_TOKEN")
```

Every extension receives all public configuration variables through
`self.extension_settings`, a read-only runtime mapping. Imported modules,
functions, classes and underscore-prefixed names are excluded. Extensions select
and validate only their own variables; the loader does not filter by prefix.
The Confluence extension recognizes `confluence_<option>` for each of its options,
then applies the action's JSON `config` as overrides. Settings stay private to
runtime: model/JSON serialization and saving the workflow do not include them.
The old `extension_config` dictionary is rejected with a migration message.
Missing or invalid Python configuration fails explicitly. Shared settings apply
to both subproject and legacy action lists.
Preview/dry-run and validation also execute the explicitly selected Python file.
Dry-run displays raw workflow settings; extensions resolve shared options at run time.
The GUI continues editing raw JSON, preserving the file reference; CLI loading
resolves shared settings when executing.

Credentials should be read with `os.getenv(...)` or `os.environ[...]`, not
hard-coded in Python or JSON. A local `.env` can set `CONFLUENCE_USER` and `CONFLUENCE_API_TOKEN`;
keep it git-ignored and provide only a placeholder `.env.example` in source control.
The example preserves existing environment values over `.env` values.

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

### Running subprojects in parallel

```bash
qualix run --config qualix.json --jobs 6      # or "jobs": 6 at the top of qualix.json
```

Up to `--jobs` subprojects (components) run at the same time. The actions of one subproject
still run in order, so `depends` and build → test → coverage chains keep working. Commands and
report parsing run concurrently; writes to the result database, results file and report stores
are serialized, and each action's output is printed as one block when it finishes.

A subproject that must wait for all others, such as publishing, sets `"parallel": false`. It
runs after the parallel ones. The default, `--jobs 1`, keeps the sequential order of the
configuration.

Mind the total load: an action whose command is itself multi-threaded (e.g. `cppcheck -j 4`)
uses that many cores per job.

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
