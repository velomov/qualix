# Build results: compiler diagnostics and module dependencies

This data model uses the same method as the [analysis data model](ANALYSIS_DATA_MODEL.md). The
tables are **independent of the tools**. Each tool has a small plugin that converts its output into
the shared records of `qualix.reports.build`. You can add clang, rustc, or a different source of
dependencies. The tables, the views, and their dashboards do not change.

| Plugin | Parser (`parse.with`) | Input | Event `report_type` | Tables |
|---|---|---|---|---|
| `qualix_gcc` | `gcc` | GCC `-fdiagnostics-format=json` files | `build_diagnostics` | `report_build_diagnostics` |
| `qualix_graphviz` | `graphviz` | DOT graph (such as `cmake --graphviz`) | `dependencies` | `report_dependency_nodes`, `report_dependency_edges` |
| Possible `qualix_clang` or `qualix_rustc` | Such as `rustc` | SARIF or JSON | `build_diagnostics` | `report_build_diagnostics` |

The column `event_id` connects all the tables to `report_events`. Qualix makes the tables and views
when a run writes to the store for the first time. It is not necessary to migrate an existing
database.

## `report_build_diagnostics`: one row for each diagnostic and build target

| Column | Description |
|---|---|
| `tool` | `gcc`, `clang`, `rustc`, and others. |
| `severity` | The normalized severity: `error`, `warning`, or `note`. |
| `tool_severity` | The severity from the compiler, such as `fatal error` or `pedantic warning`. |
| `rule_id` | The warning option, the lint, or the error code (`-Wunused-function`, `unused_variables`, `E0308`). It is NULL for errors without a code. |
| `build_target` | The unit that compiled the file: a CMake target (from `CMakeFiles/<target>.dir/`), a crate, or an equivalent unit. |
| `file`, `line_no`, `column_no` | The location, relative to the git work tree (after `path_map`). |
| `message` | The text of the diagnostic. |
| `occurrences` | The number of translation units of the target that report it. A warning in a header is one row for each target. It is not one row for each `.c` file. |
| `fingerprint` | An identifier that stays the same in all builds while the diagnostic exists, also if its line changes. |

A compiler writes a diagnostics file only for translation units with diagnostics. Thus, **no file
means a clean build**. Qualix records a run with zero diagnostics. If the build directory is
missing, the task fails.

## `report_dependency_nodes` and `report_dependency_edges`

| Table | Columns |
|---|---|
| nodes | `tool`, `name`, `kind` (`executable`, `static_library`, `shared_library`, `module_library`, `interface_library`, `object_library`, `external`, `custom`, `unknown`), `tool_kind` (the initial value, such as the DOT shape), `fan_in` (the number of modules that directly use this module), `fan_out` (the number of modules that this module directly uses) |
| edges | `tool`, `source` (depends on) → `target`, `scope` (`public`, `private`, `interface`, `unknown`), `tool_scope` (the initial value, such as the DOT style) |

## Views

| View | One row for each |
|---|---|
| `build_diagnostics_flat` | diagnostic × build |
| `dependency_nodes_flat` | module × build |
| `dependency_edges_flat` | link × build |

The views also contain `project`, `component`, `module`, `report_day`, `reported_at`, and the git
columns.

- For a page that shows the current condition, filter on the last `reported_at` of the component.
- To compare the diagnostics of two builds, use `fingerprint`. It shows the new and the corrected
  diagnostics.
- To compare the links of two builds, use the `source` and `target` pairs. They show the added and
  the removed links.

Build events are not part of `component_analysis_daily` or `component_daily`. The Confluence
dashboard ignores them.

## How to add a compiler or a source of dependencies

1. Write a subclass of `BuildDiagnosticsParser` or `DependencyGraphParser` from `qualix.api`.
2. Write its method `parse_report(path, options)`. Use `make_build_run`, `make_build_diagnostic`,
   `make_dependency_node`, and `make_dependency_edge` from `qualix.api.records`.

For more data, refer to [Writing plugins](PLUGIN_API.md). The base class supplies these functions:

- the options `path_map`, `source_root`, and `exclude_rules`
- normalized paths, without duplicate records
- fingerprints, fan-in, and fan-out
- the summary, the rows, and the views.

For a parser of build diagnostics, no file means a clean build, and a missing directory is an error.
For an example, refer to `qualix-core/tests/integration/test_build_store.py`. It contains a small
rustc parser that uses the same table as GCC.
