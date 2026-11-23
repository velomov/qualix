# Qualix Confluence extension

Bundled with Qualix; it can also be installed separately with
`pip install ./extensions/qualix_confluence`.

The `confluence:publish` action reads schema-version `2.0` aggregate JSON reports.
It publishes one managed summary page under a configured parent, with a child
history page for every reported or explicitly configured component. It does not
modify the input reports or database, and does not inject arbitrary HTML or scripts.

## Configuration

Add `"qualix_confluence"` to `extensions`, and create a reporting subproject
with a `confluence:publish` action:

```json
{
  "name": "publish-confluence",
  "extension": "confluence:publish",
  "tags": ["publish"],
  "config": {
    "report_file": "/absolute/path/to/aggregated_reports.json",
    "project": "my-project",
    "server_url": "https://example.atlassian.net/wiki",
    "space_key": "QA",
    "parent_page_id": "123456",
    "page_title": "My project - Test dashboard",
    "components": ["controller", "link"],
    "output_directory": "confluence-report"
  }
}
```

Set `CONFLUENCE_USER` and `CONFLUENCE_API_TOKEN` in the process environment.
Alternatively, explicitly select a shared `qualix_conf.py` through the JSON
`extension_config_file` property and load a local `.env` there with
`load_dotenv(Path(__file__).resolve().parent / ".env", override=False)`.
See the [shared configuration guide](../../README.md#shared-python-extension-configuration).
The test project's `.env.example` is a template; copy it to `.env` and supply
your own credentials. Use plain Sphinx-style variables:

```python
import os

confluence_server_url = "https://example.atlassian.net/wiki"
confluence_space_key = "QA"
confluence_parent_page_id = "123456"
confluence_page_title = "My project - Test dashboard"
confluence_server_user = os.getenv("CONFLUENCE_USER")
confluence_api_token = os.getenv("CONFLUENCE_API_TOKEN")
```

Each extension receives the full public namespace in `self.extension_settings`
and selects its own variables. This extension recognizes `confluence_<option>`
for every configuration option, ignoring unrelated settings. Action JSON overrides
those defaults. Secrets remain private to runtime and are excluded from model
serialization; they are not copied into action configuration or reports.
`user_env` and `token_env` can select other environment variable names.
Never put credentials in the JSON file. Publishing uses HTTPS Basic authentication,
like Sphinx Confluence Builder with an unscoped Cloud API token. Scoped tokens
requiring Atlassian's API gateway are not supported by this configuration.
TLS verification is always enabled; `ca_bundle` can select a trusted corporate
CA bundle. API redirects fail explicitly rather than forwarding credentials.
Attachment downloads may follow HTTPS redirects to signed media URLs; credentials
are removed before following any download redirect.

```sh
qualix run --config qualix.json --tag publish
```

This publishes existing report history, without rerunning tests. Regular unfiltered
runs also execute the reporting action at its position in the action list. Place it
after test and coverage actions. The current subproject runner does not enforce
`depends`, so the publisher intentionally has no implicit execution dependencies.

Set `"preview": true` to write local Storage Format XML without contacting
Confluence or requiring credentials. CLI `--dry-run` only displays the execution
plan; it does not render a preview. Successful publication also writes
`publication.json` containing verified page URLs and versions.

## Raw report attachments

By default, component history pages include a collapsed **Raw reports** Expand
section with downloads grouped by module, report type and execution timestamp
(UTC). The summary dashboard remains unchanged; full XML/JSON contents are never
embedded in the page.

When JUnit or gcov actions append aggregate reports, Qualix now archives the
original XML/JSON bytes in `raw-reports/` beside the aggregate JSON. Events carry
`raw_reports` entries with `path` (relative to the aggregate file), original `name`
and `sha256`. Identical content shares a local snapshot. Keep this directory with
the aggregate file when moving or archiving a run; later builds may overwrite the
original reports without affecting these snapshots.

The publisher validates every referenced snapshot before contacting Confluence.
It uploads attachments to the corresponding managed component page using
timestamped, module-specific, content-hashed filenames. Existing attachments are
reused instead of creating duplicate versions; each attachment is downloaded and
SHA-256 verified before publication succeeds. Upload, permission, missing-file and
checksum errors fail the action explicitly. The Confluence account must have
attachment creation and download permission as well as page editing permission.
`publication.json` includes attachment IDs, filenames, hashes and operations.
Like page updates, uploads are not transactional; retry after resolving errors.

Existing aggregate events without snapshot metadata remain valid and do not gain
invented links. Rerun test/coverage actions (or parse their current reports) to
capture raw files; old overwritten reports cannot be reconstructed. All archived
executions are retained, including multiple executions on the same day.

Set `"upload_raw_reports": false` on the publishing action (or
`confluence_upload_raw_reports = False` in shared settings) to disable uploads
and the collapsed section. Preview mode validates snapshots and renders the same
links locally, but does not upload anything. Raw reports can include captured
stdout, file paths and other diagnostic information: review them before publishing
and apply appropriate Confluence page permissions. No live uploads happen in preview.

## Status and history rules

Dashboard and component pages use **full width by default**, for both published
and draft views. Existing managed pages are updated on the next publish even if
their report content is unchanged. The publisher verifies the saved width settings.
Set `"full_width": false` (or `confluence_full_width = False` in shared settings)
to select fixed width instead. Confluence navigation and outer margins still apply.

- PASSED: nonzero test count and all tests passed.
- FAILED: any test failure or error.
- PARTIAL: some passed, some skipped, no failures or errors.
- NOT RUN: no test reports, zero tests, or all tests skipped.
- Coverage is independent of test status; no threshold is imposed.
- Numeric test values are green only when every test passed, otherwise red.
  Missing/zero-total test data is grey. Coverage values use gcovr's default
  scale: red below 75%, yellow from 75% to below 90%, green at 90% and above;
  missing coverage is grey. The same scale applies to line, branch and function
  coverage in both summary and history tables. These colors do not change
  overall status or trend arrows.
- Counts reflect the producer's granularity: CTest XML counts executables, not
  the individual Catch2 scenarios inside each executable.
- History columns are UTC dates. For each module and metric, the latest event
  that day wins; module counts are summed and coverage is weighted by covered /
  total lines, branches or functions, never an average of percentages.
- The summary groups Passed / Total, Failures + Errors and Skipped on separate
  lines inside **Test Results**, and Line, Branch and Function percentages inside
  **Coverage Results**, preserving the same badges and colors.
- Summary metrics independently use their latest available UTC date.
  Modules from older dates are not mixed into a newer day's metric.
  A single **Report execution date (UTC)** column shows the latest test or coverage
  execution as `YYYY-MM-DD` without the time, or "No data" if neither exists.
  Tests and coverage are expected to run together; for older unmatched executions
  the displayed date is the newer one. Component daily-history tables are unchanged.
- History does not carry missing metrics forward. A zero coverage denominator
  means "No data", not 0%. All dates are retained.
- Arrows compare adjacent dates' percentages (or overall status rank):
  ↑ improving, ↓ degrading, → unchanged at two-decimal display precision.
  A baseline or missing data has no arrow; NOT RUN does not rank as a passing run.
- Report timestamps must be timezone-aware. Malformed counts, mismatched projects,
  unsupported report types, and conflicting duplicate IDs fail before publication.
  Identical duplicate IDs are deduplicated.

Pages use native tables, status badges and links. Titles must be unique within the
space. The publisher checks its visible ownership marker and immediate parent
before updating an existing page, refusing to overwrite unmanaged pages. Updates
increment the existing page version; an identical body is not updated, ignoring
Confluence-generated macro IDs, link version attributes and macro-parameter order.
The read-back check compares the actual normalized content, not just an input hash.
Changing
titles or parents creates new pages rather than moving/deleting existing pages.
Concurrent version conflicts fail explicitly; rerun after resolving the conflict.
Each page is read back after writing. A multi-page publish is not transactional:
on failure, earlier pages may already be updated; fix the error and rerun.

The aggregate format does not record build failures, execution IDs or aborted-run
coverage completeness. This dashboard cannot infer those facts; coverage from an
aborted executable may be incomplete. No synthetic history is added.
