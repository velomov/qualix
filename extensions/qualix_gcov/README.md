# qualix-gcov

Qualix extension that registers the gcov/gcovr parser.

## Install

```bash
pip install qualix-gcov
```

## Usage

Add to your `extensions` list in `qualix.json`:

```json
"extensions": ["qualix_gcov"]
```

## Per-file and per-function coverage

`gcov:parse` also stores each file's and each function's coverage (lines, branches, execution
count) in the shared `report_coverage` table, next to the static-analysis and complexity data (see
[docs/ANALYSIS_DATA_MODEL.md](../../docs/ANALYSIS_DATA_MODEL.md)). gcovr writes paths relative to
its `--root`; set `coverage_root` to that directory so the stored paths are repository-relative and
match the other tables:

```json
"config": {
  "command": "gcovr --root .. build --json=build/coverage/coverage.json ...",
  "working_directory": "/path/to/component/tests",
  "coverage_root": "/path/to/component",
  "report_pattern": "coverage.json"
}
```

`coverage_root` defaults to `working_directory`; `source_root` (default: the git work tree) sets
what stored paths are relative to.
