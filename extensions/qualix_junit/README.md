# qualix-junit

Parser `junit`: reads JUnit/xUnit XML test results, whatever test runner wrote them, and
produces `unit_test` events. Qualix does not run the tests: the task's `run` command does, and
the parser reads the report afterwards.

Installed with Qualix (`pip install -e ".[extensions]"`) or on its own
(`pip install ./extensions/qualix_junit`). The plugin is found through its `qualix.plugins` entry
point, so no `plugins:` entry is needed unless you set `autoload_plugins: false`.

## Producing the report

| Runner | Command |
|---|---|
| CTest | `ctest --test-dir build --output-junit ${out}/junit.xml` |
| pytest | `pytest --junitxml=${out}/junit.xml` |
| Cargo (nightly format) | `cargo test -- -Z unstable-options --format junit > ${out}/junit.xml` (with `RUSTC_BOOTSTRAP=1`) |
| Gradle | `gradle test` (reports in `build/test-results/test/TEST-*.xml`) |
| Maven | `mvn test` (reports in `target/surefire-reports/TEST-*.xml`) |

Test runners exit non-zero when a test fails. Set `ok_exit_codes: any` (or the codes the runner
uses) so the task is judged by the report, not by the exit code.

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

| Option | Default | Meaning |
|---|---|---|
| `with` | | `junit` |
| `files` | `**/*junit*.xml`, `**/TEST-*.xml` | Glob or list of globs, relative to the task's `cwd`. Every matching file is read. |
| `required` | `true` | When `false`, no matching file is not an error. |

The parser has no other options.

## Data

Each `<testcase>` becomes a record `{suite, test, classname, status, time, message, details}`.
`status` is `failed` (`<failure>`), `error` (`<error>`), `skipped` (`<skipped>`) or `passed`.
The `unit_test` event summary (`data`) holds `tests` (total, passed, failed, skipped, error),
`duration_sec` and `suites[]` with their test cases.
In a SQL store, the test cases are also written to `report_test_cases`. See
[docs/EVENTS.md](../../docs/EVENTS.md) for the event format.

Counts follow the producer's granularity: CTest's XML has one test case per test executable,
not one per Catch2/GoogleTest case inside it.

## Troubleshooting

* **"no file matches"**: check `files` against the task's `cwd` (`qualix show comp:test`
  prints the resolved values). A runner that crashed before writing the report also gives this.
* **Task `failed` although the report is fine**: the runner exited non-zero; set `ok_exit_codes`.
* **Old results counted again**: write the report under `${out}` (one directory per task) or
  delete it before running, so a crashed run never re-reads a stale file.
* **"Failed to parse JUnit XML"**: the file is truncated or not XML (e.g. Cargo output mixed
  with build messages; redirect only stdout).
