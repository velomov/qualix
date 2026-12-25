# qualix-web

An optional web interface for [Qualix](../README.md). It shows the task graph as GitHub Actions
does for jobs, runs tasks with live statuses and logs, and edits the configuration through forms
generated from each plugin's schema. It suits teams and remote machines: run it in a container
next to your toolchain and open it in a browser.

Qualix stays a command-line tool. qualix-web is a **separate package** that drives the `qualix`
command and reads its JSON output (the [CLI protocol](../qualix-core/src/qualix/engine/protocol.py), version
1). It imports nothing from the engine. Every action in the UI corresponds to a `qualix` command
you can also type:

| In the UI | Command |
|---|---|
| Graph | `qualix graph --format json` |
| Run (with needs, unchanged dependencies reused) | `qualix run TASK --reuse` |
| Run only this | `qualix run TASK --no-deps` |
| Run with downstream | `qualix run TASK --downstream --reuse` |
| Parse reports only | `qualix parse TASK` |
| Retry failed | `qualix run FAILED... --reuse-from RUN` |
| Cancel | SIGTERM to the run (commands are killed, locks released) |
| Validate configuration | `qualix check --format json` |
| Plugin forms | `qualix plugins --format json` (option JSON Schemas with UI hints) |

Runs started in a terminal show up too: the CLI writes a manifest per run in
`<archive_dir>/runs/`.

## Quick start

```bash
pip install "qualix[web]"                      # qualix + qualix-web (from a clone: make install)
(cd qualix-web/frontend && npm ci && npm run build)   # from a clone: build the UI (make frontend)
qualix-web serve --config path/to/qualix.yaml  # http://127.0.0.1:8080, no login on localhost
```

### In a container

```bash
# from the repository root; WORKSPACE is the directory holding qualix.yaml and your sources
export WORKSPACE=$PWD/qualix-web/demo QUALIX_UID=$(id -u) QUALIX_GID=$(id -g) QUALIX_PORT=8095
QUALIX_WEB_ADMIN_PASSWORD='choose-a-long-one' \
  docker compose -f qualix-web/compose.yaml up -d --build      # first start creates 'admin'
# open http://127.0.0.1:$QUALIX_PORT
docker compose -f qualix-web/compose.yaml exec qualix-web qualix-web user add ana --role operator
docker compose -f qualix-web/compose.yaml logs -f qualix-web
docker compose -f qualix-web/compose.yaml down
```

`QUALIX_CONFIG` picks another file in the workspace (default `qualix.yaml`). `QUALIX_BIND`
(default `127.0.0.1`) chooses which host address the port is published on. Use `0.0.0.0` only
behind HTTPS.

**Configurations with absolute paths** (e.g. `path: /home/dev/wkspace/vsat/...`) need those
paths to exist inside the container. Mount them at the same place with a
`qualix-web/compose.override.yaml`. Compose reads it automatically with
`-f compose.yaml -f compose.override.yaml`:

```yaml
services:
  qualix-web:
    volumes:
      - /home/dev/wkspace:/home/dev/wkspace
    environment:
      QUALIX_WEB_CONFIG: /home/dev/wkspace/qualix/qualix-repo/qualix-test/qualix.yaml
```

Your project's tasks run **inside the container**, so the image must contain their tools. Build
it on top of your toolchain image:

```bash
docker build -f qualix-web/Dockerfile -t qualix-web \
  --build-arg BASE_IMAGE=registry.example.com/vsat-toolchain:2026.11 \
  --build-arg QUALIX_UID=$(id -u) --build-arg QUALIX_GID=$(id -g) .
```

`BASE_IMAGE` needs Python 3.9+ with `venv`. The UID/GID should match the owner of the mounted
workspace. Don't mount the Docker socket into the container: that gives it root on the host.

## Users and roles

| Role | Can |
|---|---|
| viewer | see the graph, runs, logs, configuration, plugins |
| operator | also start, cancel and retry runs |
| admin | also validate and change the configuration |

| `--auth` / `QUALIX_WEB_AUTH` | |
|---|---|
| `none` | No login; everyone is admin. Allowed only when bound to localhost (or with `--insecure` behind a protecting proxy). Default on localhost. |
| `local` | Users file (scrypt hashes), signed HttpOnly SameSite=Strict session cookie, login rate limit. Default otherwise and in the container. |
| `proxy` | Single sign-on through an authenticating proxy (oauth2-proxy with Keycloak, Entra ID, GitHub, Google…). It passes `X-Forwarded-User` and `X-Forwarded-Groups`; groups map to roles with `QUALIX_WEB_PROXY_ROLES=qa-admins=admin,devs=operator`. Headers are accepted only from `QUALIX_WEB_TRUSTED_PROXIES`. |

```bash
qualix-web user add ana --role operator -c qualix.yaml        # asks for the password
echo "$PASSWORD" | qualix-web user add ci --role operator --password-stdin -c qualix.yaml
qualix-web user set ana --role admin --keep-password -c qualix.yaml
qualix-web user list -c qualix.yaml
qualix-web user remove ana -c qualix.yaml
```

Role changes and removals apply immediately, even to open sessions.

## Settings

Every option is a command-line flag of `qualix-web serve` or an environment variable:

| Variable | Default | |
|---|---|---|
| `QUALIX_WEB_CONFIG` | — | The Qualix configuration served. |
| `QUALIX_WEB_HOST` / `_PORT` | `127.0.0.1` / `8080` | `0.0.0.0` in the container. |
| `QUALIX_WEB_AUTH` | `auto` | `none`, `local`, `proxy` (see above). |
| `QUALIX_WEB_ALLOWED_HOSTS` | loopback names without login on localhost, any otherwise | Accepted `Host` headers, comma separated, or `*`. Set it when a proxy forwards another name to a server without login. |
| `QUALIX_WEB_STATE_DIR` | `<config dir>/.qualix-web` | Web runs and their events, audit log, users, session key. Add it to `.gitignore`. |
| `QUALIX_WEB_MAX_CONCURRENT_RUNS` | `2` | Runs started from the UI at the same time. More are queued (`QUALIX_WEB_MAX_QUEUED_RUNS`, 20). Runs sharing a working directory wait for each other (qualix's directory locks). |
| `QUALIX_WEB_GIT_COMMIT` | `false` | Commit every configuration change made in the UI (author recorded in the message). |
| `QUALIX_WEB_SESSION_HOURS` | `12` | Session lifetime. |
| `QUALIX_WEB_COOKIE_SECURE` | true off localhost | Requires HTTPS for the session cookie. |
| `QUALIX_WEB_SECRET_KEY` | generated | Session signing key (stored in the state dir otherwise). |
| `QUALIX_WEB_QUALIX_COMMAND` | `python -m qualix_cli` | Another qualix installation to drive. |

## Security

Starting a run executes commands, and changing the configuration can change which commands run.
So:

- **Network:** off localhost there is always a login. Put it behind HTTPS: the compose `tls`
  profile adds Caddy with automatic certificates, the `sso` profile adds oauth2-proxy.
- **CSRF and headers:** every state-changing request needs the `X-Requested-With: qualix` header
  (CSRF protection). Strict security headers are set (CSP, frame denial, no-sniff, no-referrer).
- **DNS rebinding:** without a login on localhost, only requests addressed to a loopback name are
  answered (`QUALIX_WEB_ALLOWED_HOSTS`), so a web page cannot reach the server through a domain
  name of its own.
- **First admin password:** `QUALIX_WEB_ADMIN_PASSWORD` (or `..._FILE`) is only read when no user
  exists; the users file keeps a scrypt hash. Remove the variable after the first start. It is
  not passed on to qualix and the tasks, nor is `QUALIX_WEB_SECRET_KEY`.
- **Logs:** log text is redacted, and so are the resolved commands shown to viewers and operators. Values from the project's `.env`, and environment variables
  whose names look secret, are shown as `••••••`. Logs are only served from the archive's `logs`
  directory.
- **Configuration edits:** only for admins, validated with `qualix check` before anything is
  written. They are protected against concurrent edits (ETag), recorded in
  `.qualix-web/audit.jsonl` (also logins, runs, cancellations) and optionally committed to git.
- **File browser:** names and sizes only, limited to the configuration's directory, without the
  server's state directory.

### Trust boundary

qualix-web executes arbitrary commands by design. The roles decide who may trigger or change
them; they do not sandbox the commands:

- **admin is a shell.** Whoever changes the configuration chooses the commands and the plugins
  (Python code) that run as the server's user. Validating a configuration loads its plugins, so
  it needs this role too.
- **operator runs what the workspace contains.** An operator cannot pass a command or an
  argument, only select tasks, tags, profiles and sinks. But the tasks execute the project's
  scripts and sources: whoever can change those files (a branch checked out in the workspace, for
  instance) runs code on the next run.
- **viewer runs nothing**, but reads everything shown: raw configuration files included. Keep
  secrets out of them, in `.env` or the environment (`${env:NAME}`).
- **Tasks have the server's rights.** They run as the same user and can read `.qualix-web/`
  (password hashes, session key), the environment and the network. Task code you do not trust
  must not run on this server. Isolate with the container, a dedicated user and a workspace
  holding only what the tasks need; redaction hides secrets from log readers, not from tasks.
- **`auth=none` trusts the whole machine:** any local user or process that can connect to the
  port is an admin. Use `--auth local` on shared machines.

## How it works

```
browser ── REST + server-sent events ──► FastAPI (qualix-web)
                                              │  qualix graph/check/plugins --format json (cached
                                              │  until a configuration file changes)
                                              │  qualix run ... --format jsonl --run-id <id>
                                              ▼
                                         qualix CLI ──► your tools
```

- **Runs:** each run is a `qualix run` process. Its JSON-lines messages are stored in
  `.qualix-web/runs/<id>.jsonl` and pushed to browsers as server-sent events, which resume after
  a disconnect (`Last-Event-ID`). After a restart the history is reloaded; runs that were
  interrupted are marked as errors.
- **Logs:** the task log files qualix writes are tailed.
- **Configuration edits** keep comments and layout. The raw editor saves your text, and form
  edits change one node of the YAML/TOML/JSON document (`ruamel.yaml`, `tomlkit`).
- **Generated forms:** plugins describe their options with Pydantic. The JSON Schema plus hints
  (`qualix.api.ui()`: group, order, advanced, widget, choices from tasks/components/files…) is
  enough for the UI to build a form. Plugins ship no frontend code (see
  [Writing plugins](../docs/PLUGIN_API.md)).

API reference: [API.md](./API.md), or `/api/docs` on a running server.

## Operations

- **Health:** `/healthz` (process up) and `/readyz` (configuration loads, qualix answers) for
  Docker, Kubernetes or a load balancer.
- **Metrics:** `/metrics` in Prometheus format: runs by status, active and queued runs, task
  durations, HTTP requests.
- **Logs:** structured access logs on stdout.
- **Backups:** the report history (the `store` sink), `.qualix-web/` (runs, audit, users) and the
  configuration (ideally in git).

## Development

```bash
make install                           # every package, editable (repository root)
make test-web                          # backend: real qualix processes on a small project
cd qualix-web/frontend && npm ci
npm run dev                            # UI on :5173, proxying /api to qualix-web on :8080
npm run typecheck && npm run lint && npm run test && npm run build
```

## Limitations and next steps

- **One project per server:** run one container per project.
- **No remote agents:** tasks run where qualix-web runs.
- **Configuration sources:** forms edit a task's `parse` options and sinks, while other fields
  use the raw editor. The visual (Simulink-like) block editor is a separate project and will
  build on the same plugin schemas.
