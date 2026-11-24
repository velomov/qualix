# qualix-lizard

Measures functions and files with [lizard](https://github.com/terryyin/lizard) (cyclomatic
complexity, NLOC, tokens, parameters) and loads the results as `complexity` events. The metrics
go into the shared, tool-independent `report_code_metrics` table. See
[docs/ANALYSIS_DATA_MODEL.md](../../docs/ANALYSIS_DATA_MODEL.md).

It has two parts:

* `python -m qualix_lizard` runs lizard as an ordinary command and writes a JSON report;
* the `lizard` parser reads that report.

Installed with Qualix (`pip install qualix`) or on its own (`pip install qualix-lizard`); both install `lizard`. The plugin is found through its
entry point.

## Producing the report

```sh
python -m qualix_lizard [PATHS...] [-x PATTERN]... [-l LANGUAGE]... [-o REPORT]
```

| Argument | Default | Meaning |
|---|---|---|
| `PATHS` | `.` | Sources to analyze (missing paths exit with code 2). |
| `-x`, `--exclude` | | fnmatch pattern on full paths, repeatable (`'*/tests/*'`). |
| `-l`, `--language` | all | lizard language name, repeatable (`cpp`). |
| `-o`, `--output` | `lizard-metrics.json` | Report file. |

`${python}` is the interpreter running Qualix:

```yaml
components:
  chain:
    path: libs/chain
    tasks:
      complexity:
        run: ${python} -m qualix_lizard src -x '*/tests/*' -o ${out}/lizard.json
        parse:
          with: lizard
          files: ${out}/lizard.json
          thresholds: {cyclomatic_complexity: 15, parameter_count: 6}
```

## `parse:` options

| Option | Default | Meaning |
|---|---|---|
| `with` | | `lizard` |
| `files` | `lizard-metrics.json` | Glob or list, relative to the task's `cwd`. |
| `required` | `true` | When `false`, no matching file is not an error. |
| `source_root` | the git work tree | Stored paths are relative to it. |
| `thresholds` | `{cyclomatic_complexity: 15}` | Functions above any limit are flagged `over_threshold`. Metrics: `cyclomatic_complexity`, `nloc`, `token_count`, `parameter_count`. |

lizard does not compute nesting depth or cognitive complexity in its default mode, so those
columns stay NULL instead of holding misleading zeros.

## Troubleshooting

* **"Paths not found"** (exit code 2): paths are relative to the task's `cwd` (the component path
  by default).
* **No lizard module**: install the plugin (`pip install qualix-lizard`) or `pip install lizard`.
* **The parser rejects the file**: it only reads reports written by `python -m qualix_lizard`,
  not lizard's own XML/CSV output.
