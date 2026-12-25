# Qualix

[![CI](https://github.com/velomov/qualix/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/velomov/qualix/actions/workflows/ci.yml?query=branch%3Amain)
[![Tests](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fvelomov%2Fqualix%2Fbadges%2Ftests.json)](https://github.com/velomov/qualix/actions/workflows/ci.yml?query=branch%3Amain)
[![Coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fvelomov%2Fqualix%2Fbadges%2Fcoverage.json)](https://github.com/velomov/qualix/actions/workflows/ci.yml?query=branch%3Amain)
[![CodeQL](https://github.com/velomov/qualix/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/velomov/qualix/actions/workflows/codeql.yml)
[![Security audit](https://github.com/velomov/qualix/actions/workflows/security.yml/badge.svg?branch=main)](https://github.com/velomov/qualix/actions/workflows/security.yml)

[![Linux versions tested](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fvelomov%2Fqualix%2Fbadges%2Flinux.json)](https://github.com/velomov/qualix/actions/workflows/ci.yml?query=branch%3Amain)
[![Python 3.9 to 3.14](https://img.shields.io/badge/python-3.9%20%7C%203.10%20%7C%203.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue?logo=python&logoColor=white)](https://github.com/velomov/qualix/actions/workflows/ci.yml?query=branch%3Amain)
[![Databases: SQLite, PostgreSQL, MariaDB](https://img.shields.io/badge/databases-SQLite%20%7C%20PostgreSQL%20%7C%20MariaDB-blue)](https://github.com/velomov/qualix/actions/workflows/ci.yml?query=branch%3Amain)

[![Lint: ruff](https://img.shields.io/badge/lint-ruff-261230?logo=ruff)](ruff.toml)
[![Types: mypy](https://img.shields.io/badge/types-mypy-blue)](mypy.ini)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

Qualix runs the quality tasks of a software project (builds, tests, coverage, static analysis,
complexity, anything with a command), reads the reports those tools leave behind, and publishes
the results: a history file or database, BI views, dashboards, quality gates and notifications.

It **orchestrates, it never measures**: every tool runs as an ordinary command, so Qualix works
with any build system (CMake, Make, Cargo, Gradle, npm, Yocto…), any language and any directory
layout. Plugins only understand report formats or destinations, and you can write your own in a
few lines.

```
command (any tool) ──► report files ──► parser ──► event ──► gates ──► sinks
   make check            junit.xml        junit      unit_test   tests.failed   history, SQL/BI,
   cppcheck …            cppcheck.xml     cppcheck   …           == 0           Confluence, hooks
```

## Quick look

```yaml
# qualix.yaml
project: acme

sinks:
  history: {use: store, target: "${env:QUALIX_REPORT_DB:-.qualix/history.json}"}

templates:
  cmake-lib:                          # reusable tasks
    tasks:
      build: {run: "cmake -S . -B build && cmake --build build -j"}
      test:
        run: ctest --test-dir build --output-junit ${out}/junit.xml
        needs: [build]
        ok_exit_codes: any            # failing tests still produce the report
        parse: {with: junit, files: "${out}/junit.xml"}

components:
  net:     {path: libs/net, use: cmake-lib}
  storage: {path: libs/storage, use: cmake-lib}
  backend:
    path: services/backend
    tasks:
      test:
        run: pytest --junitxml=${out}/junit.xml
        ok_exit_codes: [0, 1]
        parse: {with: junit, files: "${out}/junit.xml"}

gates:
  - {report_type: unit_test, metric: tests.failed, max: 0}
```

```bash
qualix check                 # validate configuration, plugin options and sinks
qualix run --dry-run         # the plan, fully resolved
qualix run -j 4              # run everything, 4 tasks at a time
qualix run net               # one component; 'comp:task', task names and globs ('*:test') work too
qualix parse '*:test'        # re-read existing reports without running commands
qualix show net:test         # one task after templates, variables and profiles
qualix publish               # refresh dashboards from the history
```

## Features

- **Any tool, any layout**: tasks are commands (`run` through a shell, or `argv`), with `cwd`,
  `env`, `timeout`, accepted exit codes, and per-task logs. Only the core starts processes; Ctrl+C
  stops everything cleanly.
- **Configuration that scales**: templates with variables, defaults, includes, profiles,
  `${env:VAR:-default}` and `.env`, YAML/TOML/JSON, strict validation (typos are errors) and a
  JSON Schema for editor completion. `qualix convert --optimize` factors repetition automatically.
- **Orchestration**: dependency graph (`needs`, `after`), parallel jobs, selectors and tags,
  fail-fast, a cache that skips unchanged commands, and locks so two runs never share a build
  directory.
- **Shared data model**: tests, coverage, findings, complexity, compiler diagnostics and dependency
  graphs land in tool-independent tables and views (SQLite, PostgreSQL, MariaDB) for Power BI,
  Grafana or Tableau; every number of any report type is also in `report_metrics`.
- **Quality gates**: absolute limits or regressions against the previous run.
- **Sinks and hooks**: history store, records, run summary, Confluence dashboards (on every run or
  on demand), shell hooks and Python hooks for notifications.
- **Plugins**: parsers, report types, sinks and templates, discovered from installed packages or
  local files.
- **Web interface (optional)**: [qualix-web](qualix-web/README.md) shows the task graph with live
  statuses, runs steps one by one (dependencies reused when unchanged), streams logs, and edits the
  configuration through forms generated from the plugins' schemas. It runs in a container for
  remote use and only drives the CLI (`--format json`), so the CLI stays the product.
- **VS Code extension (optional)**: [qualix-vscode](qualix-vscode/README.md) runs tasks from the
  editor with live statuses, checks the configuration on save (errors on the line to fix),
  completes it from the schema, and shows findings, compiler diagnostics and failed tests in the
  code. Like qualix-web, it only drives the CLI.

Bundled plugins: [junit](qualix-plugins/qualix_junit/README.md) (any xUnit XML),
[gcov](qualix-plugins/qualix_gcov/README.md) (gcovr JSON),
[cppcheck](qualix-plugins/qualix_cppcheck/README.md),
[lizard](qualix-plugins/qualix_lizard/README.md) (complexity),
[gcc](qualix-plugins/qualix_gcc/README.md) (JSON diagnostics),
[graphviz](qualix-plugins/qualix_graphviz/README.md) (dependency graphs),
[confluence](qualix-plugins/qualix_confluence/README.md) (dashboards).

## Install

```bash
git clone https://github.com/velomov/qualix.git && cd qualix
pip install ./qualix-core ./qualix-plugins/* ./qualix-cli   # the 'qualix' command and all plugins
qualix plugins
```

> [!WARNING]
> Qualix is not on PyPI. The PyPI package named `qualix` is a different project: do not install it.

Install the packages in one `pip` call, so that they satisfy each other's requirements. Options:

- PostgreSQL or MariaDB history: add `"./qualix-core[postgresql]"` or `"./qualix-core[mariadb]"`.
- Web interface: run `make frontend` first (it needs Node.js), then add `./qualix-web`.
- Development (editable, with test tools): `make install`.

Python 3.9+. Nothing here depends on a build, test or analysis tool.

## Packages

This repository holds several Python distributions, released together with the same version:

| Distribution | Folder | Import | What it is |
|---|---|---|---|
| **`qualix`** | [qualix-cli/](qualix-cli/) | `qualix_cli` | The `qualix` command. Depends on everything below that it needs. |
| `qualix-core` | [qualix-core/](qualix-core/) | `qualix` | The library: engine, plugin API (`qualix.api`), report data model, run sessions. No console or tool dependency. |
| `qualix-junit`, `qualix-gcov`, `qualix-cppcheck`, `qualix-lizard`, `qualix-gcc`, `qualix-graphviz`, `qualix-confluence` | [qualix-plugins/](qualix-plugins/) | `qualix_<name>` | Plugins. They depend on `qualix-core` only. |
| `qualix-web` | [qualix-web/](qualix-web/) | `qualix_web` | The web interface. It drives the `qualix` command (JSON protocol). |

The VS Code extension, [qualix-vscode/](qualix-vscode/), is a TypeScript package (a `.vsix`, built
with `make vscode`) that drives the `qualix` command the same way.

Other folders: [docs/](docs/) (documentation), [examples/](examples/), [dev/](dev/compose.yaml)
(local MariaDB/PostgreSQL for development).

## Documentation

Read it as a site at <https://velomov.github.io/qualix/>, or here:

| | |
|---|---|
| [Quick start](docs/QUICKSTART.md) | From nothing to a gated run in ten minutes. |
| [User guide](docs/USER_GUIDE.md) | Examples for CMake, Make, Maven and analyzers; troubleshooting. |
| [Configuration](docs/CONFIGURATION.md) | Every key: tasks, templates, variables, sinks, gates, hooks, cache, profiles, commands. |
| [Writing plugins](docs/PLUGIN_API.md) | Parsers, report types, sinks and templates with `qualix.api`. |
| [Events](docs/EVENTS.md) | The event format shared by parsers, sinks, gates and dashboards. |
| [Analysis data model](docs/ANALYSIS_DATA_MODEL.md), [build data model](docs/BUILD_DATA_MODEL.md) | SQL tables and views, Power BI guide. |
| [Architecture](docs/ARCHITECTURE.md) | Layers, contracts, a run step by step. |
| [Web interface](qualix-web/README.md) | qualix-web: graph, live runs, forms, Docker, users and roles. |
| [Example](examples/qualix.toml) | CMake, Makefile, Python, Rust and parse-only components in one file. |
| [Documentation style guide](docs/STYLE_GUIDE.md) | Simplified Technical English (ASD-STE100) rules for the documentation. |
| [Contributing](CONTRIBUTING.md) | Development setup, tests, conventions, repository layout. |

## Coming from Qualix 0.1

Configuration files in the previous `repository`/`subprojects`/`actions` JSON format still run:
they are converted in memory, with a warning. Convert them once:

```bash
qualix migrate qualix.json -o qualix.yaml    # optimized: templates, variables, ${out} reports
qualix check -c qualix.yaml && qualix run -c qualix.yaml --dry-run
```

Event `module` names are preserved, so histories and dashboards continue without a break. The
previous guides are kept in [docs/archive](docs/archive/README.md).

## License

MIT, see [LICENSE](LICENSE).
