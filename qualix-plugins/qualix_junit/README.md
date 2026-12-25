# qualix-junit

The parser `junit` reads test results in JUnit/xUnit XML from all test tools and makes `unit_test`
events. Qualix does not run the tests. The `run` command of the task runs them, and then the parser
reads the report.

The plugin is [installed](../../README.md#install) with Qualix from the repository. Qualix finds it
through its `qualix.plugins` entry point. If you set `autoload_plugins: false`, add the plugin to
`plugins:`.

## How to make the report

| Test tool | Command |
|---|---|
| CTest | `ctest --test-dir build --output-junit ${out}/junit.xml` |
| pytest | `pytest --junitxml=${out}/junit.xml` |
| Cargo (nightly format) | `cargo test -- -Z unstable-options --format junit > ${out}/junit.xml` (with `RUSTC_BOOTSTRAP=1`) |
| Gradle | `gradle test` (reports in `build/test-results/test/TEST-*.xml`) |
| Maven | `mvn test` (reports in `target/surefire-reports/TEST-*.xml`) |

If a test fails, the exit code of a test tool is not zero. Set `ok_exit_codes: any`, or give the
exit codes of the tool. Then the report shows the result of the task, not the exit code.

```yaml
components:
  net:
    path: libs/net
    tasks:
      test:
        run: ctest --test-dir build --output-junit ${out}/junit.xml
        ok_exit_codes: any
        parse: {with: junit, files: "${out}/junit.xml"}
  backend:
    path: services/backend
    tasks:
      test:
        run: pytest --junitxml=${out}/junit.xml
        ok_exit_codes: [0, 1]
        parse: {with: junit, files: "${out}/junit.xml"}
  app:
    path: android/app
    tasks:
      test:
        run: ./gradlew test
        ok_exit_codes: any
        parse: {with: junit, files: "build/test-results/test/TEST-*.xml"}
```

## `parse:` options

| Option | Default | Description |
|---|---|---|
| `with` | | `junit` |
| `files` | `**/*junit*.xml`, `**/TEST-*.xml` | A glob or a list of globs, relative to the `cwd` of the task. The parser reads all the files that match. |
| `required` | `true` | If this is `false`, it is not an error when no file matches. |

The parser has no other options.

## Data

The parser makes a record `{suite, test, classname, status, time, message, details}` for each
`<testcase>`. The `status` is `failed` (`<failure>`), `error` (`<error>`), `skipped` (`<skipped>`),
or `passed`.

The summary of the `unit_test` event (`data`) contains:

- `tests`: total, passed, failed, skipped, and error
- `duration_sec`
- `suites[]`, with their test cases.

In an SQL store, the test cases also go into the table `report_test_cases`. For the format of the
event, refer to [docs/EVENTS.md](../../docs/EVENTS.md).

The counts agree with the XML of the test tool. For example, CTest writes one test case for each
test program. It does not write one for each Catch2 or GoogleTest case in the program.

## Troubleshooting

* **"no file matches"**: Compare `files` with the `cwd` of the task. To see the values, use the
  command `qualix show comp:test`. This error also occurs if the test tool stopped before it wrote
  the report.
* **The task is `failed`, but the report is correct**: The exit code of the test tool was not zero.
  Set `ok_exit_codes`.
* **Qualix counts old results again**: Write the report in `${out}`, which is different for each
  task. As an alternative, delete the report before the command runs. Then Qualix cannot read an old
  file.
* **"Failed to parse JUnit XML"**: The file is not complete, or it is not XML. For example, the
  output of Cargo also contains build messages. Redirect only stdout.
