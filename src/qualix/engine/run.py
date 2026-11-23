"""Task scheduling and the collect → parse → summarize → sinks pipeline."""

from __future__ import annotations

import glob
import hashlib
import json
import threading
import uuid
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from pydantic import ValidationError

from qualix.api import Context, Event, PluginError, QualixApp, RunContext, Sink, TaskOutcome
from qualix.engine.config import ConfigError, Project, Task, format_validation_error
from qualix.engine.executor import ExecResult, execute, kill_all
from qualix.engine.interp import InterpolationError, interpolate

EVENT_SCHEMA_VERSION = "1.0"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


# -- selection ------------------------------------------------------------------------------------

def select(project: Project, selectors: Sequence[str] = (), tags: Sequence[str] = (),
           with_deps: bool = True) -> List[str]:
    """Task ids to run, in a valid execution order.

    A selector is a task id or glob (``lib:test``, ``*:coverage``), a component name (all its
    tasks) or a task name (that task in every component). Tags filter with OR logic. With
    ``with_deps`` the ``needs`` of selected tasks are added (like make/VS Code tasks).
    """
    tasks = project.tasks
    chosen: Set[str] = set()
    for selector in selectors or ["*"]:
        matched = {task_id for task_id in tasks if fnmatchcase(task_id, selector)}
        matched |= {task_id for task_id, task in tasks.items()
                    if task.component == selector or fnmatchcase(task.name, selector)}
        if not matched:
            raise ConfigError(f"No task matches '{selector}'. See 'qualix list'.")
        chosen |= matched
    if tags:
        chosen = {task_id for task_id in chosen if set(tasks[task_id].tags) & set(tags)}
    if with_deps:
        stack = list(chosen)
        while stack:
            for dep in tasks[stack.pop()].needs:
                if dep not in chosen:
                    chosen.add(dep)
                    stack.append(dep)
    return _topological(project, chosen)


def _topological(project: Project, chosen: Set[str]) -> List[str]:
    ordered: List[str] = []
    done: Set[str] = set()

    def visit(task_id: str) -> None:
        if task_id in done:
            return
        done.add(task_id)
        task = project.tasks[task_id]
        for dep in task.needs + task.after:
            if dep in chosen:
                visit(dep)
        ordered.append(task_id)

    for task_id in project.tasks:  # configuration order, then dependencies first
        if task_id in chosen:
            visit(task_id)
    return ordered


# -- validation -----------------------------------------------------------------------------------

def check(project: Project, app: QualixApp, environ=None) -> Tuple[List[str], List[str]]:
    """Errors and warnings found without running anything."""
    import shutil

    errors: List[str] = []
    warnings: List[str] = list(getattr(app, "load_errors", []))
    for task in project.tasks.values():
        for spec in task.spec.parse_specs:
            try:
                parser = app.parser(spec.with_)
                parser.Options.model_validate(spec.options)
                report_type = spec.report_type or parser.report_type
                if report_type and report_type not in app.report_types:
                    warnings.append(f"{task.id}: report type '{report_type}' has no summarizer")
            except PluginError as exc:
                errors.append(f"{task.id}: {exc}")
            except ValidationError as exc:
                errors.append(format_validation_error(exc, f"{task.id}: parse '{spec.with_}'"))
        if task.enabled and task.spec.cwd and not task.cwd.is_dir():
            warnings.append(f"{task.id}: working directory does not exist yet: {task.cwd}")
        if task.enabled and task.command and task.spec.argv is not None:
            if shutil.which(task.command[0][0], path=_path_of(task)) is None:
                warnings.append(f"{task.id}: program not found on PATH: {task.command[0][0]}")
        for sink in task.spec.sinks or []:
            if sink not in project.sinks:
                errors.append(f"{task.id}: unknown sink '{sink}'")
    for name, spec in project.sinks.items():
        try:
            sink_class = app.sink(spec.use or name)
        except PluginError as exc:
            errors.append(f"sinks.{name}: {exc}")
            continue
        try:
            options = interpolate(spec.options, _sink_scope(project), environ, f"sinks.{name}")
            sink_class.Options.model_validate(options)
        except InterpolationError as exc:
            warnings.append(str(exc))
        except ValidationError as exc:
            errors.append(format_validation_error(exc, f"sinks.{name}"))
    return errors, warnings


def _path_of(task: Task) -> Optional[str]:
    return task.spec.env.get("PATH")


def _sink_scope(project: Project) -> Dict[str, Any]:
    return {"project": project.name, "config_dir": str(project.config_dir),
            "archive_dir": str(project.archive_dir), "vars": project.spec.vars}


def open_sinks(project: Project, app: QualixApp, run_id: str,
               names: Optional[Sequence[str]] = None, publish_only: bool = False
               ) -> Dict[str, Sink]:
    """Instantiate the enabled sinks (all, or ``names``). Fails before any task runs."""
    scope = _sink_scope(project)
    if names is not None:
        unknown = [name for name in names if name not in project.sinks]
        if unknown:
            raise ConfigError(f"Unknown sink(s): {', '.join(unknown)}")
    selected = {name: spec for name, spec in project.sinks.items()
                if names is None or name in names}
    resolved: Dict[str, Tuple[type, Dict[str, Any]]] = {}
    stores: List[str] = []
    for name, spec in selected.items():
        sink_class = app.sink(spec.use or name)
        try:
            options = interpolate(spec.options, scope, None, f"sinks.{name}")
        except InterpolationError as exc:
            raise ConfigError(str(exc)) from None
        resolved[name] = (sink_class, options)
        if (spec.use or name) == "store" and "target" in options:
            stores.append(_relative_target(options["target"], project.config_dir))
    for name, spec in project.sinks.items():  # stores not selected can still be read from
        if name not in selected and (spec.use or name) == "store" and "target" in spec.options:
            try:
                target = interpolate(spec.options["target"], scope, None, f"sinks.{name}")
                stores.append(_relative_target(target, project.config_dir))
            except InterpolationError:
                pass
    ctx = RunContext(project=project.name, config_dir=project.config_dir,
                     archive_dir=project.archive_dir, run_id=run_id,
                     profiles=tuple(project.profiles), stores=tuple(stores),
                     publish_only=publish_only)
    sinks: Dict[str, Sink] = {}
    for name, (sink_class, options) in resolved.items():
        if "target" in options:
            options["target"] = _relative_target(options["target"], project.config_dir)
        for key in ("path", "output_directory", "report_file", "raw_reports_directory"):
            if isinstance(options.get(key), str):
                options[key] = _relative_target(options[key], project.config_dir)
        try:
            validated = sink_class.Options.model_validate(options)
        except ValidationError as exc:
            raise ConfigError(format_validation_error(exc, f"sinks.{name}")) from None
        sinks[name] = sink_class(validated, ctx)
    return sinks


def _relative_target(target: str, base: Path) -> str:
    if "://" in target or Path(target).expanduser().is_absolute():
        return str(Path(target).expanduser()) if "://" not in target else target
    return str(base / target)


# -- running --------------------------------------------------------------------------------------

@dataclass
class RunOptions:
    jobs: int = 1
    execute: bool = True  # False: only parse existing reports
    fail_fast: bool = False
    verbose: bool = False


class Reporter:
    """Console output; replaced in tests or by other front-ends."""

    def task_started(self, task: Task) -> None:
        pass

    def task_finished(self, task: Task, outcome: TaskOutcome, tail: Sequence[str]) -> None:
        pass

    def message(self, text: str) -> None:
        pass


class Runner:
    def __init__(self, project: Project, app: QualixApp, sinks: Dict[str, Sink],
                 reporter: Optional[Reporter] = None, run_id: Optional[str] = None) -> None:
        self.project = project
        self.app = app
        self.sinks = sinks
        self.reporter = reporter or Reporter()
        self.run_id = run_id or datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.outcomes: Dict[str, TaskOutcome] = {}
        self._sink_lock = threading.Lock()
        self.log_dir = project.archive_dir / "logs" / self.run_id

    def run(self, task_ids: Sequence[str], options: RunOptions) -> List[TaskOutcome]:
        selected = list(task_ids)
        pending = set(selected)
        running: Dict[Future, str] = {}
        stop = False
        with ThreadPoolExecutor(max_workers=max(1, options.jobs),
                                thread_name_prefix="qualix") as pool:
            try:
                while pending or running:
                    if not stop:
                        for task_id in [t for t in selected if t in pending]:
                            if self._ready(task_id, pending, running.values()):
                                pending.discard(task_id)
                                running[pool.submit(self._run_safely, task_id, options)] = task_id
                    if not running:
                        if stop:
                            for task_id in [t for t in selected if t in pending]:
                                self._record(task_id, TaskOutcome(
                                    task_id, self.project.tasks[task_id].component,
                                    self.project.tasks[task_id].name, "skipped",
                                    message="not started (--fail-fast)"), [])
                            pending.clear()
                        break
                    finished, _ = wait(list(running), return_when=FIRST_COMPLETED)
                    for future in finished:
                        task_id = running.pop(future)
                        outcome, tail = future.result()
                        self._record(task_id, outcome, tail)
                        if options.fail_fast and not outcome.ok:
                            stop = True
            except BaseException:  # Ctrl+C: stop scheduling and kill the running commands
                stop = True
                for future in running:
                    future.cancel()
                kill_all()
                raise
        self._link_latest()
        return [self.outcomes[task_id] for task_id in selected if task_id in self.outcomes]

    def close_sinks(self) -> List[str]:
        """End-of-run hooks of every sink (dashboards publish here). Returns errors."""
        errors = []
        outcomes = list(self.outcomes.values())
        for name, sink in self.sinks.items():
            try:
                sink.close(outcomes)
            except Exception as exc:
                errors.append(f"sink '{name}': {exc}")
        return errors

    # -- internals ----------------------------------------------------------------------------
    def _ready(self, task_id: str, pending: Set[str], running) -> bool:
        task = self.project.tasks[task_id]
        busy = pending | set(running)
        return not any(dep in busy for dep in task.needs + task.after)

    def _record(self, task_id: str, outcome: TaskOutcome, tail: Sequence[str]) -> None:
        self.outcomes[task_id] = outcome
        self.reporter.task_finished(self.project.tasks[task_id], outcome, tail)

    def _blocked_by(self, task: Task) -> List[str]:
        return [dep for dep in task.needs
                if dep in self.outcomes and self.outcomes[dep].status != "success"]

    def _run_safely(self, task_id: str, options: RunOptions) -> Tuple[TaskOutcome, List[str]]:
        try:
            return self._run_task(task_id, options)
        except Exception as exc:  # one broken task must not take the others down
            task = self.project.tasks[task_id]
            return TaskOutcome(task.id, task.component, task.name, "error",
                               message=f"unexpected error: {exc}",
                               allow_failure=task.spec.allow_failure), []

    def _run_task(self, task_id: str, options: RunOptions) -> Tuple[TaskOutcome, List[str]]:
        task = self.project.tasks[task_id]
        outcome = TaskOutcome(task.id, task.component, task.name, "success",
                              allow_failure=task.spec.allow_failure)
        if not task.enabled:
            outcome.status, outcome.message = "skipped", "disabled"
            return outcome, []
        blocked = self._blocked_by(task)
        if blocked:
            outcome.status = "blocked"
            outcome.message = f"needs did not succeed: {', '.join(blocked)}"
            try:
                outcome.events = self._publish_blocked(task, blocked)
            except Exception as exc:
                outcome.status, outcome.message = "error", f"cannot record blocked event: {exc}"
            return outcome, []
        if not options.execute and not task.spec.parse_specs:
            outcome.status, outcome.message = "skipped", "no reports to parse"
            return outcome, []
        self.reporter.task_started(task)
        tail: List[str] = []
        git = self._git(task) if task.spec.parse_specs else None
        if task.command and options.execute:
            if task.out and _mentions(task, task.out):
                task.out.mkdir(parents=True, exist_ok=True)
            log_path = self.log_dir / (task.id.replace(":", "__") + ".log")
            result: ExecResult = execute(
                task.command, task.cwd, task.spec.env, task.timeout, log_path,
                task.spec.ok_exit_codes, labels=task.shell_commands,
            )
            outcome.exit_code, outcome.duration_sec = result.exit_code, result.duration_sec
            outcome.log = str(log_path)
            outcome.message = result.message
            if result.status != "success":
                outcome.status, outcome.message = (
                    "failed" if result.status == "failed" else "error", result.message)
                tail = result.tail
        if options.verbose and outcome.log:
            tail = Path(outcome.log).read_text(encoding="utf-8", errors="replace").splitlines()
        for spec in task.spec.parse_specs:
            try:
                records, events = self._parse_and_publish(task, spec, git)
                outcome.records += records
                outcome.events += events
            except Exception as exc:
                message = f"parse '{spec.with_}': {exc}"
                if outcome.status == "success":
                    outcome.status, outcome.message = "error", message
                else:
                    outcome.message += f"; {message}"
        return outcome, tail

    def _git(self, task: Task) -> Optional[Dict[str, Any]]:
        from qualix.utils.git import collect_git_info

        source = task.spec.source_dir
        directory = (task.cwd / source) if source else task.cwd
        return collect_git_info(str(directory)) if directory.is_dir() else None

    def _context(self, task: Task, git) -> Context:
        return Context(project=self.project.name, component=task.component, task=task.name,
                       task_id=task.id, cwd=task.cwd, config_dir=self.project.config_dir,
                       out=task.out, metadata=dict(task.metadata), git=git)

    def _parse_and_publish(self, task: Task, spec, git) -> Tuple[int, int]:
        parser_class = self.app.parser(spec.with_)
        try:
            parser_options = parser_class.Options.model_validate(spec.options)
        except ValidationError as exc:
            raise ValueError(format_validation_error(exc, "options")) from None
        patterns = spec.patterns or list(parser_class.default_files)
        if not patterns:
            raise ValueError("no 'files' configured and the parser has no default")
        ctx = self._context(task, git)
        files = resolve_files(patterns, task.cwd)
        required = parser_class.files_required if spec.required is None else spec.required
        if not files and required:
            raise FileNotFoundError(
                f"no report matches {', '.join(patterns)} (in {task.cwd})")
        records = parser_class().parse(files, parser_options, ctx) or []
        report_type = spec.report_type or parser_class.report_type
        tool = parser_class.name.split(":", 1)[0] if parser_class.name else spec.with_
        event = self._event(task, report_type or "raw", tool, records)
        if git:
            event["git"] = git
        snapshots = self._snapshot(files)
        if snapshots:
            event["raw_reports"] = snapshots
        self._emit(task, event, records)
        return len(records), 1

    def _event(self, task: Task, report_type: str, tool: str, records) -> Event:
        kind = self.app.report_type(report_type)
        data = kind.summarize(records)
        return {
            "event_id": str(uuid.uuid4()),
            "timestamp": _now(),
            "project": self.project.name,
            "component": task.metadata.get("component") or task.component or "unknown",
            "module": task.metadata.get("module") or task.name,
            "report_type": report_type,
            "tool": kind.tool(data, tool),
            "schema_version": EVENT_SCHEMA_VERSION,
            "data": data,
            "task": task.id,
            "run_id": self.run_id,
        }

    def _publish_blocked(self, task: Task, blocked: List[str]) -> int:
        count = 0
        for spec in task.spec.parse_specs:
            try:
                parser = self.app.parser(spec.with_)
            except PluginError:
                continue
            report_type = spec.report_type or parser.report_type
            event = self._event(task, "blocked", parser.name.split(":", 1)[0], [])
            event["data"] = {"blocked_report_type": report_type, "blocked_by": blocked}
            git = self._git(task)
            if git:
                event["git"] = git
            self._emit(task, event, [])
            count += 1
        return count

    def _emit(self, task: Task, event: Event, records) -> None:
        names = task.spec.sinks
        with self._sink_lock:
            for name, sink in self.sinks.items():
                if names is None or name in names:
                    sink.write(event, records)

    def _snapshot(self, files: Sequence[Path]) -> List[Dict[str, str]]:
        """Keep the exact report bytes behind each event (the next build overwrites them)."""
        snapshots = []
        directory = self.project.archive_dir / "raw-reports"
        for path in files:
            content = path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            target = directory / (digest + path.suffix.lower())
            with self._sink_lock:
                if not target.exists():
                    directory.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)
            snapshots.append({"path": str(target.relative_to(self.project.archive_dir)),
                              "name": path.name, "sha256": digest})
        return snapshots

    def _link_latest(self) -> None:
        if not self.log_dir.is_dir():
            return
        latest = self.log_dir.parent / "latest"
        try:
            if latest.is_symlink() or latest.exists():
                latest.unlink()
            latest.symlink_to(self.log_dir.name)
        except OSError:
            pass


def resolve_files(patterns: Sequence[str], cwd: Path) -> List[Path]:
    found: Dict[str, Path] = {}
    for pattern in patterns:
        expanded = Path(pattern).expanduser()
        full = expanded if expanded.is_absolute() else cwd / expanded
        for match in sorted(glob.glob(str(full), recursive=True)):
            path = Path(match)
            if path.is_file():
                found.setdefault(str(path.resolve()), path)
    return list(found.values())


def _mentions(task: Task, path: Path) -> bool:
    text = json.dumps(task.spec.model_dump(mode="json", by_alias=True))
    return str(path) in text


def publish_only(project: Project, app: QualixApp, sinks: Dict[str, Sink]) -> List[str]:
    """Run the end-of-run hooks of ``sinks`` without running tasks (e.g. refresh a dashboard)."""
    return Runner(project, app, sinks).close_sinks()
