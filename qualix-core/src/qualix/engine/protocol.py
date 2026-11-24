"""Machine-readable output of the CLI: the contract with front ends (web UI, CI, IDEs).

``qualix run --format jsonl`` writes one JSON object per line on stdout, nothing else. Every
message has ``type``, ``time`` (UTC ISO 8601) and ``run_id``; ``run_started`` also carries
``protocol_version``. Read commands (``graph``, ``list``, ``show``, ``check``, ``plugins``) print
one JSON document with ``--format json``, carrying ``protocol_version`` too.

Compatibility: new message types and fields may be added in the same protocol version (readers
ignore what they do not know); renaming or removing anything increases ``PROTOCOL_VERSION``.
The JSON Schema is printed by ``qualix schema --protocol``.
"""

from __future__ import annotations

import json
import sys
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional, Sequence, TextIO, Union

from pydantic import BaseModel, ConfigDict, Field

from qualix.engine.run import Reporter

PROTOCOL_VERSION = 1

TaskStatus = Literal["success", "failed", "error", "blocked", "skipped"]


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


class _Message(BaseModel):
    model_config = ConfigDict(extra="allow")

    time: str = Field(description="UTC, ISO 8601")
    run_id: str


class PlannedTask(BaseModel):
    id: str
    component: Optional[str] = None
    name: str
    needs: List[str] = Field(default_factory=list)
    after: List[str] = Field(default_factory=list)
    explicit: bool = Field(description="Selected by the user (not only added as a dependency)")
    reuse: bool = Field(description="May be reused from an earlier successful run")


class RunStarted(_Message):
    type: Literal["run_started"] = "run_started"
    protocol_version: int = PROTOCOL_VERSION
    project: str
    config: str = Field(description="Configuration file")
    archive_dir: str
    log_dir: str
    jobs: int
    mode: str = Field(description="deps, only or downstream")
    execute: bool = Field(description="False for 'qualix parse' (commands are not run)")
    profiles: List[str] = Field(default_factory=list)
    tasks: List[PlannedTask] = Field(description="The plan, in a valid execution order")


class TaskStarted(_Message):
    type: Literal["task_started"] = "task_started"
    task: str
    log: Optional[str] = Field(default=None, description="Log file (written while running)")


class TaskFinished(_Message):
    type: Literal["task_finished"] = "task_finished"
    task: str
    status: TaskStatus
    ok: bool = Field(description="Counts as passed for the run (allow_failure considered)")
    exit_code: Optional[int] = None
    duration_sec: float = 0.0
    records: int = 0
    events: int = 0
    message: str = ""
    log: Optional[str] = None
    gate_failures: List[str] = Field(default_factory=list)
    cached: bool = False
    reused_from: Optional[str] = None
    allow_failure: bool = False


class SinkStarted(_Message):
    type: Literal["sink_started"] = "sink_started"
    sink: str


class SinkProgress(_Message):
    type: Literal["sink_progress"] = "sink_progress"
    sink: str
    message: str


class SinkFinished(_Message):
    type: Literal["sink_finished"] = "sink_finished"
    sink: str
    duration_sec: float
    error: Optional[str] = None


class Log(_Message):
    type: Literal["message"] = "message"
    level: Literal["info", "warning", "error"]
    text: str
    task: Optional[str] = None


class RunFinished(_Message):
    type: Literal["run_finished"] = "run_finished"
    status: Literal["success", "failed", "error", "cancelled"]
    exit_code: int
    counts: Dict[str, int] = Field(default_factory=dict, description="Tasks per status")
    message: str = ""


Message = Union[
    RunStarted, TaskStarted, TaskFinished, SinkStarted, SinkProgress, SinkFinished, Log, RunFinished
]


class ProtocolMessage(BaseModel):
    """One line of ``qualix run --format jsonl``."""

    message: Message = Field(discriminator="type")


def protocol_schema() -> Dict[str, Any]:
    schema = ProtocolMessage.model_json_schema()
    message = schema["properties"]["message"]
    message.update({"$defs": schema.get("$defs", {})})
    message["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    message["title"] = f"Qualix CLI protocol v{PROTOCOL_VERSION} message"
    return message


class JsonlWriter:
    """Writes protocol messages, one per line, flushed immediately (thread safe)."""

    def __init__(self, run_id: str, stream: Optional[TextIO] = None) -> None:
        self.run_id = run_id
        self.stream = stream or sys.stdout
        self._lock = threading.Lock()

    def emit(self, model: type, **fields: Any) -> None:
        message = model(time=now(), run_id=self.run_id, **fields)
        line = json.dumps(message.model_dump(mode="json"), ensure_ascii=False)
        with self._lock:
            self.stream.write(line + "\n")
            self.stream.flush()


def outcome_fields(outcome: Any) -> Dict[str, Any]:
    return {
        "task": outcome.id,
        "status": outcome.status,
        "ok": outcome.ok,
        "exit_code": outcome.exit_code,
        "duration_sec": outcome.duration_sec,
        "records": outcome.records,
        "events": outcome.events,
        "message": outcome.message,
        "log": outcome.log,
        "gate_failures": list(outcome.gate_failures),
        "cached": outcome.cached,
        "reused_from": outcome.reused_from,
        "allow_failure": outcome.allow_failure,
    }


def counts(outcomes: Sequence[Any]) -> Dict[str, int]:
    result: Dict[str, int] = {}
    for outcome in outcomes:
        result[outcome.status] = result.get(outcome.status, 0) + 1
    return result


def document(kind: str, **content: Any) -> str:
    """A read command's JSON document."""
    return json.dumps(
        {"protocol_version": PROTOCOL_VERSION, "kind": kind, **content},
        indent=2,
        ensure_ascii=False,
        default=str,
    )


class JsonlReporter(Reporter):
    """A run reporter writing protocol messages."""

    def __init__(self, writer: JsonlWriter) -> None:
        self.writer = writer

    def task_started(self, task: Any, log: Optional[str] = None) -> None:
        self.writer.emit(TaskStarted, task=task.id, log=log)

    def task_finished(self, task: Any, outcome: Any, tail: Sequence[str]) -> None:
        self.writer.emit(TaskFinished, **outcome_fields(outcome))

    def sink_started(self, name: str) -> None:
        self.writer.emit(SinkStarted, sink=name)

    def sink_message(self, name: str, message: str) -> None:
        self.writer.emit(SinkProgress, sink=name, message=message)

    def sink_finished(self, name: str, seconds: float, error: Optional[str]) -> None:
        self.writer.emit(SinkFinished, sink=name, duration_sec=round(seconds, 3), error=error)

    def message(self, text: str) -> None:
        self.writer.emit(Log, level="warning", text=text)
