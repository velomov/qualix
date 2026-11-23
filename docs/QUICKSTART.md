# Quick start

Ten minutes from nothing to a tested, gated, published project. Every command below works on any
project: replace the commands with your own build and test commands.

## 1. Install

```bash
pip install -e ".[extensions]"        # from a clone; adds lizard, pydot and matplotlib
qualix plugins                        # parsers, sinks and report types now available
```

## 2. Describe your project

```bash
qualix init                           # writes a commented qualix.yaml
```

Edit it. A component is a part of your product; a task is a command plus the reports it leaves:

```yaml
project: acme

sinks:
  history: {use: store, target: .qualix/history.json}

components:
  backend:                            # a Python service
    path: services/backend
    tasks:
      test:
        run: pytest --junitxml=${out}/junit.xml
        ok_exit_codes: [0, 1]         # failing tests still produce the report
        parse: {with: junit, files: "${out}/junit.xml"}

  firmware:                           # a C project built with make
    path: firmware
    tasks:
      build: {run: make -j}
      test:
        run: make check
        needs: [build]
        ok_exit_codes: any
        parse: {with: junit, files: "build/test-results/*.xml"}
      static-analysis:
        run: cppcheck --xml --xml-version=2 --output-file=${out}/cppcheck.xml src
        parse: {with: cppcheck, files: "${out}/cppcheck.xml"}
```

## 3. Check and preview

```bash
qualix check                          # configuration, plugin options, sinks
qualix list                           # every task
qualix show firmware:test             # one task, fully resolved
qualix run --dry-run                  # the plan, in order
```

## 4. Run

```bash
qualix run                            # everything
qualix run firmware -j 4              # one component (its 'needs' are added)
qualix run '*:test'                   # every test task
qualix parse backend:test             # re-read existing reports without running the command
```

Each task prints one line; a failing one also prints the end of its log
(`.qualix/logs/latest/<task>.log`). The results are in `.qualix/history.json`
([event format](EVENTS.md)).

## 5. Add quality gates

```yaml
gates:
  - {report_type: unit_test, metric: tests.failed, max: 0}
  - {report_type: static_analysis, metric: findings_summary.error, max_increase: 0}
```

`qualix run` now exits 1 when a test fails or a new static-analysis error appears.

## 6. Share and reuse

- Same tasks for several components: move them to a `templates:` entry and write
  `use: <template>` in each component ([Configuration](CONFIGURATION.md#templates)).
- Different settings in CI: a `profiles: {ci: {...}}` entry and `qualix run --profile ci`.
- A database for BI tools: `target: ${env:QUALIX_REPORT_DB}` with a SQLite, PostgreSQL or MariaDB
  URL; tables and views are created automatically ([data model](ANALYSIS_DATA_MODEL.md)).
- A dashboard: a `confluence` sink ([its README](../extensions/qualix_confluence/README.md)).
- Editor completion: `qualix schema -o qualix.schema.json` and, as the first line of the file,
  `# yaml-language-server: $schema=qualix.schema.json`.

## 7. Your own tool

A parser for any report format is a small Python file listed in `plugins:`
([Writing plugins](PLUGIN_API.md)).
