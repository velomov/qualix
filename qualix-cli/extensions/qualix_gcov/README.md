# qualix-gcov

Parser `gcov`: reads gcovr JSON coverage reports and produces `coverage` events with line,
branch and function counts per file and per function. Qualix does not run gcov or gcovr: the
task's command does.

Installed with Qualix (`pip install -e ".[extensions]"`) or on its own
(`pip install ./extensions/qualix_gcov`). The plugin is found through its entry point.

## Producing the report

Build with coverage instrumentation (`--coverage`), run the tests, then:

```sh
gcovr --root . build --json ${out}/coverage.json
```

Older gcovr versions use `--json=FILE` or `--json --output FILE`. Any build system works
(CMake, Make, Meson, Bazel...) as long as gcovr can find the `.gcda`/`.gcno` files.

```yaml
components:
  net:
    path: libs/net
    tasks:
      build: {run: "cmake -S . -B build -DCMAKE_CXX_FLAGS=--coverage && cmake --build build -j"}
      test:
        run: ctest --test-dir build --output-junit ${out}/junit.xml
        needs: [build]
        ok_exit_codes: any
        parse: {with: junit, files: "${out}/junit.xml"}
      coverage:
        run: gcovr --root . build --json ${out}/coverage.json
        needs: [test]
        parse: {with: gcov, files: "${out}/coverage.json"}
  firmware:                       # gcovr run from a sub-directory with --root ..
    path: firmware/tests
    tasks:
      coverage:
        run: gcovr --root .. build --json build/coverage.json
        parse: {with: gcov, files: build/coverage.json, coverage_root: ..}
```

## `parse:` options

| Option | Default | Meaning |
|---|---|---|
| `with` | | `gcov` |
| `files` | `coverage.json` | Glob or list, relative to the task's `cwd`. |
| `required` | `true` | When `false`, no matching file is not an error. |
| `coverage_root` | the task's `cwd` | The `--root` given to gcovr. gcovr writes paths relative to it; set it so stored paths are correct. |
| `source_root` | the git work tree | Stored paths are relative to it, so they match the other tables. |

## Data

The `coverage` event summary (`data`) holds `summary` (line, branch and function percentages),
`counts` (`lines_*`, `branches_*`, `functions_*` totals and covered counts), and `files[]` and
`functions[]`. In a SQL store, each file and function is
written to `report_coverage`, next to the static-analysis and complexity tables. See
[docs/ANALYSIS_DATA_MODEL.md](../../docs/ANALYSIS_DATA_MODEL.md) and
[docs/EVENTS.md](../../docs/EVENTS.md).

## Troubleshooting

* **Paths look wrong or do not match other tools' paths**: set `coverage_root` to gcovr's
  `--root` and check `source_root`.
* **0 % or missing files**: gcovr found no `.gcda` files; the tests did not run, or ran from
  another build directory.
* **"Failed to parse gcovr JSON"**: the file is not gcovr JSON (e.g. `--json-summary` or
  Cobertura XML was written instead).
