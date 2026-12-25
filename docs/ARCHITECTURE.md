# Architecture

Qualix controls the tools, but it does not measure the software. The tools run as usual commands.
Qualix reads the reports that they write and changes them into **events**. Then it sends the events
to **sinks**.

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
| `qualix-core` (import `qualix`) | The engine, the plugin API, the data model, the run sessions, the documents, and the protocol. | pydantic, yaml/toml, SQLAlchemy |
| `qualix-*` plugins | The format of one tool, or one destination. | `qualix-core` |
| `qualix` (import `qualix_cli`) | The `qualix` command: arguments, console output, and exit codes. | `qualix-core`, standard plugins |
| `qualix-web` | The web interface. | The `qualix` command (protocol v1) |

The `qualix` distribution gives the command and the standard plugins. The library alone is
`qualix-core`.

The CLI has no logic of its own. A run is `qualix.engine.session` (`prepare`, `execute`). The output
of `--format json` comes from `qualix.engine.documents`. Thus, all front ends operate in the same
way.

## Layers and their contracts

| Layer | Contains | Does not contain |
|---|---|---|
| CLI (`qualix_cli`: `app.py`, `commands.py`) | Commands, options, console output, and exit codes. | The operation of the tasks. |
| Engine (`engine/`) | Tasks, processes, the schedule, events, and gates. | Tools, report formats, and destinations. |
| Plugin API (`qualix.api`) | `Parser`, `ReportType`, `Sink`, `Options`, `Context`, `RunContext`, `TaskOutcome`, base parsers, and `records` helpers. | The internal parts of the engine. |
| Plugins (`qualix.std`, `qualix-plugins/*`) | The report format of one tool, or one destination. | Other plugins, commands, and the storage of other plugins. |
| Data model (`reports/`) | Records, events, the SQL history, and its views. | The source of the events. |

These rules keep the layers independent:

- **Only the engine starts processes.** Plugins do not run tools. Thus, a parser operates correctly
  with a report from all sources, and you can test it with a sample file.
- **Only sinks know the destinations.** Parsers return records. Storage, dashboards, and
  notifications are sinks, and you configure them one time.
- **Plugins import only `qualix.api`.** This API has a version (`API_VERSION`). The function
  `setup(app)` can specify the version that it must have.
- **The engine does not contain names of tools.** The standard report types and sinks are also a
  plugin (`qualix.std`). Qualix loads it in the same way as the other plugins.
- **Events are the contract** between the parsers and the sinks. Refer to [Events](EVENTS.md).
  Report types from plugins go to the database (`report_metrics`), the gates, and the BI tools
  without changes.

## The sequence of a run

1. **Configuration.** Qualix merges the file, its includes, and its profiles. Then it validates and
   expands them. It calculates all the values of each task before it starts a command. These values
   are the command, `cwd`, `env`, `timeout`, the `parse` settings, and the dependencies. To see
   them, use the command `qualix show`.
2. **Checks.** Qualix validates the options of the parsers and sinks with the `Options` of each
   plugin. It opens the sinks, connects to the databases, and locks the directories of the tasks.
3. **Schedule.** A task starts when the tasks in its `needs` and `after` are complete. The maximum
   number of tasks at the same time is `jobs`. If a task in `needs` fails, the tasks that depend on
   it are blocked. Each of these tasks records a `blocked` event.
4. **Command.** If there is no result in the cache, Qualix runs the command. The log goes to
   `<archive_dir>/logs/<run>/`.
5. **Reports.** Qualix parses the files that match `parse.files` or the defaults of the parser. It
   does this also if the command failed. If a necessary report is missing, the task has an error.
6. **Events.** Qualix makes one event for each report. The report type makes the summary. The event
   contains git data and refers to copies of the report files. The gates examine the event.
7. **Sinks.** Qualix calls `write` for each event. At the end, it calls `close`, and the dashboards
   publish. Then the hooks run.
8. **Exit code.** The exit code is not zero if a sink failed. It is also not zero if a task failed,
   had an error, was blocked, or had a failed gate. `allow_failure` prevents this for its task.

## Front ends

The CLI has an output for CI systems, scripts, and graphical front ends:

- `run --format jsonl` writes a stream of protocol messages. For their schema, use the command
  `qualix schema --protocol`.
- `--format json` writes a document for `graph`, `list`, `show`, `check`, and `plugins`.
- The directory `<archive_dir>/runs/` contains a manifest for each run.
- The plugins supply data for forms: titles, categories, icons, examples, and option schemas with UI
  hints.

[qualix-web](../qualix-web/README.md) uses only this output. It starts `qualix` processes and reads
their output. It does not depend on the internal parts of the engine. Thus, you can use it with each
version of Qualix that has the same protocol version.

## How to extend Qualix

- For a new tool, write a `Parser`. With a base parser, 20 lines are frequently sufficient. Refer to
  [Writing plugins](PLUGIN_API.md).
- For a new type of report, write a `ReportType`.
- For a new destination or notification, write a `Sink`.
- For a set of tasks that you can use again, write a template in the configuration or in a plugin.

A plugin is a package with a `qualix.plugins` entry point, or a local `.py` file in the `plugins:`
list.

## Security

- Do not write credentials in the configuration files. Use the environment or `.env`
  (`${env:NAME}`).
- Sinks that publish through the network (Confluence) verify TLS. They do not send credentials to a
  redirect address.
- Reports and logs can contain sensitive data, such as paths and the output of commands. Examine
  this data before you publish it.
