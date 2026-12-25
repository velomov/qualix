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

Qualix runs the quality tasks of a software project, such as builds, tests, coverage, static
analysis, and complexity. It reads the reports that the tools write, and it publishes the results.
The destinations are a history file or database, BI views, dashboards, quality gates, and
notifications.

Qualix **controls the tools, but it does not measure the software**. Each tool runs as a usual
command. Thus, you can use Qualix with all build systems (such as CMake, Make, Cargo, Gradle, npm,
and Yocto), languages, and directory layouts. A plugin contains only a report format or a
destination. You can write a plugin in a small number of lines.

```
command (any tool) ──► report files ──► parser ──► event ──► gates ──► sinks
   make check            junit.xml        junit      unit_test   tests.failed   history, SQL/BI,
   cppcheck …            cppcheck.xml     cppcheck   …           == 0           Confluence, hooks
```

## Example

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

## Functions

- **All tools and all layouts**: A task is a command (`run` with a shell, or `argv`). It has `cwd`,
  `env`, `timeout`, the permitted exit codes, and its own log. Only the core starts processes.
  Ctrl+C stops all of them correctly.
- **A configuration for small and large projects**: You can use templates with variables, defaults,
  includes, profiles, `${env:VAR:-default}`, and `.env`. The format is YAML, TOML, or JSON. Qualix
  finds incorrect keys, and a JSON Schema gives completion in your editor. The command
  `qualix convert --optimize` removes repeated text automatically.
- **Control of the sequence**: Qualix has a dependency graph (`needs`, `after`), parallel tasks,
  selectors, and tags. It can stop at the first failure. A cache prevents commands without changes.
  Locks prevent two runs in the same build directory.
- **Shared data model**: Tests, coverage, findings, complexity, compiler diagnostics, and dependency
  graphs go into tables and views. These are independent of the tools (SQLite, PostgreSQL, MariaDB).
  Use them with Power BI, Grafana, or Tableau. The table `report_metrics` also contains all the
  numbers of all report types.
- **Quality gates**: A gate is a fixed limit, or a limit for the change from the previous run.
- **Sinks and hooks**: The sinks are the history store, the records, the summary of the run, and
  Confluence dashboards. A dashboard can publish after each run or only when you tell it to. For
  notifications, use shell hooks or Python hooks.
- **Plugins**: A plugin can add parsers, report types, sinks, and templates. Qualix finds plugins in
  installed packages and in local files.
- **Web interface (optional)**: [qualix-web](qualix-web/README.md) shows the task graph, the status,
  and the logs. It runs one task at a time and does not run dependencies without changes. You can
  edit the configuration with forms from the schemas of the plugins. For remote use, it runs in a
  container. It only uses the CLI (`--format json`). Thus, the CLI stays the primary product.
- **VS Code extension (optional)**: [qualix-vscode](qualix-vscode/README.md) runs tasks from the
  editor and shows their status. When you save the configuration, it shows the errors on the
  applicable line. It uses the schema for completion. It shows findings, compiler diagnostics, and
  failed tests in the code. It also only uses the CLI.

These plugins are part of Qualix:

- [junit](qualix-plugins/qualix_junit/README.md) (all xUnit XML)
- [gcov](qualix-plugins/qualix_gcov/README.md) (gcovr JSON)
- [cppcheck](qualix-plugins/qualix_cppcheck/README.md)
- [lizard](qualix-plugins/qualix_lizard/README.md) (complexity)
- [gcc](qualix-plugins/qualix_gcc/README.md) (JSON diagnostics)
- [graphviz](qualix-plugins/qualix_graphviz/README.md) (dependency graphs)
- [confluence](qualix-plugins/qualix_confluence/README.md) (dashboards).

## Install

```bash
git clone https://github.com/velomov/qualix.git && cd qualix
pip install ./qualix-core ./qualix-plugins/* ./qualix-cli   # the 'qualix' command and all plugins
qualix plugins
```

> [!WARNING]
> Qualix is not on PyPI. The PyPI package with the name `qualix` is a different project. Do not install it.

Install all the packages with one `pip` command, because they depend on each other. These options
are available:

- For a PostgreSQL or MariaDB history, add `"./qualix-core[postgresql]"` or
  `"./qualix-core[mariadb]"`.
- For the web interface, first run `make frontend`, for which you must have Node.js. Then add
  `./qualix-web`.
- For development (editable, with test tools), use `make install`.

You must have Python 3.9 or later. Qualix does not depend on a build, test, or analysis tool.

## Packages

This repository contains more than one Python distribution. All of them have the same version:

| Distribution | Folder | Import | Description |
|---|---|---|---|
| **`qualix`** | [qualix-cli/](qualix-cli/) | `qualix_cli` | The `qualix` command. It depends on the necessary packages below. |
| `qualix-core` | [qualix-core/](qualix-core/) | `qualix` | The library: the engine, the plugin API (`qualix.api`), the data model for reports, and the run sessions. It does not depend on a console or a tool. |
| `qualix-junit`, `qualix-gcov`, `qualix-cppcheck`, `qualix-lizard`, `qualix-gcc`, `qualix-graphviz`, `qualix-confluence` | [qualix-plugins/](qualix-plugins/) | `qualix_<name>` | The plugins. They depend only on `qualix-core`. |
| `qualix-web` | [qualix-web/](qualix-web/) | `qualix_web` | The web interface. It uses the `qualix` command (JSON protocol). |

The VS Code extension, [qualix-vscode/](qualix-vscode/), is a TypeScript package (a `.vsix`). To
build it, use `make vscode`. It uses the `qualix` command in the same way.

The other folders are [docs/](docs/) (documentation), [examples/](examples/), and
[dev/](dev/compose.yaml) (a local MariaDB and PostgreSQL for development).

## Documentation

Read the documentation at <https://velomov.github.io/qualix/>, or here:

| Page | Contents |
|---|---|
| [Quick start](docs/QUICKSTART.md) | How to install Qualix, run tasks, and add quality gates. |
| [User guide](docs/USER_GUIDE.md) | Examples for CMake, Make, Maven, and analyzers. Solutions to problems. |
| [Configuration](docs/CONFIGURATION.md) | All the keys: tasks, templates, variables, sinks, gates, hooks, cache, profiles, and commands. |
| [Writing plugins](docs/PLUGIN_API.md) | Parsers, report types, sinks, and templates with `qualix.api`. |
| [Events](docs/EVENTS.md) | The format of the events for parsers, sinks, gates, and dashboards. |
| [Analysis data model](docs/ANALYSIS_DATA_MODEL.md), [build data model](docs/BUILD_DATA_MODEL.md) | The SQL tables and views, and a Power BI guide. |
| [Architecture](docs/ARCHITECTURE.md) | The layers, their contracts, and the sequence of a run. |
| [Web interface](qualix-web/README.md) | qualix-web: graph, live runs, forms, Docker, users, and roles. |
| [Example](examples/qualix.toml) | CMake, Make, Python, Rust, and tasks that only parse, in one file. |
| [Documentation style guide](docs/STYLE_GUIDE.md) | The rules of Simplified Technical English (ASD-STE100) for the documentation. |
| [Contributing](CONTRIBUTING.md) | The development setup, the tests, the rules, and the layout of the repository. |

## If you used Qualix 0.1

Qualix can also run configuration files in the previous JSON format (`repository`, `subprojects`,
`actions`). It converts them in memory and shows a warning. Convert each file one time:

```bash
qualix migrate qualix.json -o qualix.yaml    # optimized: templates, variables, ${out} reports
qualix check -c qualix.yaml && qualix run -c qualix.yaml --dry-run
```

The `module` names of the events stay the same. Thus, the histories and dashboards continue
correctly. The previous guides are in [docs/archive](docs/archive/README.md).

## License

MIT. Refer to [LICENSE](LICENSE).
