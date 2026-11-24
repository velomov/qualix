# qualix-cppcheck

Parser `cppcheck`: reads [cppcheck](https://cppcheck.sourceforge.io/) XML v2 reports and
produces `static_analysis` events. The findings go into the shared, tool-independent
`report_findings` table, which other analyzers also write to. See
[docs/ANALYSIS_DATA_MODEL.md](../../docs/ANALYSIS_DATA_MODEL.md).

The XML format is used rather than cppcheck's SARIF output, because the XML keeps cppcheck's
severities (style, performance, portability) and the CWE.

The plugin is found through its entry point once installed (`pip install qualix`, or `pip install qualix-cppcheck`).

## Producing the report

cppcheck runs as the task's command:

```yaml
components:
  chain:
    path: libs/chain
    tasks:
      static-analysis:
        run: >-
          cppcheck --quiet --check-level=exhaustive
          --enable=warning,style,performance,portability --inline-suppr
          --suppress=missingIncludeSystem --suppress=missingInclude --suppress=unmatchedSuppression
          -I include -I src --xml --xml-version=2 --output-file=${out}/cppcheck.xml src
        ok_exit_codes: any
        parse:
          with: cppcheck
          files: ${out}/cppcheck.xml
          exclude_rules: [normalCheckLevelMaxBranches, checkersReport, toomanyconfigs]
```

With a CMake compilation database, `cppcheck --project=build/compile_commands.json ...` works the
same way.

## `parse:` options

| Option | Default | Meaning |
|---|---|---|
| `with` | | `cppcheck` |
| `files` | `cppcheck.xml` | Glob or list. Relative paths inside the report resolve against the task's `cwd`. |
| `required` | `true` | A missing report is an error, not a clean run. |
| `source_root` | the git work tree | Stored paths are relative to it. |
| `exclude_rules` | `[]` | cppcheck ids to drop. |

Severity mapping: `error → error`, `warning → warning`, and `style`, `performance`, `portability`
and `information → note`. The original value is kept in `tool_severity` and `category`.

## Tips and troubleshooting

* Pass every header directory with `-I`. Otherwise cppcheck may report `unknownMacro` and skip the
  rest of that file.
* Analyze `src/` and let headers be checked through inclusion. Passing C++ headers directly makes
  cppcheck parse them as C.
* Write the report under `${out}` (or delete it first), so a failed cppcheck run never re-reads
  stale results. A missing report fails the task.
* With `-j N`, also pass `--executor=thread`. The default process executor can finish writing the
  XML after cppcheck has exited, especially on a loaded machine, and the report is then read
  truncated.
* For macros that come from headers outside the analysed tree, use a small `--library=<file>.cfg`
  with `<define name="..." value="..."/>` rather than `-D`. `-D` makes cppcheck check only that
  one configuration. `-U<macro>` stops cppcheck from trying a macro it would otherwise set to `1`.
