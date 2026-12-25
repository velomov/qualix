# qualix-confluence

The sink `confluence` publishes a dashboard for tests and coverage to Confluence. It writes one
summary page below a parent page that you select. It also writes a history page for each component
that has reports or that is in your configuration.

The plugin reads the history from the `store` sink of the run. It does not change this history. It
does not add HTML or scripts from other sources to the pages.

The plugin is [installed](../../README.md#install) with Qualix from the repository. This also
installs matplotlib for the charts. Qualix finds the plugin through its entry point.

## Configuration

```yaml
project: acme
sinks:
  history:
    use: store
    target: ${env:QUALIX_REPORT_DB:-.qualix/history.json}
  dashboard:
    use: confluence
    when: manual                  # only with 'qualix publish'; omit to publish after every run
    server_url: https://example.atlassian.net/wiki
    space_key: QA
    parent_page_id: "123456"
    page_title: Acme - Test dashboard
    components: [controller, link]
```

The same configuration in TOML:

```toml
[sinks.dashboard]
use = "confluence"
when = "manual"
server_url = "https://example.atlassian.net/wiki"
space_key = "QA"
parent_page_id = "123456"
```

| Option | Default | Description |
|---|---|---|
| `server_url` | required | The HTTPS address of Confluence, with `/wiki`. Do not include credentials, a query, or a fragment. |
| `space_key` | required | The space of the pages. |
| `parent_page_id` | required | The number of the parent page. |
| `page_title` | `Qualix test dashboard` | The title of the summary page. The titles of the component pages start with it. |
| `project` | the `project` of the configuration | The project whose events the plugin publishes. |
| `report_store_url` / `report_file` | the `store` sinks of the run | The source of the history. The default is the first SQL store (a URL with `://`). If there is no SQL store, it is the first JSON store. To read a different history, set one of these options. |
| `raw_reports_directory` | `archive_dir` | The base directory of the copies of the reports. |
| `components` | `[]` | The components that the dashboard always shows. Without reports, their status is NOT RUN. |
| `user_env` / `token_env` | `CONFLUENCE_USER` / `CONFLUENCE_API_TOKEN` | The environment variables that contain the credentials. |
| `ca_bundle` | | The CA bundle of your company. |
| `timeout` | `60` | The time limit for each HTTP request, in seconds. |
| `preview` | `false` | If this is `true`, the plugin only makes local files. It does not use the network or credentials. |
| `full_width` | `true` | The pages use the full width (published view and draft view). |
| `upload_raw_reports` | `true` | The plugin attaches the copies of the reports in a collapsed section. |
| `output_directory` | `confluence-report` | The directory for the local pages and `publication.json`, relative to the configuration file. |
| `when` | `run` | With `run`, the plugin publishes at the end of each run that made events. With `manual`, it publishes only with `qualix publish`. |
| `enabled` | `true` | If this is `false`, Qualix does not use the sink. |

### Credentials

Set `CONFLUENCE_USER` and `CONFLUENCE_API_TOKEN` in the environment. As an alternative, write them
in the `.env` file in the directory of the configuration (`env_file`). Qualix does not replace
variables that have a value.

**CAUTION: Do not write credentials in the configuration file, and do not commit the `.env` file. If
you do, other persons can use your Confluence account.**

The plugin uses HTTPS Basic authentication, in the same way as Sphinx Confluence Builder. Use a
Cloud API token without scopes. The plugin does not support tokens with scopes, because they must
use the API gateway of Atlassian.

The plugin always verifies TLS. If the API sends a redirect, the plugin stops with an error and does
not send the credentials. A download of an attachment can follow an HTTPS redirect to a signed media
URL. The plugin removes the credentials before it follows this redirect.

Qualix opens the sinks before it starts the tasks. Thus, you see an incorrect option immediately,
and not after a long build. If credentials are missing, you see the error when the plugin starts to
publish.

## How to publish

```sh
qualix run                       # publishes at the end (when: run) if the run produced events
qualix publish dashboard         # publishes from the stored history, without running tasks
qualix publish                   # every sink with a publisher, including 'when: manual' ones
qualix run --no-sinks            # local experiments, nothing published
```

The plugin shows its progress. First, it shows the number of component pages. Then it shows
`dashboard page published` and `page i/n published: <component>`.

To examine the pages before you publish them, set `preview: true`, for example in a profile. The
plugin writes the Storage Format XML and the charts to `output_directory`. It does not connect to
Confluence, and credentials are not necessary. The command `qualix run --dry-run` shows only the
plan. It does not make a preview.

After a successful publication, the plugin also writes `publication.json`. This file contains the
verified URLs of the pages, their versions, and the attachments.

## Report attachments

Qualix keeps a copy of each parsed report in `<archive_dir>/raw-reports/`. The name of a copy comes
from its contents. Thus, equal reports use the same copy. The events contain `raw_reports` entries
with `path` (relative to `archive_dir`), the initial `name`, and `sha256`.

If you move or archive the history, also move this directory. A subsequent build can replace the
initial reports, but it does not change the copies.

By default, the history page of a component has a collapsed section with the name **Raw reports**.
The downloads are in groups for each module, report type, and time (UTC). The summary page does not
change. The plugin does not write the full XML or JSON in the page.

The plugin does these steps:

1. It validates all the copies before it connects to Confluence.
2. It uploads the attachments to the page of the component. The file names contain the time, the
   module, and a hash of the contents.
3. If an attachment is already there, it uses this attachment and does not make a duplicate version.
4. It downloads each attachment and verifies its SHA-256.

If an upload, a permission, a file, or a checksum is incorrect, the plugin stops with an error. The
Confluence account must have permission to edit pages, and to add and download attachments. The
uploads are not one transaction. If there is an error, correct it and publish again.

Events without data about copies are correct, but they have no links. Qualix cannot make a copy of
an old report that a build replaced. The plugin keeps all the runs that are in the archive.

**CAUTION: Reports can contain the output of programs, file paths, and other data. Examine them
before you publish them, and set the correct permissions for the pages. If you do not, other persons
can see this data.**

To disable the uploads and the collapsed section, set `upload_raw_reports: false`. In preview mode,
the plugin validates the copies and makes the same links, but it does not upload files.

## Rules for the status and the history

### Status

| Status | Condition |
|---|---|
| PASSED | There are tests, and all the tests passed. |
| FAILED | There is a test failure or an error. |
| PARTIAL | Some tests passed and some were skipped. There are no failures or errors. |
| NOT RUN | There are no test reports, there are zero tests, or all the tests were skipped. |

The coverage does not change the test status, and it has no threshold.

A `blocked` event shows that a task in `needs` was not successful. The dashboard shows it for the
report type that is missing.

### Colors

- The number of tests is green only if all the tests passed. If not, it is red. If there is no test
  data or the total is zero, it is gray.
- The coverage colors use the default scale of gcovr. Below 75%, the color is red. From 75% to below
  90%, it is yellow. At 90% and above, it is green. If there is no coverage, it is gray.
- The scale is the same for line, branch, and function coverage, in the summary and in the history.
- The colors do not change the status or the trend arrows.

### Counts and dates

- The counts agree with the report of the test tool. For example, the XML of CTest counts test
  programs. It does not count the Catch2 scenarios in each program.
- The columns of the history are UTC dates. For each module and metric, the plugin uses the last
  event of the day.
- The plugin adds the counts of the modules. It calculates the coverage from the covered and total
  lines, branches, or functions. It does not calculate the average of the percentages.
- The history does not use a metric from an earlier day when a metric is missing. If the total for
  the coverage is zero, the page shows "No data", not 0%. The history shows all the dates.

### Summary page

- **Test Results** contains Passed / Total, Failures + Errors, and Skipped. **Coverage Results**
  contains the Line, Branch, and Function percentages.
- Each metric uses its last available UTC date. A metric does not include modules from an earlier
  date.
- The column **Report execution date (UTC)** shows the date of the last test or coverage run as
  `YYYY-MM-DD`, or "No data".

### Arrows

The arrows compare the percentages, or the status, of two adjacent dates:

| Arrow | Description |
|---|---|
| ↑ | The value is better. |
| ↓ | The value is worse. |
| → | The value is the same, with two decimals. |

The first date and missing data have no arrow. The plugin does not count NOT RUN as a successful
run.

### Incorrect data

The plugin stops before it publishes if it finds one of these problems:

- a time without a time zone
- an incorrect count
- a different project
- a report type that it does not support
- two different events with the same ID.

If two events with the same ID are equal, the plugin uses one of them.

## Pages

The pages use the tables, status labels, and links of Confluence. Each title must be different from
all other titles in the space.

Before the plugin updates a page, it examines the parent of the page and the visible Qualix mark. If
the page is not a Qualix page, the plugin does not change it.

An update adds 1 to the version of the page. If the contents are the same, the plugin does not
update the page. This comparison ignores the macro IDs from Confluence, the version attributes of
links, and the sequence of macro parameters. After each update, the plugin reads the page again and
verifies its contents and its width.

If you change the title or the parent, the plugin makes new pages. It does not move or delete the
old pages.

If a different program changes the page at the same time, the plugin stops with an error. The
publication of many pages is not one transaction. Thus, some pages can have new contents after an
error. Correct the error, and publish again.

## Troubleshooting

* **"Set CONFLUENCE_USER and CONFLUENCE_API_TOKEN before publishing"**: Export the variables, or add
  them to `.env`. To use different variables, set `user_env` and `token_env`.
* **"configure report_file/report_store_url or a 'store' sink"**: Add a `store` sink, or set
  `report_store_url` or `report_file`.
* **`qualix run` does not publish**: The sink has `when: manual`, or no task made events. Use the
  command `qualix publish`.
* **The plugin does not accept a page**: A page with that title exists, but it is not a Qualix page,
  or it has a different parent. Change `page_title`, or move or remove the page.
* **A copy of a report is missing**: `raw_reports_directory` is not the `archive_dir` of the
  history. Set the correct directory, or set `upload_raw_reports: false`.
