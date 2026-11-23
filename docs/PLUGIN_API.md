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
# tools/eslint_parser.py  (listed in the config: plugins = ["tools/eslint_parser.py"])
import json
from pydantic import Field
from qualix.api import Options, Parser
from qualix.reports.analysis import STATIC_ANALYSIS, finalize_findings, make_finding, make_run


class EslintOptions(Options):          # validated; unknown keys are errors
    source_root: str | None = Field(default=None, description="Paths stored relative to it")


class EslintParser(Parser):
    name = "eslint"                    # parse = { with = "eslint", files = "..." }
    report_type = STATIC_ANALYSIS      # lands in the shared findings tables
    description = "ESLint JSON (eslint -f json -o report.json)"
    Options = EslintOptions
    default_files = ["eslint-report.json"]

    def parse(self, files, options, ctx):
        records = [make_run(STATIC_ANALYSIS, "eslint", None, str(files[0]))]
        for path in files:
            for entry in json.loads(path.read_text()):
                for message in entry["messages"]:
                    records.append(make_finding(
                        "eslint",
                        rule_id=message.get("ruleId") or "parse-error",
                        message=message["message"],
                        tool_severity=str(message["severity"]),
                        severity="error" if message["severity"] == 2 else "warning",
                        file=entry["filePath"],
                        line=message.get("line"),
                        column=message.get("column"),
                    ))
        return finalize_findings(records, base_dir=str(ctx.cwd), source_root=options.source_root)


def setup(app):
    app.add_parser(EslintParser)
    return {"version": "1.0", "api_version": 1}
```

```toml
[components.web]
path = "web"
tasks.lint = { run = "npx eslint -f json -o ${out}/eslint.json src", ok_exit_codes = [0, 1],
               parse = { with = "eslint", files = "${out}/eslint.json" } }
```

`ctx` (`qualix.api.Context`) gives the parser `project`, `component`, `task`, `cwd`, `out`,
`metadata`, `git` and `resolve(path)`. `files` holds the existing files matched by `parse.files`
(or `default_files`). When nothing matches, the core reports an error unless the parser sets
`files_required = False` or the task sets `required = false`.

Records are dictionaries. The helpers in `qualix.reports.analysis` (findings, code metrics) and
`qualix.reports.build` (compiler diagnostics, dependency graphs) produce records that land in
the shared, tool-independent tables. Test parsers produce `{suite, test, classname, status,
time}` records for the `unit_test` report type. Coverage parsers produce per-file
`lines_*`/`branches_*`/`functions_*` counts for `coverage`.

## A new kind of report

```python
from qualix.api import ReportType

class PerformanceReport(ReportType):
    name = "performance"
    def summarize(self, records):
        return {"benchmarks": len(records),
                "slowest_ms": max((r["ms"] for r in records), default=None)}

def setup(app):
    app.add_report_type(PerformanceReport)
```

Report types without a summarizer still work: their events carry `{"raw_count": N}`.

## A sink

```python
from qualix.api import Options, Sink

class SlackOptions(Options):
    webhook: str

class SlackSink(Sink):
    name = "slack"
    Options = SlackOptions

    def close(self, outcomes):           # once, at the end of the run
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

Calls to `write(event, records)` are serialized by the core, so a sink doesn't need locks.
`self.ctx` (`RunContext`) gives `project`, `config_dir`, `archive_dir`, `run_id`, `profiles`,
`stores` (targets of the configured `store` sinks, so a dashboard can read the history) and
`publish_only` (true for `qualix publish`).

## Templates

```python
def setup(app):
    app.add_template("pytest", {"tasks": {"test": {
        "run": "pytest --junitxml=${out}/junit.xml", "ok_exit_codes": [0, 1],
        "parse": {"with": "junit", "files": "${out}/junit.xml"}}}})
```

## Distribution

Declare an entry point and installing the package is enough. `qualix plugins` lists it:

```toml
[project.entry-points."qualix.plugins"]
eslint = "qualix_eslint:setup"
```

`setup` may return `{"api_version": N}`. Qualix refuses plugins that need a newer API than the
one it provides (`qualix.api.API_VERSION`).

## Extensions written for the previous API

Modules that call `registry.register_action("tool", "parse", SomeExtension)` keep working.
Their parse actions (and `AnalysisParseAction` subclasses) are adapted automatically and
receive the files resolved by the core. Their options are not validated, so new code should
use `qualix.api.Parser`.
