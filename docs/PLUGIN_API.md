# Writing plugins

A plugin is a Python module with a `setup(app)` function. It imports only `qualix.api`. It can add
these items:

| Item | Function | When Qualix calls it |
|---|---|---|
| `Parser` | Changes report files into records. | After the command of the task, for each `parse` entry. |
| `ReportType` | Changes records into the summary of the event (`event["data"]`). | One time for each parsed report. |
| `Sink` | Sends events to a destination, such as a database, a dashboard, a chat, or S3. | `write` for each event, and `close` at the end of the run. |
| Template | Supplies tasks that you can use again (`app.add_template`). | When a component has `use = "<name>"`. |

Two rules apply to all plugins:

- **A plugin does not run commands.** The core runs the `run` command of each task. The core also
  controls the time limits, the logs, the environment, and the parallel tasks.
- **A plugin does not open the history store.** The sinks receive the events.

Thus, you can test a parser with only a report file. The parser operates in the same way for all
sources of the report.

## A parser in 20 lines

```python
# tools/eslint_parser.py  (listed in the config: plugins: [tools/eslint_parser.py])
import json
from typing import Optional

from pydantic import Field
from qualix.api import Options, Parser
from qualix.api.records import STATIC_ANALYSIS, finalize_findings, make_finding, make_run


class EslintOptions(Options):  # validated; unknown keys are errors
    source_root: Optional[str] = Field(default=None, description="Paths stored relative to it")


class EslintParser(Parser):
    name = "eslint"  # parse = { with = "eslint", files = "..." }
    report_type = STATIC_ANALYSIS  # lands in the shared findings tables
    description = "ESLint JSON (eslint -f json -o report.json)"
    Options = EslintOptions
    default_files = ["eslint-report.json"]

    def parse(self, files, options, ctx):
        records = [make_run(STATIC_ANALYSIS, "eslint", None, str(files[0]))]
        for path in files:
            for entry in json.loads(path.read_text()):
                for message in entry["messages"]:
                    records.append(
                        make_finding(
                            "eslint",
                            rule_id=message.get("ruleId") or "parse-error",
                            message=message["message"],
                            tool_severity=str(message["severity"]),
                            severity="error" if message["severity"] == 2 else "warning",
                            file=entry["filePath"],
                            line=message.get("line"),
                            column=message.get("column"),
                        )
                    )
        return finalize_findings(records, base_dir=str(ctx.cwd), source_root=options.source_root)


def setup(app):
    app.add_parser(EslintParser)
    return {"version": "1.0", "api_version": 1}
```

```yaml
components:
  web:
    path: web
    tasks:
      lint:
        run: npx eslint -f json -o ${out}/eslint.json src
        ok_exit_codes: [0, 1]
        parse: {with: eslint, files: "${out}/eslint.json"}
```

`ctx` (`qualix.api.Context`) gives these items to the parser: `project`, `component`, `task`, `cwd`,
`out`, `metadata`, `git`, `patterns`, and `resolve(path)`. `patterns` contains the resolved globs of
`files`.

The argument `files` contains the files that match `parse.files` or `default_files`. If no file
matches, the core reports an error. To prevent this, set `files_required = False` in the parser or
`required = false` in the task.

Records are dictionaries. The helpers in `qualix.api.records` make records for findings, code
metrics, compiler diagnostics, and dependency graphs. These records go into the shared tables, which
are independent of the tools. Refer to the [analysis data model](ANALYSIS_DATA_MODEL.md) and the
[build data model](BUILD_DATA_MODEL.md).

- A test parser makes `{suite, test, classname, status, time}` records for the `unit_test` report
  type.
- A coverage parser makes `lines_*`, `branches_*`, and `functions_*` counts for each file, for
  `coverage`.

## A shorter parser with a base class

For findings, metrics, compiler diagnostics, and dependency graphs, use a base class. The base
classes are `FindingsParser`, `MetricsParser`, `BuildDiagnosticsParser`, and
`DependencyGraphParser`. Then your code reads only one file. The base class supplies these
functions:

- the options `source_root`, `exclude_rules`, `thresholds`, and `path_map`
- normalized paths
- fingerprints
- the removal of duplicate records.

For your own settings, extend the `Options` of the base class:

```python
from pydantic import Field
from qualix.api import BuildDiagnosticsParser, BuildOptions
from qualix.api.records import BUILD_DIAGNOSTICS, make_build_diagnostic, make_build_run


class RustcOptions(BuildOptions):
    edition: str = Field(default="2021", description="Stored with each run")


class RustcParser(BuildDiagnosticsParser):
    name = "rustc"
    tool_name = "rustc"
    Options = RustcOptions
    default_files = ["target/diagnostics/*.json"]

    def parse_report(self, path, options):
        records = [make_build_run(BUILD_DIAGNOSTICS, "rustc", None, path, edition=options.edition)]
        for item in read_cargo_messages(path):  # tool-specific parsing
            records.append(
                make_build_diagnostic(
                    "rustc",
                    item.message,
                    tool_severity=item.level,
                    rule_id=item.code,
                    file=item.file,
                    line=item.line,
                )
            )
        return records
```

The standard plugins are examples. `qualix_cppcheck` reads findings. `qualix_lizard` reads metrics,
and its command `python -m qualix_lizard` writes the report. Other examples are `qualix_gcc` and
`qualix_graphviz`.

## A new type of report

```python
from qualix.api import ReportType


class PerformanceReport(ReportType):
    name = "performance"

    def summarize(self, records):
        return {
            "benchmarks": len(records),
            "slowest_ms": max((r["ms"] for r in records), default=None),
        }


def setup(app):
    app.add_report_type(PerformanceReport)
```

A report type can have no `summarize` method. Then its events contain `{"raw_count": N}`.

The numbers of each event go into the `report_metrics` table of the database. By default, the table
gets each number in `data`, with its path. To select the numbers, write the method `metrics(data)`.
An example of its result is `[{"name": "slowest_ms", "value": 812, "subject": "parse_large"}]`.

Gates read `data` in the same way (`metric: slowest_ms`). Thus, a new report type has a history, BI
access, and gates, and it is not necessary to change Qualix.

## A sink

```python
from qualix.api import Options, Sink


class SlackOptions(Options):
    webhook: str


class SlackSink(Sink):
    name = "slack"
    Options = SlackOptions

    def close(self, outcomes):  # once, at the end of the run
        failed = [o.id for o in outcomes if not o.ok]
        if failed:
            post(self.options.webhook, f"{self.ctx.project}: {', '.join(failed)} failed")


def setup(app):
    app.add_sink(SlackSink)
```

```toml
[sinks.alerts]
use = "slack"
webhook = "${env:SLACK_WEBHOOK}"
```

The core calls the methods of a sink one after the other. Thus, a sink does not use locks:

| Method | When the core calls it |
|---|---|
| `task_started(task_id)`, `task_finished(outcome)` | Before and after each task. Use them for notifications. |
| `write(event, records)` | For each event that the sink receives. |
| `close(outcomes)` | At the end of a run that made events (`when: run`), or for the command `qualix publish`. |

`self.ctx` (`RunContext`) gives these items to the sink:

| Item | Description |
|---|---|
| `project`, `config_dir`, `archive_dir`, `run_id`, `profiles` | Data about the run. |
| `stores` | The targets of the `store` sinks in the configuration. With them, a dashboard can read the history. |
| `publish_only` | `True` for the command `qualix publish`. |
| `log(message)` | Shows a progress message to the user. |

A sink can connect to its destination in `__init__`. The core makes the sinks before it starts the
tasks. Thus, an incorrect setting stops the run immediately. If a task method has an error, Qualix
only shows a warning. If `write` or `close` has an error, the task or the run fails.

## Templates

```python
def setup(app):
    app.add_template(
        "pytest",
        {
            "tasks": {
                "test": {
                    "run": "pytest --junitxml=${out}/junit.xml",
                    "ok_exit_codes": [0, 1],
                    "parse": {"with": "junit", "files": "${out}/junit.xml"},
                }
            }
        },
    )
```

## Distribution

Add an entry point to your package. Then Qualix finds the plugin after you install the package. To
see the plugin, use the command `qualix plugins`:

```toml
[project.entry-points."qualix.plugins"]
eslint = "qualix_eslint:setup"
```

`setup` can return `{"api_version": N}`. Qualix does not load a plugin that uses a newer API than
`qualix.api.API_VERSION`.

## Presentation in forms and catalogs

Front ends such as [qualix-web](../qualix-web/README.md) make forms from the JSON Schema of your
`Options`. To get good forms:

1. Write a `description` and a default for each option.
2. Use `Literal` for a list of values.
3. Use `SecretStr` for a secret.
4. Add hints with `qualix.api.ui()`.

```python
from typing import Optional
from pydantic import Field, SecretStr
from qualix.api import Options, Parser, ui


class MyOptions(Options):
    root: Optional[str] = Field(
        default=None,
        description="Paths are relative to it",
        json_schema_extra=ui(format="path", group="Paths", advanced=True),
    )
    rules: list[str] = Field(
        default_factory=list, description="Rules to drop", json_schema_extra=ui(widget="tags")
    )
    token: Optional[SecretStr] = Field(default=None, description="Use ${env:MY_TOKEN}")


class MyParser(Parser):
    name = "mytool"
    title = "My tool"  # display name
    category = "analysis"  # test, coverage, analysis, build, publish, notify
    icon = "bug"  # a Tabler icon name
    docs_url = "https://example.com/mytool"
    examples = [{"with": "mytool", "files": "${out}/report.json"}]  # valid snippets
    Options = MyOptions
```

The hints of `ui()` are:

| Hint | Values |
|---|---|
| `group`, `order`, `advanced`, `placeholder` | The position and the presentation of the option. |
| `widget` | `textarea`, `code`, `keyvalue`, `tags` |
| `options_from` | `tasks`, `components`, `sinks`, `parsers`, `workspace-files` |
| `format` (from JSON Schema) | `path`, `glob`, `duration`, `uri`, `regex` |

A sink has the same class attributes. To see the data that the front ends receive, use the command
`qualix plugins --format json`.

## How to test a plugin

A parser is a usual Python class. In a unit test, call
`MyParser().parse([Path("sample.xml")], MyParser.Options(), ctx)` with a `qualix.api.Context`.

For a full test, write a configuration with the plugin file in its `plugins` list. Then run it in
the same way as the tests of Qualix. Refer to the fixture `workspace` in `tests/conftest.py`.
