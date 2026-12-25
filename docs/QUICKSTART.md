# Quick start

This procedure shows you how to install Qualix, run tasks, and add quality gates.
The commands are applicable to all projects. Replace the example commands with the build and test
commands of your project.

## 1. Install Qualix

Install the `qualix` command and the standard plugins. Then show the available plugins:

```bash
git clone https://github.com/velomov/qualix.git
cd qualix
pip install ./qualix-core ./qualix-plugins/* ./qualix-cli
qualix plugins                        # shows the parsers, sinks, and report types
```

Qualix is not on PyPI. The PyPI package with the name `qualix` is a different project. Do not
install it.

## 2. Describe your project

Make a configuration file:

```bash
qualix init                           # writes qualix.yaml, with comments
```

A component is a part of your product. A task is a command and the reports that it writes.
Edit the file to describe your components and their tasks:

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
        ok_exit_codes: [0, 1]         # pytest also writes the report when a test fails
        parse: {with: junit, files: "${out}/junit.xml"}

  firmware:                           # a C project that uses make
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

## 3. Examine the configuration

Before you run the tasks, make sure that the configuration is correct:

```bash
qualix check                          # finds errors in the configuration
qualix list                           # shows all the tasks
qualix show firmware:test             # shows one task with all its values
qualix run --dry-run                  # shows the sequence, but does not run the tasks
```

## 4. Run the tasks

Use one of these commands:

```bash
qualix run                            # runs all the tasks
qualix run firmware -j 4              # runs one component and the tasks in its 'needs'
qualix run '*:test'                   # runs all the test tasks
qualix parse backend:test             # reads the reports again, but does not run the command
```

Qualix shows one line for each task. If a task fails, Qualix also shows the end of its log.
The full log is in `.qualix/logs/latest/<task>.log`.

The results are in `.qualix/history.json`. For the format, refer to [Events](EVENTS.md).

## 5. Add quality gates

A quality gate is a limit for a result. Add these gates to the configuration:

```yaml
gates:
  - {report_type: unit_test, metric: tests.failed, max: 0}
  - {report_type: static_analysis, metric: findings_summary.error, max_increase: 0}
```

The first gate fails if a test fails. The second gate fails if the number of static analysis errors
increases. If a gate fails, the exit code of `qualix run` is 1.

## 6. Use more functions

- To use the same tasks in many components, put them in a `templates:` entry.
  Then write `use: <template>` in each component.
  Refer to [Templates](CONFIGURATION.md#templates).
- To use different settings in CI, add a `profiles: {ci: {...}}` entry.
  Then use the command `qualix run --profile ci`.
- To keep the results in a database, set `target: ${env:QUALIX_REPORT_DB}` in the `store` sink.
  Put a SQLite, PostgreSQL, or MariaDB URL in that variable. Qualix makes the tables and the views.
  Refer to the [analysis data model](ANALYSIS_DATA_MODEL.md).
- To show the results on a dashboard, add a `confluence` sink.
  Refer to the [Confluence plugin](../qualix-plugins/qualix_confluence/README.md).
- To get completion in your editor, use the command `qualix schema -o qualix.schema.json`.
  Then write `# yaml-language-server: $schema=qualix.schema.json` on the first line of the
  configuration file.

## 7. Add your tool

If no plugin reads the reports of your tool, write a parser. A parser is a small Python file.
Add its path to `plugins:` in the configuration. Refer to [Writing plugins](PLUGIN_API.md).
