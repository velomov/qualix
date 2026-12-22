# qualix-confluence

Sink `confluence`: publishes a test and coverage dashboard to Confluence. It writes one managed
summary page under a configured parent, with a child history page for every reported or
explicitly configured component. It reads the history that the run's `store` sink writes; it
never modifies that history, and it does not inject arbitrary HTML or scripts.

Installed with Qualix (`pip install "qualix[confluence]"`, which also installs matplotlib for the
charts) or on its own (`pip install qualix-confluence`). The plugin is found through
its entry point.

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

The same in TOML:

```toml
[sinks.dashboard]
use = "confluence"
when = "manual"
server_url = "https://example.atlassian.net/wiki"
space_key = "QA"
parent_page_id = "123456"
```

| Option | Default | Meaning |
|---|---|---|
| `server_url` | required | HTTPS Confluence base URL, including `/wiki`, without credentials, query or fragment. |
| `space_key` | required | Space of the pages. |
| `parent_page_id` | required | Numeric id of the parent page. |
| `page_title` | `Qualix test dashboard` | Title of the summary page (component pages derive from it). |
| `project` | the config's `project` | Project whose events are published. |
| `report_store_url` / `report_file` | the run's `store` sinks | Where the history is read: the first SQL store (URL with `://`), else the first JSON store. Set one of them to read another history. |
| `raw_reports_directory` | `archive_dir` | Base directory of the raw report snapshots. |
| `components` | `[]` | Components shown even with no reports (as NOT RUN). |
| `user_env` / `token_env` | `CONFLUENCE_USER` / `CONFLUENCE_API_TOKEN` | Environment variables holding the credentials. |
| `ca_bundle` | | Trusted corporate CA bundle. |
| `timeout` | `60` | Seconds per HTTP request. |
| `retries` | `3` | Retries of a request after a transient failure, with exponential backoff (1 s, 2 s, 4 s…) or the server's `Retry-After`. Any request is retried on HTTP 429/503 or when it could not be sent; only reads are retried on timeouts, dropped connections and HTTP 502/504, since a write may already have been applied. |
| `preview` | `false` | Render locally, no network access and no credentials. |
| `full_width` | `true` | Full-width pages (published and draft views). |
| `upload_raw_reports` | `true` | Attach the archived raw reports in a collapsed section. |
| `output_directory` | `confluence-report` | Rendered pages and `publication.json`, relative to the config file. |
| `when` | `run` | `run`: publish at the end of every run that produced events. `manual`: only with `qualix publish`. |
| `enabled` | `true` | |

### Credentials

Set `CONFLUENCE_USER` and `CONFLUENCE_API_TOKEN` in the environment, or put them in the `.env`
file next to the configuration (`env_file`, loaded without overriding variables that are already
set; never commit it). Never put credentials in the configuration file.

Publishing uses HTTPS Basic authentication, like Sphinx Confluence Builder with an unscoped Cloud
API token. Scoped tokens requiring Atlassian's API gateway are not supported. TLS verification is
always enabled. API redirects fail explicitly rather than forwarding credentials. Attachment
downloads may follow HTTPS redirects to signed media URLs; credentials are removed before
following any download redirect.

Sinks are opened before any task starts, so invalid options fail immediately rather than after a
long build. Missing credentials are reported when publishing starts.

## Publishing

```sh
qualix run                       # publishes at the end (when: run) if the run produced events
qualix publish dashboard         # publishes from the stored history, without running tasks
qualix publish                   # every sink with a publisher, including 'when: manual' ones
qualix run --no-sinks            # local experiments, nothing published
```

Progress is printed while publishing: the number of component pages rendered, then
`dashboard page published` and `page i/n published: <component>`.

Set `preview: true` (for example in a profile) to write the Storage Format XML and charts to
`output_directory` without contacting Confluence or requiring credentials. `qualix run --dry-run`
only shows the plan; it does not render a preview. A successful publication also writes
`publication.json` with verified page URLs, versions and attachments.

## Raw report attachments

Qualix archives the bytes of every parsed report in `<archive_dir>/raw-reports/`
(content-addressed; identical content shares one snapshot). Events carry `raw_reports` entries
with `path` (relative to `archive_dir`), the original `name` and `sha256`. Keep this directory
with the history when moving or archiving it; later builds may overwrite the original reports
without affecting the snapshots.

By default, component history pages include a collapsed **Raw reports** section with downloads
grouped by module, report type and execution timestamp (UTC). The summary dashboard is
unchanged; full XML/JSON contents are never embedded in the page.

The publisher validates every referenced snapshot before contacting Confluence. It uploads
attachments to the corresponding component page using timestamped, module-specific,
content-hashed filenames. Existing attachments are reused instead of creating duplicate versions;
each attachment is downloaded and SHA-256 verified before publication succeeds. Upload,
permission, missing-file and checksum errors fail explicitly. The Confluence account needs
attachment creation and download permission as well as page editing permission. Like page
updates, uploads are not transactional; retry after resolving errors.

Events without snapshot metadata remain valid and do not gain invented links. Old overwritten
reports cannot be reconstructed. All archived executions are retained.

Set `upload_raw_reports: false` to disable uploads and the collapsed section. Raw reports can
include captured stdout, file paths and other diagnostic information: review them before
publishing and apply appropriate page permissions. Preview mode validates snapshots and renders
the same links locally, but uploads nothing.

## Status and history rules

- PASSED: nonzero test count and all tests passed.
- FAILED: any test failure or error.
- PARTIAL: some passed, some skipped, no failures or errors.
- NOT RUN: no test reports, zero tests, or all tests skipped.
- Coverage is independent of test status; no threshold is imposed.
- Numeric test values are green only when every test passed, otherwise red. Missing/zero-total
  test data is grey. Coverage values use gcovr's default scale: red below 75%, yellow from 75% to
  below 90%, green at 90% and above; missing coverage is grey. The same scale applies to line,
  branch and function coverage in both summary and history tables. These colors do not change
  overall status or trend arrows.
- Counts reflect the producer's granularity: CTest XML counts executables, not the individual
  Catch2 scenarios inside each executable.
- History columns are UTC dates. For each module and metric, the latest event that day wins;
  module counts are summed and coverage is weighted by covered / total lines, branches or
  functions, never an average of percentages.
- The summary groups Passed / Total, Failures + Errors and Skipped inside **Test Results**, and
  Line, Branch and Function percentages inside **Coverage Results**.
- Summary metrics independently use their latest available UTC date. Modules from older dates
  are not mixed into a newer day's metric. A single **Report execution date (UTC)** column shows
  the latest test or coverage execution as `YYYY-MM-DD`, or "No data".
- History does not carry missing metrics forward. A zero coverage denominator means "No data",
  not 0%. All dates are retained.
- Arrows compare adjacent dates' percentages (or overall status rank): ↑ improving, ↓ degrading,
  → unchanged at two-decimal display precision. A baseline or missing data has no arrow; NOT RUN
  does not rank as a passing run.
- `blocked` events (a task whose `needs` did not succeed) are shown for the report type that
  could not be produced.
- Report timestamps must be timezone-aware. Malformed counts, mismatched projects, unsupported
  report types, and conflicting duplicate IDs fail before publication. Identical duplicate IDs
  are deduplicated.

## Pages

Pages use native tables, status badges and links. Titles must be unique within the space. The
publisher checks its visible ownership marker and immediate parent before updating an existing
page, refusing to overwrite unmanaged pages. Updates increment the page version; an identical
body is not updated (ignoring Confluence-generated macro IDs, link version attributes and
macro-parameter order). Each page is read back after writing and its normalized content and
width settings are verified. Changing titles or parents creates new pages rather than moving or
deleting existing ones. Concurrent version conflicts fail explicitly. A multi-page publish is not
transactional: on failure, earlier pages may already be updated; fix the error and rerun.

## Troubleshooting

* **"Set CONFLUENCE_USER and CONFLUENCE_API_TOKEN before publishing"**: export them or add them
  to `.env` (or point `user_env`/`token_env` at other variables).
* **"configure report_file/report_store_url or a 'store' sink"**: add a `store` sink, or set
  `report_store_url`/`report_file` explicitly.
* **Nothing published after `qualix run`**: the sink has `when: manual`, or no task produced
  events; use `qualix publish`.
* **A page is refused**: a page with that title exists but is not managed by Qualix or has another
  parent. Change `page_title` or move/remove the page.
* **Missing raw report snapshot**: `raw_reports_directory` does not point at the `archive_dir`
  that wrote the history; set it, or `upload_raw_reports: false`.
