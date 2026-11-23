# Static analysis, complexity & coverage: data model and Power BI guide

Qualix stores static-analysis findings and code metrics in **tool-independent** tables. Each tool
has its own extension (`qualix_cppcheck`, `qualix_lizard`, a future `qualix_clang`, …) that knows
its tool's report format and converts it into the same normalized records. Dashboards built on
these tables therefore keep working when a tool is added or replaced.

| Extension | Action | Event `report_type` | Table |
|---|---|---|---|
| `qualix_cppcheck` | `cppcheck:parse` | `static_analysis` | `report_findings` |
| `qualix_lizard` | `lizard:analyze` | `complexity` | `report_code_metrics` |
| future `qualix_clang` | e.g. `clang:tidy`, `clang:analyzer` | `static_analysis` | `report_findings` |
| `qualix_gcov` | `gcov:parse` | `coverage` | `report_coverage` (per file and per function) |

```
                      report_events  (one row per action run: project, component, module,
                       event_id PK    day, report_type, tool, git_*)
                      /            \
   report_findings (N)              report_code_metrics (N)
   one row per finding              one row per function / file
   (report_type = static_analysis)  (report_type = complexity)
```

Both fact tables join to `report_events` on `event_id`. The tables and views are created
automatically the first time a run writes to the store. They live in the same database as the
unit-test and coverage data, so on an existing database nothing has to be migrated.

## Tables

### `report_findings`: one row per finding

| Column | Meaning |
|---|---|
| `event_id` | Run the finding belongs to (FK to `report_events`) |
| `tool` | Lower-case analyzer name (`cppcheck`, `clang-tidy`, `gcc`, `semgrep`, …) |
| `rule_id` | The tool's rule/checker id (`nullPointer`, `bugprone-use-after-move`, …) |
| `severity` | Normalized: `error`, `warning`, `note` (same levels as SARIF) |
| `tool_severity` | The tool's own severity (`style`, `performance`, `portability`, …) |
| `category` | Rule family (cppcheck: its severity; clang-tidy would use the check prefix, e.g. `bugprone`) |
| `file`, `line_no`, `column_no` | Location; `file` is relative to the git work tree |
| `symbol` | Function or variable involved, when the tool reports it |
| `cwe` | CWE number, when the tool reports it |
| `message` | Finding text |
| `fingerprint` | Same value across runs while the finding exists, even if its line number changes |

cppcheck severity mapping: `error → error`, `warning → warning`, and `style`, `performance`,
`portability` and `information → note`.

### `report_code_metrics`: one row per function and per file

| Column | Meaning |
|---|---|
| `event_id` | Run (FK to `report_events`) |
| `tool` | `lizard`, … |
| `entity_kind` | `function` or `file` |
| `file`, `name`, `long_name`, `start_line`, `end_line` | Entity identity (`name` is NULL for files) |
| `cyclomatic_complexity` | McCabe CCN (file rows: sum over the file) |
| `cognitive_complexity` | NULL unless the tool computes it |
| `nloc` | Non-comment lines of code |
| `token_count`, `parameter_count`, `max_nesting_depth` | NULL when not computed |
| `over_threshold` | Function exceeds one of the action's `thresholds` |

### `report_coverage`: one row per file and per function

| Column | Meaning |
|---|---|
| `event_id` | Coverage run (FK to `report_events`) |
| `entity_kind` | `file` or `function` |
| `file` | Relative to the git work tree, so it matches the findings and metrics tables |
| `name`, `start_line` | Function (demangled for C++); NULL for files |
| `execution_count` | How many times the function was called during the tests |
| `lines_total` / `lines_covered`, `branches_total` / `branches_covered` | Line and branch coverage |
| `functions_total` / `functions_covered` | File rows only |

Component totals in `report_events` are computed exactly as before; this table adds the detail.
gcovr paths are relative to its `--root`; set the gcov action's `coverage_root` to that directory
(the qualix-test config does). Per-file coverage exists from the first run with this version
onwards; component coverage is available for the whole history.

## Views (use these in Power BI)

### Drill-down by component → file → function → finding (daily snapshots)

| View | One row per | Key columns | Main measures |
|---|---|---|---|
| `component_analysis_daily` | component × day | `component_key` | `analysis_status`, findings by severity, files, functions, NLOC, CCN avg/max, functions over threshold, findings/KLOC, line/branch/function coverage % |
| `file_analysis_daily` | file × component × day | `file_key`, `file_id`, `component_key` | NLOC, functions, CCN total/avg/max, functions over threshold, findings by severity, findings/KLOC, line/branch/function coverage % |
| `function_analysis_daily` | function × component × day | `function_key`, `function_id`, `file_key`, `file_id`, `component_key` | CCN, NLOC, tokens, parameters, `over_threshold`, findings by severity inside the function, `execution_count`, line/branch coverage %, `crap_score` |
| `findings_daily` | finding × day | `finding_id`, `function_key`, `file_key`, `component_key` | rule, severity, location, **enclosing function** (`function_name`), message, fingerprint |

All four use the same rule as `component_daily` (tests/coverage): for each module, only the
**last run of that day** counts, and nothing is carried over from earlier days.

* **Keys.** `*_key` identifies one daily snapshot row: `component_key = project|component|day`,
  `file_key = project|component|day|file`, `function_key = file_key + function signature +
  start line`. `*_id` is stable across days (`file_id = project|component|file`,
  `function_id = project|component|file|signature`), so use it for trends of one file or function.
* **Findings per function.** Each finding is assigned to the innermost function of the same
  component, day and file whose line range contains it, whatever tools produced the finding and
  the metrics. Findings outside any function (globals, macros, headers lizard did not measure)
  have an empty `function_key` but still count at file and component level.
* **Files.** `file_analysis_daily` lists every file that has metrics, findings *or* coverage. A
  header with findings but no metrics has NULL metrics; a file the tests never compiled has NULL
  coverage (not measured), not 0%.
* **Coverage per function.** Coverage functions are attributed to the innermost measured
  (lizard) function containing their start line, so several gcov functions (template
  instances, constructor variants) add up into one row. Coverage functions no complexity tool
  measured are still listed, with NULL metrics and an empty `metric_id`.
* **CRAP score** (Change Risk Anti-Patterns) = CCN² × (1 − line coverage)³ + CCN. It is high for
  complex, poorly tested functions, which are the riskiest to change. Above about 30 is usually
  considered a refactoring or testing priority.
* **NULL vs 0.** Finding counts are `0` when static analysis ran that day and found nothing, and
  NULL when no static analysis ran (so "not measured" never looks clean). Metric columns are NULL
  when no complexity tool measured the file.
* `analysis_status`: `ERRORS` / `WARNINGS` (also when functions are over a threshold) / `NOTES` /
  `CLEAN` / `BLOCKED`, or `NOT RUN` on days with coverage but no static analysis or complexity.

### Per-run views (history of every run)

| View | Grain | Typical use |
|---|---|---|
| `findings_flat` | finding × run | Audit trail of every run, new/fixed findings via `fingerprint` |
| `code_metrics_flat` | function/file × run | Metrics of every run |
| `analysis_events_flat` | run | Trend of totals per module/tool over time |
| `coverage_flat` | file/function × coverage run | Coverage of every run |

They carry `project`, `component`, `module`, `report_day`, `reported_at` and the git columns
(`git_branch`, `git_commit`, `git_describe`, `git_dirty`).

## Power BI setup

1. **Get Data → MySQL database** (MariaDB) or **PostgreSQL**, database `qualix`. Import
   `component_analysis_daily`, `file_analysis_daily`, `function_analysis_daily` and
   `findings_daily` (Import mode, refresh daily).
2. **Model view:** create these relationships (many-to-one, single direction):

```
findings_daily[function_key]          → function_analysis_daily[function_key]
findings_daily[file_key]              → file_analysis_daily[file_key]
function_analysis_daily[file_key]     → file_analysis_daily[file_key]
file_analysis_daily[component_key]    → component_analysis_daily[component_key]
```

   Only one path between two tables may be active. Keep the `findings_daily → file` link inactive
   and enable it with `USERELATIONSHIP` in measures that need findings outside functions, or
   slice findings by `findings_daily[file]` directly.
3. Add a date table marked as date table, related to `component_analysis_daily[report_day]`, and
   slicers for `project`, `component` and date. Default the date slicer to the latest day for a
   "current state" page.
4. Useful measures (DAX):

```DAX
Findings          = SUM(file_analysis_daily[findings_total])
Errors            = SUM(file_analysis_daily[findings_error])
Findings per KLOC = DIVIDE(1000 * [Findings], SUM(file_analysis_daily[nloc]))
Functions         = COUNTROWS(function_analysis_daily)
Hotspots          = CALCULATE([Functions], function_analysis_daily[over_threshold] = TRUE())
Avg CCN           = AVERAGE(function_analysis_daily[cyclomatic_complexity])
Risky functions   = CALCULATE([Functions], function_analysis_daily[over_threshold] = TRUE(),
                      function_analysis_daily[findings_total] > 0)
Line coverage %   = DIVIDE(SUM(file_analysis_daily[coverage_lines_covered]),
                      SUM(file_analysis_daily[coverage_lines_total])) * 100
Branch coverage % = DIVIDE(SUM(file_analysis_daily[coverage_branches_covered]),
                      SUM(file_analysis_daily[coverage_branches_total])) * 100
Untested functions = CALCULATE([Functions], function_analysis_daily[execution_count] = 0)
CRAP hotspots     = CALCULATE([Functions], function_analysis_daily[crap_score] > 30)
```

5. Typical report pages, in the style of SonarQube:
   * **Overview:** a card per KPI and a matrix of components with `analysis_status`, coverage %,
     findings by severity, CCN avg/max and findings/KLOC. Drill-through to the file page.
   * **Files:** a treemap (size = `nloc`, colour = `line_coverage_pct`, `findings_per_kloc` or
     `ccn_max`), and a table of files sorted by coverage, findings or CCN. Drill-through to the
     function page.
   * **Functions:** a scatter plot of `cyclomatic_complexity` vs `line_coverage_pct` (size =
     `findings_total`; complex and untested sits bottom-right), with the top functions by
     `crap_score` and the untested functions (`execution_count = 0`). Drill-through to findings.
   * **Findings:** a table with rule, severity, file:line, function and message, and a bar chart
     by `rule_id` / `category` / `tool`.
   * **Trends:** a line chart over `report_day`, from `component_analysis_daily` for components, or
     from `file_analysis_daily` / `function_analysis_daily` filtered by `file_id` / `function_id`.
6. **Directories:** in Power Query, split `file` by the last `/` to add a directory column, for a
   component → directory → file hierarchy.
7. **New vs fixed findings:** compare the `fingerprint` values of two days of the same component.
   A fingerprint present only on the newer day is a new finding; one present only on the older
   day was fixed.

## Adding another analyzer (e.g. `qualix_clang`)

A new tool gets its own extension, like `qualix_cppcheck`. To share the tables, it only has to
produce the shared records from `qualix.reports.analysis`:

1. Create `extensions/qualix_clang/src/qualix_clang/` with a `setup(registry)` that registers its
   actions (e.g. `clang:tidy`), and add the package to the root `pyproject.toml`.
2. Subclass `FindingsParseAction` (findings) or `MetricsParseAction` (metrics) from
   `qualix.plugins.analysis` and implement `parse_report(path)`:

```python
from qualix.plugins.analysis import FindingsParseAction
from qualix.reports.analysis import STATIC_ANALYSIS, make_finding, make_run


class ClangTidyAction(FindingsParseAction):
    default_report_pattern = "clang-tidy.txt"

    @property
    def plugin_type(self):
        return "clang:tidy"

    def parse_report(self, path):
        records = [make_run(STATIC_ANALYSIS, "clang-tidy", version, path)]
        for diagnostic in read_clang_tidy(path):          # tool-specific parsing
            records.append(make_finding(
                "clang-tidy", diagnostic.check, diagnostic.message,
                tool_severity=diagnostic.level,           # error / warning / note
                file=diagnostic.file, line=diagnostic.line, column=diagnostic.column,
                category=diagnostic.check.split("-", 1)[0],
            ))
        return records
```

Everything else is inherited: report lookup, repository-relative paths, `exclude_rules`,
fingerprints, the event summary, the table rows and the views. Map the tool's severities onto
`error | warning | note` (`make_finding` does this from `tool_severity`) and keep the original in
`tool_severity`, so Power BI can compare tools on one severity scale.
`tests/test_analysis.py::test_another_analyzer_shares_findings_tables_and_views` shows such an
extension sharing the tables with cppcheck.

Raw reports are snapshotted as `.xml`, `.json`, `.sarif`, `.plist`, `.txt`, `.yaml` or `.yml`.

## Event payload

Each run is also kept as a JSON event (aggregated JSON file and `report_events.payload`), with
`report_type` `static_analysis` or `complexity`:

```json
{"report_type": "static_analysis", "tool": "cppcheck",
 "data": {"tools": [{"name": "cppcheck", "version": "2.18.3"}],
          "findings_summary": {"total": 17, "error": 0, "warning": 0, "note": 17},
          "by_category": {"style": 17}, "files_with_findings": 4, "findings": [ ... ]}}

{"report_type": "complexity", "tool": "lizard",
 "data": {"tools": [...], "thresholds": {"cyclomatic_complexity": 15},
          "summary": {"files": 15, "functions": 67, "nloc_total": 2133, "ccn_total": 318,
                      "ccn_avg": 4.75, "ccn_max": 37, "functions_over_threshold": 3},
          "files": [ ... ], "functions": [ ... ]}}
```

The Confluence dashboard ignores these two report types. It keeps showing tests and coverage only.
