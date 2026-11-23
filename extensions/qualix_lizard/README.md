# qualix-lizard

Measures functions and files with [lizard](https://github.com/terryyin/lizard) (cyclomatic
complexity, NLOC, tokens, parameters) and loads the results as `complexity` events. The metrics
go into the shared, tool-independent `report_code_metrics` table. See
[docs/ANALYSIS_DATA_MODEL.md](../../docs/ANALYSIS_DATA_MODEL.md).

| Action | What it does |
|---|---|
| `lizard:analyze` | Runs lizard inside Qualix (no `command`), writes `lizard-metrics.json` and loads it |

```json
{
  "name": "chain-complexity",
  "extension": "lizard:analyze",
  "config": {
    "working_directory": "/path/to/component",
    "output_directory": "/path/to/analysis/chain",
    "paths": ["src", "include"],
    "exclude": ["*/tests/*"],
    "thresholds": {"cyclomatic_complexity": 15},
    "append_report_file": "aggregated_reports.json",
    "report_store_url": "${QUALIX_REPORT_DB}"
  },
  "metadata": {"component": "chain"}
}
```

Options:

* `paths`: relative to `working_directory`.
* `exclude`: fnmatch patterns on full paths.
* `languages`: lizard language names, e.g. `cpp`.
* `report_name`: default `lizard-metrics.json`.
* `source_root`: stored paths are relative to it.
* `thresholds`: functions above any limit are flagged `over_threshold`. Valid metrics are
  `cyclomatic_complexity`, `nloc`, `token_count` and `parameter_count`.

lizard does not compute nesting depth or cognitive complexity in its default mode, so those
columns stay NULL instead of holding misleading zeros.
