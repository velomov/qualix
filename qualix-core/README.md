# qualix-core

The Qualix library: the task engine, the plugin API and the report data model. It has no command
line: install [`qualix`](../qualix-cli/README.md) for the `qualix` command, and
[`qualix-web`](../qualix-web/README.md) for the web interface.

Depend on `qualix-core` when you write a **plugin** or another **front end**.

| Module | |
|---|---|
| `qualix.api` | Plugin API: `Parser`, `ReportType`, `Sink`, `Options`, `ui()` hints, base parsers for the shared data model, `qualix.api.records` helpers. See [Writing plugins](../docs/PLUGIN_API.md). |
| `qualix.engine` | Configuration (load, validate, expand), planning (`select`, `plan`), `Runner`, executor, locks, cache, gates, migration/conversion, JSON schemas. |
| `qualix.engine.session` | A complete run without any user interface: `prepare(RunRequest)` then `execute(prepared, reporter)`, returning a `RunResult` with the exit code. |
| `qualix.engine.documents` | The JSON documents front ends consume: graph, tasks, plan, check (structured errors), plugins. |
| `qualix.engine.protocol` | The CLI protocol (version 1): message models, JSON-lines writer and reporter. |
| `qualix.reports` | Records, events and the history stores (JSON file, SQL with BI views). |
| `qualix.std` | Built-in plugin: standard report types and the `store`, `records`, `summary` sinks. |

```python
from qualix.engine import Reporter, session

prepared = session.prepare(session.RunRequest(config="qualix.yaml", selectors=["lib:test"],
                                              reuse="any"))
result = session.execute(prepared, reporter=Reporter())   # Reporter: override to show progress
print(result.status, result.counts)
```

Plugins are found through the `qualix.plugins` entry-point group. Optional extras:
`qualix-core[postgresql]`, `qualix-core[mariadb]` (database drivers for the history store).
