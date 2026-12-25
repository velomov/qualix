# Events

Qualix makes an **event** for each report that it parses. The event is the contract between the
parsers, the sinks, the history stores, the gates, and the dashboards. To get its JSON Schema, use
the command `qualix schema --events`. The source is `qualix-core/src/qualix/reports/events.py`.

```json
{
  "event_id": "0b3c…",                    "timestamp": "2026-11-23T11:46:02.123456Z",
  "project": "vsat-scpc",                 "component": "libhop",
  "module": "libhop-unit-tests",          "report_type": "unit_test",
  "tool": "junit",                        "schema_version": "1.1",
  "task": "libhop:unit-tests",            "run_id": "20261123-112519-2ed778",
  "data": {"tests": {"total": 42, "passed": 41, "failed": 1, "skipped": 0, "error": 0},
           "duration_sec": 3.2, "suites": [ … ]},
  "git": {"branch": "main", "commit": "4b4a49d5…", "dirty": false},
  "raw_reports": [{"path": "raw-reports/9f2c….xml", "name": "unit_tests.xml", "sha256": "9f2c…"}],
  "metrics": [ … ]
}
```

| Field | Description |
|---|---|
| `event_id` | A UUID. If you store the same event again, there is no effect. A different event with the same ID is an error. |
| `timestamp` | The time in UTC, in ISO 8601 format, with `Z` at the end. |
| `project` | The `project` of the configuration. |
| `component` | `metadata.component`. If it is not set, the component of the task. If there is no component, `unknown`. |
| `module` | `metadata.module`. If it is not set, the name of the task. Dashboards show the history of a module. |
| `report_type` | The type of the parser or of `parse.report_type`: `unit_test`, `coverage`, `static_analysis`, `complexity`, `build_diagnostics`, `dependencies`, `blocked`, or the type of a plugin. |
| `tool` | The tool that made the data, such as `junit`, `cppcheck`, or the analyzer that the data gives. |
| `data` | The summary from the report type. Refer to the subsequent section. |
| `task`, `run_id` | The task and the run (version 1.1). |
| `git` | The branch, the commit, and `dirty` of the `source_dir` of the task (default `cwd`). Qualix records them before the command. |
| `raw_reports` | Accurate copies of the report files, in `<archive_dir>/raw-reports/`. The name of a copy comes from its contents. |
| `metrics` | Optional numbers for the `report_metrics` table (version 1.1). Without this field, the table gets all the numbers in `data`. |

## The `data` of each report type

| `report_type` | Primary keys of `data` | Examples of gate metrics |
|---|---|---|
| `unit_test` | `tests{total,passed,failed,skipped,error}`, `duration_sec`, `suites[]` with `testcases[]` | `tests.failed`, `tests.total`, `duration_sec` |
| `coverage` | `summary{line_percent,branch_percent,function_percent}`, `counts{…}`, `files[]`, `functions[]` | `summary.line_percent` |
| `static_analysis` | `findings_summary{total,error,warning,note}`, `by_category`, `files_with_findings`, `findings[]` | `findings_summary.error` |
| `complexity` | `summary{files,functions,nloc_total,ccn_total,ccn_avg,ccn_max,functions_over_threshold}`, `thresholds`, `files[]`, `functions[]` | `summary.functions_over_threshold` |
| `build_diagnostics` | `diagnostics_summary{total,error,warning,note}`, `by_rule`, `by_build_target`, `files_with_diagnostics`, `diagnostics[]` | `diagnostics_summary.warning` |
| `dependencies` | `dependency_summary{nodes,edges,by_kind,by_scope,max_fan_in,max_fan_out}`, `nodes[]`, `edges[]` | `dependency_summary.max_fan_in` |
| `blocked` | `blocked_report_type`, `blocked_by[]`. The task that makes the report could not run. | |
| Types from plugins | The result of `ReportType.summarize` in the plugin. Without this method, `{"raw_count": N}`. | The path of each number |

For more data, refer to the [analysis data model](ANALYSIS_DATA_MODEL.md) and the
[build data model](BUILD_DATA_MODEL.md).

## Destinations of the events

Each sink receives all the events. If a task has a `sinks` list, only these sinks receive its
events.

- `store` with a JSON file writes `{"schema_version": "2.0", "project": …, "reports": [events]}`. It
  replaces the file in one operation. The version `2.0` is the version of the file format. It is not
  the version of the events.
- `store` with a database URL writes one row for each event in `report_events`. The column `payload`
  contains the full event. It also writes the tables and views for BI tools: `report_test_cases`,
  `report_findings`, `report_code_metrics`, `report_coverage`, `report_build_diagnostics`,
  `report_dependency_*`, and `report_metrics` for all types.
- `records` writes all the parsed records, with one JSON line for each event.
- `confluence` publishes pages for unit tests and coverage. It ignores the other report types.

## Versions

| `schema_version` | Changes |
|---|---|
| 1.0 | The base fields, `data`, and the optional fields `git` and `raw_reports`. |
| 1.1 | Adds `task`, `run_id`, and the optional field `metrics`. |

Programs that read events accept all versions. A new version can add fields, but it does not change
the names of fields. The command `qualix import-reports` copies a JSON history into a database. It
accepts all the versions in the history.
