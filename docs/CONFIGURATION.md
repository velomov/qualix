# Configuration

Qualix runs **tasks**. A task has a command, a directory where the command runs, and, if applicable,
the report files that Qualix must read. Qualix does not include a test tool or an analysis tool.
You can use it with all build systems, languages, and directory layouts. Examples are CMake, Make,
Cargo, pytest, npm, Yocto, and shell scripts.

```
command (any tool) ──► report files ──► parser ──► event ──► gates ──► sinks (history, dashboards…)
```

The configuration file is `qualix.yaml`, `qualix.yml`, `qualix.toml`, or `qualix.json`. All these
formats have the same functions. If you do not use the option `-c`, Qualix looks for the file in the
current directory, and then in its parent directories. An unknown key is an error. Thus, Qualix finds
incorrect spelling.

To make a new configuration:

1. Use the command `qualix init` to write a first file.
2. Edit the file.
3. Use the command `qualix check` to find errors.
4. Use the command `qualix run --dry-run` to see the sequence of the tasks.

For a full example with CMake, Make, Python, and Rust, refer to
[examples/qualix.toml](../examples/qualix.toml).

To get completion and error messages in your editor:

1. Use the command `qualix schema -o qualix.schema.json`. The schema includes the options of all the
   installed plugins.
2. In a YAML file, write `# yaml-language-server: $schema=qualix.schema.json` on the first line.
   In a JSON file, add the key `"$schema"`.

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

| Key | Description |
|---|---|
| `project` | The name that Qualix writes in each event. |
| `plugins` | More plugin modules (`qualix_foo`) or local files (`tools/my_parser.py`). Qualix finds the installed plugins automatically. |
| `autoload_plugins` | If this is `true`, Qualix loads the installed plugins (entry points `qualix.plugins`). The default is `true`. |
| `include` | Other files or globs, such as `[components/*.yaml]`. Qualix merges them below this file. Thus, each team can have its own file. |
| `env_file` | A file with environment variables. The default is `.env`. Qualix loads it if it is there, but does not replace variables that have a value. |
| `vars` | Variables that you can use in all the file as `${name}`. |
| `defaults` | Task fields that apply to all the tasks, such as `timeout`, `env`, and `tags`. |
| `templates` | Sets of tasks that you can use again. |
| `components` | The parts of your product, such as a library, a service, a crate, or an image. |
| `tasks` | The tasks that are not part of a component. |
| `sinks` | The destinations of the results. |
| `gates` | The quality gates. |
| `hooks` | The commands that run when a task or the run ends. |
| `profiles` | Changes to the configuration that you apply with `--profile NAME`. |
| `jobs` | The maximum number of tasks that run at the same time. The option `-j` replaces this value. |
| `archive_dir` | The directory for the logs, the `${out}` directories, the cache, and the copies of the reports. The default is `.qualix`. |

A relative path starts at the directory of the configuration file. The `cwd` of a task starts at the
`path` of its component.

## Tasks

| Field | Description |
|---|---|
| `run` | A shell command, or a list of shell commands. Qualix runs a list in sequence and stops at the first failure. |
| `argv` | The program and its arguments. Qualix does not use a shell. |
| `shell` | `bash`, `sh`, `pwsh`, `cmd`, or a full prefix such as `[bash, -euo, pipefail, -c]`. The default is the shell of the system. |
| `cwd` | The directory where the command runs. The default is the component path. If there is no component path, the default is the configuration directory. |
| `env` | More environment variables. |
| `timeout` | The time limit, in seconds or as a duration: `90`, `90s`, `10m`, `2h`. At the limit, Qualix stops the command and all its processes. |
| `needs` | The tasks that must be **successful** first: `build` (same component), `lib:build`, `*:build`. When you select a task, Qualix also adds these tasks. |
| `after` | The tasks that must end first. Their results have no effect. |
| `ok_exit_codes` | The exit codes that show success. The default is `[0]`. With `any`, only the reports show the result. Use `any` for test tools with exit code 1 for a test failure. |
| `allow_failure` | If this is `true`, Qualix reports a failure of the task, but the run does not fail. |
| `parse` | `{with: <parser>, files: <glob or list>, required: true/false, report_type: …, <parser options>}`, or a list of these. |
| `out` | The value of `${out}`. The default is `<archive_dir>/out/<component>/<task>`. Qualix makes the directory when a task uses it. |
| `copy_log` | If this is `true`, Qualix also copies the log to `${out}/<task>.log` when the command ends. Then the last log is with the reports of the task. The log of the run stays in `<archive_dir>/logs/<run_id>/`. To apply this to all the tasks, set it in `defaults`. |
| `cache`, `inputs` | Qualix does not run the command again if there were no changes after its last success. Refer to [Cache](#cache). |
| `sinks` | The only sinks that receive the events of this task. |
| `source_dir` | The directory from which Qualix records the git branch and commit. The default is `cwd`. |
| `tags` | Labels that you can use to select tasks. |
| `metadata` | More values for the event. `metadata.component` and `metadata.module` replace the component and the module of the event. |
| `description` | A text that describes the task. |
| `enabled` | If this is `false`, Qualix does not run the task. |
| `vars` | Variables for this task. |

If a task has no `run` and no `argv`, Qualix only reads its reports. Use such a task for reports that
a different system writes, such as a Yocto build or a CI server.

In a component, the tasks run in the sequence of the file. This is the default (`sequential: true`).
With `sequential: false`, only `needs` and `after` control the sequence. Different components run at
the same time, up to the limit in `jobs`.

A task has one of these results:

| Result | Description |
|---|---|
| `success` | The task completed correctly. |
| `failed` | The exit code is not in `ok_exit_codes`. |
| `error` | The time limit ended, a report is missing, or a parser or a sink had an error. |
| `blocked` | A task in `needs` was not successful. If the blocked task has reports, Qualix records a `blocked` event. |
| `skipped` | The task is disabled. |

If a command fails, Qualix continues to read and publish its reports.

## Variables

You can use these variables:

```
${name} / ${vars.name}        vars: project < template < component < task
${component.name} ${component.path} ${task.name} ${task.id} ${project}
${config_dir} ${archive_dir} ${out} ${python}      (${python}: the interpreter running qualix)
${env:NAME}  ${env:NAME:-default}
$${literal}
```

`${python}` is the Python interpreter that runs Qualix. Use `$${literal}` to write `${literal}` as
text. A variable can contain other variables.

You can set the same variable in the `vars` of more than one level. Then a task has priority over its
component, a component has priority over its templates, and a template has priority over the project.

Qualix does not change other names, such as `${HOME}` and `${CC}`. The shell replaces them.

## Templates

A template is a set of tasks that many components can use:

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

A template can also `use` other templates. A plugin can supply templates. To see them, use the
command `qualix plugins`. Qualix applies a template only when a component uses it.

## Sinks

A sink is a destination for the results:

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

Qualix opens the sinks and connects to the databases before it starts the tasks. Thus, you see an
incorrect URL or a missing credential immediately, and not after the build.

The key `when` controls when a sink publishes:

- With `when: run`, the sink publishes at the end of each run that made events. This is the default.
- With `when: manual`, the sink publishes only when you use the command `qualix publish`.

Qualix shows the progress, such as `Publishing dashboard… page 3/12 published`.

## Gates

A gate is a limit for a value in an event:

```yaml
gates:
  - {report_type: unit_test, metric: tests.failed, max: 0}
  - {report_type: coverage, metric: summary.line_percent, min: 80, tasks: ["core:*"]}
  - {report_type: static_analysis, metric: findings_summary.error, max_increase: 0}   # no new errors
  - {name: coverage-trend, report_type: coverage, metric: summary.line_percent,
     max_decrease: 1, level: warning}
```

`metric` is the path of a value in the `data` of the event, with dots between the names. Refer to
[Events](EVENTS.md).

- `min` and `max` are fixed limits.
- `max_increase` and `max_decrease` are limits for the change from the previous event. Qualix finds
  that event in the first `store` sink, for the same component and module.

If a gate fails, the task is not correct, and the exit code of the run is 1. But the tasks that need
this task can continue. With `level: warning`, Qualix only shows a message.

## Hooks

A hook is a command that Qualix runs when a task or the run ends:

```yaml
hooks:
  on_task_failed: notify-send "qualix" "$QUALIX_TASK: $QUALIX_MESSAGE"
  on_run_end: ./scripts/post-to-chat.sh "$QUALIX_STATUS" "$QUALIX_FAILED" "$QUALIX_SUMMARY"
  timeout: 1m
```

The hooks run in the configuration directory. `on_task_end` runs for each task. If a hook fails,
Qualix only shows a warning. Qualix gives these environment variables to the hooks:

| Hooks | Variables |
|---|---|
| All | `QUALIX_PROJECT`, `QUALIX_RUN_ID`, `QUALIX_CONFIG` |
| Task hooks | `QUALIX_TASK`, `QUALIX_STATUS`, `QUALIX_MESSAGE`, `QUALIX_GATES` |
| Run hook | `QUALIX_STATUS`, `QUALIX_FAILED`, `QUALIX_SUMMARY` (a JSON file with the result of each task) |

A plugin can do the same in Python with `Sink.task_started`, `Sink.task_finished`, and `Sink.close`.

## Cache

With `cache: true`, Qualix does not run a command again if its result cannot change:

```yaml
tasks:
  complexity:
    run: ${python} -m qualix_lizard src -o ${out}/lizard.json
    cache: true
    inputs: ["src/**/*.c", "src/**/*.h"]   # without inputs: the git state of cwd
    parse: {with: lizard, files: "${out}/lizard.json"}
```

Qualix compares the definition of the task and its `inputs` with the last success. If there are no
`inputs`, Qualix uses the git state of `cwd`. If there are no changes, Qualix does not run the
command. But it reads and publishes the reports again, and thus dashboards get data for each run.

Qualix runs the command again in these conditions:

- a definition or an input changed
- a report is missing
- the task was not successful after the last change
- you use the option `--no-cache`.

## Locks

Each run locks the directories where its tasks run. If a different run has a lock on one of these
directories, `qualix run` stops and shows the owner of the lock. This applies to all configurations.

- To wait for the other run, use the option `--wait`.
- To disable the locks, use the option `--no-lock`. If two runs use the same directory at the same
  time, they can damage the files of each other.

## Profiles

A profile contains changes to the configuration:

```yaml
profiles:
  ci:
    jobs: 8
    sinks: {history: {target: "${env:QUALIX_REPORT_DB}"}, dashboard: {when: run}}
    gates: [{report_type: unit_test, metric: tests.failed, max: 0}]
```

The command `qualix run --profile ci` merges the profile into the configuration at all levels.
A list in the profile replaces the full list in the file. You can use `--profile` more than one time.

## Commands

| Command | Description |
|---|---|
| `qualix run [SELECTOR...]` | Runs the tasks. Refer to [Options of the run command](#options-of-the-run-command). |
| `qualix parse [SELECTOR...]` | Reads the reports that are there, but does not run the commands. |
| `qualix list` | Shows the tasks. |
| `qualix show TASK...` | Shows all the values of a task. `--provenance` also shows the source of each field. |
| `qualix graph [SELECTOR...]` | Shows the task graph as JSON, Graphviz DOT (`-f dot`), or Mermaid (`-f mermaid`). |
| `qualix check [--connect]` | Finds errors in the configuration, the plugin options, the gates, and the sinks. `--connect` also opens the stores. |
| `qualix plugins` | Shows the plugins, parsers, sinks, report types, and templates. |
| `qualix publish [SINK...]` | Publishes the stored history to the dashboards. |
| `qualix schema [--events \| --protocol]` | Shows the JSON Schema of the configuration, the events, or the messages of the CLI protocol. |
| `qualix init [FILE]` | Writes a first file with comments (`.yaml`, `.toml`, or `.json`). |
| `qualix convert SRC -o OUT [--optimize]` | Changes the format of a file. For `--optimize`, refer to [Optimize a configuration](#optimize-a-configuration). |
| `qualix migrate OLD.json -o NEW.yaml` | Converts a file from the previous format. It also optimizes the file by default. |
| `qualix import-reports --from F --to URL -p P` | Copies a JSON history into a database. |

### Options of the run command

A selector is `comp:task`, a component, a task name, or a glob.

| Option | Description |
|---|---|
| `-t TAG` | Runs only the tasks with this tag. |
| `-j N` | Sets the maximum number of tasks that run at the same time. |
| `-p PROFILE` | Applies a profile. |
| `-n`, `--dry-run` | Shows the sequence, but does not run the tasks. |
| `--no-deps` | Runs only the selected tasks, without the tasks in their `needs`. |
| `--downstream` | Also runs all the tasks that depend on the selected tasks. |
| `--reuse`, `--reuse-from RUN` | Does not run a dependency again if it was successful before and did not change. Refer to [Use results again](#use-results-again). |
| `-x`, `--fail-fast` | Stops at the first failure. |
| `--no-sinks` | Does not send the results to the sinks. |
| `--sink NAME` | Uses only this sink. You can use this option more than one time. |
| `--no-cache` | Runs all the commands, also when there are no changes. |
| `--wait`, `--no-lock` | Refer to [Locks](#locks). |
| `-v` | Shows the full output of each task. |
| `--format jsonl` | Writes messages for other programs. Refer to [Output for other programs](#output-for-other-programs). |
| `--run-id ID` | Sets the ID of the run. |

### Logs and run files

Qualix keeps the log of each task in `<archive_dir>/logs/<run>/<task>.log`. The link `logs/latest`
goes to the last run. If a task fails, Qualix also shows the end of its log.

Each run also writes the file `<archive_dir>/runs/<run>.json` with the status of each task. The option
`--reuse` and the front ends use this file.

### Output for other programs

CI systems, scripts, and front ends such as [qualix-web](../qualix-web/README.md) can read the output
of Qualix.

With `--format jsonl`, `qualix run` and `qualix parse` write only JSON lines on stdout:

- `run_started`, with the plan
- `task_started`, with the log file
- `task_finished`
- `sink_started`, `sink_progress`, and `sink_finished`
- `message`
- `run_finished`.

To get the schema of these messages, use the command `qualix schema --protocol`. The protocol version
is 1. In one version, Qualix can add fields, but it does not remove or change them.

With `--format json`, these commands write one JSON document: `qualix graph`, `list`, `show`,
`check`, and `plugins`. For `qualix run --dry-run`, use `--format jsonl`. The errors of
`qualix check` have the format `{location, field, message}`.

| Exit code | Description |
|---|---|
| 0 | Success. |
| 1 | A task or a sink failed. |
| 2 | The configuration, a lock, or the command line has an error. |
| 130 | Ctrl+C or SIGTERM stopped the run. Qualix stops the commands that run. |

### Use results again

The command `qualix run lib:test --reuse` runs `lib:test`. But it does not run a dependency again if
these two conditions are true:

- the dependency was successful in an earlier run
- its definition and its `inputs` did not change. If there are no `inputs`, Qualix uses the git state
  of its directory.

Use this option to run one task again without a full build. Add the build files to `.gitignore`.
If you do not, git reports them as changes, and Qualix runs the dependencies again.

## Optimize a configuration

To remove repeated text from a configuration, use this command:

```bash
qualix convert qualix.yaml -o qualix.yaml.new --optimize
```

The command `qualix migrate` does the same by default. The command makes these changes:

- If a task writes its reports in a shared directory below the configuration directory, it moves them
  to the `${out}` of the task.
- If all the tasks of a component have the same tag, it moves the tag to the component.
- If many components have the same task, it makes a template.
- If the tasks are almost the same, it makes one template with variables, such as
  `${unit_tests_build}`. Each component sets its values.

Qualix makes sure that the new file gives the same tasks. If a change does not give the same tasks,
Qualix does not make that change. The names of the variables come from the adjacent options or words. You can change these names.

## The previous format

Qualix can also run files in the previous format, with the keys `repository`, `subprojects`, and
`actions`. It converts them in memory and shows a warning. To convert a file permanently, use this
command:

```bash
qualix migrate qualix.json -o qualix.yaml
```

The `module` names of the events stay the same. Thus, the history and the dashboards continue
correctly.
