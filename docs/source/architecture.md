# Qualix Architecture

This page is a short overview. The detailed description is in
[docs/ARCHITECTURE.md](../ARCHITECTURE.md).

## Layers

```
qualix CLI (qualix-cli/src/qualix_cli: app.py, commands.py)
    │  run / parse / publish / check / list / show / plugins / schema / init / migrate
    ▼
engine (qualix-core/src/qualix/engine)
    config + interp   load the file (TOML/YAML/JSON), includes, profiles, templates, ${vars};
                      expand everything into a flat list of resolved tasks
    select            selectors, tags and 'needs' → the tasks to run, in dependency order
    Runner            schedules tasks (jobs, sequential components, needs/after, fail-fast)
    executor          the only place that starts processes: shell/argv, env, timeouts, logs
    lock              cross-process locks on the directories tasks run in
    cache             skips commands whose inputs did not change (cache: true)
    gates / hooks     quality gates on the results; commands run on task/run end
    plugins           loads qualix.std, entry points, then the 'plugins' list
    ▼
plugins (only through qualix.api)
    Parser            report files → records         (junit, gcov, cppcheck, lizard, gcc, graphviz...)
    ReportType        records → event summary         (unit_test, coverage, static_analysis...)
    Sink              events → destinations           (store, records, summary, confluence...)
    ▼
events (qualix-core/src/qualix/reports/events.py)
    one event per parsed report or blocked task: project, component, module, report_type, tool,
    schema_version, data, task, run_id, git, raw_reports
    ▼
sinks and stores
    store (qualix-core/src/qualix/reports/store.py): JSON history file or SQL database (SQLite, PostgreSQL,
    MariaDB) with tool-independent tables; dashboards (Confluence) read the store
```

## Pipeline of one task

1. The executor runs the task's command in its `cwd` (if it has one) and records the exit code.
2. Each `parse` entry's `files` are resolved and the parser converts them to records (its options
   were validated when the configuration was loaded).
3. The parsed files are copied to `<archive_dir>/raw-reports/` (content-addressed) and listed in
   the event's `raw_reports`.
4. The report type summarizes the records into the event's `data`.
5. The event and its records are written to every selected sink. At the end of the run, sinks'
   `close` publishes (e.g. dashboards); sinks with `when: manual` only publish with
   `qualix publish`.

## Principles

- The engine knows no tool, report type or destination by name: they all come from plugins,
  including the built-in `qualix.std`.
- Plugins never run commands and never open the history store.
- Everything is validated before anything runs: unknown keys, plugin options, sinks.
- The shared data model (`qualix.reports.analysis`, `qualix.reports.build`) makes different tools
  land in the same tables (see `docs/ANALYSIS_DATA_MODEL.md`, `docs/BUILD_DATA_MODEL.md`).

## Extending

See [docs/PLUGIN_API.md](../PLUGIN_API.md) for parsers, report types, sinks and templates.

## Security considerations

- Keep credentials out of configuration files: use the environment or `.env` (`${env:NAME}`).
- Sinks that publish over the network (Confluence) verify TLS and never forward credentials on
  redirects.
- Reports and logs may contain sensitive data (paths, captured output); review what you publish.
