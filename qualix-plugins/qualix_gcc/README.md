# qualix-gcc

Parser `gcc`: loads GCC diagnostics (`-fdiagnostics-format=json`, GCC 9+) as `build_diagnostics`
events. They go into the shared, compiler-independent `report_build_diagnostics` table. See
[docs/BUILD_DATA_MODEL.md](../../docs/BUILD_DATA_MODEL.md).

The input is one JSON file per compiled translation unit. The plugin is found through its entry
point once installed.

## Producing the report

GCC before version 15 cannot write text and JSON in one run. Use a compiler launcher that
compiles normally and, for translation units with diagnostics, writes `<object>.diag.json` next to
the object (the vsat-access CMake helper `cmake/scripts/gcc_diag_launcher.sh` does this). No file
therefore means a clean build.

```yaml
components:
  rsp:
    path: rsp
    tasks:
      build:
        run: cmake -S . -B build -DCMAKE_CXX_COMPILER_LAUNCHER=$PWD/cmake/scripts/gcc_diag_launcher.sh && cmake --build build -j
        parse: {with: gcc, files: "build/**/*.diag.json", exclude_rules: [-Wpedantic]}
  image:                          # files produced by a Yocto build: parse only
    path: ${env:IMAGE_BUILD_DIR:-build/image}
    tasks:
      build-diagnostics:
        parse:
          with: gcc
          files: metrics/gcc-diagnostics/**/*.diag.json
          path_map: {/yocto/work/rsp/1.0-r0/access: /path/to/repo/access}
          size_reports: [metrics/rsp/metrics.json]   # image size, same event
          tool_version: "13.3"
```

## `parse:` options

| Option | Default | Meaning |
|---|---|---|
| `with` | | `gcc` |
| `files` | `**/*.diag.json` | Glob or list, relative to the task's `cwd`. |
| `target_pattern` | `CMakeFiles/([^/]+)\.dir/` | Regex on each file's path. Group 1 is the build target. The default matches CMake build trees; empty means no target. |
| `path_map` | `{}` | `{old_prefix: new_prefix}`, like GCC's `-ffile-prefix-map`; the longest prefix wins. Use it to map a copy of the sources (e.g. a Yocto WORKDIR) back onto the repository. |
| `source_root` | the git work tree | Stored paths are relative to it. |
| `exclude_rules` | `[]` | Warning options to drop (`-Wunused-parameter`). |
| `tool_version` | | GCC's JSON does not include the version. |
| `size_reports` | `[]` | Files with the size of the built binaries (globs, relative to `cwd`). Stored in the same event as the diagnostics, in `report_build_artifacts`. A configured file that does not exist is an error. |

No matching file is a clean build (an event with zero diagnostics), but a directory that does
not exist is an error: the build did not run.

Severity: anything containing `error` (incl. `fatal error`) and ICEs map to `error`, warnings
(incl. `pedantic warning`) to `warning`, the rest to `note`. `children` notes are not stored.

### Image size (`size_reports`)

The size of each binary as measured by the toolchain's binutils `size` and `strip`, read from a
JSON file whose `size` object (or the document itself) has:

```json
{"size": {"file": ".../build/rsp", "file_size": 31684496, "stripped_size": 6065168,
          "text": 5632887, "data": 426440, "bss": 2488144, "sections": {".text": 4100000}}}
```

This is the `size` part of the `metrics.json` written by the vsat-access build metrics step
(`cmake/scripts/build_metrics.py`). The artifact name is the file name of `file` (`rsp`).
`text` follows `size -B` (code and read-only data); `stripped_size` is the on-target file size.
Per-section sizes stay in the event payload; the totals also reach `report_metrics` as
`artifact_sizes.<name>.<size>` for trends.

## Troubleshooting

* **"Build directory not found"**: the fixed part of `files` (before the first glob) does not
  exist; check the task's `cwd` and that the build ran.
* **Zero diagnostics although the log shows warnings**: the compiler did not write JSON
  (missing launcher or `-fdiagnostics-format=json`).
* **Paths outside the repository**: add a `path_map` entry for the build's copy of the sources.
* **No `build_target`**: adjust `target_pattern` for non-CMake trees.
