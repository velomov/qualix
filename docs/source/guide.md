# User Guide

Qualix runs your build, test and analysis commands, parses the reports they write, and sends the
results to sinks (a JSON or SQL history, a Confluence dashboard...). It does not assume a build
system, language or directory layout. The full reference is
[docs/CONFIGURATION.md](../CONFIGURATION.md); plugins are described in
[docs/PLUGIN_API.md](../PLUGIN_API.md).

## Installation

```bash
cd qualix
pip install qualix                      # the qualix command and the standard plugins
pip install "qualix[postgresql]"        # optional: PostgreSQL history ("qualix[mariadb]" for MariaDB)
```

Installed plugins (junit, gcov, cppcheck, lizard, gcc, graphviz, confluence) are found
automatically through their entry points. `qualix plugins` lists parsers, sinks, report types and
templates.

## Quick start

### 1. Create the configuration

`qualix init` writes a starter file. A minimal `qualix.yaml`:

```yaml
project: my-project

sinks:
  history:
    use: store
    target: .qualix/history.json          # or sqlite:///qualix.db, postgresql+psycopg://...

components:
  backend:
    path: services/backend
    tasks:
      test:
        run: pytest --junitxml=${out}/junit.xml
        ok_exit_codes: [0, 1]             # failing tests still produce the report
        parse: {with: junit, files: "${out}/junit.xml"}
```

The file can also be `qualix.toml`, `qualix.yml` or `qualix.json`. Qualix looks for it in the
current directory and its parents, unless you pass `-c`.

### 2. Check it

```bash
qualix check                  # configuration, plugin options and sinks
qualix list                   # every task with its command, parsers, needs and tags
qualix run --dry-run          # the fully resolved plan
```

### 3. Run

```bash
qualix run                    # everything
qualix run backend            # one component (its 'needs' are added)
qualix run '*:test' -j 4      # every test task, 4 at a time
qualix run -t static-analysis # by tag
qualix parse backend:test     # re-read reports without re-running the command
```

Logs are written to `.qualix/logs/<run>/<task>.log` (`logs/latest` is the last run). When a task
fails, the end of its log is printed.

### 4. Publish

Results go to the configured sinks at the end of the run. `qualix publish [SINK]` reruns
end-of-run publishers (e.g. the Confluence dashboard) from the stored history without running
tasks.

## Tasks

| Field | Meaning |
|---|---|
| `run` / `argv` | The command (shell string or list, or program and arguments without a shell). |
| `cwd` | Working directory (default: the component path). |
| `env`, `timeout` | Extra environment, time limit (`"10m"`). |
| `needs` / `after` | Tasks that must succeed first / ordering only. |
| `ok_exit_codes` | Exit codes meaning success (`any`: only the reports decide). |
| `parse` | `{with: <parser>, files: <glob>, ...parser options}`; a list for several reports. |
| `tags`, `metadata`, `allow_failure`, `enabled` | Selection, event fields, reporting. |

A task without `run` only parses (reports produced elsewhere, e.g. by CI or Yocto).

Outcomes: `success`, `failed` (exit code not accepted), `error` (timeout, missing report, parser
or sink error), `blocked` (a `needs` task did not succeed), `skipped` (disabled).

## Examples

### CMake + CTest + gcovr

```yaml
templates:
  cmake-lib:
    tasks:
      build: {run: "cmake -S . -B build -DENABLE_COVERAGE=ON && cmake --build build -j"}
      test:
        run: ctest --test-dir build --output-junit ${out}/junit.xml
        needs: [build]
        ok_exit_codes: any
        parse: {with: junit, files: "${out}/junit.xml"}
      coverage:
        run: gcovr --root . build --json ${out}/coverage.json
        needs: [test]
        parse: {with: gcov, files: "${out}/coverage.json"}

components:
  net: {path: libs/net, use: cmake-lib}
```

### Make

```yaml
components:
  firmware:
    path: firmware
    tasks:
      build: {run: make -j all}
      test:
        run: make check
        needs: [build]
        ok_exit_codes: any
        parse: {with: junit, files: reports/*.xml}
```

### Maven / Gradle

```yaml
components:
  service:
    path: service
    tasks:
      test:
        run: mvn test
        ok_exit_codes: any
        parse: {with: junit, files: "target/surefire-reports/TEST-*.xml"}
```

### Static analysis and complexity

```yaml
tasks:
  static-analysis:
    run: cppcheck --enable=warning,style --xml --xml-version=2 --output-file=${out}/cppcheck.xml src
    ok_exit_codes: any
    parse: {with: cppcheck, files: "${out}/cppcheck.xml"}
  complexity:
    run: ${python} -m qualix_lizard src -x '*/tests/*' -o ${out}/lizard.json
    parse: {with: lizard, files: "${out}/lizard.json"}
```

Each extension's README (`qualix-plugins/qualix_*/README.md`) lists its `parse:` options.

## History stores

The `store` sink's `target` is a JSON file or a SQLAlchemy URL:

| Target | Use |
|---|---|
| `.qualix/history.json` | Local experiments, export. |
| `sqlite:///qualix.db` | Single machine. |
| `postgresql+psycopg://user@host/qualix` | Teams and CI (`.[postgresql]`). |
| `mysql+pymysql://user@host/qualix` | MariaDB/MySQL (`.[mariadb]`). |

Put secrets in the environment or in `.env` (`${env:QUALIX_REPORT_DB}`), never in the file. SQL
stores also fill tool-independent tables (test cases, coverage, findings, code metrics, build
diagnostics, dependencies); see `docs/ANALYSIS_DATA_MODEL.md` and `docs/BUILD_DATA_MODEL.md`.

## Profiles

```yaml
profiles:
  ci:
    jobs: 8
    sinks:
      history: {target: "${env:QUALIX_REPORT_DB}"}
```

`qualix run --profile ci` deep-merges the profile over the file.

## Troubleshooting

### Configuration errors

- Unknown keys are errors: check the spelling `qualix check` reports.
- `qualix show comp:task` prints the fully resolved task (variables expanded).
- `qualix schema -o qualix.schema.json` gives editors completion and validation.

### Parser or sink not found

- Run `qualix plugins` to see what is loaded.
- With `autoload_plugins: false`, list the modules in `plugins:`. Local `.py` plugins always need
  a `plugins:` entry.

### Reports not found

- `files` is relative to the task's `cwd` (the component path by default).
- Writing reports under `${out}` avoids reading stale files.
- Set `required: false` when a report is optional.

### Command failed

- Read `.qualix/logs/latest/<task>.log`.
- Test runners exit non-zero on failing tests: set `ok_exit_codes`.
- Run the command manually in the task's `cwd`, with the task's `env`.

### Store or dashboard errors

- Sinks are opened before any task runs, so connection and option errors appear immediately.
- Use `--no-sinks` for local experiments.
