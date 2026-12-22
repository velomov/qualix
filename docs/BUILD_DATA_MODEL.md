# Build results: compiler diagnostics and module dependencies

Same approach as [ANALYSIS_DATA_MODEL.md](ANALYSIS_DATA_MODEL.md): the tables are
**tool-independent**, and each tool has its own small extension that converts its output into
the shared records of `qualix.reports.build`. Adding clang, rustc or another dependency source
does not change the tables, the views or the dashboards built on them.

| Plugin | Parser (`parse.with`) | Input | Event `report_type` | Tables |
|---|---|---|---|---|
| `qualix_gcc` | `gcc` | GCC `-fdiagnostics-format=json` files | `build_diagnostics` | `report_build_diagnostics` |
| `qualix_graphviz` | `graphviz` | DOT graph (e.g. `cmake --graphviz`) | `dependencies` | `report_dependency_nodes`, `report_dependency_edges` |
| future `qualix_clang` / `qualix_rustc` | e.g. `rustc` | SARIF / JSON | `build_diagnostics` | `report_build_diagnostics` |

All tables join to `report_events` on `event_id`. They and their views are created the first time
a run writes to the store; existing databases need no migration.

## `report_build_diagnostics`: one row per distinct diagnostic and build target

| Column | Meaning |
|---|---|
| `tool` | `gcc`, `clang`, `rustc`, … |
| `severity` | Normalized: `error`, `warning`, `note` |
| `tool_severity` | The compiler's own kind (`fatal error`, `pedantic warning`, …) |
| `rule_id` | Warning option / lint / error code (`-Wunused-function`, `unused_variables`, `E0308`); NULL for plain errors |
| `build_target` | Unit that compiled it: CMake target (from `CMakeFiles/<target>.dir/`), crate, … |
| `file`, `line_no`, `column_no` | Location, relative to the git work tree (after `path_map`) |
| `message` | Diagnostic text |
| `occurrences` | Translation units of that target reporting it. A header warning is one row per target, not one per `.c` file |
| `fingerprint` | Same value across builds while the diagnostic exists, even if its line moves |

Compilers only write a diagnostics file for translation units that have diagnostics, so **no file
means a clean build**: it is recorded as a run with zero diagnostics. A missing build directory
fails the action.

## `report_build_artifacts`: one row per built binary

Written by the same `build_diagnostics` event when the task has `size_reports` (see the
`qualix_gcc` README), so the size of a build is stored next to its diagnostics.

| Column | Meaning |
|---|---|
| `tool` | Tool that measured it (`binutils-size`) |
| `name` | Artifact name, e.g. the executable's file name (`rsp`) |
| `file_size` | File size as built, with symbols and debug info |
| `stripped_size` | File size without symbols and debug info: the on-target size |
| `text_size`, `data_size`, `bss_size` | Code + read-only data, initialized data, zero-initialized data (as `size -B`) |

Sizes are bytes; a size the tool does not report is NULL. The same numbers are in
`report_metrics` as `artifact_sizes.<name>.<column>`.

## `report_dependency_nodes` / `report_dependency_edges`

| Table | Columns |
|---|---|
| nodes | `tool`, `name`, `kind` (`executable`, `static_library`, `shared_library`, `module_library`, `interface_library`, `object_library`, `external`, `custom`, `unknown`), `tool_kind` (raw, e.g. the DOT shape), `fan_in` (direct dependents), `fan_out` (direct dependencies) |
| edges | `tool`, `source` (depends on) → `target`, `scope` (`public`, `private`, `interface`, `unknown`), `tool_scope` (raw, e.g. the DOT style) |

## Views

| View | One row per |
|---|---|
| `build_diagnostics_flat` | diagnostic × build (every qualix run) |
| `build_diagnostics_latest` | diagnostic of the newest build of each component |
| `build_diagnostics_daily` | diagnostic of the last build of each component per UTC day |
| `build_artifacts_flat` | binary × build |
| `dependency_nodes_flat` | module × build |
| `dependency_edges_flat` | link × build |

They carry the usual event context: `project`, `component`, `module`, `report_day`,
`reported_at` and the git columns.

Every qualix run stores the full diagnostics of the build it parsed, so a sum over
`build_diagnostics_flat` counts a warning once per run (three runs in a day give three times the
warnings). Use `build_diagnostics_latest` for the current state and `build_diagnostics_daily`
(filter or axis on `report_day`) for trends. A clean build has no rows in either view. To compare two builds, use `fingerprint` (new vs fixed diagnostics) or the
`source`/`target` pairs (added vs removed links).

Build events are not part of `component_analysis_daily` / `component_daily`, and the Confluence
dashboard ignores them.

## Adding another compiler or dependency source

Subclass `BuildDiagnosticsParser` or `DependencyGraphParser` from `qualix.api` and implement
`parse_report(path, options)` with `make_build_run`, `make_build_diagnostic`,
`make_dependency_node` and `make_dependency_edge` from `qualix.api.records` (see
[PLUGIN_API.md](PLUGIN_API.md)). The `path_map`, `source_root` and `exclude_rules` options, path
normalization, deduplication, fingerprints, fan-in/fan-out, the summary, the rows and the views
are inherited. A build-diagnostics parser treats "no file" as a clean build and a missing
directory as an error. `qualix-core/tests/integration/test_build_store.py` shows a rustc stand-in sharing the
table with GCC.
