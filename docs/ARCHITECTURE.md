# Architecture

Qualix orchestrates; it never measures. Tools run as ordinary commands, Qualix reads the reports
they leave behind, turns them into **events** and hands the events to **sinks**.

```
                     qualix.yaml (+ includes, profiles, .env)
                                    │
 qualix_cli (app.py, commands.py) ─┤
                                    ▼
 engine/config.py    load → validate (pydantic, unknown keys = errors) → expand
                     (templates, defaults, variables, paths) → resolved Tasks
 engine/plugins.py   qualix.std + entry points "qualix.plugins" + local files → QualixApp
 engine/run.py       select (selectors, tags, needs) → Runner
                       ├─ engine/lock.py      lock the working directories of the run
                       ├─ scheduler           thread pool, needs/after, fail-fast, Ctrl+C
                       ├─ engine/cache.py     skip unchanged commands (inputs / git state)
                       ├─ engine/executor.py  the only place processes start: shell/argv, env,
                       │                      timeout (process group killed), per-task log
                       ├─ parse               Parser.parse(files, options, ctx) → records
                       ├─ event               ReportType.summarize/tool/metrics + git + raw snapshots
                       ├─ engine/gates.py     limits and regressions on event data
                       ├─ sinks               write(event, records), task hooks, close(outcomes)
                       └─ hooks               shell commands on task/run end
```

## Packages

| Distribution | Contents | Depends on |
|---|---|---|
| `qualix-core` (import `qualix`) | engine, plugin API, data model, run sessions, documents, protocol | pydantic, yaml/toml, SQLAlchemy |
| `qualix-*` plugins | one tool's format or one destination | `qualix-core` |
| `qualix` (import `qualix_cli`) | the `qualix` command: arguments, console output, exit codes | `qualix-core`, standard plugins |
| `qualix-web` | web interface | the `qualix` command (protocol v1) |

The `qualix` distribution gives the command and the standard plugins; the library alone is
`qualix-core`. The CLI holds no logic of its own: a run is `qualix.engine.session`
(`prepare`, `execute`), and what `--format json` prints comes from `qualix.engine.documents`, so
any other front end gets exactly the same behaviour.

## Layers and their contracts

| Layer | Knows | Does not know |
|---|---|---|
| CLI (`qualix_cli`: `app.py`, `commands.py`) | commands, options, console output, exit codes | task semantics |
| Engine (`engine/`) | tasks, processes, scheduling, events, gates | any tool, report format, destination |
| Plugin API (`qualix.api`) | `Parser`, `ReportType`, `Sink`, `Options`, `Context`, `RunContext`, `TaskOutcome`, base parsers, `records` helpers | the engine's internals |
| Plugins (`qualix.std`, `qualix-plugins/*`) | one tool's report format, or one destination | other plugins, commands, storage of others |
| Data model (`reports/`) | records, events, the SQL history and its views | where events come from |

Rules that keep the coupling low:

- **Only the engine starts processes.** Plugins never run tools, so a parser works whatever built
  the report and can be tested with a sample file.
- **Only sinks see destinations.** Parsers return records; storage, dashboards and notifications
  are sinks configured once.
- **Plugins import only `qualix.api`.** It is versioned (`API_VERSION`); `setup(app)` may require a
  version.
- **The engine has no tool names.** Even the standard report types and sinks are a plugin
  (`qualix.std`), loaded like the others.
- **Events are the contract** between producers and consumers ([EVENTS.md](EVENTS.md)); report
  types added by plugins reach the database (`report_metrics`), gates and BI tools unchanged.

## A run, step by step

1. **Configuration**: the file, its includes and profiles are merged, validated and expanded;
   every task is resolved (command, cwd, env, timeout, parse settings, dependencies) before
   anything runs. `qualix show` prints this resolved form.
2. **Checks**: parser/sink options validated against each plugin's `Options`; sinks opened
   (databases connected); working directories locked.
3. **Scheduling**: a task starts when its `needs`/`after` are done; up to `jobs` at once. A failed
   `needs` blocks its dependents (they record a `blocked` event).
4. **Execution**: unless cached, the command runs with its log in `<archive_dir>/logs/<run>/`.
5. **Parsing**: files matching `parse.files` (or the parser's defaults) are parsed even if the
   command failed; missing required reports are errors.
6. **Events**: one per parsed report, summarized by its report type, with git info and
   content-addressed snapshots of the report files; gates evaluate it.
7. **Sinks**: `write` per event; at the end, `close` (dashboards publish) and the hooks.
8. **Exit code**: non-zero if a task is not ok (failed, error, blocked, failed gate) unless
   `allow_failure`, or a sink failed.

## Front ends

The CLI has a machine-readable side for CI systems, scripts and graphical front ends:
`run --format jsonl` (a stream of protocol messages, `qualix schema --protocol`), `--format json`
documents for `graph`, `list`, `show`, `check`, `plugins`, run manifests in
`<archive_dir>/runs/`, and plugin presentation metadata (titles, categories, icons, examples,
option schemas with UI hints). [qualix-web](../qualix-web/README.md) is built only on these: it starts
`qualix` processes and reads their output, so it never depends on the engine's internals and
works with any qualix speaking the same protocol version.

## Extending

- A new tool: a `Parser` (often 20 lines on a base parser), see [PLUGIN_API.md](PLUGIN_API.md).
- A new kind of report: a `ReportType`.
- A new destination or notification: a `Sink`.
- Reusable task sets: templates in the configuration, or shipped by a plugin.

Plugins are packages with a `qualix.plugins` entry point, or local `.py` files listed in
`plugins:`.

## Security considerations

- Keep credentials out of configuration files: use the environment or `.env` (`${env:NAME}`).
- Sinks that publish over the network (Confluence) verify TLS and never forward credentials on
  redirects.
- Reports and logs may contain sensitive data (paths, captured output); review what you publish.
