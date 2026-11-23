# Configuration (format v3)

Qualix runs **tasks**. A task is a command, where to run it, and (optionally) which report files
to parse afterwards. Qualix does not run test frameworks or analyzers itself. It does not assume
a build system, a language or a directory layout. CMake, Makefiles, Cargo, pytest, npm, Yocto and
shell scripts are all used the same way.

```
command (any tool)  ──►  report files  ──►  parser  ──►  event  ──►  sinks (history, dashboards…)
```

The file is `qualix.toml` (or `qualix.yaml`, `qualix.yml`, `qualix.json`). Qualix looks for it in
the current directory and then in parent directories, unless you pass `-c`. Unknown keys are
errors, so typos are reported. `qualix schema -o qualix.schema.json` writes a JSON Schema that
also covers the options of every loaded plugin, so editors can complete and validate the file.

Start with `qualix init`, then `qualix check` and `qualix run --dry-run`.

## Minimal file

```toml
project = "acme"

[sinks.history]
use = "store"
target = ".qualix/history.json"

[components.backend]
path = "services/backend"
tasks.test = { run = "pytest --junitxml=${out}/junit.xml", parse = { with = "junit", files = "${out}/junit.xml" } }
```

## Top level

| Key | Meaning |
|---|---|
| `project` | Name stored in every event. |
| `plugins` | Plugin modules (`"qualix_junit"`) or local files (`"tools/my_parser.py"`). |
| `autoload_plugins` | Also load installed `qualix.plugins` entry points (default `true`). |
| `include` | Other config files or globs merged under this one (`["components/*.toml"]`), so each team can own a file. |
| `env_file` | Loaded into the environment if present (default `.env`). It never overrides variables that are already set. |
| `vars` | Variables usable everywhere as `${name}`. |
| `defaults` | Task fields applied to every task (`timeout`, `env`, `tags`...). |
| `templates` | Reusable task sets. |
| `components` | Units of your product (library, service, crate, image...). |
| `tasks` | Tasks that belong to no component. |
| `sinks` | Destinations for the results. |
| `profiles` | Overlays applied with `--profile NAME`. |
| `jobs` | Tasks run at the same time (`-j` overrides it). |
| `archive_dir` | Logs, `${out}` directories and raw report snapshots (default `.qualix`). |

Relative paths are resolved against the configuration file. A component's `path` is resolved
against the configuration file too. A task's `cwd` is resolved against its component path.

## Tasks

| Field | Meaning |
|---|---|
| `run` | Shell command. A list of strings runs several commands in order and stops at the first failure. |
| `argv` | Program and arguments, run without a shell. |
| `shell` | `"bash"`, `"sh"`, `"pwsh"`, `"cmd"`, or a full prefix such as `["bash", "-euo", "pipefail", "-c"]`. The default is the system shell. |
| `cwd` | Working directory. The default is the component path, or the config directory. |
| `env` | Extra environment variables. |
| `timeout` | Seconds or a duration: `90`, `"90s"`, `"10m"`, `"2h"`. When it expires, the whole process tree is killed. |
| `needs` | Tasks that must **succeed** first. `"build"` refers to a task in the same component, `"lib:build"` to another component's task, and globs such as `"*:build"` are allowed. |
| `after` | Ordering only: the task runs after these tasks, whatever their outcome. |
| `ok_exit_codes` | Exit codes that mean success (default `[0]`). With `"any"`, only the reports decide. Use this for test runners that exit non-zero when tests fail. |
| `allow_failure` | The task is reported but does not fail the run. |
| `parse` | `{ with = "<parser>", files = "<glob or list>", required = true/false, ...parser options }`. It can also be a list of these. |
| `out` | Value of `${out}`. The default is `<archive_dir>/out/<component>/<task>`, created on demand. |
| `sinks` | Send this task's events only to these sinks. |
| `source_dir` | Directory whose git branch and commit are recorded (default: `cwd`). |
| `tags`, `metadata`, `description`, `enabled`, `vars` | As their names say. `metadata.component` and `metadata.module` override the event's component and module. |

Tasks with no `run` or `argv` only parse. Use this for reports produced elsewhere, such as a
Yocto or CI build.

Within a component, tasks run in declaration order by default (`sequential = true`). Tasks of
different components run in parallel up to `jobs`. Set `sequential = false` on a component so
that only `needs` and `after` order its tasks.

**Outcomes:** `success`, `failed` (exit code not accepted), `error` (timeout, missing report,
parser error, sink error), `blocked` (a `needs` task did not succeed; reporting tasks then
record a `blocked` event), and `skipped` (disabled). If a command fails, its reports are still
parsed and published.

## Variables

```
${name} / ${vars.name}      vars: project < template < component < task
${component.name} ${component.path} ${task.name} ${task.id} ${project}
${config_dir} ${archive_dir} ${out} ${python}
${env:NAME}  ${env:NAME:-default}
$${literal}
```

Variables Qualix doesn't know, such as `${HOME}` or `${CC}`, are left for the shell. Variables
can refer to other variables (`dir = "${component.path}/build"`).

## Templates

```toml
[templates.cmake-lib]
vars = { build_dir = "build" }
tasks.build = { run = "cmake -S . -B ${build_dir} && cmake --build ${build_dir} -j" }
tasks.test  = { run = "ctest --test-dir ${build_dir} --output-junit ${out}/junit.xml", needs = ["build"],
                parse = { with = "junit", files = "${out}/junit.xml" } }

[components.net]
path = "libs/net"
use = ["cmake-lib", "c-analysis"]      # several templates, applied in order
vars = { build_dir = "out" }           # per-component value
tasks.test = { timeout = "1h" }        # deep-merged over the template task
tasks.coverage = false                 # remove a template task
```

A template can `use` other templates. Plugins can also ship templates (`app.add_template`). They
are only suggestions and are never applied unless a component asks for them.

## Sinks

```toml
[sinks.history]                 # 'use' defaults to the entry name
use = "store"
target = "${env:QUALIX_REPORT_DB:-.qualix/history.json}"   # JSON file or SQLAlchemy URL

[sinks.records]                 # every parsed record as JSON Lines
path = ".qualix/records.jsonl"

[sinks.summary]                 # outcome of every task (CI annotations, gates)
path = ".qualix/summary.json"

[sinks.dashboard]
use = "confluence"              # from qualix_confluence; reads the store above
server_url = "https://example.atlassian.net/wiki"
space_key = "QA"
parent_page_id = "123456"
```

Sinks are opened before any task starts, so a missing credential fails immediately and not after
a long build. Use `--no-sinks` for local experiments, `--sink NAME` to pick sinks, and
`qualix publish [NAME]` to rerun end-of-run publishers without running tasks.

## Profiles

```toml
[profiles.ci]
jobs = 8
sinks.history.target = "${env:QUALIX_REPORT_DB}"
components.firmware.vars = { flags = "-Werror" }
```

`qualix run --profile ci` deep-merges the profile over the file. You can pass `--profile` more
than once.

## Commands

| Command | |
|---|---|
| `qualix run [SELECTOR...]` | Run tasks. A selector is `comp:task`, a component, a task name or a glob. Options: `-t TAG`, `-j N`, `-p PROFILE`, `--dry-run`, `--no-deps`, `-x/--fail-fast`, `--no-sinks`, `--sink`, `-v`. |
| `qualix parse [SELECTOR...]` | Parse existing reports without running commands. |
| `qualix list [SELECTOR...]` | Tasks, commands, parsers, needs and tags. |
| `qualix show TASK...` | Fully resolved tasks (`--json`). |
| `qualix check` | Validate the configuration, plugin options and sinks. |
| `qualix plugins` | Plugins, parsers, sinks, report types and templates. |
| `qualix publish [SINK...]` | Run sink publishers (dashboards) from the stored history. |
| `qualix schema` | JSON Schema for editors. |
| `qualix init` | Starter file. |
| `qualix migrate qualix.json -o qualix.toml` | Convert the previous format. |

Logs of every command are written to `<archive_dir>/logs/<run>/<task>.log`, and `logs/latest`
points to the last run. When a task fails, the last lines of its log are printed.

## Migrating from the previous format

`qualix migrate qualix.json -o qualix.toml` converts `repository`/`subprojects`/`actions` files:

- report targets repeated on every action become sinks;
- components get a `path`, so `cwd` and `files` become relative;
- the common source root becomes `vars.root`;
- tasks that are identical across components become templates;
- event `module` names are kept, so the history and dashboards continue without a break;
- `lizard:analyze` becomes a command (`${python} -m qualix_lizard ...`) followed by the `lizard`
  parser;
- Confluence publishing becomes a sink.

Previous-format files still run unchanged with `qualix run -c qualix.json`.
