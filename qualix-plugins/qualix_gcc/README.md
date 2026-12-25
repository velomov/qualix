# qualix-gcc

The parser `gcc` reads the diagnostics of GCC (`-fdiagnostics-format=json`, GCC 9 or later) and
makes `build_diagnostics` events. They go into the table `report_build_diagnostics`, which is the
same for all compilers. Refer to [docs/BUILD_DATA_MODEL.md](../../docs/BUILD_DATA_MODEL.md).

The input is one JSON file for each translation unit. After you install the plugin, Qualix finds it
through its entry point.

## How to make the report

Before version 15, GCC cannot write text and JSON at the same time. Thus, use a compiler launcher.
The launcher compiles the file in the usual way. If the translation unit has diagnostics, the
launcher also writes `<object>.diag.json` in the directory of the object.

The CMake script `cmake/scripts/gcc_diag_launcher.sh` of vsat-access is an example. Thus, no file
means a clean build.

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
          tool_version: "13.3"
```

## `parse:` options

| Option | Default | Description |
|---|---|---|
| `with` | | `gcc` |
| `files` | `**/*.diag.json` | A glob or a list, relative to the `cwd` of the task. |
| `target_pattern` | `CMakeFiles/([^/]+)\.dir/` | A regular expression for the path of each file. Group 1 is the build target. The default is for CMake build trees. If it is empty, there is no target. |
| `path_map` | `{}` | `{old_prefix: new_prefix}`, equivalent to `-ffile-prefix-map` of GCC. The longest prefix has priority. Use it to change the paths of a copy of the sources (such as a Yocto WORKDIR) to the paths of the repository. |
| `source_root` | the git work tree | The stored paths are relative to this directory. |
| `exclude_rules` | `[]` | The warning options to ignore (`-Wunused-parameter`). |
| `tool_version` | | The version of GCC. The JSON of GCC does not contain it. |

If no file matches, the build is clean, and the event has zero diagnostics. But if the directory
does not exist, there is an error, because the build did not run.

The parser changes the severities as follows:

| GCC | Qualix |
|---|---|
| All that contain `error` (such as `fatal error`), and internal compiler errors (ICE) | `error` |
| Warnings (such as `pedantic warning`) | `warning` |
| All others | `note` |

The parser does not store the `children` notes.

## Troubleshooting

* **"Build directory not found"**: The first part of `files`, before the glob, does not exist.
  Examine the `cwd` of the task, and make sure that the build ran.
* **There are zero diagnostics, but the log shows warnings**: The compiler did not write JSON. Make
  sure that you use the launcher or `-fdiagnostics-format=json`.
* **Paths are not in the repository**: Add a `path_map` entry for the copy of the sources.
* **There is no `build_target`**: If you do not use CMake, change `target_pattern`.
