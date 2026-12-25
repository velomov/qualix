"""The FastAPI application."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional, Union

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field
from sse_starlette.sse import EventSourceResponse

from qualix_web import __version__
from qualix_web.auth import COOKIE, Authenticator, User
from qualix_web.config_files import ConfigFiles, Conflict, Forbidden, Invalid
from qualix_web.events import EventBus
from qualix_web.logs import Redactor, read_chunk, safe_log_path
from qualix_web.qualix_command import CLIError, QualixCLI
from qualix_web.runs import FINAL_TASK, QueueFull, RunManager, RunRequest, WebRun
from qualix_web.settings import Settings

log = logging.getLogger("uvicorn.error")

STATIC = Path(__file__).parent / "static"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; worker-src 'self' blob:; connect-src 'self'; font-src 'self' data:; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)
# The API documentation page loads its assets from a CDN
DOCS_CSP = (
    CSP.replace("script-src 'self'", "script-src 'self' 'unsafe-inline' cdn.jsdelivr.net")
    .replace(
        "style-src 'self' 'unsafe-inline'", "style-src 'self' 'unsafe-inline' cdn.jsdelivr.net"
    )
    .replace("img-src 'self' data:", "img-src 'self' data: fastapi.tiangolo.com")
)


class Metrics:
    def __init__(self) -> None:
        self.requests: Dict[tuple, int] = {}
        self.runs: Dict[str, int] = {}
        self.task_seconds = 0.0
        self.task_count = 0

    def run_finished(self, run: WebRun) -> None:
        self.runs[run.status] = self.runs.get(run.status, 0) + 1
        for state in run.tasks.values():
            if state.get("duration_sec"):
                self.task_seconds += float(state["duration_sec"])
                self.task_count += 1

    def render(self, active: int, queued: int) -> str:
        lines = ["# TYPE qualix_web_runs_total counter"]
        lines += [
            f'qualix_web_runs_total{{status="{s}"}} {n}' for s, n in sorted(self.runs.items())
        ]
        lines += [
            "# TYPE qualix_web_runs_active gauge",
            f"qualix_web_runs_active {active}",
            "# TYPE qualix_web_runs_queued gauge",
            f"qualix_web_runs_queued {queued}",
            "# TYPE qualix_web_task_duration_seconds summary",
            f"qualix_web_task_duration_seconds_sum {self.task_seconds:.3f}",
            f"qualix_web_task_duration_seconds_count {self.task_count}",
            "# TYPE qualix_web_http_requests_total counter",
        ]
        lines += [
            f'qualix_web_http_requests_total{{method="{m}",status="{s}"}} {n}'
            for (m, s), n in sorted(self.requests.items())
        ]
        return "\n".join(lines) + "\n"


class Audit:
    def __init__(self, path: Path, auth: Authenticator) -> None:
        self.path = path
        self.auth = auth

    def __call__(self, request: Request, user: User, action: str, **details: Any) -> None:
        entry = {
            "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "user": user.name,
            "role": user.role,
            "ip": self.auth.client_address(request),
            "action": action,
            **details,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _host_name(header: str) -> str:
    """The host of a Host header, without the port and the brackets of an IPv6 address."""
    if header.startswith("["):
        return header[1:].split("]", 1)[0].lower()
    return header.rsplit(":", 1)[0].lower()


def _redact_all(value: Any, redact: Redactor) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [_redact_all(item, redact) for item in value]
    if isinstance(value, dict):
        return {key: _redact_all(item, redact) for key, item in value.items()}
    return value


def redact_task(task: Dict[str, Any], redact: Redactor) -> Dict[str, Any]:
    """A task document without secrets: ``${env:NAME}`` is already expanded in these fields."""
    hidden = {k: _redact_all(task[k], redact) for k in ("commands", "spec", "metadata")}
    return {**task, **hidden}


class LoginBody(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class ContentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file: Optional[str] = None
    content: str = Field(max_length=5_000_000)
    etag: Optional[str] = None
    message: Optional[str] = Field(default=None, max_length=500)


class NodeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file: Optional[str] = None
    path: List[Union[str, int]] = Field(min_length=1, max_length=20)
    value: Any = None
    etag: Optional[str] = None


def create_app(settings: Settings) -> FastAPI:
    settings.state_path.mkdir(parents=True, exist_ok=True)
    cli = QualixCLI(settings.command, settings.config, settings.cli_timeout)
    bus = EventBus()
    metrics = Metrics()
    auth = Authenticator(settings)
    audit = Audit(settings.state_path / "audit.jsonl", auth)
    redact = Redactor([settings.config.parent / ".env"])
    archive = {"dir": settings.config.parent / ".qualix"}

    def archive_dir() -> Path:
        return archive["dir"]

    def refresh_archive() -> None:
        try:
            archive["dir"] = Path(cli.graph()["archive_dir"])
        except (CLIError, KeyError):
            pass

    runs = RunManager(
        settings.command,
        settings.config,
        settings.state_path,
        archive_dir,
        bus,
        settings.max_concurrent_runs,
        settings.max_queued_runs,
        on_finished=metrics.run_finished,
    )
    config_files = ConfigFiles(
        cli,
        settings.git_commit,
        on_change=lambda path, tag: bus.publish("config", {"file": str(path), "etag": tag}),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await asyncio.get_running_loop().run_in_executor(None, refresh_archive)
        yield
        await asyncio.get_running_loop().run_in_executor(None, runs.shutdown)

    app = FastAPI(
        title="qualix-web",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    hosts = settings.hosts
    app.state.settings, app.state.runs, app.state.cli = settings, runs, cli

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        response: Response
        if hosts is not None and _host_name(request.headers.get("host", "")) not in hosts:
            response = JSONResponse(
                {"detail": "Unknown host name (see QUALIX_WEB_ALLOWED_HOSTS)"}, status_code=400
            )
        elif (
            path.startswith("/api/")
            and request.method not in SAFE_METHODS
            and request.headers.get("x-requested-with") != "qualix"
        ):
            response = JSONResponse({"detail": "Missing X-Requested-With: qualix"}, status_code=403)
        else:
            response = await call_next(request)
        response.headers["Content-Security-Policy"] = DOCS_CSP if path == "/api/docs" else CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if path.startswith("/api/") and "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
        key = (request.method, str(response.status_code))
        metrics.requests[key] = metrics.requests.get(key, 0) + 1
        return response

    def current_user(request: Request) -> User:
        return auth.current(request)

    def role(required: str):
        def dependency(user: User = Depends(current_user)) -> User:
            if not user.has(required):
                raise HTTPException(403, f"This needs the {required} role")
            return user

        return dependency

    viewer, operator, admin = role("viewer"), role("operator"), role("admin")

    def cli_call(function, *args):
        try:
            return function(*args)
        except CLIError as exc:
            raise HTTPException(502, f"{exc}\n{exc.stderr}".strip()) from None

    api = APIRouter(prefix="/api/v1")

    # -- auth ---------------------------------------------------------------------------------
    @api.get("/me")
    def me(user: User = Depends(current_user)):
        return user.document(auth.mode)

    @api.post("/auth/login")
    def login(body: LoginBody, request: Request, response: Response):
        user = auth.login(request, body.username, body.password)
        response.set_cookie(
            COOKIE,
            auth.cookie(user),
            httponly=True,
            samesite="strict",
            secure=bool(settings.cookie_secure),
            max_age=int(settings.session_hours * 3600),
            path="/",
        )
        audit(request, user, "login")
        return user.document(auth.mode)

    @api.post("/auth/logout", status_code=204)
    def logout(response: Response):
        response.delete_cookie(COOKIE, path="/")

    # -- project ------------------------------------------------------------------------------
    @api.get("/project")
    def project(user: User = Depends(viewer)):
        graph = cli_call(cli.graph)
        profiles: List[str] = []
        try:
            raw = config_files.read()
            profiles = _profiles(raw["content"], raw["format"])
        except Exception:  # an unreadable file shows up in /check
            pass
        return {
            "project": graph["project"],
            "config": graph["config"],
            "config_files": graph["config_files"],
            "archive_dir": graph["archive_dir"],
            "profiles": profiles,
            "jobs": graph["jobs"],
            "versions": {
                "qualix": cli.version(),
                "qualix_web": __version__,
                "protocol": graph.get("protocol_version"),
            },
            "limits": {"max_concurrent_runs": settings.max_concurrent_runs},
        }

    @api.get("/graph")
    def graph(profile: List[str] = Query(default=[]), user: User = Depends(viewer)):
        document = cli_call(cli.graph, profile)
        archive["dir"] = Path(document["archive_dir"])
        if not user.has("admin"):
            document = {**document, "tasks": [redact_task(t, redact) for t in document["tasks"]]}
        return document

    @api.get("/tasks/{task_id:path}")
    def task(task_id: str, user: User = Depends(viewer)):
        document = cli_call(cli.graph)
        found = next((t for t in document["tasks"] if t["id"] == task_id), None)
        if found is None:
            raise HTTPException(404, f"No task {task_id}")
        if not user.has("admin"):
            found = redact_task(found, redact)
        return {"task": found, "history": runs.history(task_id)}

    @api.get("/check")
    def check(user: User = Depends(viewer)):
        return cli_call(cli.check)

    @api.get("/plugins")
    def plugins(user: User = Depends(viewer)):
        return cli_call(cli.plugins)

    @api.get("/schema")
    def schema(user: User = Depends(viewer)):
        return cli_call(cli.schema)

    # -- runs ---------------------------------------------------------------------------------
    @api.get("/session")
    def session(user: User = Depends(viewer)):
        return runs.session()

    @api.get("/runs")
    def list_runs(limit: int = Query(default=50, ge=1, le=500), user: User = Depends(viewer)):
        return runs.list(limit)

    @api.post("/runs", status_code=202)
    def start_run(body: RunRequest, request: Request, user: User = Depends(operator)):
        try:
            run = runs.submit(body, user.name)
        except QueueFull as exc:
            raise HTTPException(429, str(exc)) from None
        audit(request, user, "run", run_id=run.run_id, body=body.model_dump())
        return run.summary()

    @api.post("/runs/plan")
    def plan_run(body: RunRequest, user: User = Depends(viewer)):
        args = [a for a in body.cli_args() if a != "--wait"]
        try:
            return cli.plan(args, body.selectors)
        except CLIError as exc:
            raise HTTPException(422, str(exc)) from None

    @api.get("/runs/{run_id}")
    def run_detail(run_id: str, user: User = Depends(viewer)):
        detail = runs.detail(run_id)
        if detail is None:
            raise HTTPException(404, f"No run {run_id}")
        return detail

    @api.post("/runs/{run_id}/cancel", status_code=202)
    def cancel_run(run_id: str, request: Request, user: User = Depends(operator)):
        if not runs.cancel(run_id):
            raise HTTPException(409, "The run is not queued or running")
        audit(request, user, "cancel", run_id=run_id)
        return {"run_id": run_id, "cancel_requested": True}

    @api.post("/runs/{run_id}/retry", status_code=202)
    def retry_run(run_id: str, request: Request, user: User = Depends(operator)):
        retry = runs.retry_request(run_id)
        if retry is None:
            raise HTTPException(409, "Nothing to retry (no failed task, or unknown run)")
        try:
            run = runs.submit(retry, user.name)
        except QueueFull as exc:
            raise HTTPException(429, str(exc)) from None
        audit(request, user, "retry", run_id=run.run_id, of=run_id)
        return run.summary()

    @api.get("/runs/{run_id}/events")
    async def run_events(
        run_id: str,
        request: Request,
        after: int = Query(default=0, ge=0),
        user: User = Depends(viewer),
    ):
        run = runs.runs.get(run_id)
        if run is None:
            raise HTTPException(404, f"No live stream for run {run_id}")
        last = request.headers.get("last-event-id")
        start = int(last) if last and last.isdigit() else after

        async def stream() -> AsyncIterator[Dict[str, Any]]:
            subscription = run.bus.subscribe()
            try:
                with run.lock:
                    backlog = [e for e in run.events if e["id"] > start]
                    finished = run.done
                sent = start
                for event in backlog:
                    sent = event["id"]
                    yield _sse(event)
                if finished:
                    return
                while True:
                    if await request.is_disconnected():
                        return
                    try:
                        _name, event = await asyncio.wait_for(subscription.queue.get(), 15)
                    except asyncio.TimeoutError:
                        continue
                    if event["id"] <= sent:
                        continue
                    sent = event["id"]
                    yield _sse(event)
                    if event["event"] == "run_finished":
                        return
            finally:
                run.bus.unsubscribe(subscription)

        return EventSourceResponse(stream(), ping=15)

    @api.get("/events")
    async def global_events(request: Request, user: User = Depends(viewer)):
        async def stream() -> AsyncIterator[Dict[str, Any]]:
            subscription = bus.subscribe()
            try:
                while True:
                    if await request.is_disconnected() or subscription.overflowed:
                        return
                    try:
                        name, data = await asyncio.wait_for(subscription.queue.get(), 15)
                    except asyncio.TimeoutError:
                        continue
                    yield {"event": name, "data": json.dumps(data, ensure_ascii=False)}
            finally:
                bus.unsubscribe(subscription)

        return EventSourceResponse(stream(), ping=15)

    def _log_state(run_id: str, task_id: str):
        state = runs.task_state(run_id, task_id)
        if state is None:
            raise HTTPException(404, f"No task {task_id} in run {run_id}")
        path = safe_log_path(state.get("log"), archive_dir() / "logs")
        if path is None:
            raise HTTPException(404, "This task has no log (not run, reused or parse only)")
        return path, state.get("status") in FINAL_TASK

    @api.get("/runs/{run_id}/tasks/{task_id}/log")
    def task_log(
        run_id: str,
        task_id: str,
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=65536, ge=1, le=4_000_000),
        user: User = Depends(viewer),
    ):
        path, finished = _log_state(run_id, task_id)
        text, next_offset, size, complete = read_chunk(
            path, offset, limit, finished, redact.secrets()
        )
        return {
            "text": text,
            "offset": offset,
            "next_offset": next_offset,
            "size": size,
            "complete": complete,
        }

    @api.get("/runs/{run_id}/tasks/{task_id}/log/stream")
    async def task_log_stream(
        run_id: str, task_id: str, request: Request, user: User = Depends(viewer)
    ):
        loop = asyncio.get_running_loop()
        deadline = time.monotonic() + 30
        while True:  # the log appears when the task starts
            try:
                path, _finished = await loop.run_in_executor(None, _log_state, run_id, task_id)
                break
            except HTTPException:
                state = runs.task_state(run_id, task_id) or {}
                if state.get("status") in FINAL_TASK or time.monotonic() > deadline:
                    raise
                await asyncio.sleep(0.5)

        async def stream() -> AsyncIterator[Dict[str, Any]]:
            offset = 0
            while not await request.is_disconnected():
                state = runs.task_state(run_id, task_id) or {}
                finished = state.get("status") in FINAL_TASK
                text, offset_next, _size, complete = await loop.run_in_executor(
                    None, read_chunk, path, offset, 262144, finished, redact.secrets()
                )
                if text:
                    yield {
                        "event": "log",
                        "data": json.dumps({"text": text, "offset": offset}, ensure_ascii=False),
                    }
                offset = offset_next
                if complete:
                    yield {"event": "end", "data": "{}"}
                    return
                if not text:
                    await asyncio.sleep(0.5)

        return EventSourceResponse(stream(), ping=15)

    # -- configuration ------------------------------------------------------------------------
    def config_errors(function, *args, **kwargs):
        try:
            return function(*args, **kwargs)
        except Forbidden as exc:
            raise HTTPException(403, str(exc)) from None
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from None
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from None
        except Invalid as exc:
            return JSONResponse({"detail": str(exc), "check": exc.check}, status_code=422)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @api.get("/config")
    def get_config(file: Optional[str] = None, user: User = Depends(viewer)):
        cli_call(cli.check)  # refreshes the list of included files
        document = config_errors(config_files.read, file)
        document["writable"] = document["writable"] and user.has("admin")
        return document

    @api.post("/config/validate")
    def validate_config(body: ContentBody, user: User = Depends(admin)):
        # Admin, as for saving: checking a configuration loads its plugins (Python code) and
        # expands ${env:...}, and an included file is checked in place.
        return config_errors(config_files.validate, body.content, body.file)

    @api.put("/config")
    def put_config(body: ContentBody, request: Request, user: User = Depends(admin)):
        result = config_errors(
            config_files.save, body.content, body.etag, body.file, user.name, body.message
        )
        if not isinstance(result, Response):
            audit(request, user, "config.save", file=body.file or str(settings.config))
        return result

    @api.patch("/config/node")
    def patch_config(body: NodeBody, request: Request, user: User = Depends(admin)):
        result = config_errors(
            config_files.patch, body.path, body.value, body.etag, body.file, user.name
        )
        if not isinstance(result, Response):
            audit(
                request,
                user,
                "config.patch",
                file=body.file or str(settings.config),
                path=body.path,
            )
        return result

    # -- workspace files ----------------------------------------------------------------------
    @api.get("/files")
    def files(path: str = "", user: User = Depends(viewer)):
        root = settings.config.parent.resolve()
        try:
            target = (root / path).resolve()
            relative = target.relative_to(root)
        except ValueError:
            raise HTTPException(403, "Outside the project directory") from None
        state = settings.state_path
        if root in state.parents and (target == state or state in target.parents):
            raise HTTPException(403, "The server's own files are not listed")
        if not target.is_dir():
            raise HTTPException(404, "Not a directory")
        entries = []
        for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name))[:2000]:
            if child.name.startswith(".qualix-web") or child == state:
                continue
            entry: Dict[str, Any] = {
                "name": child.name,
                "type": "dir" if child.is_dir() else "file",
            }
            if entry["type"] == "file":
                entry["size"] = child.stat().st_size
            entries.append(entry)
        return {"path": "" if str(relative) == "." else str(relative), "entries": entries}

    app.include_router(api)

    # -- operations ---------------------------------------------------------------------------
    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    def readyz():
        try:
            document = cli.check()
        except CLIError as exc:
            log.warning("not ready: %s", exc)
            return JSONResponse({"status": "unavailable"}, status_code=503)
        if document.get("kind") == "error":
            log.warning("not ready: invalid configuration: %s", document.get("errors"))
            return JSONResponse({"status": "invalid configuration"}, status_code=503)
        return {"status": "ready", "valid": document.get("valid")}

    @app.get("/metrics", include_in_schema=False)
    def prometheus():
        counts = runs.counts()
        return PlainTextResponse(
            metrics.render(counts["active"], counts["queued"]),
            media_type="text/plain; version=0.0.4",
        )

    # -- the single-page application ----------------------------------------------------------
    if STATIC.is_dir() and (STATIC / "index.html").is_file():
        index = STATIC / "index.html"

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404)
            candidate = (STATIC / path).resolve()
            if path and candidate.is_file() and STATIC.resolve() in candidate.parents:
                headers = (
                    {"Cache-Control": "public, max-age=31536000, immutable"}
                    if "/assets/" in f"/{path}"
                    else {}
                )
                return FileResponse(candidate, headers=headers)
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
    else:

        @app.get("/", include_in_schema=False)
        def no_frontend():
            return JSONResponse(
                {
                    "detail": "The frontend is not built (cd qualix-web/frontend && npm "
                    "ci && npm run build). The API is at /api/docs."
                }
            )

    return app


def _sse(event: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(event["id"]),
        "event": event["event"],
        "data": json.dumps(event["data"], ensure_ascii=False),
    }


def _profiles(content: str, fmt: str) -> List[str]:
    if fmt == "toml":
        import tomlkit

        data = tomlkit.parse(content).unwrap()
    elif fmt == "json":
        data = json.loads(content)
    else:
        import yaml

        data = yaml.safe_load(content) or {}
    return sorted((data.get("profiles") or {}).keys())
