# Configuration

Qualix runs **tasks**. A task is a command, where to run it, and (optionally) which report files
to parse afterwards. Qualix never runs a test framework or an analyzer itself and assumes no build
system, language or directory layout: CMake, Makefiles, Cargo, pytest, npm, Yocto or shell scripts
are all used the same way.

```
command (any tool) ──► report files ──► parser ──► event ──► gates ──► sinks (history, dashboards…)
```

The file is `qualix.yaml` (or `.yml`, `.toml`, `.json`; all equivalent). Without `-c`, Qualix
looks for it in the current directory, then in its parents. Unknown keys are errors, so typos are
reported. `qualix schema -o qualix.schema.json` writes a JSON Schema including the options of every
installed plugin; with `# yaml-language-server: $schema=qualix.schema.json` on the first line (or
`"$schema"` in JSON), editors complete and validate the file.

Start with `qualix init`, then `qualix check` and `qualix run --dry-run`. A complete example
mixing CMake, Make, Python and Rust: [examples/qualix.toml](../examples/qualix.toml).

## A minimal file

```yaml
project: acme

sinks:
  history: {use: store, target: .qualix/history.json}

components:
  backend:
    path: services/backend
    tasks:
      test:
        run: pytest --junitxml=${out}/junit.xml
        ok_exit_codes: [0, 1]               # 1 = some tests failed: the report still decides
        parse: {with: junit, files: "${out}/junit.xml"}
```

## Top level

| Key | Meaning |
|---|---|
| `project` | Name stored in every event. |
| `plugins` | Extra plugin modules (`qualix_foo`) or local files (`tools/my_parser.py`). Installed plugins are found automatically. |
| `autoload_plugins` | Load installed `qualix.plugins` entry points (default `true`). |
| `include` | Other files or globs merged under this one (`[components/*.yaml]`), so teams can own a file each. |
| `env_file` | Loaded into the environment if present (default `.env`); never overrides set variables. |
| `vars` | Variables usable everywhere as `${name}`. |
| `defaults` | Task fields applied to every task (`timeout`, `env`, `tags`…). |
| `templates` | Reusable task sets. |
| `components` | Units of your product (library, service, crate, image…). |
| `tasks` | Tasks belonging to no component. |
| `sinks` | Destinations of the results. |
| `gates` | Quality gates. |
| `hooks` | Commands run when tasks or the run end. |
| `profiles` | Overlays applied with `--profile NAME`. |
| `jobs` | Tasks run at the same time (`-j` overrides). |
| `archive_dir` | Logs, `${out}` directories, cache and raw report snapshots (default `.qualix`). |

Relative paths resolve against the configuration file; a task's `cwd` against its component's
`path`.

## Tasks

| Field | Meaning |
|---|---|
| `run` | Shell command; a list runs several commands in order, stopping at the first failure. |
| `argv` | Program and arguments, run without a shell. |
| `shell` | `bash`, `sh`, `pwsh`, `cmd` or a full prefix like `[bash, -euo, pipefail, -c]`. Default: the system shell. |
| `cwd` | Working directory (default: the component path, else the config directory). |
| `env` | Extra environment variables. |
| `timeout` | Seconds or a duration: `90`, `90s`, `10m`, `2h`. The whole process tree is killed when it expires. |
| `needs` | Tasks that must **succeed** first: `build` (same component), `lib:build`, `*:build`. Added automatically when you select a task. |
| `after` | Ordering only: run after these tasks whatever their outcome. |
| `ok_exit_codes` | Exit codes meaning success (default `[0]`). `any`: only the reports decide (test runners that exit 1 when tests fail). |
| `allow_failure` | Reported but does not fail the run. |
| `parse` | `{with: <parser>, files: <glob or list>, required: true/false, report_type: …, <parser options>}`, or a list of them. |
| `out` | Value of `${out}` (default `<archive_dir>/out/<component>/<task>`, created when used). |
| `copy_log` | Also copy the command's log to `${out}/<task>.log` when it ends, so the latest log sits next to the task's reports (set it in `defaults` for every task). The run's log stays in `<archive_dir>/logs/<run_id>/`. |
| `cache` / `inputs` | Skip the command when nothing changed since its last success; see [Cache](#cache). |
| `sinks` | Send this task's events only to these sinks. |
| `source_dir` | Directory whose git branch/commit is recorded (default `cwd`). |
| `tags`, `metadata`, `description`, `enabled`, `vars` | `metadata.component` / `metadata.module` override the event's component and module. |

A task without `run`/`argv` only parses: for reports produced elsewhere (a Yocto build, CI).

Inside a component, tasks run in declaration order (`sequential: true`, the default); components
run in parallel up to `jobs`. With `sequential: false` only `needs`/`after` order a component.

**Outcomes:** `success`; `failed` (exit code not accepted); `error` (timeout, missing report,
parser or sink error); `blocked` (a `needs` did not succeed, reporting tasks record a `blocked`
event); `skipped` (disabled). The reports of a failed command are still parsed and published.

## Variables

```
${name} / ${vars.name}        vars: project < template < component < task
${component.name} ${component.path} ${task.name} ${task.id} ${project}
${config_dir} ${archive_dir} ${out} ${python}      (${python}: the interpreter running qualix)
${env:NAME}  ${env:NAME:-default}
$${literal}
```

Other `${...}` (`${HOME}`, `${CC}`) are left to the shell. Variables may reference variables.

## Templates

```yaml
templates:
  cmake-lib:
    vars: {build_dir: build}
    tasks:
      build: {run: "cmake -S . -B ${build_dir} && cmake --build ${build_dir} -j"}
      test:
        run: ctest --test-dir ${build_dir} --output-junit ${out}/junit.xml
        needs: [build]
        ok_exit_codes: any
        parse: {with: junit, files: "${out}/junit.xml"}

components:
  net:
    path: libs/net
    use: [cmake-lib, c-analysis]     # several templates, applied in order
    vars: {build_dir: out}           # per-component value
    tags: [networking]               # added to every task of the component
    tasks:
      test: {timeout: 1h}            # deep-merged over the template task
      coverage: false                # removes a template task (null in YAML/JSON)
```

Templates may `use` other templates. Plugins can ship templates too (`qualix plugins` lists them);
they are applied only when a component uses them.

## Sinks

```yaml
sinks:
  history:                           # 'use' defaults to the entry name
    use: store
    target: ${env:QUALIX_REPORT_DB:-.qualix/history.json}   # JSON file or SQLAlchemy URL
  records: {path: .qualix/records.jsonl}     # every parsed record, JSON Lines
  summary: {path: .qualix/summary.json}      # outcome of every task (CI, gates)
  dashboard:
    use: confluence                  # qualix_confluence; reads the history above
    when: manual                     # only with 'qualix publish dashboard'
    server_url: https://example.atlassian.net/wiki
    space_key: QA
    parent_page_id: "123456"
```

Sinks are opened, and databases connected, before any task starts: a wrong URL or a missing
credential fails at once instead of after the build. `when: run` (default) publishers work at the
end of every run that produced events; `when: manual` ones only with `qualix publish`. Their
progress is printed (`Publishing dashboard… page 3/12 published`).

## Gates

```yaml
gates:
  - {report_type: unit_test, metric: tests.failed, max: 0}
  - {report_type: coverage, metric: summary.line_percent, min: 80, tasks: ["core:*"]}
  - {report_type: static_analysis, metric: findings_summary.error, max_increase: 0}   # no new errors
  - {name: coverage-trend, report_type: coverage, metric: summary.line_percent,
     max_decrease: 1, level: warning}
```

`metric` is a dotted path into the event's `data` (see [EVENTS.md](EVENTS.md)). `min`/`max` are
absolute limits; `max_increase`/`max_decrease` compare with the previous event of the same
component and module in the first `store` sink. A failed `error` gate makes the task not ok (the
run exits 1) without blocking the tasks that need it; `level: warning` only prints.

## Hooks

```yaml
hooks:
  on_task_failed: notify-send "qualix" "$QUALIX_TASK: $QUALIX_MESSAGE"
  on_run_end: ./scripts/post-to-chat.sh "$QUALIX_STATUS" "$QUALIX_FAILED" "$QUALIX_SUMMARY"
  timeout: 1m
```

Commands run by the core (from the configuration directory) with `QUALIX_PROJECT`,
`QUALIX_RUN_ID`, `QUALIX_CONFIG`, and `QUALIX_TASK`, `QUALIX_STATUS`, `QUALIX_MESSAGE`,
`QUALIX_GATES` (task hooks) or `QUALIX_STATUS`, `QUALIX_FAILED`, `QUALIX_SUMMARY` (a JSON file with
every outcome; run hook). `on_task_end` runs for every task. A failing hook only warns. Plugins
can react the same way in Python (`Sink.task_started`/`task_finished`/`close`).

## Cache

```yaml
tasks:
  complexity:
    run: ${python} -m qualix_lizard src -o ${out}/lizard.json
    cache: true
    inputs: ["src/**/*.c", "src/**/*.h"]   # without inputs: the git state of cwd
    parse: {with: lizard, files: "${out}/lizard.json"}
```

A cached task whose resolved definition and inputs did not change since its last success skips
its command; its reports are still parsed and published, so dashboards get a point for every run.
Missing reports, a failure, or `qualix run --no-cache` run the command again.

## Locks

Each run locks the working directories of the tasks it executes. A second `qualix run` (of any
configuration) needing one of them stops with the owner's name; `--wait` waits, `--no-lock`
disables the check.

## Profiles

```yaml
profiles:
  ci:
    jobs: 8
    sinks: {history: {target: "${env:QUALIX_REPORT_DB}"}, dashboard: {when: run}}
    gates: [{report_type: unit_test, metric: tests.failed, max: 0}]
```

`qualix run --profile ci` deep-merges the profile over the file (lists replace); `--profile` is
repeatable.

## Commands

| Command | |
|---|---|
| `qualix run [SELECTOR...]` | Run tasks. Selector: `comp:task`, component, task name or glob. `-t TAG`, `-j N`, `-p PROFILE`, `-n/--dry-run`, `--no-deps` (only the selected tasks), `--downstream` (also every task depending on them), `--reuse` / `--reuse-from RUN` (skip dependencies that succeeded earlier and did not change), `-x/--fail-fast`, `--no-sinks`, `--sink NAME`, `--no-cache`, `--wait`, `--no-lock`, `-v`, `--format jsonl`, `--run-id ID`. |
| `qualix parse [SELECTOR...]` | Parse existing reports without running commands. |
| `qualix list` / `qualix show TASK...` | Tasks; one task fully resolved (`--provenance`: where each field comes from). |
| `qualix graph [SELECTOR...]` | The task graph as JSON, Graphviz DOT (`-f dot`) or Mermaid (`-f mermaid`). |
| `qualix check [--connect]` | Validate configuration, plugin options, gates and sinks (`--connect`: open the stores). |
| `qualix plugins` | Plugins, parsers, sinks, report types, templates. |
| `qualix publish [SINK...]` | Run publishers (dashboards) from the stored history. |
| `qualix schema [--events \| --protocol]` | JSON Schema of the configuration, the events, or the CLI protocol messages. |
| `qualix init [FILE]` | Commented starter file (`.yaml`, `.toml` or `.json`). |
| `qualix convert SRC -o OUT [--optimize]` | Change format; `--optimize` factors repetition (below). |
| `qualix migrate OLD.json -o NEW.yaml` | Convert the previous format (optimized by default). |
| `qualix import-reports --from F --to URL -p P` | Copy a JSON history into a database. |

Logs are kept per run in `<archive_dir>/logs/<run>/<task>.log` (`logs/latest` → last run); the
end of a failed task's log is printed. Every run also writes `<archive_dir>/runs/<run>.json`
(status of each task), which `--reuse` and front ends use.

### Machine-readable output

For CI systems, scripts and front ends ([qualix-web](../qualix-web/README.md)):

- `qualix run/parse --format jsonl` prints only JSON lines on stdout: `run_started` (with the plan),
  `task_started` (with the log file), `task_finished`, `sink_started/progress/finished`, `message`,
  `run_finished`. Schema: `qualix schema --protocol` (protocol version 1; fields are only added
  within a version).
- `qualix graph`, `list`, `show`, `check`, `plugins` and `run --dry-run` print one JSON document
  with `--format json` (`jsonl` for run). `check` reports `{location, field, message}` errors.
- Exit codes: 0 success, 1 a task or sink failed, 2 configuration/lock/usage error, 130 cancelled
  (Ctrl+C or SIGTERM: running commands are killed).

### Reusing earlier results

`qualix run lib:test --reuse` runs `lib:test` but skips each of its dependencies that succeeded in
an earlier run and has not changed since (same resolved definition and same `inputs` or git state
of its working directory). Useful to run one step again without rebuilding everything before it;
keep build outputs out of git (`.gitignore`) so they do not count as changes.

## Optimizing a configuration

`qualix convert qualix.yaml -o qualix.yaml.new --optimize` (and `migrate`, by default):

- moves reports written into a shared folder below the config directory to each task's `${out}`;
- moves tags present on every task of a component to the component;
- turns tasks defined identically in several components into templates, and near-identical ones
  into one template whose differences are variables (`${unit_tests_build}`) set per component.

The result is checked to expand to exactly the same tasks; otherwise the file is left unchanged.
Variable names are derived from the surrounding flags or words: rename them freely.

## The previous format

Files in the `repository`/`subprojects`/`actions` format still run: they are converted in memory
with a warning. Convert them once with `qualix migrate qualix.json -o qualix.yaml`; event
`module` names are kept, so history and dashboards continue without a break.
