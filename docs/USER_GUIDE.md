# User guide

Qualix runs your build, test, and analysis commands. It reads the reports that they write, and it
sends the results to sinks. A sink is a destination, such as a JSON file, an SQL database, or a
Confluence dashboard.

If this is your first time with Qualix, start with the [quick start](QUICKSTART.md).
The full description of each key and command is in [Configuration](CONFIGURATION.md).

## Installation

Install the `qualix` command and the standard plugins:

```bash
git clone https://github.com/velomov/qualix.git
cd qualix
pip install ./qualix-core ./qualix-plugins/* ./qualix-cli
```

Qualix is not on PyPI. The PyPI package with the name `qualix` is a different project. Do not
install it.

To keep the results in a PostgreSQL or MariaDB database, also use one of these commands in the
same directory:

```bash
pip install "./qualix-core[postgresql]"
pip install "./qualix-core[mariadb]"
```

Qualix finds the installed plugins automatically. To see the parsers, sinks, report types, and
templates, use the command `qualix plugins`.

## Configuration file

The configuration file is `qualix.yaml`, `qualix.yml`, `qualix.toml`, or `qualix.json`.
Qualix looks for this file in the current directory, and then in the parent directories.
To use a different file, use the option `-c`.

## Tasks

A task can have these fields:

| Field | Description |
|---|---|
| `run` | The shell command, or a list of shell commands. |
| `argv` | The program and its arguments. Qualix does not use a shell. |
| `cwd` | The directory where the command runs. The default is the component path. |
| `env` | More environment variables. |
| `timeout` | The time limit, such as `"10m"`. |
| `needs` | The tasks that must be successful before this task starts. |
| `after` | The tasks that must end before this task starts. Their results have no effect. |
| `ok_exit_codes` | The exit codes that show success. With `any`, only the reports show the result. |
| `parse` | The parser, the report files, and the parser options. Use a list for more than one report. |
| `tags` | The labels that you can use to select tasks. |
| `metadata` | Values for the event, such as the component and the module. |
| `allow_failure` | If this is `true`, a failure of the task does not cause a failure of the run. |
| `enabled` | If this is `false`, Qualix does not run the task. |

If a task has no command, Qualix only reads its reports. Use such a task for reports that a
different system writes, such as a CI server.

## Task results

| Result | Description |
|---|---|
| `success` | The task completed correctly. |
| `failed` | The exit code is not in `ok_exit_codes`. |
| `error` | The time limit ended, a report is missing, or a parser or a sink had an error. |
| `blocked` | A task in `needs` was not successful. |
| `skipped` | The task is disabled. |

## Examples

### CMake + CTest + gcovr

```yaml
templates:
  cmake-lib:
    tasks:
      build: {run: "cmake -S . -B build -DENABLE_COVERAGE=ON && cmake --build build -j"}
      test:
        run: ctest --test-dir build --output-junit ${out}/junit.xml
        needs: [build]
        ok_exit_codes: any
        parse: {with: junit, files: "${out}/junit.xml"}
      coverage:
        run: gcovr --root . build --json ${out}/coverage.json
        needs: [test]
        parse: {with: gcov, files: "${out}/coverage.json"}

components:
  net: {path: libs/net, use: cmake-lib}
```

### Make

```yaml
components:
  firmware:
    path: firmware
    tasks:
      build: {run: make -j all}
      test:
        run: make check
        needs: [build]
        ok_exit_codes: any
        parse: {with: junit, files: reports/*.xml}
```

### Maven / Gradle

```yaml
components:
  service:
    path: service
    tasks:
      test:
        run: mvn test
        ok_exit_codes: any
        parse: {with: junit, files: "target/surefire-reports/TEST-*.xml"}
```

### Static analysis and complexity

```yaml
tasks:
  static-analysis:
    run: cppcheck --enable=warning,style --xml --xml-version=2 --output-file=${out}/cppcheck.xml src
    ok_exit_codes: any
    parse: {with: cppcheck, files: "${out}/cppcheck.xml"}
  complexity:
    run: ${python} -m qualix_lizard src -x '*/tests/*' -o ${out}/lizard.json
    parse: {with: lizard, files: "${out}/lizard.json"}
```

For the options of each parser, refer to [Standard plugins](plugins/index.md).

## History

The `store` sink keeps the history of the results. Its `target` is a JSON file or a database URL:

| Target | Use |
|---|---|
| `.qualix/history.json` | Local tests. |
| `sqlite:///qualix.db` | One computer. |
| `postgresql+psycopg://user@host/qualix` | Teams and CI. Install `qualix-core[postgresql]`. |
| `mysql+pymysql://user@host/qualix` | MariaDB or MySQL. Install `qualix-core[mariadb]`. |

Do not write passwords in the configuration file. If you do, all persons who can read the file can
read the passwords. Put them in the environment or in the `.env` file, and use `${env:NAME}`.

A database also has tables that are the same for all tools. Refer to the
[analysis data model](ANALYSIS_DATA_MODEL.md) and the [build data model](BUILD_DATA_MODEL.md).

## Dashboards

Qualix updates a dashboard at the end of each run. If the sink has `when: manual`, Qualix does not
update it automatically. To update a dashboard from the history, use the command `qualix publish`.
This command does not run the tasks.

## Profiles

A profile changes some values of the configuration. This profile is for CI:

```yaml
profiles:
  ci:
    jobs: 8
    sinks:
      history: {target: "${env:QUALIX_REPORT_DB}"}
```

To use the profile, use the command `qualix run --profile ci`.

## Troubleshooting

### The configuration has an error

- Use the command `qualix check`, and read the error. An unknown key is an error.
- To see all the values of a task, use the command `qualix show <component>:<task>`.
- To find errors in your editor, make a schema with `qualix schema -o qualix.schema.json`.

### Qualix does not find a parser or a sink

- Use the command `qualix plugins` to see the available plugins.
- If `autoload_plugins` is `false`, add the plugin module to `plugins:`.
- If the plugin is a local `.py` file, always add its path to `plugins:`.

### Qualix does not find a report

- Make sure that the path in `files` is relative to the `cwd` of the task.
- Write the reports in `${out}`. Then Qualix does not read old files.
- If the report is optional, set `required: false`.

### The command fails

- Read the log in `.qualix/logs/latest/<task>.log`.
- If the test tool gives a different exit code when a test fails, set `ok_exit_codes`.
- Run the command manually in the `cwd` of the task, with the same `env`.

### A database or a dashboard has an error

- Read the error at the start of the run. Qualix opens the sinks before it starts the tasks.
- To run the tasks without sinks, use the option `--no-sinks`.
