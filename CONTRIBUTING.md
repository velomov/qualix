# Contributing to Qualix

## Development setup

```bash
cd qualix                                   # the repository
python -m venv .venv && . .venv/bin/activate
make install                                # every package, editable, with test tools
make frontend                               # optional: build the web UI
```

`make install` installs `qualix-core`, every plugin, `qualix-cli` (the `qualix` command) and
`qualix-web` in editable mode **in one pip call**: they depend on each other by version
(`qualix==0.3.*` needs `qualix-core==0.3.*`), and pip resolves those from the local folders
only when they are installed together.

Tools: ruff (lint and formatting, configured in `ruff.toml`), mypy (types, `mypy.ini`),
pytest (tests), pre-commit (git hooks).

```bash
make hooks           # once: run ruff and the file checks on every commit
make format          # ruff: fix what can be fixed, then format
make lint            # ruff: lint and formatting check, changes nothing
make typecheck       # mypy on every package
make test            # every suite: core, cli, web, frontend
make check           # everything CI checks: lint, types, versions, all tests
```

## Continuous integration

GitHub Actions runs `.github/workflows/ci.yml` on every pull request and every push to `main`:

| Job | Checks |
|-----|--------|
| Lint and format | `ruff check`, `ruff format --check` |
| Types | `mypy` on every package |
| qualix-core | tests on Python 3.9 to 3.14, with real PostgreSQL and MariaDB services |
| qualix CLI | tests on Python 3.9, 3.12 and 3.14, then the demo project runs through the `qualix` command |
| qualix-web backend / frontend | pytest; TypeScript typecheck, ESLint, Vitest, production build |
| VS Code extension | TypeScript typecheck, ESLint, unit tests (`node --test`), `.vsix` package |
| Build packages | versions aligned (`dev/check_versions.py`), wheels and sdists build, `twine check` |
| Documentation | the Sphinx site builds without warnings (`make docs`) |
| Docker image | the image builds, starts on the demo project and answers `/readyz` |
| CI passed | succeeds only when every job above did: the one check to require on `main` |

`ruff` and `mypy` versions are pinned in the workflow (`RUFF_VERSION`, `MYPY_VERSION`) and in
`.pre-commit-config.yaml`; upgrade them together, on purpose. `.github/workflows/security.yml`
audits the Python and npm dependencies for known vulnerabilities every Monday (or on demand),
and Dependabot proposes dependency and action updates weekly. Two more workflows are advisory
and never block a merge: `codeql.yml` (static analysis, on pull requests and weekly) and
`scorecard.yml` (OpenSSF Scorecard, on `main` and weekly).

On `main`, the advisory `README badges` job reads the reports of the test jobs (`dev/badges.py`) and
writes the test pass rate, the coverage and the tested Linux versions to the `badges` branch, where
shields.io reads them. The Python and database badges are static text in the README: change them
when you change the test matrix.

Actions are pinned to a commit SHA with the version in a comment
(`uses: actions/checkout@<sha> # v7.0.1`); Dependabot updates both. A checkout that does not push
sets `persist-credentials: false`. Report vulnerabilities as described in
[SECURITY.md](SECURITY.md), not in issues.

## Repository layout

One repository, several distributions released together with the same version:

```
qualix-core/      distribution qualix-core, import qualix: the library (no console, no tools)
  src/qualix/
    api/          the plugin API: Parser, ReportType, Sink, Options, ui(), Context, RunContext,
                  TaskOutcome, QualixApp; parsers.py (FindingsParser, MetricsParser,
                  BuildDiagnosticsParser, DependencyGraphParser); records.py (record helpers)
    engine/       config.py (format v3, expansion), interp.py (${...}), run.py (select, plan,
                  Runner, open_sinks, check), executor.py (the only place that starts
                  processes), session.py (a whole run: prepare/execute/publish),
                  documents.py (JSON documents for front ends), protocol.py (CLI protocol v1),
                  lock.py, cache.py, gates.py, plugins.py, schema.py, migrate.py, optimize.py
    reports/      the shared data model: analysis.py, build.py, events.py, store.py
    std.py        built-in plugin: report types; store, records, summary sinks
  tests/          unit/ and integration/ (engine, plugins, stores), data/, conftest.py
qualix-plugins/   one distribution per tool: qualix_junit, qualix_gcov, qualix_cppcheck,
                  qualix_lizard, qualix_gcc, qualix_graphviz, qualix_confluence
qualix-cli/       distribution qualix, import qualix_cli: the `qualix` command
  src/qualix_cli/ app.py (typer commands), commands.py (console output, exit codes)
  tests/          the command end to end (CliRunner and subprocesses)
qualix-web/       distribution qualix-web: backend (src/qualix_web), frontend/, Dockerfile,
                  compose.yaml, demo/ (a fast fake project), tests/
qualix-vscode/    the VS Code extension (TypeScript, not a Python distribution): drives the
                  `qualix` command like qualix-web
docs/             the documentation site: Markdown pages, conf.py (Sphinx), requirements.txt
examples/         sample configurations
dev/              compose.yaml: local MariaDB/PostgreSQL; dev/.env and dev/db are not committed
```

Dependencies only point downwards: plugins and front ends depend on `qualix-core`;
`qualix-web` drives the `qualix` command; `qualix-core` imports none of them. Logic that a front
end needs (documents, run sessions) belongs in `qualix-core`, not in the CLI.

The engine never names a tool, report type or destination: everything tool-specific lives in a
plugin that only imports `qualix.api` (and the record helpers).

## Running tests

Each package has its own test suite; run them from the repository root:

```bash
make test-core                 # qualix-core: engine, data model, plugins
make test-cli                  # the qualix command
make test-web                  # qualix-web backend
make test-frontend             # typecheck, lint, unit tests of the UI
make test-vscode               # typecheck, lint, unit tests of the VS Code extension
make coverage                  # core and plugins with coverage, HTML report in htmlcov/
cd qualix-core && pytest -m unit   # only the fast unit tests
```

In `qualix-core`, tests under `tests/unit` and `tests/integration` are marked `unit` and
`integration` automatically. Tests that need an external service are marked `external`.

### PostgreSQL and MariaDB

```bash
docker compose -f dev/compose.yaml up -d postgres mariadb
cd qualix-core && pytest -m external
```

`qualix-core/tests/integration/test_postgres.py` connects with `POSTGRES_HOST`, `POSTGRES_PORT`,
`POSTGRES_USER`, `POSTGRES_DB` and `POSTGRES_PASSWORD` (defaults: `localhost`, `5432`, `qualix`;
they may come from `dev/.env`, which is never committed) and skips when the server is
unreachable or `psycopg` is not installed (`pip install "qualix-core[postgresql]"`). The store tests run
against a real server only when `QUALIX_TEST_POSTGRES_URL` / `QUALIX_TEST_MARIADB_URL` point at a
*dedicated test database*.

### Writing tests

* Parsers, record normalization, summaries and stores: unit tests calling the function directly
  with a file from `tests/data/`.
* Anything that runs tasks or writes files: `qualix-core` integration tests using the
  `workspace` fixture. Command-line behaviour (arguments, output, exit codes) goes to
  `qualix-cli/tests`:

```python
def test_junit_task(workspace):
    path = workspace.config(
        {
            "plugins": ["qualix_junit"],
            "sinks": {"history": {"use": "store", "target": "history.json"}},
            "tasks": {"test": {"parse": {"with": "junit", "files": "junit.xml"}}},
        }
    )
    # ... write junit.xml under the workspace ...
    project, outcomes, runner = workspace.run(path)
    assert outcomes["test"].status == "success"
    assert workspace.events("history.json")[0]["report_type"] == "unit_test"
```

## Adding a parser, report type or sink

Read [docs/PLUGIN_API.md](docs/PLUGIN_API.md). In short:

1. Create `qualix-plugins/qualix_<tool>/` with `pyproject.toml` (depending on
   `qualix-core==0.3.*`), `README.md` and `src/qualix_<tool>/__init__.py` defining `setup(app)`.
2. A parser subclasses `Parser`, or one of `FindingsParser`, `MetricsParser`,
   `BuildDiagnosticsParser`, `DependencyGraphParser` from `qualix.api` (implement
   `parse_report(path, options)`; path normalization, exclusions and thresholds are done for you).
   Options are a pydantic `Options` class; unknown keys are errors.
3. A new kind of data gets a `ReportType` with `summarize(records)`.
4. A destination is a `Sink` (`write(event, records)`, `close(outcomes)`).
5. Declare the entry point (`[project.entry-points."qualix.plugins"]`) in the plugin's
   `pyproject.toml`, add tests with a sample report in `qualix-core/tests/data/`, and, if it is a
   standard plugin, add it to the dependencies of `qualix-cli/pyproject.toml` (or as an extra).
6. Document the tool command that produces the report, the `parse:` options and where the data
   lands in the extension's README.

Plugins never run commands and never open the history store: the core runs the task's command,
and sinks receive the events.

## Documentation

User documentation is Markdown in `docs/`, built into a site with Sphinx and MyST. The pages of the
plugins, `qualix-web` and `qualix-vscode` include the README of each package: edit the README.
Build the site with Python 3.13 or later (only the documentation tools need it):

```bash
pip install -r docs/requirements.txt
make docs                      # docs/_build/html/index.html; a broken link is an error
```

`.github/workflows/pages.yml` publishes the site at <https://velomov.github.io/qualix/> on every push
to `main`.

Add a new page to a `toctree` in `docs/index.md`. Link to other files with ordinary relative links:
they work on GitHub, and in the site they lead to the page of the file or to GitHub. Write in
Simplified Technical English: see [docs/STYLE_GUIDE.md](docs/STYLE_GUIDE.md).

When you change an option, update the extension README and run
`qualix schema` to check the generated schema.

## Pull request process

1. Create a feature branch: `git checkout -b feature/my-feature`
2. Make changes with tests
3. Run the checks: `make format && make check` (what CI runs)
4. Submit a pull request with a description; every CI job must pass

## Code style

Follow PEP 8 with:
- Line length: 100 characters (enforced by ruff)
- `Optional[X]` / `List[X]` rather than `X | None` / `list[X]`: Python 3.9 is supported and
  pydantic evaluates annotations at runtime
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

1. Set the same version in every `pyproject.toml` (`qualix-core`, `qualix-plugins/*`,
   `qualix-cli`, `qualix-web`), in `qualix-core/src/qualix/version.py` and in
   `qualix-vscode/package.json`; keep the `==X.Y.*` requirements between them in step
2. Update the changelog
3. Tag the release: `git tag vX.Y.Z`
4. Build and publish:
   ```bash
   for p in qualix-core qualix-plugins/* qualix-cli qualix-web; do python -m build "$p"; done
   python -m twine upload qualix-*/dist/* qualix-plugins/*/dist/*
   ```
