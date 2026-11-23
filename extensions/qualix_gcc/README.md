# qualix-gcc

Loads GCC diagnostics (`-fdiagnostics-format=json`, GCC 9+) as `build_diagnostics` events. They
go into the shared, compiler-independent `report_build_diagnostics` table. See
[docs/BUILD_DATA_MODEL.md](../../docs/BUILD_DATA_MODEL.md).

| Action | Input |
|---|---|
| `gcc:parse` | One JSON file per compiled translation unit, found with `report_pattern` below `output_directory`. If a `command` is given, it runs first |

```json
{
  "name": "rsp-build-diagnostics",
  "extension": "gcc:parse",
  "config": {
    "working_directory": "/path/to/repo",
    "output_directory": "/path/to/deploy/metrics/gcc-diagnostics",
    "report_pattern": "**/*.diag.json",
    "path_map": {"/yocto/work/rsp/1.0-r0/access": "/path/to/repo/access"},
    "append_report_file": "aggregated_reports.json",
    "report_store_url": "${QUALIX_REPORT_DB}"
  },
  "metadata": {"component": "rsp"}
}
```

Options:

* `report_pattern`: default `**/*.diag.json`.
* `target_pattern`: regex on each file's path. Group 1 is the build target. The default,
  `CMakeFiles/([^/]+)\.dir/`, matches CMake build trees.
* `path_map`: `{old_prefix: new_prefix}`, like GCC's `-ffile-prefix-map`; the longest prefix wins.
  Use it to map a copy of the sources (e.g. a Yocto WORKDIR) back onto the repository.
* `source_root`: stored paths are relative to it. The default is the git work tree of
  `working_directory`.
* `exclude_rules`: warning options to drop.
* `tool_version`: GCC's JSON does not include the version.

Severity: anything containing `error` (incl. `fatal error`) and ICEs map to `error`, warnings
(incl. `pedantic warning`) to `warning`, the rest to `note`. `children` notes are not stored.

GCC before version 15 cannot write text and JSON in one run. The vsat-access CMake helper
`cmake/scripts/gcc_diag_launcher.sh` keeps the normal log and writes `<object>.diag.json`
only for translation units with diagnostics. No file therefore means a clean build.
