"""Configuration format v3: components, tasks, templates, variables, sinks and profiles.

The whole file is validated (unknown keys are errors) and expanded into a flat list of resolved
tasks before anything runs, so ``qualix show`` displays exactly what will be executed.

Nothing here assumes a build system or a directory layout: a task is a command, an optional
working directory and optional report files to parse, each of them free-form.
"""

from __future__ import annotations

import copy
import glob
import json
import os
import re
import shlex
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Literal, Mapping, Optional, Sequence, Union

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from qualix.engine.interp import InterpolationError, interpolate

CONFIG_NAMES = ("qualix.toml", "qualix.yaml", "qualix.yml", "qualix.json")
_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")


class ConfigError(Exception):
    pass


# -- schema ---------------------------------------------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ParseSpec(BaseModel):
    """Which parser reads which report files. Every other key is a parser option."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    with_: str = Field(alias="with", description="Parser name, e.g. 'junit', 'cppcheck'")
    files: Optional[Union[str, List[str]]] = Field(
        default=None,
        description="Glob(s) of report files, relative to the task's cwd ('**' allowed). "
        "Default: the parser's default_files",
    )
    required: Optional[bool] = Field(
        default=None, description="Fail when no file matches (default: decided by the parser)"
    )
    report_type: Optional[str] = Field(default=None, description="Override the parser's type")

    @property
    def options(self) -> Dict[str, Any]:
        return dict(self.model_extra or {})

    @property
    def patterns(self) -> List[str]:
        if self.files is None:
            return []
        return [self.files] if isinstance(self.files, str) else list(self.files)


class TaskSpec(_Strict):
    description: Optional[str] = None
    run: Optional[Union[str, List[str]]] = Field(
        default=None,
        description="Command. A string runs through the shell; a list of strings runs several "
        "commands in sequence (stops at the first failure)",
    )
    argv: Optional[List[str]] = Field(
        default=None, description="Program and arguments, executed without a shell"
    )
    shell: Optional[Union[str, List[str]]] = Field(
        default=None,
        description="Shell for 'run': 'bash', 'sh', 'pwsh', 'cmd' or a full prefix such as "
        "['bash', '-euo', 'pipefail', '-c']. Default: the system shell",
    )
    cwd: Optional[str] = Field(
        default=None,
        description="Working directory (default: the component path, else the "
        "directory of the configuration file)",
    )
    env: Dict[str, str] = Field(default_factory=dict)
    timeout: Optional[Union[int, float, str]] = Field(
        default=None, description="Seconds or a duration such as '90s', '10m', '2h'"
    )
    needs: List[str] = Field(
        default_factory=list,
        description="Tasks that must succeed first: 'build' (same component), 'lib:build', "
        "'*:build'",
    )
    after: List[str] = Field(
        default_factory=list,
        description="Ordering only: run after these tasks, whatever their outcome",
    )
    ok_exit_codes: Union[List[int], Literal["any"]] = Field(
        default_factory=lambda: [0],
        description='Exit codes meaning success. "any": only the parsed reports decide (a test '
        "runner failing because tests failed still produced its report)",
    )
    allow_failure: bool = Field(
        default=False, description="A failure of this task does not fail the run"
    )
    enabled: bool = True
    tags: List[str] = Field(default_factory=list)
    parse: Optional[Union[ParseSpec, List[ParseSpec]]] = None
    out: Optional[str] = Field(
        default=None, description="Value of ${out} (default: <archive_dir>/out/<component>/<task>)"
    )
    copy_log: bool = Field(
        default=False,
        description="Also copy the command's log to ${out}/<task>.log when it ends (kept next to "
        "the task's reports; the run's own log stays in <archive_dir>/logs)",
    )
    source_dir: Optional[str] = Field(
        default=None, description="Directory whose git revision is recorded (default: cwd)"
    )
    sinks: Optional[List[str]] = Field(
        default=None, description="Restrict the sinks receiving this task's events"
    )
    cache: bool = Field(
        default=False,
        description="Skip the command when nothing changed since its last success (reports are "
        "still parsed and published). Changes are detected from 'inputs', else from git",
    )
    inputs: List[str] = Field(
        default_factory=list,
        description="Globs (relative to cwd) whose content decides whether a cached task reruns",
    )
    vars: Dict[str, Any] = Field(default_factory=dict)
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @property
    def parse_specs(self) -> List[ParseSpec]:
        if self.parse is None:
            return []
        return self.parse if isinstance(self.parse, list) else [self.parse]


TaskEntry = Union[Dict[str, Any], bool, None]


class TemplateSpec(_Strict):
    description: Optional[str] = None
    use: Union[str, List[str]] = Field(default_factory=list, description="Templates extended")
    vars: Dict[str, Any] = Field(default_factory=dict)
    tasks: Dict[str, TaskEntry] = Field(default_factory=dict)


class ComponentSpec(_Strict):
    description: Optional[str] = None
    path: Optional[str] = Field(default=None, description="Component root (relative to the config)")
    use: Union[str, List[str]] = Field(default_factory=list, description="Templates applied")
    vars: Dict[str, Any] = Field(default_factory=dict)
    env: Dict[str, str] = Field(default_factory=dict, description="Added to every task's env")
    tags: List[str] = Field(default_factory=list, description="Added to every task's tags")
    metadata: Dict[str, Any] = Field(default_factory=dict)
    tasks: Dict[str, TaskEntry] = Field(
        default_factory=dict,
        description="Tasks, or overrides of template tasks (false removes one)",
    )
    sequential: bool = Field(
        default=True, description="Tasks run in declaration order (besides their 'needs')"
    )
    enabled: bool = True


class SinkSpec(BaseModel):
    """A destination for events. Every key besides these is a sink option."""

    model_config = ConfigDict(extra="allow")

    use: Optional[str] = Field(default=None, description="Sink type (default: the entry's name)")
    enabled: bool = True
    when: Literal["run", "manual"] = Field(
        default="run",
        description="'run': publish at the end of every run that produced events; 'manual': "
        "only with 'qualix publish'",
    )

    @property
    def options(self) -> Dict[str, Any]:
        return dict(self.model_extra or {})


class GateSpec(_Strict):
    """A quality gate: a number of an event's data compared with a limit or with the previous
    event of the same component/module."""

    name: Optional[str] = None
    report_type: str = Field(description="Events checked, e.g. 'coverage', 'unit_test'")
    metric: str = Field(
        description="Dotted path in the event data, e.g. 'summary.line_percent', "
        "'tests.failed', 'findings_summary.error'"
    )
    min: Optional[float] = None
    max: Optional[float] = None
    max_increase: Optional[float] = Field(
        default=None, description="Largest allowed increase over the previous event (regression)"
    )
    max_decrease: Optional[float] = Field(
        default=None, description="Largest allowed decrease from the previous event"
    )
    tasks: List[str] = Field(default_factory=lambda: ["*"], description="Task id globs checked")
    level: Literal["error", "warning"] = Field(
        default="error", description="'warning' reports without failing the run"
    )

    @property
    def label(self) -> str:
        return self.name or f"{self.report_type}.{self.metric}"


class HooksSpec(_Strict):
    """Commands run by the core (environment: QUALIX_PROJECT, QUALIX_RUN_ID, QUALIX_TASK,
    QUALIX_STATUS, QUALIX_MESSAGE, QUALIX_FAILED, QUALIX_SUMMARY). Their failures only warn."""

    on_task_end: Optional[Union[str, List[str]]] = None
    on_task_failed: Optional[Union[str, List[str]]] = None
    on_run_end: Optional[Union[str, List[str]]] = None
    timeout: Optional[Union[int, float, str]] = "5m"


class ProjectSpec(_Strict):
    schema_: Optional[str] = Field(
        default=None, alias="$schema", description="JSON Schema for editors (qualix schema)"
    )
    project: str = Field(description="Project name stored in every event")
    description: Optional[str] = None
    version: Optional[Union[str, int]] = Field(default=None, description="Config format version")
    plugins: List[str] = Field(
        default_factory=list,
        description="Plugin modules ('qualix_junit') or local files ('tools/my_parser.py')",
    )
    autoload_plugins: bool = Field(
        default=True, description="Also load every installed 'qualix.plugins' entry point"
    )
    include: List[str] = Field(default_factory=list, description="Other config files (globs)")
    env_file: Optional[Union[str, List[str]]] = Field(
        default=".env", description="Loaded into the environment if present (never overrides)"
    )
    vars: Dict[str, Any] = Field(default_factory=dict)
    defaults: Dict[str, Any] = Field(default_factory=dict, description="Applied to every task")
    templates: Dict[str, TemplateSpec] = Field(default_factory=dict)
    components: Dict[str, ComponentSpec] = Field(default_factory=dict)
    tasks: Dict[str, TaskEntry] = Field(
        default_factory=dict, description="Tasks that belong to no component"
    )
    sinks: Dict[str, SinkSpec] = Field(default_factory=dict)
    profiles: Dict[str, Dict[str, Any]] = Field(
        default_factory=dict, description="Overlays selected with --profile"
    )
    gates: List[GateSpec] = Field(default_factory=list, description="Quality gates")
    hooks: HooksSpec = Field(default_factory=HooksSpec)
    jobs: int = Field(default=1, ge=1, description="Tasks run at the same time")
    archive_dir: str = Field(
        default=".qualix", description="Logs, ${out} directories and raw report snapshots"
    )

    @field_validator("components", "templates", "tasks", "sinks")
    @classmethod
    def valid_names(cls, value: Dict[str, Any]) -> Dict[str, Any]:
        for name in value:
            if not _NAME.match(name):
                raise ValueError(f"'{name}': use letters, digits, '_', '-' and '.' only")
        return value


# -- resolved model -------------------------------------------------------------------------------


@dataclass
class Task:
    """A fully expanded task: every variable resolved, every path absolute."""

    id: str
    name: str
    component: Optional[str]
    spec: TaskSpec
    cwd: Path
    out: Path
    timeout: Optional[float]
    command: Optional[List[List[str]]]  # argv lists run in sequence; None: nothing to execute
    shell_commands: List[str] = field(default_factory=list)  # for display
    needs: List[str] = field(default_factory=list)
    after: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    # Where each field of the task was set: "defaults", "template:<name>", "component:<name>",
    # "tasks" (project-level task). Profiles are merged before, so they are not distinguished.
    sources: Dict[str, str] = field(default_factory=dict)

    @property
    def tags(self) -> List[str]:
        return self.spec.tags

    @property
    def enabled(self) -> bool:
        return self.spec.enabled


@dataclass
class Project:
    name: str
    spec: ProjectSpec
    config_path: Path
    config_dir: Path
    archive_dir: Path
    tasks: Dict[str, Task]
    profiles: List[str]
    sinks: Dict[str, SinkSpec]

    @property
    def jobs(self) -> int:
        return self.spec.jobs


# -- reading --------------------------------------------------------------------------------------


def find_config(start: Optional[str] = None) -> Path:
    """The config file given, else the first qualix.{toml,yaml,yml,json} in the current
    directory or its parents."""
    if start:
        path = Path(start)
        if not path.is_file():
            raise ConfigError(f"Configuration file not found: {start}")
        return path
    directory = Path.cwd()
    for candidate in [directory, *directory.parents]:
        for name in CONFIG_NAMES:
            if (candidate / name).is_file():
                return candidate / name
    raise ConfigError(
        f"No configuration found ({', '.join(CONFIG_NAMES)}). Create one with 'qualix init'."
    )


def read_file(path: Path) -> Dict[str, Any]:
    suffix = path.suffix.lower()
    text = path.read_text(encoding="utf-8")
    try:
        if suffix == ".toml":
            if sys.version_info >= (3, 11):
                import tomllib
            else:  # Python < 3.11
                import tomli as tomllib
            data = tomllib.loads(text)
        elif suffix in (".yaml", ".yml"):
            import yaml

            data = yaml.safe_load(text) or {}
        elif suffix == ".json":
            data = json.loads(text)
        else:
            raise ConfigError(f"{path}: unsupported format (use .toml, .yaml or .json)")
    except ConfigError:
        raise
    except Exception as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: the top level must be a table/mapping")
    return data


def is_legacy(data: Mapping[str, Any]) -> bool:
    """Format v2 (``repository`` + ``subprojects``/``actions``/``plugins``)."""
    return "project" not in data and (
        "repository" in data or "subprojects" in data or "actions" in data
    )


def deep_merge(base: Any, overlay: Any) -> Any:
    """Tables merge key by key; any other value (lists included) is replaced."""
    if isinstance(base, dict) and isinstance(overlay, dict):
        merged = dict(base)
        for key, value in overlay.items():
            merged[key] = deep_merge(base[key], value) if key in base else copy.deepcopy(value)
        return merged
    return copy.deepcopy(overlay)


def _read_with_includes(path: Path, seen: Optional[set] = None) -> Dict[str, Any]:
    seen = set() if seen is None else seen
    resolved = path.resolve()
    if resolved in seen:
        raise ConfigError(f"{path}: included twice (include cycle?)")
    seen.add(resolved)
    data = read_file(path)
    merged: Dict[str, Any] = {}
    for pattern in data.get("include") or []:
        matches = sorted(glob.glob(str(path.parent / pattern), recursive=True))
        if not matches and not glob.has_magic(pattern):
            raise ConfigError(f"{path}: included file not found: {pattern}")
        for match in matches:
            merged = deep_merge(merged, _read_with_includes(Path(match), seen))
    data = deep_merge(merged, data)
    data.pop("include", None)
    return data


def load_raw(path: Path, profiles: Sequence[str] = ()) -> Dict[str, Any]:
    """The merged configuration (includes and profiles applied), not yet validated."""
    data = _read_with_includes(path)
    available = data.get("profiles") or {}
    for profile in profiles:
        if profile not in available:
            known = ", ".join(sorted(available)) or "none defined"
            raise ConfigError(f"Unknown profile '{profile}' ({known})")
        data = deep_merge(data, available[profile])
    return data


def _load_env_files(spec: ProjectSpec, config_dir: Path) -> None:
    files = spec.env_file
    if not files:
        return
    from dotenv import load_dotenv

    for name in [files] if isinstance(files, str) else files:
        candidate = config_dir / name
        if candidate.is_file():
            load_dotenv(candidate, override=False)


def validate_spec(data: Dict[str, Any], source: Path) -> ProjectSpec:
    try:
        return ProjectSpec.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(format_validation_error(exc, str(source))) from None


def format_validation_error(exc: ValidationError, where: str) -> str:
    lines = [f"{where}: invalid configuration"]
    for error in exc.errors():
        location = ".".join(
            str(part) for part in error["loc"] if not str(part).startswith("function")
        )
        message = error["msg"]
        if error["type"] == "extra_forbidden":
            message = "unknown key (typo?)"
        lines.append(f"  - {location}: {message}")
    return "\n".join(lines)


# -- expansion ------------------------------------------------------------------------------------


def parse_duration(value: Union[int, float, str, None]) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(ms|s|m|h)?\s*", value)
    if not match:
        raise ConfigError(f"Invalid duration '{value}' (examples: 90, '90s', '10m', '2h')")
    number, unit = float(match.group(1)), match.group(2) or "s"
    return number * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[unit]


def shell_prefix(shell: Union[str, List[str], None]) -> Optional[List[str]]:
    """argv prefix running a command string with ``shell``; None means the system shell."""
    if shell is None:
        return None
    if isinstance(shell, list):
        return list(shell)
    parts = shlex.split(shell)
    if len(parts) > 1:
        return parts
    flag = {"pwsh": "-Command", "powershell": "-Command", "cmd": "/c"}.get(
        Path(parts[0]).stem.lower(), "-c"
    )
    return [parts[0], flag]


def _system_shell() -> List[str]:
    if os.name == "nt":
        return [os.environ.get("COMSPEC", "cmd.exe"), "/c"]
    return ["/bin/sh", "-c"]


def _resolve_templates(
    names: Union[str, List[str]], templates: Mapping[str, TemplateSpec], chain: Sequence[str] = ()
) -> List[TemplateSpec]:
    names = [names] if isinstance(names, str) else list(names)
    ordered: List[TemplateSpec] = []
    for name in names:
        if name in chain:
            raise ConfigError(f"Template cycle: {' -> '.join([*chain, name])}")
        if name not in templates:
            known = ", ".join(sorted(templates)) or "none"
            raise ConfigError(f"Unknown template '{name}' (available: {known})")
        template = templates[name]
        ordered.extend(_resolve_templates(template.use, templates, [*chain, name]))
        ordered.append(template)
    return ordered


def _template_names(
    names: Union[str, List[str]], templates: Mapping[str, TemplateSpec], chain: Sequence[str] = ()
) -> List[str]:
    """Names in the order ``_resolve_templates`` applies them."""
    names = [names] if isinstance(names, str) else list(names)
    ordered: List[str] = []
    for name in names:
        if name in templates and name not in chain:
            ordered.extend(_template_names(templates[name].use, templates, [*chain, name]))
            ordered.append(name)
    return ordered


def _sources(
    task_name: str, layers, layer_names, defaults, component, component_name
) -> Dict[str, str]:
    sources: Dict[str, str] = dict.fromkeys(defaults, "defaults")
    for layer, name in zip(layers, layer_names):
        entry = layer.get(task_name, None) if task_name in layer else ...
        if entry is ...:
            continue
        if entry is False or entry is None:
            sources = dict.fromkeys(defaults, "defaults")
        elif isinstance(entry, dict):
            sources.update(dict.fromkeys(entry, name))
    if component is not None:
        for key in ("env", "tags", "metadata"):
            if getattr(component, key):
                origin = f"component:{component_name}"
                sources[key] = (
                    origin
                    if key not in sources or sources[key] == origin
                    else f"{sources[key]} + {origin}"
                )
    return sources


def included_files(path: Path) -> List[Path]:
    """The configuration file and every file it includes (recursively), existing ones only."""
    found: List[Path] = []

    def visit(current: Path) -> None:
        resolved = current.resolve()
        if resolved in found or not resolved.is_file():
            return
        found.append(resolved)
        try:
            data = read_file(resolved)
        except ConfigError:
            return
        for pattern in data.get("include") or []:
            for match in sorted(glob.glob(str(resolved.parent / pattern), recursive=True)):
                visit(Path(match))

    visit(path)
    return found


def _merge_tasks(layers: Sequence[Mapping[str, TaskEntry]]) -> Dict[str, Dict[str, Any]]:
    tasks: Dict[str, Dict[str, Any]] = {}
    for layer in layers:
        for name, entry in layer.items():
            if entry is False or entry is None:
                tasks.pop(name, None)
            elif entry is True:
                tasks.setdefault(name, {})
            else:
                tasks[name] = deep_merge(tasks.get(name, {}), entry)
    return tasks


def _abs(path: str, base: Path) -> Path:
    candidate = Path(path).expanduser()
    return (candidate if candidate.is_absolute() else base / candidate).resolve()


def expand(
    spec: ProjectSpec,
    config_path: Path,
    profiles: Sequence[str] = (),
    plugin_templates: Optional[Mapping[str, Mapping[str, Any]]] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> Project:
    config_dir = config_path.resolve().parent
    archive_dir = _abs(spec.archive_dir, config_dir)
    templates: Dict[str, TemplateSpec] = {}
    for name, raw in (plugin_templates or {}).items():
        templates[name] = TemplateSpec.model_validate(raw)
    templates.update(spec.templates)

    base_scope = {
        "project": spec.project,
        "config_dir": str(config_dir),
        "archive_dir": str(archive_dir),
        "python": sys.executable,
    }

    groups: List[tuple] = [(None, None, spec.tasks, [], [])]
    for name, component in spec.components.items():
        if component.enabled:
            groups.append(
                (
                    name,
                    component,
                    component.tasks,
                    _resolve_templates(component.use, templates),
                    _template_names(component.use, templates),
                )
            )

    tasks: Dict[str, Task] = {}
    order: Dict[Optional[str], List[str]] = {}
    for component_name, component, own_tasks, used, used_names in groups:
        layers = [t.tasks for t in used] + [own_tasks]
        layer_names = [f"template:{n}" for n in used_names] + [
            f"component:{component_name}" if component_name else "tasks"
        ]
        variables: Dict[str, Any] = dict(spec.vars)
        for template in used:
            variables.update(template.vars)
        scope = dict(base_scope)
        root = config_dir
        if component is not None:
            variables.update(component.vars)
            scope["component.name"] = component_name
            where = f"components.{component_name}"
            component_path = interpolate(
                component.path or ".", {**scope, "vars": variables}, environ, f"{where}.path"
            )
            root = _abs(component_path, config_dir)
            scope["component.path"] = str(root)
        for task_name, raw in _merge_tasks(layers).items():
            task_id = f"{component_name}:{task_name}" if component_name else task_name
            where = f"{task_id}"
            raw = deep_merge(spec.defaults, raw)
            if component is not None:
                raw["env"] = {**component.env, **(raw.get("env") or {})}
                raw["tags"] = list(dict.fromkeys([*(raw.get("tags") or []), *component.tags]))
                raw["metadata"] = {**component.metadata, **(raw.get("metadata") or {})}
            task_vars = {**variables, **(raw.get("vars") or {})}
            task_scope: Dict[str, Any] = {
                **scope,
                "vars": task_vars,
                "task.name": task_name,
                "task.id": task_id,
            }
            try:
                out_value = raw.get("out") or str(
                    archive_dir / "out" / (component_name or "_") / task_name
                )
                task_scope["out"] = str(
                    _abs(interpolate(out_value, task_scope, environ, where), root)
                )
                raw.pop("vars", None)
                resolved = interpolate(raw, task_scope, environ, where)
            except InterpolationError as exc:
                raise ConfigError(str(exc)) from None
            try:
                task_spec = TaskSpec.model_validate({**resolved, "vars": task_vars})
            except ValidationError as exc:
                raise ConfigError(format_validation_error(exc, f"task '{task_id}'")) from None
            tasks[task_id] = _build_task(
                task_id, task_name, component_name, task_spec, root, Path(task_scope["out"])
            )
            tasks[task_id].sources = _sources(
                task_name, layers, layer_names, spec.defaults, component, component_name
            )
            order.setdefault(component_name, []).append(task_id)

    _resolve_dependencies(tasks, order, spec)
    return Project(
        name=spec.project,
        spec=spec,
        config_path=config_path,
        config_dir=config_dir,
        archive_dir=archive_dir,
        tasks=tasks,
        profiles=list(profiles),
        sinks={name: sink for name, sink in spec.sinks.items() if sink.enabled},
    )


def _build_task(
    task_id: str, name: str, component: Optional[str], spec: TaskSpec, root: Path, out: Path
) -> Task:
    if spec.run is not None and spec.argv is not None:
        raise ConfigError(f"task '{task_id}': use either 'run' or 'argv', not both")
    commands: Optional[List[List[str]]] = None
    display: List[str] = []
    if spec.argv is not None:
        commands = [list(spec.argv)]
        display = [shlex.join(spec.argv)]
    elif spec.run is not None:
        lines = [spec.run] if isinstance(spec.run, str) else list(spec.run)
        prefix = shell_prefix(spec.shell) or _system_shell()
        commands = [prefix + [line] for line in lines if line.strip()]
        display = [line for line in lines if line.strip()]
        commands = commands or None
    if commands is None and not spec.parse_specs:
        raise ConfigError(f"task '{task_id}': nothing to do (set 'run', 'argv' or 'parse')")
    return Task(
        id=task_id,
        name=name,
        component=component,
        spec=spec,
        cwd=_abs(spec.cwd, root) if spec.cwd else root,
        out=out,
        timeout=parse_duration(spec.timeout),
        command=commands,
        shell_commands=display,
        metadata=dict(spec.metadata),
    )


def _match(
    reference: str, component: Optional[str], tasks: Mapping[str, Task], where: str
) -> List[str]:
    from fnmatch import fnmatchcase

    if any(char in reference for char in "*?["):
        found = [task_id for task_id in tasks if fnmatchcase(task_id, reference)]
        return [task_id for task_id in found if task_id != where]
    candidates = [f"{component}:{reference}", reference] if component else [reference]
    for candidate in candidates:
        if candidate in tasks:
            return [candidate]
    raise ConfigError(f"task '{where}': unknown task '{reference}' in needs/after")


def _resolve_dependencies(
    tasks: Dict[str, Task], order: Mapping[Optional[str], List[str]], spec: ProjectSpec
) -> None:
    for task in tasks.values():
        task.needs = list(
            dict.fromkeys(
                dep
                for ref in task.spec.needs
                for dep in _match(ref, task.component, tasks, task.id)
            )
        )
        task.after = list(
            dict.fromkeys(
                dep
                for ref in task.spec.after
                for dep in _match(ref, task.component, tasks, task.id)
            )
        )
    for component, ids in order.items():
        if component is not None and spec.components[component].sequential:
            for previous, current in zip(ids, ids[1:]):
                # Declaration order never overrides an explicit dependency in the other direction
                if previous not in tasks[current].needs and not _reaches(tasks, previous, current):
                    tasks[current].after.append(previous)
    _check_cycles(tasks)


def _reaches(tasks: Mapping[str, Task], start: str, target: str) -> bool:
    stack, seen = [start], set()
    while stack:
        task_id = stack.pop()
        if task_id == target:
            return True
        if task_id not in seen:
            seen.add(task_id)
            stack.extend(tasks[task_id].needs + tasks[task_id].after)
    return False


def _check_cycles(tasks: Mapping[str, Task]) -> None:
    state: Dict[str, int] = {}

    def visit(task_id: str, path: List[str]) -> None:
        if state.get(task_id) == 2:
            return
        if state.get(task_id) == 1:
            cycle = path[path.index(task_id) :] + [task_id]
            raise ConfigError(f"Dependency cycle: {' -> '.join(cycle)}")
        state[task_id] = 1
        for dep in tasks[task_id].needs + tasks[task_id].after:
            visit(dep, path + [task_id])
        state[task_id] = 2

    for task_id in tasks:
        visit(task_id, [])


def load_project(
    path: Path,
    profiles: Sequence[str] = (),
    plugin_templates: Optional[Mapping[str, Mapping[str, Any]]] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> Project:
    """Read, validate and expand a v3 configuration (see ``qualix.engine.open_project`` to also
    load its plugins)."""
    spec = load_spec(path, profiles)
    return expand(spec, path, profiles, plugin_templates, environ)


def load_spec(path: Path, profiles: Sequence[str] = ()) -> ProjectSpec:
    data = load_raw(path, profiles)
    if is_legacy(data):
        raise ConfigError(
            f"{path} uses the previous format (repository/subprojects). "
            f"Convert it with: qualix migrate {path}"
        )
    spec = validate_spec(data, path)
    _load_env_files(spec, path.resolve().parent)
    return spec
