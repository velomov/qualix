# qualix-lizard

This plugin measures functions and files with [lizard](https://github.com/terryyin/lizard). It gives
the cyclomatic complexity, the NLOC, the tokens, and the parameters. The results are `complexity`
events. The metrics go into the table `report_code_metrics`, which is independent of the tool. Refer
to [docs/ANALYSIS_DATA_MODEL.md](../../docs/ANALYSIS_DATA_MODEL.md).

The plugin has two parts:

* `python -m qualix_lizard` runs lizard as a usual command and writes a JSON report.
* The parser `lizard` reads that report.

The plugin is [installed](../../README.md#install) with Qualix from the repository. This also
installs `lizard`. Qualix finds the plugin through its entry point.

## How to make the report

```sh
python -m qualix_lizard [PATHS...] [-x PATTERN]... [-l LANGUAGE]... [-o REPORT]
```

| Argument | Default | Description |
|---|---|---|
| `PATHS` | `.` | The sources to analyze. If a path is missing, the exit code is 2. |
| `-x`, `--exclude` | | An fnmatch pattern for full paths, such as `'*/tests/*'`. You can use it more than one time. |
| `-l`, `--language` | all | The lizard name of a language, such as `cpp`. You can use it more than one time. |
| `-o`, `--output` | `lizard-metrics.json` | The report file. |

`${python}` is the Python interpreter that runs Qualix:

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

| Option | Default | Description |
|---|---|---|
| `with` | | `lizard` |
| `files` | `lizard-metrics.json` | A glob or a list, relative to the `cwd` of the task. |
| `required` | `true` | If this is `false`, it is not an error when no file matches. |
| `source_root` | the git work tree | The stored paths are relative to this directory. |
| `thresholds` | `{cyclomatic_complexity: 15}` | If a function is above one of the limits, Qualix sets `over_threshold`. The metrics are `cyclomatic_complexity`, `nloc`, `token_count`, and `parameter_count`. |

In its default mode, lizard does not calculate the nesting depth or the cognitive complexity. Thus,
these columns stay NULL. A zero is not correct in this condition.

## Troubleshooting

* **"Paths not found"** (exit code 2): The paths are relative to the `cwd` of the task. The default
  is the component path.
* **There is no lizard module**: Use the command `pip install lizard`.
* **The parser does not accept the file**: It reads only the reports of `python -m qualix_lizard`.
  It does not read the XML or CSV output of lizard.
