# Static analysis, complexity, and coverage: data model and Power BI guide

Qualix keeps the findings of static analysis and the code metrics in tables that are **independent
of the tools**. Each tool has its own plugin, such as `qualix_cppcheck` or `qualix_lizard`. The
plugin reads the report format of its tool and converts it into the same normalized records. Thus, a
dashboard continues to operate correctly when you add or replace a tool.

| Plugin | Parser (`parse.with`) | Event `report_type` | Table |
|---|---|---|---|
| `qualix_cppcheck` | `cppcheck` | `static_analysis` | `report_findings` |
| `qualix_lizard` | `lizard` (report of `python -m qualix_lizard`) | `complexity` | `report_code_metrics` |
| Possible `qualix_clang` | Such as `clang-tidy` | `static_analysis` | `report_findings` |
| `qualix_gcov` | `gcov` | `coverage` | `report_coverage` (for each file and each function) |
| All plugins | All | All | `report_metrics` (all the numbers of the event) |

```
                      report_events  (one row per action run: project, component, module,
                       event_id PK    day, report_type, tool, git_*)
                      /            \
   report_findings (N)              report_code_metrics (N)
   one row per finding              one row per function / file
   (report_type = static_analysis)  (report_type = complexity)
```

The column `event_id` connects the two tables to `report_events`. Qualix makes the tables and views
when a run writes to the store for the first time. They are in the same database as the unit test
data and the coverage data. It is not necessary to migrate an existing database.

## Tables

### `report_findings`: one row for each finding

| Column | Description |
|---|---|
| `event_id` | The run of the finding (foreign key to `report_events`). |
| `tool` | The name of the analyzer in lower case (`cppcheck`, `clang-tidy`, `gcc`, `semgrep`, and others). |
| `rule_id` | The rule identifier of the tool (`nullPointer`, `bugprone-use-after-move`, and others). |
| `severity` | The normalized severity: `error`, `warning`, or `note`. SARIF has the same levels. |
| `tool_severity` | The severity from the tool (`style`, `performance`, `portability`, and others). |
| `category` | The group of the rule. For cppcheck, it is the severity. For clang-tidy, it is the prefix of the check, such as `bugprone`. |
| `file`, `line_no`, `column_no` | The location. `file` is relative to the git work tree. |
| `symbol` | The applicable function or variable, if the tool reports it. |
| `cwe` | The CWE number, if the tool reports it. |
| `message` | The text of the finding. |
| `fingerprint` | An identifier that stays the same in all runs while the finding exists, also if its line number changes. |

For cppcheck, Qualix changes the severities as follows: `error → error`, `warning → warning`, and
`style`, `performance`, `portability`, and `information → note`.

### `report_code_metrics`: one row for each function and each file

| Column | Description |
|---|---|
| `event_id` | The run (foreign key to `report_events`). |
| `tool` | `lizard` and others. |
| `entity_kind` | `function` or `file`. |
| `file`, `name`, `long_name`, `start_line`, `end_line` | The identification of the function or file. `name` is NULL for files. |
| `cyclomatic_complexity` | The McCabe CCN. For a file, it is the sum for all the functions. |
| `cognitive_complexity` | NULL, unless the tool calculates it. |
| `nloc` | The number of lines of code without comments. |
| `token_count`, `parameter_count`, `max_nesting_depth` | NULL, unless the tool calculates them. |
| `over_threshold` | Shows that the function is more than one of the `thresholds` of the task. |

### `report_coverage`: one row for each file and each function

| Column | Description |
|---|---|
| `event_id` | The coverage run (foreign key to `report_events`). |
| `entity_kind` | `file` or `function`. |
| `file` | The path relative to the git work tree. It is the same as in the tables of findings and metrics. |
| `name`, `start_line` | The function (demangled for C++). They are NULL for files. |
| `execution_count` | The number of calls of the function during the tests. |
| `lines_total` / `lines_covered`, `branches_total` / `branches_covered` | The line coverage and the branch coverage. |
| `functions_total` / `functions_covered` | Only for files. |

This table gives more data than the totals for each component in `report_events`. It does not change
these totals. The paths of gcovr are relative to its `--root`. Set `coverage_root` of the `gcov`
parser to that directory.

The coverage for each file starts with the first run of a Qualix version that has this table. The
coverage for each component is available for all the history.

## Views (use these in Power BI)

### From component to file, function, and finding (daily data)

| View | One row for each | Key columns | Primary measures |
|---|---|---|---|
| `component_analysis_daily` | component × day | `component_key` | `analysis_status`, findings for each severity, files, functions, NLOC, CCN average and maximum, functions above a threshold, findings/KLOC, line, branch, and function coverage % |
| `file_analysis_daily` | file × component × day | `file_key`, `file_id`, `component_key` | NLOC, functions, CCN total, average, and maximum, functions above a threshold, findings for each severity, findings/KLOC, line, branch, and function coverage % |
| `function_analysis_daily` | function × component × day | `function_key`, `function_id`, `file_key`, `file_id`, `component_key` | CCN, NLOC, tokens, parameters, `over_threshold`, findings for each severity in the function, `execution_count`, line and branch coverage %, `crap_score` |
| `findings_daily` | finding × day | `finding_id`, `function_key`, `file_key`, `component_key` | rule, severity, location, **the function that contains the finding** (`function_name`), message, fingerprint |

These four views use the same rule as `component_daily` (tests and coverage). For each module, they
use only the **last run of the day**. They do not use data from earlier days.

#### Keys

A `*_key` column identifies one row for one day:

- `component_key = project|component|day`
- `file_key = project|component|day|file`
- `function_key = file_key + function signature + start line`.

A `*_id` column is the same on all days. Use it to show the trend of one file or function:

- `file_id = project|component|file`
- `function_id = project|component|file|signature`.

#### Findings for each function

The view connects each finding to a function of the same component, day, and file. It uses the
smallest function whose lines contain the finding. The tools that made the finding and the metrics
have no effect.

Some findings are not in a function. Examples are findings in global variables, macros, and headers
that lizard did not measure. Their `function_key` is empty, but the totals of the file and the
component include them.

#### Files

`file_analysis_daily` contains all the files that have metrics, findings, *or* coverage. If a header
has findings but no metrics, its metrics are NULL. If the tests did not compile a file, its coverage
is NULL (not measured). It is not 0%.

#### Coverage for each function

The view connects each function in the coverage data to a function that lizard measured. It uses the
smallest function that contains the start line. Thus, more than one gcov function can be in one row.
Examples are template instances and different versions of a constructor.

If no complexity tool measured a function, the view also shows it. Its metrics are NULL, and its
`metric_id` is empty.

#### CRAP score

The CRAP score (Change Risk Anti-Patterns) is CCN² × (1 − line coverage)³ + CCN. It is high for
complex functions without sufficient tests. A change to these functions has the highest risk. If the
score is more than approximately 30, the function usually must have more tests or a simpler
structure.

#### NULL and 0

- The number of findings is `0` if static analysis ran on that day and found nothing.
- The number of findings is NULL if static analysis did not run. Thus, a file that was not measured
  does not look clean.
- The metrics are NULL if no complexity tool measured the file.

#### Analysis status

`analysis_status` has one of these values:

| Value | Description |
|---|---|
| `ERRORS` | There are errors. |
| `WARNINGS` | There are warnings, or functions above a threshold. |
| `NOTES` | There are only notes. |
| `CLEAN` | There are no findings. |
| `BLOCKED` | The analysis was blocked. |
| `NOT RUN` | The day has coverage, but no static analysis and no complexity. |

### Views for each run (the history of all runs)

| View | One row for each | Typical use |
|---|---|---|
| `findings_flat` | finding × run | The record of all runs. Use `fingerprint` to find new and corrected findings. |
| `code_metrics_flat` | function or file × run | The metrics of all runs. |
| `analysis_events_flat` | run | The trend of the totals for each module and tool. |
| `coverage_flat` | file or function × coverage run | The coverage of all runs. |

These views also contain `project`, `component`, `module`, `report_day`, `reported_at`, and the git
columns (`git_branch`, `git_commit`, `git_describe`, `git_dirty`).

## How to set up Power BI

### Import the data

1. Select **Get Data → MySQL database** for MariaDB, or **PostgreSQL**.
2. Select the database `qualix`.
3. Import `component_analysis_daily`, `file_analysis_daily`, `function_analysis_daily`, and
   `findings_daily`. Use the Import mode with a daily refresh.

### Make the relationships

In the **Model view**, make these relationships (many-to-one, single direction):

```
findings_daily[function_key]          → function_analysis_daily[function_key]
findings_daily[file_key]              → file_analysis_daily[file_key]
function_analysis_daily[file_key]     → file_analysis_daily[file_key]
file_analysis_daily[component_key]    → component_analysis_daily[component_key]
```

Power BI permits only one active path between two tables. Thus, keep the link
`findings_daily → file` inactive. For findings that are not in a function, use one of these methods:

- Enable the link with `USERELATIONSHIP` in the measure.
- Filter the findings directly with `findings_daily[file]`.

### Add the dates and filters

1. Add a date table, and mark it as a date table.
2. Connect it to `component_analysis_daily[report_day]`.
3. Add slicers for `project`, `component`, and the date.
4. For a page that shows the current condition, set the date slicer to the last day.

### Add the measures

These DAX measures are useful:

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

### Make the report pages

These pages are typical, and they are similar to SonarQube:

| Page | Contents | Drill-through |
|---|---|---|
| **Overview** | A card for each KPI. A matrix of components with `analysis_status`, coverage %, findings for each severity, CCN average and maximum, and findings/KLOC. | The file page |
| **Files** | A treemap with `nloc` as the size. For the color, use `line_coverage_pct`, `findings_per_kloc`, or `ccn_max`. A table of files in the sequence of coverage, findings, or CCN. | The function page |
| **Functions** | A scatter plot of `cyclomatic_complexity` and `line_coverage_pct`, with `findings_total` as the size. Complex functions without tests are at the bottom right. The functions with the highest `crap_score`, and the functions without tests (`execution_count = 0`). | The findings page |
| **Findings** | A table with the rule, the severity, the file and line, the function, and the message. A bar chart for each `rule_id`, `category`, or `tool`. | |
| **Trends** | A line chart with `report_day`. For components, use `component_analysis_daily`. For one file or function, filter `file_analysis_daily` or `function_analysis_daily` with `file_id` or `function_id`. | |

### Add directories

To show the levels component → directory → file, add a directory column. In Power Query, divide
`file` at the last `/`.

### Compare the findings of two days

Compare the `fingerprint` values of two days of the same component:

- If a fingerprint is only on the newer day, the finding is new.
- If a fingerprint is only on the older day, the finding is corrected.

## `report_metrics`: all the numbers of all events

Some report types do not have their own tables, such as a report type from a plugin. Their numbers
also go into SQL, with one row for each number. The numbers come from the `metrics` list of the
event. The method `metrics()` of the report type makes this list.

If there is no list, Qualix uses all the numbers in `data`, with their paths. Examples of paths are
`tests.failed`, `summary.line_percent`, and `findings_summary.error`.

The view `report_metrics_flat` adds the project, component, module, day, report type, tool, and git
data. Thus, a BI tool can show all metrics of all tools, and the schema does not change.

## How to add an analyzer (such as `qualix_clang`)

A new tool is a plugin with a parser. For findings, the parser extends `FindingsParser` from
`qualix.api`. For metrics, it extends `MetricsParser`. The parser makes the records with
`qualix.api.records`. Refer to [Writing plugins](PLUGIN_API.md).

```python
from qualix.api import FindingsParser
from qualix.api.records import STATIC_ANALYSIS, make_finding, make_run


class ClangTidyParser(FindingsParser):
    name = "clang-tidy"  # parse: {with: clang-tidy, files: ...}
    default_files = ["clang-tidy.txt"]

    def parse_report(self, path, options):
        records = [make_run(STATIC_ANALYSIS, "clang-tidy", version, path)]
        for diagnostic in read_clang_tidy(path):  # tool-specific parsing
            records.append(
                make_finding(
                    "clang-tidy",
                    diagnostic.check,
                    diagnostic.message,
                    tool_severity=diagnostic.level,  # error / warning / note
                    file=diagnostic.file,
                    line=diagnostic.line,
                    column=diagnostic.column,
                    category=diagnostic.check.split("-", 1)[0],
                )
            )
        return records


def setup(app):
    app.add_parser(ClangTidyParser)
```

The base class supplies these functions:

- the options `source_root` and `exclude_rules`
- paths relative to the repository
- fingerprints
- the summary of the event, the rows of the tables, and the views.

Change the severities of the tool into `error | warning | note`. `make_finding` does this from
`tool_severity`. Keep the initial value in `tool_severity`. Then Power BI can compare different
tools with one set of severities.

For an example, refer to `qualix-core/tests/integration/test_analysis_store.py`. It contains a
plugin that uses the same tables as cppcheck.

The engine keeps a copy of each report file that a parser reads, for all formats.

## Contents of the events

Qualix also keeps each parsed report as a JSON event. The event is in the JSON history or in
`report_events.payload`. Refer to [Events](EVENTS.md). Its `report_type` is `static_analysis` or
`complexity`:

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

The Confluence dashboard ignores these two report types. It shows only tests and coverage.
