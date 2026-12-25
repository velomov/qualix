# Contributing to Qualix

## Development setup

```bash
cd qualix                                   # the repository
python -m venv .venv && . .venv/bin/activate
make install                                # every package, editable, with test tools
make frontend                               # optional: build the web UI
```

`make install` installs `qualix-core`, all the plugins, `qualix-cli` (the `qualix` command), and
`qualix-web` in editable mode. It uses **one pip command**, because the packages depend on each
other by version. For example, `qualix==0.3.*` must have `qualix-core==0.3.*`. pip finds these
packages in the local folders only when you install them together.

The tools are:

- ruff, for lint and format (`ruff.toml`)
- mypy, for types (`mypy.ini`)
- pytest, for tests
- pre-commit, for git hooks.

```bash
make hooks           # once: run ruff and the file checks on every commit
make format          # ruff: fix what can be fixed, then format
make lint            # ruff: lint and formatting check, changes nothing
make typecheck       # mypy on every package
make test            # every suite: core, cli, web, frontend
make check           # everything CI checks: lint, types, versions, all tests
```

## Continuous integration

GitHub Actions runs `.github/workflows/ci.yml` on each pull request and on each push to `main`:

| Job | Checks |
|-----|--------|
| Lint and format | `ruff check` and `ruff format --check`. |
| Types | `mypy` on all the packages. |
| qualix-core | Tests on Python 3.9 to 3.14, with PostgreSQL and MariaDB servers. |
| qualix CLI | Tests on Python 3.9, 3.12, and 3.14. Then the `qualix` command runs the demo project. |
| qualix-web backend / frontend | pytest. TypeScript type check, ESLint, Vitest, and production build. |
| VS Code extension | TypeScript type check, ESLint, unit tests (`node --test`), and `.vsix` package. |
| Build packages | The versions agree (`dev/check_versions.py`). The wheels and sdists build. `twine check` is successful. |
| Documentation | The Sphinx site builds without warnings (`make docs`). |
| Docker image | The image builds, starts with the demo project, and answers `/readyz`. |
| CI passed | This job is successful only if all the jobs above are successful. It is the one necessary check for `main`. |

The versions of `ruff` and `mypy` are fixed in the workflow (`RUFF_VERSION`, `MYPY_VERSION`) and in
`.pre-commit-config.yaml`. Change them together, and only when that is your intention.

These other workflows and services also run:

- `.github/workflows/security.yml` examines the Python and npm dependencies for known
  vulnerabilities each Monday. You can also start it manually.
- Dependabot recommends updates of dependencies and actions each week.
- `codeql.yml` does static analysis on pull requests and each week. It does not prevent a merge.
- `scorecard.yml` runs the OpenSSF Scorecard on `main` and each week. It does not prevent a merge.

On `main`, the job `README badges` reads the reports of the test jobs (`dev/badges.py`). It writes
the test pass rate, the coverage, and the tested Linux versions to the `badges` branch. shields.io
reads them from there. This job does not prevent a merge. The Python and database badges are fixed
text in the README. When you change the test matrix, also change these badges.

Each action has a commit SHA, with the version in a comment
(`uses: actions/checkout@<sha> # v7.0.1`). Dependabot updates the two values. If a checkout does not
push, it sets `persist-credentials: false`.

Do not report vulnerabilities in issues. Refer to [SECURITY.md](SECURITY.md).

## Repository layout

One repository contains all the distributions. They have the same version, and we release them
together:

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

Dependencies go only in one direction. The plugins and the front ends depend on `qualix-core`.
`qualix-web` uses the `qualix` command. `qualix-core` does not import these packages. If a front end
must have some logic, such as documents or run sessions, put this logic in `qualix-core`, not in the
CLI.

The engine does not contain the name of a tool, a report type, or a destination. All the code for a
tool is in a plugin. The plugin imports only `qualix.api` and the record helpers.

## How to run the tests

Each package has its own tests. Run them from the root of the repository:

```bash
make test-core                 # qualix-core: engine, data model, plugins
make test-cli                  # the qualix command
make test-web                  # qualix-web backend
make test-frontend             # typecheck, lint, unit tests of the UI
make test-vscode               # typecheck, lint, unit tests of the VS Code extension
make coverage                  # core and plugins with coverage, HTML report in htmlcov/
cd qualix-core && pytest -m unit   # only the fast unit tests
```

In `qualix-core`, the tests in `tests/unit` and `tests/integration` automatically get the marks
`unit` and `integration`. Tests that use an external service have the mark `external`.

### PostgreSQL and MariaDB

```bash
docker compose -f dev/compose.yaml up -d postgres mariadb
cd qualix-core && pytest -m external
```

`qualix-core/tests/integration/test_postgres.py` connects with these variables: `POSTGRES_HOST`,
`POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_DB`, and `POSTGRES_PASSWORD`. The defaults are
`localhost`, `5432`, and `qualix`. You can write the variables in `dev/.env`. Do not commit this
file.

pytest skips these tests if it cannot connect to the server, or if `psycopg` is not installed.
`make install` installs it.

The store tests use a server only if `QUALIX_TEST_POSTGRES_URL` or `QUALIX_TEST_MARIADB_URL` is set.

**CAUTION: Use a *separate test database* for these variables. The tests can change or delete its
data.**

### How to write tests

* For parsers, the normalization of records, summaries, and stores, write unit tests. Call the
  function directly with a file from `tests/data/`.
* For code that runs tasks or writes files, write integration tests in `qualix-core`. Use the
  fixture `workspace`.
* For the command line (arguments, output, exit codes), write tests in `qualix-cli/tests`.

This is an example of an integration test:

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

## How to add a parser, a report type, or a sink

Read [docs/PLUGIN_API.md](docs/PLUGIN_API.md). These are the steps:

1. Make the directory `qualix-plugins/qualix_<tool>/`. Add these files:
   - `pyproject.toml`, which depends on `qualix-core==0.3.*`
   - `README.md`
   - `src/qualix_<tool>/__init__.py`, which defines `setup(app)`.
2. For a parser, write a subclass of `Parser`. As an alternative, extend `FindingsParser`,
   `MetricsParser`, `BuildDiagnosticsParser`, or `DependencyGraphParser` from `qualix.api`. For
   these classes, write only `parse_report(path, options)`. They normalize the paths, and they apply
   the exclusions and the thresholds.
3. Write the options as a pydantic `Options` class. An unknown key is an error.
4. For a new type of data, write a `ReportType` with `summarize(records)`.
5. For a destination, write a `Sink` with `write(event, records)` and `close(outcomes)`.
6. Add the entry point (`[project.entry-points."qualix.plugins"]`) to the `pyproject.toml` of the
   plugin.
7. Add tests with a sample report in `qualix-core/tests/data/`.
8. If it is a standard plugin, add it to the dependencies in `qualix-cli/pyproject.toml`, or add it
   as an extra.
9. In the README of the plugin, describe the command that makes the report, the `parse:` options,
   and the destination of the data.

A plugin does not run commands, and it does not open the history store. The core runs the command of
the task, and the sinks receive the events.

## Documentation

The user documentation is Markdown in `docs/`. Sphinx and MyST make a site from it. The pages of the
plugins, `qualix-web`, and `qualix-vscode` include the README of each package. To change these
pages, edit the README.

To build the site, use Python 3.13 or later. Only the documentation tools must have this version:

```bash
pip install -r docs/requirements.txt
make docs                      # docs/_build/html/index.html; a broken link is an error
```

`.github/workflows/pages.yml` publishes the site at <https://velomov.github.io/qualix/> on each push
to `main`.

- If you add a page, also add it to a `toctree` in `docs/index.md`.
- Use usual relative links to other files. They operate correctly on GitHub. In the site, they go to
  the page of the file or to GitHub.
- Write in Simplified Technical English. Refer to [docs/STYLE_GUIDE.md](docs/STYLE_GUIDE.md).
- If you change an option, update the README of the plugin. Then run `qualix schema` to examine the
  schema.

## Pull request process

1. Make a branch: `git checkout -b feature/my-feature`
2. Make your changes, with tests.
3. Run the checks: `make format && make check`
4. Open a pull request with a description. All the CI jobs must be successful.

## Code style

Obey PEP 8, with these rules:

- The maximum length of a line is 100 characters. ruff makes sure of this.
- Use `Optional[X]` and `List[X]`. Do not use `X | None` or `list[X]`, because Qualix supports
  Python 3.9 and pydantic evaluates the annotations at runtime.
- Write type hints for all functions.
- Write docstrings for modules, classes, and public functions.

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

1. Set the same version in these files:
   - each `pyproject.toml` (`qualix-core`, `qualix-plugins/*`, `qualix-cli`, `qualix-web`)
   - `qualix-core/src/qualix/version.py`
   - `qualix-vscode/package.json`.
2. Make sure that the `==X.Y.*` requirements between the packages agree with this version.
3. Update the changelog.
4. Add a tag for the release: `git tag vX.Y.Z`
5. Build and publish the packages:
   ```bash
   for p in qualix-core qualix-plugins/* qualix-cli qualix-web; do python -m build "$p"; done
   python -m twine upload qualix-*/dist/* qualix-plugins/*/dist/*
   ```
