# qualix-web

qualix-web is an optional web interface for [Qualix](../README.md). It shows the task graph in the
same way as GitHub Actions shows jobs. It runs tasks and shows their status and their logs
immediately. You can edit the configuration with forms that come from the schema of each plugin.

It is useful for teams and remote computers. Run it in a container with your tools, and open it in a
browser.

Qualix stays a command line tool. qualix-web is a **separate package** that uses the `qualix`
command and reads its JSON output (the [CLI protocol](../qualix-core/src/qualix/engine/protocol.py),
version 1). It does not import the engine. For each action in the interface, there is a `qualix`
command that you can also type:

| In the interface | Command |
|---|---|
| Graph | `qualix graph --format json` |
| Run (with the tasks in `needs`, but not the dependencies without changes) | `qualix run TASK --reuse` |
| Run only this | `qualix run TASK --no-deps` |
| Run with downstream | `qualix run TASK --downstream --reuse` |
| Parse reports only | `qualix parse TASK` |
| Retry failed | `qualix run FAILED... --reuse-from RUN` |
| Cancel | SIGTERM to the run (this stops the commands and releases the locks) |
| Validate configuration | `qualix check --format json` |
| Plugin forms | `qualix plugins --format json` (JSON Schemas of the options, with UI hints) |

qualix-web also shows the runs that you start in a terminal. The CLI writes a manifest for each run
in `<archive_dir>/runs/`.

## Quick start

```bash
# from a clone of the repository
make frontend                                  # build the UI (needs Node.js)
pip install ./qualix-core ./qualix-plugins/* ./qualix-cli ./qualix-web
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

`QUALIX_CONFIG` selects a different file in the workspace. The default is `qualix.yaml`.
`QUALIX_BIND` selects the address of the host for the port. The default is `127.0.0.1`.

The containers use the network `172.30.99.0/24`, and oauth2-proxy has the address `172.30.99.250`.
If this network overlaps one of your networks, set `QUALIX_SUBNET` and `QUALIX_PROXY_IP`.

**CAUTION: Use `0.0.0.0` only behind HTTPS. If you do not, other persons on the network can read the
passwords.**

**Configurations with absolute paths**, such as `path: /home/dev/wkspace/vsat/...`, must have the
same paths in the container. Mount the directories at the same location with the file
`qualix-web/compose.override.yaml`. To use this file, add the options
`-f compose.yaml -f compose.override.yaml`:

```yaml
services:
  qualix-web:
    volumes:
      - /home/dev/wkspace:/home/dev/wkspace
    environment:
      QUALIX_WEB_CONFIG: /home/dev/wkspace/qualix/qualix-repo/qualix-test/qualix.yaml
```

The tasks of your project run **in the container**. Thus, the image must contain their tools. Use
the image of your tools as the base image:

```bash
docker build -f qualix-web/Dockerfile -t qualix-web \
  --build-arg BASE_IMAGE=registry.example.com/vsat-toolchain:2026.11 \
  --build-arg QUALIX_UID=$(id -u) --build-arg QUALIX_GID=$(id -g) .
```

`BASE_IMAGE` must have Python 3.9 or later with `venv`. The UID and GID must be the same as those of
the owner of the workspace.

**WARNING: Do not mount the Docker socket in the container. If you do, the container gets root
access to the host.**

## Users and roles

| Role | Permissions |
|---|---|
| viewer | See the graph, the runs, the logs, the configuration, and the plugins. |
| operator | Also start, cancel, and retry runs. |
| admin | Also validate and change the configuration. |

| `--auth` / `QUALIX_WEB_AUTH` | Description |
|---|---|
| `none` | There is no login, and all users are admin. This is the default on localhost. The server permits it only on localhost, or with `--insecure` behind a proxy that gives protection. |
| `local` | A file contains the users (scrypt hashes). The session cookie is signed, HttpOnly, and SameSite=Strict. There is a limit for the number of login attempts. This is the default in the container and when the server is not on localhost. |
| `proxy` | Single sign-on through a proxy that authenticates the users, such as oauth2-proxy with Keycloak, Entra ID, GitHub, or Google. The proxy sends `X-Forwarded-User` and `X-Forwarded-Groups`. To give roles to groups, set `QUALIX_WEB_PROXY_ROLES=qa-admins=admin,devs=operator`. The server accepts these headers only from a proxy in `QUALIX_WEB_TRUSTED_PROXIES`. |

```bash
qualix-web user add ana --role operator -c qualix.yaml        # asks for the password
echo "$PASSWORD" | qualix-web user add ci --role operator --password-stdin -c qualix.yaml
qualix-web user set ana --role admin --keep-password -c qualix.yaml
qualix-web user list -c qualix.yaml
qualix-web user remove ana -c qualix.yaml
```

If you change a role or remove a user, the change has an immediate effect. This also applies to open
sessions.

## Settings

Each setting is an option of `qualix-web serve` or an environment variable:

| Variable | Default | Description |
|---|---|---|
| `QUALIX_WEB_CONFIG` | — | The Qualix configuration that the server uses. |
| `QUALIX_WEB_HOST` / `_PORT` | `127.0.0.1` / `8080` | The address and the port. In the container, the address is `0.0.0.0`. |
| `QUALIX_WEB_AUTH` | `auto` | `none`, `local`, or `proxy`. Refer to the section above. |
| `QUALIX_WEB_ALLOWED_HOSTS` | loopback names if there is no login on localhost, all names in other conditions | The `Host` headers that the server accepts, with commas between them, or `*`. Set it when a proxy sends a different name to a server without a login. |
| `QUALIX_WEB_TRUSTED_PROXIES` | `127.0.0.1,::1` (in `compose.yaml`: the address of oauth2-proxy) | Only for `proxy`. The addresses and networks (CIDR, such as `10.0.0.0/24`) of the proxies, with commas between them. The server compares them with the address that connects to it, and not with `X-Forwarded-For`. |
| `QUALIX_WEB_STATE_DIR` | `<config dir>/.qualix-web` | The directory for the web runs and their events, the audit log, the users, and the session key. Add it to `.gitignore`. |
| `QUALIX_WEB_MAX_CONCURRENT_RUNS` | `2` | The maximum number of runs from the interface at the same time. Other runs wait in a queue (`QUALIX_WEB_MAX_QUEUED_RUNS`, 20). Runs that use the same directory wait for each other, because Qualix locks the directories. |
| `QUALIX_WEB_GIT_COMMIT` | `false` | If this is `true`, the server commits each change of the configuration from the interface. The commit message contains the author. |
| `QUALIX_WEB_SESSION_HOURS` | `12` | The duration of a session. |
| `QUALIX_WEB_COOKIE_SECURE` | true if the server is not on localhost | The browser sends the session cookie only through HTTPS. |
| `QUALIX_WEB_SECRET_KEY` | generated | The key that signs the sessions. If you do not set it, the server keeps a key in the state directory. |
| `QUALIX_WEB_QUALIX_COMMAND` | `python -m qualix_cli` | The command of a different Qualix installation. |

## Security

A run executes commands, and a change of the configuration can change these commands. Thus, the
server has these protections:

- **Network:** If the server is not on localhost, there is always a login. Put the server behind
  HTTPS. The compose profile `tls` adds Caddy with automatic certificates. The profile `sso` adds
  oauth2-proxy.
- **Trusted proxies:** With `auth=proxy`, a computer in `QUALIX_WEB_TRUSTED_PROXIES` can give the
  name of any user. Thus, include only the proxy, and not a full network that has other computers.
  Do not include the gateway of a Docker network. The connections to the published port can come
  from it.
- **CSRF and headers:** Each request that changes data must have the header
  `X-Requested-With: qualix` (CSRF protection). The server sets strict security headers (CSP, no
  frames, no-sniff, no-referrer).
- **DNS rebinding:** Without a login on localhost, the server accepts only requests to a loopback
  name (`QUALIX_WEB_ALLOWED_HOSTS`). Thus, a web page cannot get access to the server through its
  own domain name.
- **First admin password:** The server reads `QUALIX_WEB_ADMIN_PASSWORD` (or `..._FILE`) only if
  there are no users. The users file keeps a scrypt hash. Remove the variable after the first start.
  The server does not give this variable or `QUALIX_WEB_SECRET_KEY` to Qualix and the tasks.
- **Logs:** The server hides secrets in the logs, and in the commands that viewers and operators
  see. It replaces the values from the `.env` file of the project with `••••••`. It does the same
  with environment variables whose names look secret. It supplies only logs from the `logs`
  directory of the archive.
- **Changes of the configuration:** Only an admin can make them. The server validates a change with
  `qualix check` before it writes the file. An ETag prevents conflicts between two persons. The file
  `.qualix-web/audit.jsonl` records the changes, the logins, the runs, and the cancellations. With
  `auth=proxy`, it contains the address of the user from `X-Forwarded-For`. The server can also
  commit the changes to git.
- **File browser:** It shows only names and sizes. It is limited to the directory of the
  configuration, without the state directory of the server.

### Trust boundary

The function of qualix-web is to execute all the commands in the configuration. The roles control
who can start or change the commands. The roles do not isolate the commands from the server:

- **An admin has the same access as a shell.** An admin selects the commands and the plugins (Python
  code). They run as the user of the server. The server loads the plugins when it validates a
  configuration. Thus, only an admin can validate.
- **An operator runs the contents of the workspace.** An operator cannot give a command or an
  argument. An operator can only select tasks, tags, profiles, and sinks. But the tasks execute the
  scripts and sources of the project. Thus, each person who can change these files can run code in
  the next run. An example is a branch that you check out in the workspace.
- **A viewer runs nothing**, but can read all the data in the interface. This includes the
  configuration files. Do not write secrets in these files. Put them in `.env` or in the environment
  (`${env:NAME}`).
- **Tasks have the permissions of the server.** They run as the same user. They can read
  `.qualix-web/` (password hashes and the session key), the environment, and the network.
- **`auth=none` gives access to the full computer.** Each local user or process that can connect to
  the port is an admin. On a shared computer, use `--auth local`.

**WARNING: Do not run code on this server if you do not trust it. Such code can read all the data of
the server. The protection of secrets in the logs does not prevent this.**

To isolate the tasks, use the container and a separate user. The workspace must contain only the
files that the tasks use.

## How it works

```
browser ── REST + server-sent events ──► FastAPI (qualix-web)
                                              │  qualix graph/check/plugins --format json (cached
                                              │  until a configuration file changes)
                                              │  qualix run ... --format jsonl --run-id <id>
                                              ▼
                                         qualix CLI ──► your tools
```

- **Runs:** Each run is a `qualix run` process. The server keeps its JSON lines in
  `.qualix-web/runs/<id>.jsonl` and sends them to the browsers as server-sent events. After a
  disconnection, the browser continues from the last event (`Last-Event-ID`). After a restart, the
  server loads the history again. It marks the runs that stopped as errors.
- **Logs:** The server reads the log files of the tasks while Qualix writes them.
- **Changes of the configuration:** They keep the comments and the layout. The text editor saves
  your text. A form changes one node of the YAML, TOML, or JSON document (`ruamel.yaml`, `tomlkit`).
- **Generated forms:** The plugins describe their options with Pydantic. The interface makes a form
  from the JSON Schema and its hints (`qualix.api.ui()`: group, order, advanced, widget, and values
  from tasks, components, or files). The plugins do not contain frontend code. Refer to [Writing
  plugins](../docs/PLUGIN_API.md).

For the API, refer to [API.md](./API.md), or to `/api/docs` on a server.

## Operations

- **Health:** `/healthz` shows that the process operates. `/readyz` shows that the configuration
  loads and that Qualix answers. Use them for Docker, Kubernetes, or a load balancer.
- **Metrics:** `/metrics` has the Prometheus format. It contains the runs for each status, the
  active and queued runs, the duration of the tasks, and the HTTP requests.
- **Logs:** The server writes structured access logs to stdout.
- **Backups:** Make backups of the report history (the `store` sink) and `.qualix-web/` (runs,
  audit, users). Also make a backup of the configuration. We recommend git for it.

## Development

```bash
make install                           # every package, editable (repository root)
make test-web                          # backend: real qualix processes on a small project
cd qualix-web/frontend && npm ci
npm run dev                            # UI on :5173, proxying /api to qualix-web on :8080
npm run typecheck && npm run lint && npm run test && npm run build
```

## Limits and next steps

- **One project for each server:** Run one container for each project.
- **No remote agents:** The tasks run on the computer of qualix-web.
- **Forms:** The forms change the `parse` options of a task and the sinks. For other fields, use the
  text editor. A visual block editor, similar to Simulink, is a separate project. It will use the
  same plugin schemas.
