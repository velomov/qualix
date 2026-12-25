"""Runs: ``qualix run --format jsonl`` processes, their live state, and the run history.

Web runs are queued here, executed as separate processes (the CLI does the work), and their
protocol messages are kept in ``<state_dir>/runs/<run_id>.jsonl`` for replay. Runs started from a
terminal are found through the run manifests the CLI writes in ``<archive_dir>/runs``, so the UI
shows every run, whoever started it.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator

from qualix_web.events import EventBus
from qualix_web.settings import child_environment

FINAL_RUN = ("success", "failed", "error", "cancelled")
FINAL_TASK = ("success", "failed", "error", "blocked", "skipped", "cancelled")
_RUN_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


def new_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


class QueueFull(RuntimeError):
    pass


class RunRequest(BaseModel):
    """What to run (see API.md)."""

    model_config = ConfigDict(extra="forbid")

    selectors: List[str] = Field(default_factory=list, max_length=500)
    mode: Literal["deps", "only", "downstream"] = "deps"
    reuse: Union[bool, str] = True
    parse_only: bool = False
    tags: List[str] = Field(default_factory=list, max_length=50)
    profiles: List[str] = Field(default_factory=list, max_length=10)
    jobs: Optional[int] = Field(default=None, ge=1, le=256)
    fail_fast: bool = False
    no_sinks: bool = False
    sinks: Optional[List[str]] = Field(default=None, max_length=50)

    @field_validator("selectors", "tags", "profiles", "sinks")
    @classmethod
    def plain_values(cls, values):
        for value in values or []:
            if not value or value.startswith("-") or len(value) > 300 or "\n" in value:
                raise ValueError(f"invalid value {value!r}")
        return values

    @field_validator("reuse")
    @classmethod
    def run_id_or_flag(cls, value):
        if isinstance(value, str) and not _RUN_ID.match(value):
            raise ValueError("reuse must be true, false or a run id")
        return value

    def cli_args(self, run_id: Optional[str] = None) -> List[str]:
        """Arguments of ``qualix`` (before ``-c``) for this request."""
        args: List[str] = ["parse" if self.parse_only else "run"]
        for tag in self.tags:
            args += ["-t", tag]
        for profile in self.profiles:
            args += ["-p", profile]
        if self.no_sinks:
            args.append("--no-sinks")
        for sink in self.sinks or []:
            args += ["--sink", sink]
        if not self.parse_only:
            args.append("--wait")  # queue behind runs using the same directories
            if self.mode == "only":
                args.append("--no-deps")
            elif self.mode == "downstream":
                args.append("--downstream")
            if self.reuse is True:
                args.append("--reuse")
            elif isinstance(self.reuse, str):
                args += ["--reuse-from", self.reuse]
            if self.jobs:
                args += ["-j", str(self.jobs)]
            if self.fail_fast:
                args.append("--fail-fast")
        if run_id:
            args += ["--run-id", run_id]
        return args


@dataclass
class WebRun:
    run_id: str
    request: Dict[str, Any]
    user: str
    created: str
    status: str = "queued"
    started: Optional[str] = None
    finished: Optional[str] = None
    exit_code: Optional[int] = None
    counts: Dict[str, int] = field(default_factory=dict)
    message: str = ""
    plan: List[Dict[str, Any]] = field(default_factory=list)
    tasks: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    sinks: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    messages: List[Dict[str, Any]] = field(default_factory=list)
    events: List[Dict[str, Any]] = field(default_factory=list)  # {"id", "event", "data"}
    process: Optional[subprocess.Popen] = None
    cancel_requested: bool = False
    bus: EventBus = field(default_factory=EventBus)
    lock: threading.RLock = field(default_factory=threading.RLock)

    @property
    def done(self) -> bool:
        return self.status in FINAL_RUN

    def summary(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "source": "web",
            "user": self.user,
            "created": self.created,
            "started": self.started,
            "finished": self.finished,
            "request": self.request,
            "selection": [t["id"] for t in self.plan],
            "counts": dict(self.counts) or _count(self.tasks),
            "exit_code": self.exit_code,
            "message": self.message,
        }

    def apply(self, message: Dict[str, Any]) -> None:
        kind, time = message.get("type"), message.get("time")
        if kind == "run_started":
            self.status, self.started = "running", time
            self.plan = list(message.get("tasks") or [])
            for planned in self.plan:
                self.tasks[planned["id"]] = {
                    "task": planned["id"],
                    "status": "queued",
                    "run_id": self.run_id,
                }
        elif kind == "task_started":
            self.tasks.setdefault(message["task"], {"task": message["task"]}).update(
                status="running", started=time, log=message.get("log"), run_id=self.run_id
            )
        elif kind == "task_finished":
            state = self.tasks.setdefault(message["task"], {"task": message["task"]})
            state.update({k: v for k, v in message.items() if k not in ("type", "time")})
            state["finished"] = time
            state["run_id"] = self.run_id
        elif kind == "sink_started":
            self.sinks[message["sink"]] = {
                "status": "running",
                "duration_sec": None,
                "error": None,
                "messages": [],
            }
        elif kind == "sink_progress":
            self.sinks.setdefault(message["sink"], {"status": "running", "messages": []})[
                "messages"
            ].append(message.get("message", ""))
        elif kind == "sink_finished":
            sink = self.sinks.setdefault(message["sink"], {"messages": []})
            sink.update(
                status="error" if message.get("error") else "success",
                duration_sec=message.get("duration_sec"),
                error=message.get("error"),
            )
        elif kind == "message":
            self.messages.append(
                {
                    "time": time,
                    "level": message.get("level"),
                    "text": message.get("text"),
                    "task": message.get("task"),
                }
            )
        elif kind == "run_finished":
            self.status = message.get("status", "error")
            self.exit_code = message.get("exit_code")
            self.finished = time
            self.counts = dict(message.get("counts") or {})
            self.message = message.get("message", "")
            for state in self.tasks.values():
                if state.get("status") in ("queued", "running"):
                    state["status"] = "cancelled"


def _count(tasks: Dict[str, Dict[str, Any]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for state in tasks.values():
        status = state.get("status", "queued")
        counts[status] = counts.get(status, 0) + 1
    return counts


class ManifestReader:
    """The CLI's run manifests (``<archive_dir>/runs/*.json``), re-read only when changed."""

    def __init__(self, archive_dir: Callable[[], Path]) -> None:
        self._archive_dir = archive_dir
        self._cache: Dict[str, tuple] = {}
        self._lock = threading.Lock()

    def load(self, limit: int = 300) -> List[Dict[str, Any]]:
        directory = self._archive_dir() / "runs"
        if not directory.is_dir():
            return []
        files = sorted(directory.glob("*.json"), key=lambda p: p.name, reverse=True)[:limit]
        result = []
        with self._lock:
            for path in files:
                try:
                    stat = path.stat()
                except OSError:
                    continue
                cached = self._cache.get(path.name)
                if cached and cached[0] == (stat.st_mtime_ns, stat.st_size):
                    result.append(cached[1])
                    continue
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                self._cache[path.name] = ((stat.st_mtime_ns, stat.st_size), data)
                result.append(data)
        return result


def _pid_alive(pid: Optional[int]) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class RunManager:
    def __init__(
        self,
        command: List[str],
        config: Path,
        state_dir: Path,
        archive_dir: Callable[[], Path],
        bus: EventBus,
        max_concurrent: int = 2,
        max_queued: int = 20,
        on_finished: Optional[Callable[[WebRun], None]] = None,
    ) -> None:
        self.command = command
        self.config = config
        self.directory = state_dir / "runs"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.archive_dir = archive_dir
        self.bus = bus
        self.max_concurrent = max_concurrent
        self.max_queued = max_queued
        self.on_finished = on_finished
        self.runs: Dict[str, WebRun] = {}
        self.pending: Deque[WebRun] = deque()
        self.active: Dict[str, WebRun] = {}
        self.manifests = ManifestReader(archive_dir)
        self._lock = threading.RLock()
        self._load_history()

    # -- submission ---------------------------------------------------------------------------
    def submit(self, request: RunRequest, user: str) -> WebRun:
        with self._lock:
            if len(self.pending) >= self.max_queued and len(self.active) >= self.max_concurrent:
                raise QueueFull(f"{len(self.pending)} runs already queued")
            run = WebRun(new_run_id(), request.model_dump(), user, now())
            while run.run_id in self.runs:
                run.run_id = new_run_id()
            self.runs[run.run_id] = run
            self._save_meta(run)
            self._record(run, {"type": "run_queued", "time": run.created, "run_id": run.run_id})
            self.pending.append(run)
            self._dispatch()
        return run

    def cancel(self, run_id: str) -> bool:
        with self._lock:
            run = self.runs.get(run_id)
            if run is None or run.done:
                return False
            run.cancel_requested = True
            if run in self.pending:
                self.pending.remove(run)
                self._record(
                    run,
                    {
                        "type": "run_finished",
                        "time": now(),
                        "run_id": run_id,
                        "status": "cancelled",
                        "exit_code": 130,
                        "counts": {},
                        "message": "cancelled before it started",
                    },
                )
                return True
            process = run.process
        if process and process.poll() is None:
            process.send_signal(signal.SIGTERM)
        return True

    def retry_request(self, run_id: str) -> Optional[RunRequest]:
        detail = self.detail(run_id)
        if detail is None:
            return None
        failed = [
            tid
            for tid, state in detail["tasks"].items()
            if state.get("status") in ("failed", "error", "blocked", "cancelled")
            or (state.get("status") == "success" and state.get("ok") is False)
        ]
        if not failed:
            return None
        previous = detail["run"].get("request") or {}
        return RunRequest(
            selectors=failed,
            mode="deps",
            reuse=run_id,
            profiles=previous.get("profiles", []),
            no_sinks=previous.get("no_sinks", False),
            sinks=previous.get("sinks"),
        )

    def shutdown(self, timeout: float = 10.0) -> None:
        with self._lock:
            self.pending.clear()
            processes = [r.process for r in self.active.values() if r.process]
        for process in processes:
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
        for process in processes:
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()

    # -- execution ----------------------------------------------------------------------------
    def _dispatch(self) -> None:
        while self.pending and len(self.active) < self.max_concurrent:
            run = self.pending.popleft()
            self.active[run.run_id] = run
            threading.Thread(
                target=self._execute, args=(run,), name=f"run-{run.run_id}", daemon=True
            ).start()

    def _execute(self, run: WebRun) -> None:
        request = RunRequest.model_validate(run.request)
        args = request.cli_args(run.run_id)
        command = [*self.command, *args, "-c", str(self.config), "--format", "jsonl"]
        if request.selectors:
            command += ["--", *request.selectors]
        stderr_path = self.directory / f"{run.run_id}.stderr"
        finished = False
        try:
            with stderr_path.open("w", encoding="utf-8") as stderr:
                process = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=stderr,
                    cwd=self.config.parent,
                    env=child_environment(),
                    text=True,
                    bufsize=1,
                    start_new_session=True,
                )
                with self._lock:
                    run.process = process
                    if run.cancel_requested:
                        process.send_signal(signal.SIGTERM)
                assert process.stdout is not None
                for line in process.stdout:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        message = json.loads(line)
                    except ValueError:
                        message = {
                            "type": "message",
                            "time": now(),
                            "run_id": run.run_id,
                            "level": "warning",
                            "text": line[:2000],
                        }
                    if isinstance(message, dict) and message.get("type"):
                        finished = finished or message["type"] == "run_finished"
                        self._record(run, message)
                code = process.wait()
            if not finished:
                tail = _tail(stderr_path)
                self._record(
                    run,
                    {
                        "type": "run_finished",
                        "time": now(),
                        "run_id": run.run_id,
                        "status": "cancelled" if run.cancel_requested else "error",
                        "exit_code": code,
                        "counts": {},
                        "message": tail or f"qualix exited with {code}",
                    },
                )
        except Exception as exc:  # the CLI could not even start
            self._record(
                run,
                {
                    "type": "run_finished",
                    "time": now(),
                    "run_id": run.run_id,
                    "status": "error",
                    "exit_code": -1,
                    "counts": {},
                    "message": f"cannot start qualix: {exc}",
                },
            )
        finally:
            with self._lock:
                run.process = None
                self.active.pop(run.run_id, None)
                self._dispatch()
            if self.on_finished:
                self.on_finished(run)

    def _record(self, run: WebRun, message: Dict[str, Any]) -> None:
        with run.lock:
            event = {"id": len(run.events) + 1, "event": message["type"], "data": message}
            run.events.append(event)
            run.apply(message)
            try:
                with (self.directory / f"{run.run_id}.jsonl").open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(event, ensure_ascii=False) + "\n")
            except OSError:
                pass
        run.bus.publish("message", event)
        kind = message["type"]
        if kind in ("task_started", "task_finished"):
            self.bus.publish("task", dict(run.tasks.get(message["task"], {}), run_id=run.run_id))
        if kind in ("run_queued", "run_started", "run_finished"):
            self.bus.publish("run", run.summary())

    # -- persistence --------------------------------------------------------------------------
    def _save_meta(self, run: WebRun) -> None:
        meta = {
            "run_id": run.run_id,
            "request": run.request,
            "user": run.user,
            "created": run.created,
        }
        (self.directory / f"{run.run_id}.meta.json").write_text(json.dumps(meta), encoding="utf-8")

    def _load_history(self) -> None:
        for meta_path in sorted(self.directory.glob("*.meta.json"))[-500:]:
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                run = WebRun(meta["run_id"], meta["request"], meta["user"], meta["created"])
                events_path = self.directory / f"{run.run_id}.jsonl"
                if events_path.is_file():
                    for line in events_path.read_text(encoding="utf-8").splitlines():
                        event = json.loads(line)
                        run.events.append(event)
                        run.apply(event["data"])
            except (OSError, ValueError, KeyError):
                continue
            if not run.done:  # the server stopped while it ran
                self._record(
                    run,
                    {
                        "type": "run_finished",
                        "time": now(),
                        "run_id": run.run_id,
                        "status": "error",
                        "exit_code": -1,
                        "counts": {},
                        "message": "interrupted: the server restarted",
                    },
                )
            self.runs[run.run_id] = run

    # -- queries ------------------------------------------------------------------------------
    def list(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            summaries = {run_id: run.summary() for run_id, run in self.runs.items()}
        for manifest in self.manifests.load():
            run_id = manifest.get("run_id")
            if run_id and run_id not in summaries:
                summaries[run_id] = _manifest_summary(manifest)
        ordered = sorted(summaries.values(), key=lambda s: s["run_id"], reverse=True)
        return ordered[:limit]

    def detail(self, run_id: str) -> Optional[Dict[str, Any]]:
        run = self.runs.get(run_id)
        if run is not None:
            with run.lock:
                return {
                    "run": run.summary(),
                    "tasks": json.loads(json.dumps(run.tasks)),
                    "plan": list(run.plan),
                    "sinks": json.loads(json.dumps(run.sinks)),
                    "messages": list(run.messages),
                }
        for manifest in self.manifests.load():
            if manifest.get("run_id") == run_id:
                tasks = {
                    tid: _task_state(tid, entry, run_id, manifest)
                    for tid, entry in (manifest.get("tasks") or {}).items()
                }
                plan = [
                    {
                        "id": tid,
                        "component": tid.split(":", 1)[0] if ":" in tid else None,
                        "name": tid.split(":", 1)[-1],
                        "needs": [],
                        "after": [],
                        "explicit": True,
                        "reuse": False,
                    }
                    for tid in manifest.get("selection") or []
                ]
                return {
                    "run": _manifest_summary(manifest),
                    "tasks": tasks,
                    "plan": plan,
                    "sinks": {},
                    "messages": [],
                }
        return None

    def session(self) -> Dict[str, Any]:
        states: Dict[str, Dict[str, Any]] = {}
        for manifest in self.manifests.load():
            alive = manifest.get("status") != "running" or _pid_alive(manifest.get("pid"))
            for tid, entry in (manifest.get("tasks") or {}).items():
                if tid in states:
                    continue
                status = entry.get("status")
                if status in FINAL_TASK or (status == "running" and alive):
                    states[tid] = _task_state(tid, entry, manifest["run_id"], manifest)
        with self._lock:
            active = sorted((r for r in self.runs.values() if not r.done), key=lambda r: r.run_id)
            for run in active:
                with run.lock:
                    for tid, state in run.tasks.items():
                        states[tid] = dict(state)
        return {"tasks": states, "active_runs": [r.run_id for r in active]}

    def history(self, task_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        result = []
        for manifest in self.manifests.load():
            entry = (manifest.get("tasks") or {}).get(task_id)
            if entry and entry.get("status") in FINAL_TASK:
                result.append(_task_state(task_id, entry, manifest["run_id"], manifest))
                if len(result) >= limit:
                    break
        return result

    def task_state(self, run_id: str, task_id: str) -> Optional[Dict[str, Any]]:
        detail = self.detail(run_id)
        return detail["tasks"].get(task_id) if detail else None

    def counts(self) -> Dict[str, int]:
        with self._lock:
            return {"active": len(self.active), "queued": len(self.pending)}


def _task_state(
    task_id: str, entry: Dict[str, Any], run_id: str, manifest: Dict[str, Any]
) -> Dict[str, Any]:
    state = {key: value for key, value in entry.items() if key != "key"}
    state.update(task=task_id, run_id=run_id)
    if state.get("status") == "running" and manifest.get("status") not in (None, "running"):
        state["status"] = "cancelled"
    return state


def _manifest_summary(manifest: Dict[str, Any]) -> Dict[str, Any]:
    status = manifest.get("status", "running")
    if status == "running" and not _pid_alive(manifest.get("pid")):
        status = "error"
    tasks = manifest.get("tasks") or {}
    return {
        "run_id": manifest.get("run_id"),
        "status": status,
        "source": "cli",
        "user": None,
        "created": manifest.get("started"),
        "started": manifest.get("started"),
        "finished": manifest.get("finished"),
        "request": None,
        "selection": list(manifest.get("selection") or []),
        "counts": _count(tasks),
        "exit_code": None,
        "message": "interrupted" if status == "error" else "",
    }


def _tail(path: Path, lines: int = 20) -> str:
    try:
        content = path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        return ""
    return "\n".join(content[-lines:])
