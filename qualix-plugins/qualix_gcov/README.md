# qualix-gcov

The parser `gcov` reads the JSON coverage reports of gcovr and makes `coverage` events. The events
contain the line, branch, and function counts for each file and each function. Qualix does not run
gcov or gcovr. The command of the task runs them.

The plugin is [installed](../../README.md#install) with Qualix from the repository. Qualix finds it
through its entry point.

## How to make the report

1. Build the software with coverage data (`--coverage`).
2. Run the tests.
3. Run gcovr:

   ```sh
   gcovr --root . build --json ${out}/coverage.json
   ```

Older versions of gcovr use `--json=FILE` or `--json --output FILE`. You can use all build systems,
such as CMake, Make, Meson, and Bazel, if gcovr can find the `.gcda` and `.gcno` files.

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

| Option | Default | Description |
|---|---|---|
| `with` | | `gcov` |
| `files` | `coverage.json` | A glob or a list, relative to the `cwd` of the task. |
| `required` | `true` | If this is `false`, it is not an error when no file matches. |
| `coverage_root` | the `cwd` of the task | The `--root` of gcovr. The paths from gcovr are relative to it. Set it to get correct stored paths. |
| `source_root` | the git work tree | The stored paths are relative to this directory. Thus, they are the same as in the other tables. |

## Data

The summary of the `coverage` event (`data`) contains:

- `summary`: the line, branch, and function percentages
- `counts`: the totals and the covered counts (`lines_*`, `branches_*`, `functions_*`)
- `files[]` and `functions[]`.

In an SQL store, each file and function also goes into the table `report_coverage`. The tables for
static analysis and complexity are in the same database. Refer to
[docs/ANALYSIS_DATA_MODEL.md](../../docs/ANALYSIS_DATA_MODEL.md) and
[docs/EVENTS.md](../../docs/EVENTS.md).

## Troubleshooting

* **The paths are incorrect or different from the paths of other tools**: Set `coverage_root` to the
  `--root` of gcovr. Then examine `source_root`.
* **The coverage is 0 %, or files are missing**: gcovr did not find `.gcda` files. The tests did not
  run, or they ran from a different build directory.
* **"Failed to parse gcovr JSON"**: The file is not gcovr JSON. For example, the command wrote
  `--json-summary` or Cobertura XML.
