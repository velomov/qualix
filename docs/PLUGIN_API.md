# Writing plugins

A plugin is a Python module with a `setup(app)` function. It imports only `qualix.api`. It can
add:

| Kind | Job | Called |
|---|---|---|
| `Parser` | report files → records | after the task's command, for each `parse` entry |
| `ReportType` | records → event summary (`event["data"]`) | once per parsed report |
| `Sink` | events → somewhere (database, dashboard, chat, S3...) | `write` per event, `close` at the end of the run |
| template | reusable tasks (`app.add_template`) | when a component has `use = "<name>"` |

Plugins **never run commands**: the core runs every task's `run` and owns timeouts, logs,
environment and parallelism. Plugins **never open the history store**: sinks receive the
events. Because of this, a parser can be tested with a report file alone, and the same parser
works whatever produced the report.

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

`ctx` (`qualix.api.Context`) gives the parser `project`, `component`, `task`, `cwd`, `out`,
`metadata`, `git`, `patterns` (the `files` globs, resolved) and `resolve(path)`. `files` holds the existing files matched by `parse.files`
(or `default_files`). When nothing matches, the core reports an error unless the parser sets
`files_required = False` or the task sets `required = false`.

Records are dictionaries. The helpers in `qualix.api.records` (findings, code metrics, compiler
diagnostics, dependency graphs) produce records that land in the shared, tool-independent tables
([ANALYSIS_DATA_MODEL.md](ANALYSIS_DATA_MODEL.md), [BUILD_DATA_MODEL.md](BUILD_DATA_MODEL.md)). Test parsers produce `{suite, test, classname, status,
time}` records for the `unit_test` report type. Coverage parsers produce per-file
`lines_*`/`branches_*`/`functions_*` counts for `coverage`.

## Shorter: derive from a shared-model parser

For findings, metrics, compiler diagnostics and dependency graphs, derive from `FindingsParser`,
`MetricsParser`, `BuildDiagnosticsParser` or `DependencyGraphParser` and only read one file.
Their options (`source_root`, `exclude_rules`, `thresholds`, `path_map`), path normalization,
fingerprints and deduplication come for free; extend their `Options` for your own settings:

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

The bundled plugins are examples: `qualix_cppcheck` (findings), `qualix_lizard` (metrics, plus a
`python -m qualix_lizard` command producing its report), `qualix_gcc`, `qualix_graphviz`.

## A new kind of report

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

Report types without a summarizer still work: their events carry `{"raw_count": N}`.

Every number of an event reaches the database's generic `report_metrics` table: by default each
numeric value of `data` by its dotted path; override `metrics(data)` to choose
(`[{"name": "slowest_ms", "value": 812, "subject": "parse_large"}]`). Gates read `data` the
same way (`metric: slowest_ms`), so a new report type gets history, BI access and gates without
changes to Qualix.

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

Calls are serialized by the core, so a sink doesn't need locks:

| Method | Called |
|---|---|
| `task_started(task_id)` / `task_finished(outcome)` | around every task (notifications) |
| `write(event, records)` | for every event the sink receives |
| `close(outcomes)` | at the end of a run that produced events (`when: run`), or on `qualix publish` |

`self.ctx` (`RunContext`) gives `project`, `config_dir`, `archive_dir`, `run_id`, `profiles`,
`stores` (targets of the configured `store` sinks, so a dashboard can read the history),
`publish_only` (true for `qualix publish`) and `log(message)`, shown to the user as progress.
A sink can connect in `__init__`: sinks are created before any task runs, so a wrong setting
stops the run early. Hook errors only warn; `write`/`close` errors fail the task or the run.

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

Declare an entry point and installing the package is enough. `qualix plugins` lists it:

```toml
[project.entry-points."qualix.plugins"]
eslint = "qualix_eslint:setup"
```

`setup` may return `{"api_version": N}`. Qualix refuses plugins that need a newer API than the
one it provides (`qualix.api.API_VERSION`).

## Presentation (forms, catalogs, graphical front ends)

Front ends such as [qualix-web](../qualix-web/README.md) generate forms from your `Options` JSON Schema,
so describe options well (`description`, defaults, `Literal` for choices, `SecretStr` for
secrets) and add hints with `qualix.api.ui()`:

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

`ui()` hints: `group`, `order`, `advanced`, `widget` (`textarea`, `code`, `keyvalue`, `tags`),
`options_from` (`tasks`, `components`, `sinks`, `parsers`, `workspace-files`), `placeholder`,
plus standard JSON Schema `format` (`path`, `glob`, `duration`, `uri`, `regex`). Sinks take the
same class attributes. `qualix plugins --format json` shows what front ends receive.

## Testing a plugin

Parsers are plain classes: call `MyParser().parse([Path("sample.xml")], MyParser.Options(),
ctx)` with a `qualix.api.Context` in a unit test. For an end-to-end test, write a configuration
listing the plugin file and run it like the bundled tests do (`tests/conftest.py`, fixture
`workspace`).
