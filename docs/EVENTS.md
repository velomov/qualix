# Events

An **event** is what Qualix produces for every parsed report: the contract between parsers,
sinks, history stores, gates and dashboards. Its JSON Schema is printed by
`qualix schema --events` (source: `qualix-core/src/qualix/reports/events.py`).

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

| Field | Meaning |
|---|---|
| `event_id` | UUID. Storing the same event twice is a no-op; a different event with the same id is an error. |
| `timestamp` | UTC, ISO 8601, trailing `Z`. |
| `project` | The configuration's `project`. |
| `component` | `metadata.component`, else the task's component, else `unknown`. |
| `module` | `metadata.module`, else the task name. Dashboards follow a module's history. |
| `report_type` | The parser's (or `parse.report_type`): `unit_test`, `coverage`, `static_analysis`, `complexity`, `build_diagnostics`, `dependencies`, `blocked`, or a plugin's type. |
| `tool` | The producer (`junit`, `cppcheck`, the analyzer named in the data…). |
| `data` | The summary built by the report type (below). |
| `task`, `run_id` | The task and the run (1.1). |
| `git` | Branch, commit, `dirty` of the task's `source_dir` (default `cwd`), recorded before the command. |
| `raw_reports` | Exact copies of the parsed files, under `<archive_dir>/raw-reports/`, content-addressed. |
| `metrics` | Optional numbers for the `report_metrics` table (1.1); absent: every number of `data`. |

## `data` per report type

| `report_type` | `data` (main keys) | Gate metrics, e.g. |
|---|---|---|
| `unit_test` | `tests{total,passed,failed,skipped,error}`, `duration_sec`, `suites[]` with `testcases[]` | `tests.failed`, `tests.total`, `duration_sec` |
| `coverage` | `summary{line_percent,branch_percent,function_percent}`, `counts{…}`, `files[]`, `functions[]` | `summary.line_percent` |
| `static_analysis` | `findings_summary{total,error,warning,note}`, `by_category`, `files_with_findings`, `findings[]` | `findings_summary.error` |
| `complexity` | `summary{files,functions,nloc_total,ccn_total,ccn_avg,ccn_max,functions_over_threshold}`, `thresholds`, `files[]`, `functions[]` | `summary.functions_over_threshold` |
| `build_diagnostics` | `diagnostics_summary{total,error,warning,note}`, `by_rule`, `by_build_target`, `files_with_diagnostics`, `artifact_sizes{<name>: sizes}`, `diagnostics[]`, `artifacts[]` | `diagnostics_summary.warning` |
| `dependencies` | `dependency_summary{nodes,edges,by_kind,by_scope,max_fan_in,max_fan_out}`, `nodes[]`, `edges[]` | `dependency_summary.max_fan_in` |
| `blocked` | `blocked_report_type`, `blocked_by[]`: the reporting task could not run | |
| plugin types | whatever the plugin's `ReportType.summarize` returns (`{"raw_count": N}` without one) | any numeric path |

Details: [ANALYSIS_DATA_MODEL.md](ANALYSIS_DATA_MODEL.md),
[BUILD_DATA_MODEL.md](BUILD_DATA_MODEL.md).

## Where events go

Every sink receives every event (or the ones of tasks listing it in `sinks`):

- `store` with a JSON file: `{"schema_version": "2.0", "project": …, "reports": [events]}`, written
  atomically. The `2.0` is the file format version, independent of the event version.
- `store` with a database URL: `report_events` (one row per event, the exact event in `payload`)
  and the detail tables and views for BI tools (`report_test_cases`, `report_findings`,
  `report_code_metrics`, `report_coverage`, `report_build_diagnostics`, `report_build_artifacts`,
  `report_dependency_*`, and `report_metrics` for every type).
- `records`: the full parsed records, one JSON line per event.
- `confluence`: unit tests and coverage pages; other report types are skipped.

## Versions

| `schema_version` | Changes |
|---|---|
| 1.0 | Envelope, `data`, optional `git` and `raw_reports`. |
| 1.1 | Adds `task`, `run_id` and optional `metrics`. |

Readers accept every version; new fields are only added, never renamed. `qualix import-reports`
copies a JSON history into a database whatever the versions it contains.
