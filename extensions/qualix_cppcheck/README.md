# qualix-cppcheck

Runs [cppcheck](https://cppcheck.sourceforge.io/) and loads its findings as `static_analysis`
events. The findings go into the shared, tool-independent `report_findings` table, which other
analyzer extensions (e.g. a future `qualix_clang`) also write to. See
[docs/ANALYSIS_DATA_MODEL.md](../../docs/ANALYSIS_DATA_MODEL.md).

| Action | Input |
|---|---|
| `cppcheck:parse` | cppcheck `--xml --xml-version=2` report. If a `command` is given, it runs first |

The XML format is used rather than cppcheck's SARIF output, because the XML keeps cppcheck's
severities (style, performance, portability) and the CWE.

```json
{
  "name": "chain-static-analysis",
  "extension": "cppcheck:parse",
  "config": {
    "command": "rm -f out/cppcheck.xml && cppcheck --quiet --check-level=exhaustive --enable=warning,style,performance,portability --inline-suppr --suppress=missingIncludeSystem --suppress=missingInclude --suppress=unmatchedSuppression -I include -I src --xml --xml-version=2 --output-file=out/cppcheck.xml src",
    "working_directory": "/path/to/component",
    "output_directory": "/path/to/component/out",
    "report_pattern": "cppcheck.xml",
    "exclude_rules": ["normalCheckLevelMaxBranches", "checkersReport", "toomanyconfigs"],
    "append_report_file": "aggregated_reports.json",
    "report_store_url": "${QUALIX_REPORT_DB}"
  },
  "metadata": {"component": "chain"}
}
```

Options: `command` (optional), `working_directory` (relative paths in the report resolve here),
`output_directory`, `report_pattern`, `source_root` (stored paths are relative to it; default is
the git work tree), and `exclude_rules`.

Severity mapping: `error → error`, `warning → warning`, and `style`, `performance`, `portability`
and `information → note`. The original value is kept in `tool_severity` and `category`.

Tips:

* Pass every header directory with `-I`. Otherwise cppcheck may report `unknownMacro` and skip the
  rest of that file.
* Analyze `src/` and let headers be checked through inclusion. Passing C++ headers directly makes
  cppcheck parse them as C.
* Delete the old report first (`rm -f …`), so a failed cppcheck run never re-uploads stale results.
* A missing report fails the action rather than being recorded as a clean run.
* With `-j N`, also pass `--executor=thread`. The default process executor can finish writing the
  XML after cppcheck has exited, especially on a loaded machine, and the report is then read
  truncated.
* For macros that come from headers outside the analysed tree, use a small `--library=<file>.cfg`
  with `<define name="..." value="..."/>` rather than `-D`. `-D` makes cppcheck check only that
  one configuration. `-U<macro>` stops cppcheck from trying a macro it would otherwise set to `1`.
