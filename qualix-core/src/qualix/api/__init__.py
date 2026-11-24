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

Parsers for the shared data model derive from ``FindingsParser``, ``MetricsParser``,
``BuildDiagnosticsParser`` or ``DependencyGraphParser`` and only implement ``parse_report``;
``qualix.api.records`` builds the records.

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
    Callable,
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
    # The task's ``parse.files`` globs, resolved against ``cwd`` (e.g. to check a directory exists)
    patterns: Sequence[str] = ()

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
    # Progress messages shown to the user (e.g. "page 3/12 uploaded")
    log: Callable[[str], None] = field(default=lambda message: None, compare=False, repr=False)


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
    gate_failures: List[str] = field(default_factory=list)
    cached: bool = False
    reused_from: Optional[str] = None  # run id whose success was reused (--reuse)

    @property
    def ok(self) -> bool:
        if self.allow_failure:
            return True
        return self.status in ("success", "skipped") and not self.gate_failures


class Parser:
    """Turns report files written by a tool into records.

    ``files`` are the existing files matched by the task's ``parse.files`` globs (or
    ``default_files``), already resolved against the task's working directory.
    """

    name: ClassVar[str] = ""
    report_type: ClassVar[str] = ""
    description: ClassVar[str] = ""
    # Presentation metadata, used by 'qualix plugins --format json' and graphical front ends.
    title: ClassVar[str] = ""
    category: ClassVar[str] = ""  # e.g. test, coverage, analysis, build, publish, notify
    icon: ClassVar[str] = ""  # an icon name (Tabler icons) or a URL
    docs_url: ClassVar[str] = ""
    # Complete, valid configuration snippets a user can start from: for a parser the ``parse``
    # mapping (with ``with``), for a sink the sink mapping (with ``use``).
    examples: ClassVar[Sequence[Mapping[str, Any]]] = ()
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

    def metrics(self, data: Mapping[str, Any]) -> Optional[List[Dict[str, Any]]]:
        """Numbers stored in the generic ``report_metrics`` table:
        ``[{"name": "tests.failed", "value": 3, "subject": None}, ...]``.

        ``None`` (the default) stores every numeric value of ``data`` by its dotted path, so the
        numbers of any report type reach the database and BI tools without a schema change.
        """
        return None


class Sink:
    """Receives events. ``write`` is called once per event, serialized by the core;
    ``close`` once at the end of the run (publishers such as dashboards do their work there)."""

    name: ClassVar[str] = ""
    description: ClassVar[str] = ""
    # Presentation metadata, used by 'qualix plugins --format json' and graphical front ends.
    title: ClassVar[str] = ""
    category: ClassVar[str] = ""  # e.g. test, coverage, analysis, build, publish, notify
    icon: ClassVar[str] = ""  # an icon name (Tabler icons) or a URL
    docs_url: ClassVar[str] = ""
    # Complete, valid configuration snippets a user can start from: for a parser the ``parse``
    # mapping (with ``with``), for a sink the sink mapping (with ``use``).
    examples: ClassVar[Sequence[Mapping[str, Any]]] = ()
    Options: ClassVar[Type[BaseModel]] = Options

    def __init__(self, options: Any, ctx: RunContext) -> None:
        self.options = options
        self.ctx = ctx

    # "run": ``close`` publishes at the end of every run that produced events.
    # "manual": only with ``qualix publish`` (set per sink with ``when`` in the configuration).
    when: str = "run"
    # Private: routes the sink's progress messages, set by the runner.
    _qualix_log: Any = None

    def task_started(self, task_id: str) -> None:
        """A task is about to run (hook for notifications)."""

    def task_finished(self, outcome: TaskOutcome) -> None:
        """A task finished, whatever its status (hook for notifications)."""

    def write(self, event: Event, records: Sequence[Record]) -> None:
        pass

    def close(self, outcomes: Sequence[TaskOutcome]) -> None:
        pass


def ui(
    *,
    group: Optional[str] = None,
    order: Optional[int] = None,
    advanced: bool = False,
    widget: Optional[str] = None,
    options_from: Optional[str] = None,
    placeholder: Optional[str] = None,
    **extra: Any,
) -> Dict[str, Any]:
    """Presentation hints for an option, for front ends generating forms from the schema::

        source_root: Optional[str] = Field(default=None, description="...", format="path",
                                           json_schema_extra=ui(group="Paths", advanced=True))

    ``widget``: ``textarea``, ``code``, ``keyvalue``, ``tags`` (front ends may ignore unknown
    widgets). ``options_from``: ``tasks``, ``components``, ``sinks``, ``parsers`` or
    ``workspace-files``, to offer choices known at run time. Use the standard JSON Schema
    ``format`` for the kind of value: ``path``, ``glob``, ``duration``, ``uri``, ``regex``;
    ``SecretStr`` fields are marked ``writeOnly`` (never displayed back).
    """
    hints: Dict[str, Any] = {"x-ui-advanced": True} if advanced else {}
    for key, value in (
        ("group", group),
        ("order", order),
        ("widget", widget),
        ("options-from", options_from),
        ("placeholder", placeholder),
    ):
        if value is not None:
            hints[f"x-ui-{key}"] = value
    hints.update(extra)
    return hints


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


from qualix.api import records  # noqa: E402  (helpers building shared records)
from qualix.api.parsers import (  # noqa: E402
    BuildDiagnosticsParser,
    BuildOptions,
    DependencyGraphParser,
    FindingsOptions,
    FindingsParser,
    MetricsOptions,
    MetricsParser,
    ReportParser,
)

__all__ = [
    "API_VERSION",
    "BuildDiagnosticsParser",
    "BuildOptions",
    "DependencyGraphParser",
    "FindingsOptions",
    "FindingsParser",
    "MetricsOptions",
    "MetricsParser",
    "ReportParser",
    "records",
    "ui",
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
