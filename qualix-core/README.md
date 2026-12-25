# qualix-core

This is the Qualix library. It contains the task engine, the plugin API, and the data model for the
reports. It has no command line. For the `qualix` command, install
[`qualix`](../qualix-cli/README.md). For the web interface, install
[`qualix-web`](../qualix-web/README.md).

Use `qualix-core` as a dependency when you write a **plugin** or a different **front end**.

| Module | Contents |
|---|---|
| `qualix.api` | The plugin API: `Parser`, `ReportType`, `Sink`, `Options`, the `ui()` hints, the base parsers for the shared data model, and the `qualix.api.records` helpers. Refer to [Writing plugins](../docs/PLUGIN_API.md). |
| `qualix.engine` | The configuration (load, validate, expand), the plan (`select`, `plan`), `Runner`, the executor, the locks, the cache, the gates, the conversion of formats, and the JSON schemas. |
| `qualix.engine.session` | A full run without a user interface. Call `prepare(RunRequest)`, and then `execute(prepared, reporter)`. The result is a `RunResult` with the exit code. |
| `qualix.engine.documents` | The JSON documents for front ends: graph, tasks, plan, check (structured errors), and plugins. |
| `qualix.engine.protocol` | The CLI protocol (version 1): the message models, and the writer and reporter for JSON lines. |
| `qualix.reports` | The records, the events, and the history stores (a JSON file, or SQL with BI views). |
| `qualix.std` | The internal plugin: the standard report types, and the sinks `store`, `records`, and `summary`. |

```python
from qualix.engine import Reporter, session

prepared = session.prepare(
    session.RunRequest(config="qualix.yaml", selectors=["lib:test"], reuse="any")
)
result = session.execute(prepared, reporter=Reporter())  # Reporter: override to show progress
print(result.status, result.counts)
```

Qualix finds the plugins through the entry point group `qualix.plugins`. For a PostgreSQL or MariaDB
history store, install the extra `qualix-core[postgresql]` or `qualix-core[mariadb]`. These extras
contain the database drivers.
