# qualix-web HTTP API (v1)

The base path is `/api/v1`. All data is JSON (UTF-8). All times are in UTC, in ISO 8601 format
(`...Z`). For the interactive documentation, go to `/api/docs` (OpenAPI 3, from the code:
`/api/openapi.json`).

Most endpoints that read data return the **documents of the Qualix CLI** without changes
(`--format json`, protocol v1). Refer to `qualix-core/src/qualix/engine/protocol.py`. Thus, the
frontend and the CLI use the same words.

## Authentication and roles

| Role | Permissions |
|---|---|
| `viewer` | Read all the data (graph, runs, logs, configuration, plugins). |
| `operator` | Also start, cancel, and retry runs. |
| `admin` | Also validate and change the configuration. |

The server has these authentication modes:

- `none`: For local use. All users are `admin`.
- `local`: A users file and a session cookie.
- `proxy`: A proxy that authenticates the users, such as oauth2-proxy, sets the headers for the user
  and the groups.

These endpoints are for the session:

- `GET /api/v1/me` →
  `{"user": "ana", "role": "operator", "auth": "local", "can": {"run": true, "edit": false}}`
  - If there is no login (local mode), the response is 401 `{"detail": "..."}`. Then the frontend
    shows the login page.
- `POST /api/v1/auth/login` `{"username", "password"}` → 200 with the `me` document. It sets the
  session cookie. If the credentials are incorrect, the response is 401.
- `POST /api/v1/auth/logout` → 204.

**Each request that is not GET must have the header `X-Requested-With: qualix`** (CSRF protection).
If it does not, the response is 403. The cookies are `HttpOnly` and `SameSite=Strict`.

An error is `{"detail": "message"}` with 400, 401, 403, 404, 409, or 422. For an error in the
configuration, 422 contains `{"detail": "...", "check": <check document>}`.

## Project

`GET /api/v1/project` →
```json
{"project": "acme", "config": "/work/qualix.yaml", "config_files": ["/work/qualix.yaml"],
 "archive_dir": "/work/.qualix", "profiles": ["ci"], "jobs": 4,
 "versions": {"qualix": "0.2.0", "qualix_web": "0.1.0", "protocol": 1},
 "limits": {"max_concurrent_runs": 2}}
```

`GET /api/v1/graph?profile=ci` → the graph document of the CLI. You can use `profile` more than one
time.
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
This is a task document. The server hides the secrets in `commands`, `spec`, and `metadata`, unless
the user is `admin`:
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
The task in `edges[].from` must be complete before the task in `edges[].to` starts. With `needs`,
the first task must be successful. If it fails, `to` is blocked. `after` controls only the sequence.

`GET /api/v1/tasks/{task_id}` → `{"task": <task document>, "history": [<task state>, ...]}`. The
task ID contains `:`, and you must use URL encoding. The history starts with the newest state and
has a maximum of 50 states.

`GET /api/v1/check` → the check document of the CLI:
```json
{"protocol_version": 1, "kind": "check", "valid": false,
 "errors": [{"location": "net:test", "field": "wrod", "message": "parse 'junit': wrod: unknown key (typo?)"}],
 "warnings": [{"location": null, "message": "..."}],
 "summary": {"components": 3, "tasks": 9, "sinks": 1}, "config_files": [...]}
```
If Qualix cannot load the configuration, `kind` is `"error"`. Then `location` is a path in the
configuration, with dots between the names, or null.

`GET /api/v1/plugins` → the plugins document of the CLI:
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
The option schemas are JSON Schema 2020-12 with these UI hints:

| Hint | Values |
|---|---|
| `x-ui-group`, `x-ui-order`, `x-ui-placeholder` | The group, the position, and the example text. |
| `x-ui-advanced` | A bool. |
| `x-ui-widget` | `textarea`, `code`, `keyvalue`, `tags` |
| `x-ui-options-from` | `tasks`, `components`, `sinks`, `parsers`, `workspace-files` |
| `format` | `path`, `glob`, `duration`, `uri`, `regex`, `password` |
| `writeOnly: true` | The option is a secret. Do not show its value. Recommend `${env:NAME}`. |

`GET /api/v1/schema` → the JSON Schema of the full configuration file, for the YAML editor.

## Session and runs

This is a task state. `session` and the run details use it:
```json
{"task": "net:test", "status": "success", "ok": true, "run_id": "20261123-101500-ab12cd",
 "started": "...", "finished": "...", "duration_sec": 3.2, "exit_code": 0,
 "message": "", "records": 12, "events": 1, "gate_failures": [], "cached": false,
 "reused_from": null, "log": "/work/.qualix/logs/<run>/net__test.log"}
```
The `status` is `queued` | `running` | `success` | `failed` | `error` | `blocked` | `skipped` |
`cancelled`. The frontend uses these colors:

| Color | Condition |
|---|---|
| **green** | `status == "success"` and `ok` |
| **red** | `failed`, `error`, or `success` without `ok` (a failed gate) |
| **orange** | `blocked` |
| **yellow** | `running` |
| **gray** | `queued`, `skipped`, `cancelled`, or no run |

Show `reused_from` and `cached` with a different mark (↺).

`GET /api/v1/session` → the last state of each task in all the runs (web and CLI):
`{"tasks": {"net:test": <task state>, ...}, "active_runs": ["<run_id>", ...]}`

`GET /api/v1/runs?limit=50` → the runs. The newest run is first:
```json
[{"run_id": "20261123-101500-ab12cd", "status": "running", "source": "web",
  "user": "ana", "created": "...", "started": "...", "finished": null,
  "request": <run request>, "selection": ["net:build", "net:test"],
  "counts": {"success": 1}, "exit_code": null}]
```
The `status` is `queued` | `running` | `success` | `failed` | `error` | `cancelled`. The format of a
run ID is `YYYYMMDD-HHMMSS-xxxxxx` in UTC, for the CLI and the server. Thus, you can sort the runs
by their start time. The `source` is `web` for a run from this server. It is `cli` for a run from
the run manifests, such as a run in a terminal.

`POST /api/v1/runs` (operator) starts a run. This is the run request:
```json
{"selectors": ["net:test"], "mode": "deps", "reuse": true, "parse_only": false,
 "tags": [], "profiles": [], "jobs": null, "fail_fast": false, "no_sinks": false,
 "sinks": null}
```
- `mode` selects the tasks:
  - `deps`: The selected tasks and the tasks in their `needs`.
  - `only`: Only the selected tasks.
  - `downstream`: The selected tasks, all the tasks that depend on them, and the tasks in their
    `needs`.
- `reuse` is `true`, `false`, or a run ID. With `true`, Qualix does not run dependencies that were
  successful before and did not change.
- `parse_only` reads the reports again and does not run commands.
- If `selectors` is empty, Qualix runs all the tasks.

→ 202 `<run summary>` (status `queued`). If the queue is full, the response is 429.

`POST /api/v1/runs/plan` (viewer), with the same body →
`{"kind": "plan", "tasks": [{"id", "component", "name", "needs", "after", "explicit", "reuse"}]}`.
It shows the tasks in their sequence. `reuse: true` shows that Qualix can use an earlier result.

`GET /api/v1/runs/{run_id}` →
```json
{"run": <run summary>, "tasks": {"net:test": <task state>},
 "plan": [<planned task>], "sinks": {"history": {"status": "success", "duration_sec": 0.1,
          "error": null, "messages": ["..."]}},
 "messages": [{"time": "...", "level": "warning", "text": "...", "task": null}]}
```

`POST /api/v1/runs/{run_id}/cancel` (operator) → 202. The server removes a run from the queue. If
the run started, the server sends SIGTERM. This stops the commands, and the status becomes
`cancelled`.

`POST /api/v1/runs/{run_id}/retry` (operator) → 202 with a new run summary. The new run contains the
tasks of the initial run that failed, had an error, or were blocked. It uses `mode: deps` and
`reuse: <that run id>`.

### Live updates (Server-Sent Events)

`GET /api/v1/runs/{run_id}/events` → `text/event-stream`. Each SSE event has these fields:

- `id`: the sequence number
- `event`: the `type` of the protocol message
- `data`: the JSON of the protocol message. It is the same line as in `qualix run --format jsonl`.
  The first message is `{"type": "run_queued"}`.

To continue after a disconnection, use the header `Last-Event-ID` or `?after=<id>`. The stream ends
after `run_finished`. If the run is complete, the server sends all its history, and then the stream
ends.

`GET /api/v1/events` → the global stream, with these events:

- `run`: `data` is the run summary (when a run enters the queue, starts, completes, or stops).
- `task`: `data` is `{"run_id", ...task state}` (when a task of a web run starts or completes).
- `config`: `data` is `{"etag", "file"}` when the configuration changed.
- Each 15 s, a comment keeps the connection open.

### Logs

`GET /api/v1/runs/{run_id}/tasks/{task_id}/log?offset=0&limit=65536` →
`{"text": "...", "offset": 0, "next_offset": 1234, "size": 1234, "complete": false}`.

`complete` is true after the task completes and you read all the log. The server replaces secrets
with `••••••`. The secrets are the values from the `.env` file of the project. They are also the
environment variables whose name contains TOKEN, PASSWORD, SECRET, or KEY. The text can contain ANSI
color codes. If the task has no log, the response is 404. This occurs if the task did not run, or if
Qualix used an earlier result or only parsed the reports.

`GET /api/v1/runs/{run_id}/tasks/{task_id}/log/stream` → SSE. While the task runs, the stream sends
`event: log` with the `data` `{"text": "...", "offset": n}`. At the end, it sends `event: end`.

## Configuration (only an admin can change it)

`GET /api/v1/config?file=<path>` →
`{"file": "/work/qualix.yaml", "format": "yaml", "content": "...", "etag": "\"sha256...\"", "files": ["/work/qualix.yaml", ...], "writable": true}`.
The default is the primary file. The file must be one of `config_files`.

`POST /api/v1/config/validate` `{"file": optional, "content": "..."}` → the check document. Only an
admin can use it, because it loads the plugins in the content. The server does not save the content.
The paths of the includes are relative to the initial file.

`PUT /api/v1/config`
`{"file": optional, "content": "...", "etag": "<from GET>", "message": "optional commit message"}` →
`{"etag": "...", "check": <check document>}`. The server writes the file in one operation and keeps
the comments, because it saves your text. It does not write the file in these conditions:

- 409: The `etag` is different, because a different person changed the file.
- 422, with `check`: The result is not correct.

`PATCH /api/v1/config/node`
`{"file": optional, "path": ["components", "net", "tasks", "test", "parse"], "value": {...} | null, "etag": "..."}`
→ the same as PUT, and also `"content"`. It sets one node of the YAML, TOML, or JSON document. With
`null`, it deletes the node. It keeps the comments and the format of the other nodes. The generated
forms use this endpoint.

## Workspace files

`GET /api/v1/files?path=libs/net` →
`{"path": "libs/net", "entries": [{"name": "build", "type": "dir"}, {"name": "CMakeLists.txt", "type": "file", "size": 1234}]}`.
The paths are relative to the configuration directory. For a path that is not in this directory, the
response is 403.

## Operations

- `GET /healthz` → `{"status": "ok"}`. The process operates.
- `GET /readyz` → 200 if the configuration loads and `qualix` runs. If not, the response is 503 with
  `{"status": "..."}`. A login is not necessary. Thus, the cause is only in the log of the server
  and in `/api/v1/check`.
- `GET /metrics` → text in the Prometheus format: `qualix_web_runs_total{status}`,
  `qualix_web_runs_active`, `qualix_web_runs_queued`, `qualix_web_task_duration_seconds` (summary),
  and `qualix_web_http_requests_total{method,status}`.
