# qualix-web HTTP API (v1)

Base path `/api/v1`. JSON everywhere (UTF-8). Timestamps: UTC ISO 8601 (`...Z`).
Interactive documentation: `/api/docs` (OpenAPI 3, generated; `/api/openapi.json`).

Most read endpoints return the **documents of the qualix CLI** (`--format json`, protocol v1,
see `qualix-core/src/qualix/engine/protocol.py`) unchanged, so the frontend and the CLI share one
vocabulary.

## Authentication and roles

| Role | Can |
|---|---|
| `viewer` | read everything (graph, runs, logs, config, plugins) |
| `operator` | + start, cancel, retry runs |
| `admin` | + validate and change the configuration |

Auth modes (server setting): `none` (local use; everyone is `admin`), `local` (users file,
session cookie), `proxy` (an authenticating reverse proxy such as oauth2-proxy sets user and
groups headers).

- `GET /api/v1/me` → `{"user": "ana", "role": "operator", "auth": "local", "can": {"run": true, "edit": false}}`
  - 401 `{"detail": "..."}` when not logged in (local mode). The frontend then shows the login page.
- `POST /api/v1/auth/login` `{"username", "password"}` → 200 `me` document, sets the session cookie; 401 on bad credentials.
- `POST /api/v1/auth/logout` → 204.

**Every non-GET request must send the header `X-Requested-With: qualix`** (CSRF protection);
otherwise 403. Cookies are `HttpOnly`, `SameSite=Strict`.

Errors: `{"detail": "message"}` with 400/401/403/404/409/422; 422 for config validation errors
carries `{"detail": "...", "check": <check document>}`.

## Project

`GET /api/v1/project` →
```json
{"project": "acme", "config": "/work/qualix.yaml", "config_files": ["/work/qualix.yaml"],
 "archive_dir": "/work/.qualix", "profiles": ["ci"], "jobs": 4,
 "versions": {"qualix": "0.2.0", "qualix_web": "0.1.0", "protocol": 1},
 "limits": {"max_concurrent_runs": 2}}
```

`GET /api/v1/graph?profile=ci` (profile repeatable) → the CLI graph document:
```json
{"protocol_version": 1, "kind": "graph", "project": "acme", "config": "...",
 "config_files": [...], "archive_dir": "...", "jobs": 4, "profiles": [],
 "components": [{"name": "net", "description": null, "path": "libs/net", "tags": [],
                 "enabled": true, "use": ["cmake-lib"]}],
 "sinks": [{"name": "history", "use": "store", "when": "run"}],
 "tasks": [<task document>],
 "edges": [{"from": "net:build", "to": "net:test", "kind": "needs"},
           {"from": "net:test", "to": "net:lint", "kind": "after"}]}
```
Task document (secret values in `commands`, `spec` and `metadata` are masked unless the user is
`admin`):
```json
{"id": "net:test", "name": "test", "component": "net", "description": null,
 "enabled": true, "tags": ["test"], "commands": ["ctest --test-dir build ..."],
 "has_command": true, "cwd": "/work/libs/net", "out": "/work/.qualix/out/net/test",
 "timeout_sec": 600.0, "needs": ["net:build"], "after": [],
 "parse": [{"with": "junit", "files": ["/work/.qualix/out/net/test/junit.xml"]}],
 "allow_failure": false, "cache": false, "sinks": null, "metadata": {},
 "sources": {"run": "template:cmake-lib", "timeout": "defaults"},
 "spec": { ...resolved task fields as in the configuration... }}
```
`edges[].from` must finish before `edges[].to`. `needs`: must succeed (failure blocks `to`).
`after`: ordering only.

`GET /api/v1/tasks/{task_id}` (task id URL-encoded, it contains `:`) →
`{"task": <task document>, "history": [<task state>, ...]}` (newest first, up to 50).

`GET /api/v1/check` → CLI check document:
```json
{"protocol_version": 1, "kind": "check", "valid": false,
 "errors": [{"location": "net:test", "field": "wrod", "message": "parse 'junit': wrod: unknown key (typo?)"}],
 "warnings": [{"location": null, "message": "..."}],
 "summary": {"components": 3, "tasks": 9, "sinks": 1}, "config_files": [...]}
```
(`kind` is `"error"` when the configuration cannot even be loaded; `location` is then a dotted
configuration path or null.)

`GET /api/v1/plugins` → CLI plugins document:
```json
{"plugins": [{"name": "junit", "version": "0.4.0", "api_version": 1}],
 "parsers": [{"name": "junit", "kind": "parser", "title": "JUnit / xUnit tests",
              "description": "...", "category": "test", "icon": "test-pipe", "docs_url": "",
              "examples": [{"with": "junit", "files": "${out}/junit.xml"}],
              "options_schema": {<JSON Schema>}, "report_type": "unit_test",
              "default_files": ["**/*junit*.xml"], "files_required": true}],
 "sinks": [{"name": "store", "kind": "sink", ..., "options_schema": {...}}],
 "report_types": [{"name": "unit_test", "description": "..."}],
 "templates": {}, "load_errors": []}
```
Option schemas are JSON Schema 2020-12 with UI hints: `x-ui-group`, `x-ui-order`,
`x-ui-advanced` (bool), `x-ui-widget` (`textarea`, `code`, `keyvalue`, `tags`),
`x-ui-options-from` (`tasks`, `components`, `sinks`, `parsers`, `workspace-files`),
`x-ui-placeholder`; `format` (`path`, `glob`, `duration`, `uri`, `regex`, `password`);
`writeOnly: true` for secrets (never display a value; suggest `${env:NAME}`).

`GET /api/v1/schema` → JSON Schema of the whole configuration file (for the YAML editor).

## Session and runs

Task state (used by `session` and run details):
```json
{"task": "net:test", "status": "success", "ok": true, "run_id": "20261123-101500-ab12cd",
 "started": "...", "finished": "...", "duration_sec": 3.2, "exit_code": 0,
 "message": "", "records": 12, "events": 1, "gate_failures": [], "cached": false,
 "reused_from": null, "log": "/work/.qualix/logs/<run>/net__test.log"}
```
`status`: `queued` | `running` | `success` | `failed` | `error` | `blocked` | `skipped` |
`cancelled`. A task is **green** when `status == "success"` and `ok`; **red** when `failed`,
`error` or (`success` and not `ok`, i.e. gate failure); **orange** when `blocked`; **yellow**
when `running`; **grey** when `queued`, `skipped`, `cancelled` or never run. Show
`reused_from`/`cached` with a distinct marker (↺).

`GET /api/v1/session` → latest state of every task across all runs (web and CLI):
`{"tasks": {"net:test": <task state>, ...}, "active_runs": ["<run_id>", ...]}`

`GET /api/v1/runs?limit=50` → newest first:
```json
[{"run_id": "20261123-101500-ab12cd", "status": "running", "source": "web",
  "user": "ana", "created": "...", "started": "...", "finished": null,
  "request": <run request>, "selection": ["net:build", "net:test"],
  "counts": {"success": 1}, "exit_code": null}]
```
`status`: `queued` | `running` | `success` | `failed` | `error` | `cancelled`.
Run ids are `YYYYMMDD-HHMMSS-xxxxxx` in UTC (CLI and server alike), so they sort by start time.
`source`: `web` (started here) or `cli` (found in the run manifests, e.g. a terminal run).

`POST /api/v1/runs` (operator) — run request:
```json
{"selectors": ["net:test"], "mode": "deps", "reuse": true, "parse_only": false,
 "tags": [], "profiles": [], "jobs": null, "fail_fast": false, "no_sinks": false,
 "sinks": null}
```
- `mode`: `deps` (selected tasks and their needs), `only` (selected tasks only), `downstream`
  (selected tasks, everything depending on them, and their needs).
- `reuse`: `true` (skip dependencies unchanged since an earlier success), `false`, or a run id.
- `parse_only`: re-read reports without running commands.
- Empty `selectors` = everything.
→ 202 `<run summary>` (status `queued`); 429 when the queue is full.

`POST /api/v1/runs/plan` (viewer) — same body → `{"kind": "plan", "tasks": [{"id", "component",
"name", "needs", "after", "explicit", "reuse"}]}` (what would run, in order; `reuse: true` = may
be skipped as reused).

`GET /api/v1/runs/{run_id}` →
```json
{"run": <run summary>, "tasks": {"net:test": <task state>},
 "plan": [<planned task>], "sinks": {"history": {"status": "success", "duration_sec": 0.1,
          "error": null, "messages": ["..."]}},
 "messages": [{"time": "...", "level": "warning", "text": "...", "task": null}]}
```

`POST /api/v1/runs/{run_id}/cancel` (operator) → 202. Queued runs are removed; running ones get
SIGTERM (their commands are killed; status becomes `cancelled`).

`POST /api/v1/runs/{run_id}/retry` (operator) → 202 new run summary: the failed, errored and
blocked tasks of that run, `mode: deps`, `reuse: <that run id>`.

### Live updates (Server-Sent Events)

`GET /api/v1/runs/{run_id}/events` → `text/event-stream`. Each SSE event: `id` = sequence
number, `event` = protocol message `type`, `data` = the protocol message JSON (exactly the lines
of `qualix run --format jsonl`, plus `{"type": "run_queued"}` first). Resumable with the
`Last-Event-ID` header (or `?after=<id>`). The stream ends after `run_finished`. For finished runs
the whole history is replayed, then the stream ends.

`GET /api/v1/events` → global stream, events:
- `run` — `data`: run summary (on queue/start/finish/cancel)
- `task` — `data`: `{"run_id", ...task state}` (on task start/finish, from any web run)
- `config` — `data`: `{"etag", "file"}` when the configuration changed
- keep-alive comments every 15 s.

### Logs

`GET /api/v1/runs/{run_id}/tasks/{task_id}/log?offset=0&limit=65536` →
`{"text": "...", "offset": 0, "next_offset": 1234, "size": 1234, "complete": false}`.
`complete` is true once the task finished and everything was read. Secrets (values of the
project's `.env` and of environment variables whose name contains TOKEN, PASSWORD, SECRET, KEY)
are replaced by `••••••`. Text may contain ANSI colour codes. 404 if the task has no log (not run,
reused, parse only).

`GET /api/v1/runs/{run_id}/tasks/{task_id}/log/stream` → SSE, `event: log`, `data`:
`{"text": "...", "offset": n}` chunks while the task runs; `event: end` at the end.

## Configuration (admin to change)

`GET /api/v1/config?file=<path>` (default: main file; must be one of `config_files`) →
`{"file": "/work/qualix.yaml", "format": "yaml", "content": "...", "etag": "\"sha256...\"",
  "files": ["/work/qualix.yaml", ...], "writable": true}`

`POST /api/v1/config/validate` (admin: it loads the plugins the content names) `{"file": optional, "content": "..."}` → check document (nothing
saved; includes are resolved relative to the real file).

`PUT /api/v1/config` `{"file": optional, "content": "...", "etag": "<from GET>",
"message": "optional commit message"}` → `{"etag": "...", "check": <check document>}`.
409 if `etag` does not match (someone else changed the file); 422 with `check` if the result is
invalid (nothing written). Written atomically; comments are preserved (it is your text).

`PATCH /api/v1/config/node` `{"file": optional, "path": ["components", "net", "tasks", "test",
"parse"], "value": {...} | null, "etag": "..."}` → same as PUT plus `"content"`. Sets (or with
`null`, deletes) one node of the YAML/TOML/JSON document, keeping comments and formatting of the
rest. Used by the generated forms.

## Workspace files

`GET /api/v1/files?path=libs/net` → `{"path": "libs/net", "entries": [{"name": "build", "type":
"dir"}, {"name": "CMakeLists.txt", "type": "file", "size": 1234}]}`. Paths are relative to the
configuration directory; nothing outside it is served (403).

## Operations

`GET /healthz` → `{"status": "ok"}` (process up). `GET /readyz` → 200 when the configuration
loads and `qualix` runs, else 503 with `{"status": "..."}` (no login needed, so the reason is
only in the server log and `/api/v1/check`).
`GET /metrics` → Prometheus text: `qualix_web_runs_total{status}`, `qualix_web_runs_active`,
`qualix_web_runs_queued`, `qualix_web_task_duration_seconds` (summary),
`qualix_web_http_requests_total{method,status}`.
