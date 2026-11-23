# Contributing to Qualix

## Development setup

```bash
cd qualix
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,extensions]"
```

The `extensions` extra installs what the bundled plugins need (lizard, pydot, matplotlib). The
bundled plugins under `extensions/*/src` are part of the editable install and are registered
through `qualix.plugins` entry points, so `qualix plugins` lists them right away.

Tools: black and isort (formatting), flake8 (lint), mypy (types), pytest (tests).

```bash
make format          # black + isort on src/qualix
make lint            # flake8 + mypy on src/qualix
pytest -m unit       # fast tests
```

## Repository layout

```
src/qualix/
  api/            the plugin API: Parser, ReportType, Sink, Options, Context, RunContext,
                  TaskOutcome, QualixApp; parsers.py (FindingsParser, MetricsParser,
                  BuildDiagnosticsParser, DependencyGraphParser); records.py (record helpers)
  engine/         config.py (format v3, expansion), interp.py (${...}), run.py (select, Runner,
                  open_sinks, check, publish), executor.py (the only place that starts
                  processes), lock.py, cache.py, gates.py, plugins.py (loading), schema.py,
                  migrate.py / optimize.py (previous format -> v3)
  reports/        the shared data model: analysis.py, build.py, events.py, store.py (JSON/SQL history)
  std.py          built-in plugin: unit_test and coverage report types; store, records, summary sinks
  commands/       CLI command implementations
  cli.py          the `qualix` entry point
extensions/       one package per tool: qualix_junit, qualix_gcov, qualix_cppcheck, qualix_lizard,
                  qualix_gcc, qualix_graphviz, qualix_confluence (each has a README)
tests/
  unit/           one module at a time, no processes or databases (marker: unit)
  integration/    the engine end to end: commands, files, SQLite, CLI (marker: integration)
  data/           shared sample reports (junit, gcovr, plugins...)
  conftest.py     fixtures, e.g. `workspace` (writes a config, runs it, reads the history)
docs/             CONFIGURATION.md, PLUGIN_API.md, data models; docs/source for Sphinx
examples/         sample configurations (qualix.toml)
```

The engine never names a tool, report type or destination: everything tool-specific lives in a
plugin that only imports `qualix.api` (and the record helpers).

## Running tests

```bash
pytest -m unit                 # fast unit tests
pytest -m "not external"       # everything that needs no external service
pytest                         # all; external tests skip themselves when the service is down
make coverage                  # pytest with coverage, HTML report in htmlcov/
```

Tests under `tests/unit` and `tests/integration` are marked `unit` and `integration`
automatically. Tests that need an external service are marked `external`.

### PostgreSQL and MariaDB

```bash
docker compose up -d postgres mariadb
pytest -m external
```

`tests/integration/test_postgres.py` connects with `POSTGRES_HOST`, `POSTGRES_PORT`,
`POSTGRES_USER`, `POSTGRES_DB` and `POSTGRES_PASSWORD` (defaults: `localhost`, `5432`, `qualix`;
they may come from `qualix/.env`, which is never committed) and skips when the server is
unreachable or `psycopg` is not installed (`pip install -e ".[postgresql]"`). The store tests run
against a real server only when `QUALIX_TEST_POSTGRES_URL` / `QUALIX_TEST_MARIADB_URL` point at a
*dedicated test database*.

### Writing tests

* Parsers, record normalization, summaries and stores: unit tests calling the function directly
  with a file from `tests/data/`.
* Anything that runs tasks, writes files or uses the CLI: integration tests using the
  `workspace` fixture:

```python
def test_junit_task(workspace):
    path = workspace.config({
        "plugins": ["qualix_junit"],
        "sinks": {"history": {"use": "store", "target": "history.json"}},
        "tasks": {"test": {"parse": {"with": "junit", "files": "junit.xml"}}},
    })
    # ... write junit.xml under the workspace ...
    project, outcomes, runner = workspace.run(path)
    assert outcomes["test"].status == "success"
    assert workspace.events("history.json")[0]["report_type"] == "unit_test"
```

## Adding a parser, report type or sink

Read [docs/PLUGIN_API.md](docs/PLUGIN_API.md). In short:

1. Create `extensions/qualix_<tool>/` with `pyproject.toml`, `README.md` and
   `src/qualix_<tool>/__init__.py` defining `setup(app)`.
2. A parser subclasses `Parser`, or one of `FindingsParser`, `MetricsParser`,
   `BuildDiagnosticsParser`, `DependencyGraphParser` from `qualix.api` (implement
   `parse_report(path, options)`; path normalization, exclusions and thresholds are done for you).
   Options are a pydantic `Options` class; unknown keys are errors.
3. A new kind of data gets a `ReportType` with `summarize(records)`.
4. A destination is a `Sink` (`write(event, records)`, `close(outcomes)`).
5. Declare the entry point (`[project.entry-points."qualix.plugins"]`), add the package to the
   root `pyproject.toml` (packages, `extensions` extra, entry points), and add unit tests with a
   sample report in `tests/data/`.
6. Document the tool command that produces the report, the `parse:` options and where the data
   lands in the extension's README.

Plugins never run commands and never open the history store: the core runs the task's command,
and sinks receive the events.

## Documentation

User documentation is Markdown in `docs/` (start with `docs/CONFIGURATION.md`). Sphinx sources are
in `docs/source/`. When you change an option, update the extension README and run
`qualix schema` to check the generated schema.

## Pull request process

1. Create a feature branch: `git checkout -b feature/my-feature`
2. Make changes with tests
3. Run the checks:
   ```bash
   black src/qualix tests
   isort src/qualix tests
   flake8 src/qualix tests
   mypy src/qualix
   pytest -m "not external"
   ```
4. Submit a pull request with a description

## Code style

Follow PEP 8 with:
- Line length: 100 characters (black and isort are configured for it)
- Type hints for all functions
- Docstrings for modules, classes and public functions

### Docstring format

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
```

## Release process

1. Update the version in `src/qualix/version.py`
2. Update the changelog
3. Tag the release: `git tag vX.Y.Z`
4. Build and publish:
   ```bash
   python -m build
   python -m twine upload dist/*
   ```
