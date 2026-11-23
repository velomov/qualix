"""Qualix public plugin API.

This is the only module a plugin needs to import. A plugin is a Python module (installed package,
or a local ``.py`` file listed in ``plugins``) exposing ``setup(app)``::

    from qualix.api import Context, Options, Parser, QualixApp

    class MyToolOptions(Options):
        strict: bool = False

    class MyToolParser(Parser):
        name = "mytool"
        report_type = "static_analysis"
        Options = MyToolOptions
        default_files = ["mytool-report.json"]

        def parse(self, files, options, ctx):
            return [...]  # records, see qualix.reports.* helpers

    def setup(app: QualixApp):
        app.add_parser(MyToolParser)
        return {"version": "1.0", "api_version": 1}

Plugins never run commands (the core executes every task's ``run``) and never touch storage
(sinks receive the events). They only turn report files into records (``Parser``), records into
an event summary (``ReportType``) or events into some destination (``Sink``). Plugins may also
contribute reusable task templates (``app.add_template``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import (
    Any,
    ClassVar,
    Dict,
    List,
    Mapping,
    Optional,
    Sequence,
    Type,
)

from pydantic import BaseModel, ConfigDict

API_VERSION = 1

Record = Dict[str, Any]
Event = Dict[str, Any]


class Options(BaseModel):
    """Base class for plugin options. Unknown keys are errors, so typos are reported."""

    model_config = ConfigDict(extra="forbid")


class AnyOptions(BaseModel):
    """Options accepted verbatim (used for plugins without a declared schema)."""

    model_config = ConfigDict(extra="allow")


@dataclass(frozen=True)
class Context:
    """What a parser knows about the task whose reports it reads."""

    project: str
    component: Optional[str]
    task: str
    task_id: str
    cwd: Path
    config_dir: Path
    out: Optional[Path] = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    git: Optional[Mapping[str, Any]] = None

    def resolve(self, path: str) -> Path:
        """``path`` relative to the task's working directory."""
        candidate = Path(path).expanduser()
        return candidate if candidate.is_absolute() else self.cwd / candidate


@dataclass(frozen=True)
class RunContext:
    """What a sink knows about the run."""

    project: str
    config_dir: Path
    archive_dir: Path
    run_id: str
    profiles: Sequence[str] = ()
    # Targets of the configured report stores, so a sink can read what the run wrote
    stores: Sequence[str] = ()
    # True for 'qualix publish': no task ran, ``close`` is asked to publish anyway
    publish_only: bool = False


@dataclass
class TaskOutcome:
    """Result of one task, handed to ``Sink.close``."""

    id: str
    component: Optional[str]
    task: str
    status: str  # success | failed | error | skipped | blocked
    exit_code: Optional[int] = None
    duration_sec: float = 0.0
    records: int = 0
    events: int = 0
    message: str = ""
    log: Optional[str] = None
    allow_failure: bool = False

    @property
    def ok(self) -> bool:
        return self.status in ("success", "skipped") or self.allow_failure


class Parser:
    """Turns report files written by a tool into records.

    ``files`` are the existing files matched by the task's ``parse.files`` globs (or
    ``default_files``), already resolved against the task's working directory.
    """

    name: ClassVar[str] = ""
    report_type: ClassVar[str] = ""
    description: ClassVar[str] = ""
    Options: ClassVar[Type[BaseModel]] = Options
    default_files: ClassVar[Sequence[str]] = ()
    # No matching file is an error unless the parser (or the task) says otherwise
    files_required: ClassVar[bool] = True

    def parse(self, files: List[Path], options: Any, ctx: Context) -> List[Record]:
        raise NotImplementedError


class ReportType:
    """Owns the summary (``event["data"]``) of one kind of report."""

    name: ClassVar[str] = ""
    description: ClassVar[str] = ""

    def summarize(self, records: Sequence[Record]) -> Dict[str, Any]:
        return {"raw_count": len(records)}

    def tool(self, data: Mapping[str, Any], default: str) -> str:
        """The ``tool`` column of the event (e.g. the analyzer named in the data)."""
        return default


class Sink:
    """Receives events. ``write`` is called once per event, serialized by the core;
    ``close`` once at the end of the run (publishers such as dashboards do their work there)."""

    name: ClassVar[str] = ""
    description: ClassVar[str] = ""
    Options: ClassVar[Type[BaseModel]] = Options

    def __init__(self, options: Any, ctx: RunContext) -> None:
        self.options = options
        self.ctx = ctx

    def write(self, event: Event, records: Sequence[Record]) -> None:
        pass

    def close(self, outcomes: Sequence[TaskOutcome]) -> None:
        pass


class PluginError(Exception):
    pass


class QualixApp:
    """Registry handed to ``setup(app)``."""

    def __init__(self) -> None:
        self.parsers: Dict[str, Type[Parser]] = {}
        self.report_types: Dict[str, ReportType] = {}
        self.sinks: Dict[str, Type[Sink]] = {}
        self.templates: Dict[str, Dict[str, Any]] = {}
        self.plugins: Dict[str, Dict[str, Any]] = {}
        # Classes registered through the pre-API ``register_action``; adapted lazily
        self.legacy_actions: Dict[str, type] = {}
        self._current: Optional[str] = None

    # -- registration -------------------------------------------------------------------------
    def add_parser(self, parser: Type[Parser], name: Optional[str] = None) -> None:
        key = name or parser.name
        if not key:
            raise PluginError(f"{parser.__name__} has no name")
        self.parsers[key] = parser

    def add_report_type(self, report_type: Any) -> None:
        instance = report_type() if isinstance(report_type, type) else report_type
        if not instance.name:
            raise PluginError(f"{type(instance).__name__} has no name")
        self.report_types[instance.name] = instance

    def add_sink(self, sink: Type[Sink], name: Optional[str] = None) -> None:
        key = name or sink.name
        if not key:
            raise PluginError(f"{sink.__name__} has no name")
        self.sinks[key] = sink

    def add_template(self, name: str, template: Mapping[str, Any]) -> None:
        """A reusable set of tasks, used by components with ``use = "<name>"``."""
        self.templates[name] = dict(template)

    # -- lookup -------------------------------------------------------------------------------
    def parser(self, name: str) -> Type[Parser]:
        for key in (name, f"{name}:parse"):
            if key in self.parsers:
                return self.parsers[key]
        known = ", ".join(sorted(self.parsers)) or "none"
        raise PluginError(f"Unknown parser '{name}' (available: {known}). Is its plugin listed?")

    def sink(self, name: str) -> Type[Sink]:
        if name not in self.sinks:
            known = ", ".join(sorted(self.sinks)) or "none"
            raise PluginError(f"Unknown sink '{name}' (available: {known})")
        return self.sinks[name]

    def report_type(self, name: str) -> ReportType:
        return self.report_types.get(name) or ReportType()

    # -- pre-API compatibility (``setup(registry)`` of existing extensions) --------------------
    def register(self, extension_type: str, extension_class: type) -> None:
        """Old single-class registration; superseded by ``register_action``."""

    def register_action(self, extension: str, action: str, handler_class: type,
                        config_schema: Optional[type] = None) -> None:
        self.legacy_actions[f"{extension}:{action}"] = handler_class


__all__ = [
    "API_VERSION",
    "AnyOptions",
    "Context",
    "Event",
    "Options",
    "Parser",
    "PluginError",
    "QualixApp",
    "Record",
    "ReportType",
    "RunContext",
    "Sink",
    "TaskOutcome",
]
