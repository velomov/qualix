# qualix-cppcheck

The parser `cppcheck` reads the XML v2 reports of [cppcheck](https://cppcheck.sourceforge.io/) and
makes `static_analysis` events. The findings go into the table `report_findings`, which other
analyzers also use. Refer to [docs/ANALYSIS_DATA_MODEL.md](../../docs/ANALYSIS_DATA_MODEL.md).

The parser uses the XML format, not the SARIF output of cppcheck. The XML keeps the severities of
cppcheck (style, performance, portability) and the CWE.

The plugin is [installed](../../README.md#install) with Qualix. Qualix finds it through its entry
point.

## How to make the report

The command of the task runs cppcheck:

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

With a CMake compilation database, you can use `cppcheck --project=build/compile_commands.json ...`
in the same way.

## `parse:` options

| Option | Default | Description |
|---|---|---|
| `with` | | `cppcheck` |
| `files` | `cppcheck.xml` | A glob or a list. Relative paths in the report start at the `cwd` of the task. |
| `required` | `true` | A missing report is an error. It does not mean that there are no findings. |
| `source_root` | the git work tree | The stored paths are relative to this directory. |
| `exclude_rules` | `[]` | The cppcheck identifiers to ignore. |

The parser changes the severities as follows: `error → error`, `warning → warning`, and `style`,
`performance`, `portability`, and `information → note`. It keeps the initial value in
`tool_severity` and `category`.

## Recommendations and troubleshooting

* Give each header directory with `-I`. If you do not, cppcheck can report `unknownMacro` and ignore
  the remaining part of that file.
* Analyze `src/`. Then cppcheck also examines the headers that the files include. If you give C++
  headers directly, cppcheck reads them as C.
* Write the report in `${out}`, or delete the old report first. Then Qualix cannot read old results
  after a failure of cppcheck. If the report is missing, the task fails.
* With `-j N`, also use `--executor=thread`. The default process executor can continue to write the
  XML after cppcheck stops. Then Qualix can read an incomplete report. The risk is higher on a
  computer with a high load.
* For macros from headers that you do not analyze, use a small `--library=<file>.cfg`. In this file,
  write `<define name="..." value="..."/>`. Do not use `-D`, because cppcheck then examines only
  that configuration.
* If cppcheck sets a macro to `1` and this is incorrect, use `-U<macro>`.
