"""Task scheduling and the collect → parse → summarize → sinks pipeline."""

from __future__ import annotations

import dataclasses
import glob
import hashlib
import json
import os
import shutil
import threading
import time
import uuid
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple, Type

from pydantic import ValidationError

from qualix.api import Context, Event, PluginError, QualixApp, RunContext, Sink, TaskOutcome
from qualix.engine.cache import TaskCache, fingerprint, reuse_key
from qualix.engine.config import (
    ConfigError,
    Project,
    Task,
    format_validation_error,
    parse_duration,
    shell_prefix,
)
from qualix.engine.executor import ExecResult, execute, kill_all
from qualix.engine.gates import EventKey, Gates, latest_index
from qualix.engine.interp import InterpolationError, interpolate
from qualix.reports.events import EVENT_SCHEMA_VERSION


def new_run_id() -> str:
    """``YYYYMMDD-HHMMSS-xxxxxx`` in UTC: sorts by start time on every machine."""
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


# -- selection ------------------------------------------------------------------------------------


def select(
    project: Project,
    selectors: Sequence[str] = (),
    tags: Sequence[str] = (),
    with_deps: bool = True,
) -> List[str]:
    """Task ids to run, in a valid execution order.

    A selector is a task id or glob (``lib:test``, ``*:coverage``), a component name (all its
    tasks) or a task name (that task in every component). Tags filter with OR logic. With
    ``with_deps`` the ``needs`` of selected tasks are added (like make/VS Code tasks).
    """
    tasks = project.tasks
    chosen: Set[str] = set()
    for selector in selectors or ["*"]:
        matched = {task_id for task_id in tasks if fnmatchcase(task_id, selector)}
        matched |= {
            task_id
            for task_id, task in tasks.items()
            if task.component == selector or fnmatchcase(task.name, selector)
        }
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


def plan(
    project: Project, selectors: Sequence[str] = (), tags: Sequence[str] = (), mode: str = "deps"
) -> Tuple[List[str], Set[str]]:
    """(task ids in execution order, explicitly selected ids).

    ``mode``: ``deps`` adds the ``needs`` of the selected tasks; ``only`` runs just the selected
    tasks; ``downstream`` adds every task depending (through ``needs``) on a selected one, then
    the ``needs`` of all of them. Tasks added as dependencies are the ones ``--reuse`` may skip.
    """
    if mode not in ("deps", "only", "downstream"):
        raise ConfigError(f"Unknown selection mode '{mode}' (deps, only, downstream)")
    explicit = set(select(project, selectors, tags, with_deps=False))
    chosen = set(explicit)
    if mode == "downstream":
        dependents: Dict[str, Set[str]] = {}
        for task_id, task in project.tasks.items():
            for dep in task.needs:
                dependents.setdefault(dep, set()).add(task_id)
        stack = list(explicit)
        while stack:
            for child in dependents.get(stack.pop(), ()):
                if child not in chosen:
                    chosen.add(child)
                    stack.append(child)
        explicit = set(chosen)
    if mode != "only":
        stack = list(chosen)
        while stack:
            for dep in project.tasks[stack.pop()].needs:
                if dep not in chosen:
                    chosen.add(dep)
                    stack.append(dep)
    return _topological(project, chosen), explicit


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
    for gate in project.spec.gates:
        if gate.report_type not in app.report_types:
            warnings.append(f"gate {gate.label}: no report type '{gate.report_type}'")
        if gate.min is gate.max is gate.max_increase is gate.max_decrease is None:
            errors.append(f"gate {gate.label}: set min, max, max_increase or max_decrease")
    for name, sink_spec in project.sinks.items():
        try:
            sink_class = app.sink(sink_spec.use or name)
        except PluginError as exc:
            errors.append(f"sinks.{name}: {exc}")
            continue
        try:
            options = interpolate(sink_spec.options, _sink_scope(project), environ, f"sinks.{name}")
            sink_class.Options.model_validate(options)
        except InterpolationError as exc:
            warnings.append(str(exc))
        except ValidationError as exc:
            errors.append(format_validation_error(exc, f"sinks.{name}"))
    return errors, warnings


def _path_of(task: Task) -> Optional[str]:
    return task.spec.env.get("PATH")


def _sink_scope(project: Project) -> Dict[str, Any]:
    return {
        "project": project.name,
        "config_dir": str(project.config_dir),
        "archive_dir": str(project.archive_dir),
        "vars": project.spec.vars,
    }


class _LogRouter:
    """Forwards a sink's ``ctx.log`` messages to whoever reports them (set by the Runner)."""

    def __init__(self, name: str, target: Optional[Callable[[str, str], None]]) -> None:
        self.name = name
        self.target = target

    def __call__(self, message: str) -> None:
        if self.target is not None:
            self.target(self.name, message)


def open_sinks(
    project: Project,
    app: QualixApp,
    run_id: str,
    names: Optional[Sequence[str]] = None,
    publish_only: bool = False,
    log: Optional[Callable[[str, str], None]] = None,
) -> Dict[str, Sink]:
    """Instantiate the enabled sinks (all, or ``names``). Fails before any task runs.

    ``log(sink, message)`` receives the sinks' progress messages; a Runner given these sinks
    routes them to its reporter when ``log`` is not set."""
    scope = _sink_scope(project)
    if names is not None:
        unknown = [name for name in names if name not in project.sinks]
        if unknown:
            raise ConfigError(f"Unknown sink(s): {', '.join(unknown)}")
    selected = {
        name: spec for name, spec in project.sinks.items() if names is None or name in names
    }
    resolved: Dict[str, Tuple[Type[Sink], Dict[str, Any]]] = {}
    stores: List[str] = []
    for name, spec in project.sinks.items():
        is_store = (spec.use or name) == "store" and "target" in spec.options
        if name not in selected and not is_store:
            continue
        try:
            options = interpolate(spec.options, scope, None, f"sinks.{name}")
        except InterpolationError as exc:
            if name in selected:
                raise ConfigError(str(exc)) from None
            continue  # an unselected store with unset variables is simply not readable
        if is_store:
            stores.append(_relative_target(options["target"], project.config_dir))
        if name in selected:
            resolved[name] = (app.sink(spec.use or name), options)
    ctx = RunContext(
        project=project.name,
        config_dir=project.config_dir,
        archive_dir=project.archive_dir,
        run_id=run_id,
        profiles=tuple(project.profiles),
        stores=tuple(stores),
        publish_only=publish_only,
    )
    sinks: Dict[str, Sink] = {}
    for name, (sink_class, options) in resolved.items():
        for key in ("target", "path", "output_directory", "report_file", "raw_reports_directory"):
            if isinstance(options.get(key), str):
                options[key] = _relative_target(options[key], project.config_dir)
        try:
            validated = sink_class.Options.model_validate(options)
        except ValidationError as exc:
            raise ConfigError(format_validation_error(exc, f"sinks.{name}")) from None
        router = _LogRouter(name, log)
        sink = sink_class(validated, dataclasses.replace(ctx, log=router))
        sink.when = project.sinks[name].when
        sink._qualix_log = router
        sinks[name] = sink
    return sinks


def _relative_target(target: str, base: Path) -> str:
    if "://" in target:
        return target
    path = Path(target).expanduser()
    return str(path if path.is_absolute() else base / path)


# -- running --------------------------------------------------------------------------------------


@dataclass
class RunOptions:
    jobs: int = 1
    execute: bool = True  # False: only parse existing reports
    fail_fast: bool = False
    verbose: bool = False
    use_cache: bool = True
    # --reuse: tasks in ``reusable`` that succeeded earlier with the same reuse key are not run
    # again ("any": any recorded run; otherwise only that run id)
    reuse: Optional[str] = None
    reusable: Set[str] = dataclasses.field(default_factory=set)


class Reporter:
    """Console output; replaced in tests or by other front-ends."""

    def task_started(self, task: Task, log: Optional[str] = None) -> None:
        pass

    def task_finished(self, task: Task, outcome: TaskOutcome, tail: Sequence[str]) -> None:
        pass

    def sink_started(self, name: str) -> None:
        pass

    def sink_message(self, name: str, message: str) -> None:
        pass

    def sink_finished(self, name: str, seconds: float, error: Optional[str]) -> None:
        pass

    def message(self, text: str) -> None:
        pass


class Runner:
    def __init__(
        self,
        project: Project,
        app: QualixApp,
        sinks: Dict[str, Sink],
        reporter: Optional[Reporter] = None,
        run_id: Optional[str] = None,
    ) -> None:
        self.project = project
        self.app = app
        self.reporter = reporter or Reporter()
        self.sinks = sinks
        self.run_id = run_id or new_run_id()
        self.outcomes: Dict[str, TaskOutcome] = {}
        self._sink_lock = threading.Lock()
        self._history_lock = threading.Lock()
        self._history: Optional[Dict[EventKey, Mapping[str, Any]]] = None
        self.log_dir = project.archive_dir / "logs" / self.run_id
        self.cache = TaskCache(project.archive_dir)
        self.gates = Gates(project.spec.gates, self._previous_event)
        self.manifest = RunManifest(project, self.run_id)
        self._reuse_index: Optional[Dict[str, List[Tuple[str, str]]]] = None

    @property
    def sinks(self) -> Dict[str, Sink]:
        return self._sinks

    @sinks.setter
    def sinks(self, sinks: Dict[str, Sink]) -> None:
        self._sinks = sinks
        for sink in sinks.values():
            router = sink._qualix_log
            if router is not None and router.target is None:
                router.target = self.reporter.sink_message

    # -- public -------------------------------------------------------------------------------
    def log_path(self, task: Task) -> Path:
        return self.log_dir / (task.id.replace(":", "__") + ".log")

    def run(self, task_ids: Sequence[str], options: RunOptions) -> List[TaskOutcome]:
        selected = list(task_ids)
        self.manifest.begin(selected, options)
        pending = set(selected)
        running: Dict[Future, str] = {}
        stop = False
        with ThreadPoolExecutor(
            max_workers=max(1, options.jobs), thread_name_prefix="qualix"
        ) as pool:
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
                                task = self.project.tasks[task_id]
                                self._record(
                                    task_id,
                                    TaskOutcome(
                                        task_id,
                                        task.component,
                                        task.name,
                                        "skipped",
                                        message="not started (--fail-fast)",
                                    ),
                                    [],
                                )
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
                self.manifest.finish("cancelled")
                raise
        self.manifest.finish(
            "success"
            if all(self.outcomes[t].ok for t in selected if t in self.outcomes)
            else "failed"
        )
        self._link_latest()
        return [self.outcomes[task_id] for task_id in selected if task_id in self.outcomes]

    def close_sinks(self) -> List[str]:
        """End-of-run step of every sink (dashboards publish here), then the run hooks."""
        errors = []
        outcomes = list(self.outcomes.values())
        for name, sink in self.sinks.items():
            publish_only = getattr(getattr(sink, "ctx", None), "publish_only", False)
            if getattr(sink, "when", "run") == "manual" and not publish_only:
                continue
            started = time.monotonic()
            self.reporter.sink_started(name)
            error = None
            try:
                sink.close(outcomes)
            except Exception as exc:
                error = str(exc)
                errors.append(f"sink '{name}': {exc}")
            self.reporter.sink_finished(name, time.monotonic() - started, error)
        if outcomes:
            self._run_end_hooks(outcomes)
        return errors

    # -- scheduling ---------------------------------------------------------------------------
    def _ready(self, task_id: str, pending: Set[str], running) -> bool:
        task = self.project.tasks[task_id]
        busy = pending | set(running)
        return not any(dep in busy for dep in task.needs + task.after)

    def _record(self, task_id: str, outcome: TaskOutcome, tail: Sequence[str]) -> None:
        self.outcomes[task_id] = outcome
        self.manifest.record(outcome)
        self.reporter.task_finished(self.project.tasks[task_id], outcome, tail)
        self._notify(lambda sink: sink.task_finished(outcome))
        self._task_hooks(outcome)

    def _blocked_by(self, task: Task) -> List[str]:
        return [
            dep
            for dep in task.needs
            if dep in self.outcomes and self.outcomes[dep].status != "success"
        ]

    def _run_safely(self, task_id: str, options: RunOptions) -> Tuple[TaskOutcome, List[str]]:
        try:
            return self._run_task(task_id, options)
        except Exception as exc:  # one broken task must not take the others down
            task = self.project.tasks[task_id]
            return TaskOutcome(
                task.id,
                task.component,
                task.name,
                "error",
                message=f"unexpected error: {exc}",
                allow_failure=task.spec.allow_failure,
            ), []

    # -- one task -----------------------------------------------------------------------------
    def _run_task(self, task_id: str, options: RunOptions) -> Tuple[TaskOutcome, List[str]]:
        task = self.project.tasks[task_id]
        outcome = TaskOutcome(
            task.id, task.component, task.name, "success", allow_failure=task.spec.allow_failure
        )
        if not task.enabled:
            outcome.status, outcome.message = "skipped", "disabled"
            return outcome, []
        key = reuse_key(task)
        self.manifest.set_key(task.id, key)
        if options.reuse and task.id in options.reusable:
            earlier = self._reusable(task.id, key, options.reuse)
            if earlier:
                outcome.reused_from = earlier
                outcome.message = f"reused from run {earlier}"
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
        log = str(self.log_path(task)) if task.command and options.execute else None
        self.manifest.started(task.id, log)
        self.reporter.task_started(task, log)
        self._notify(lambda sink: sink.task_started(task.id))
        tail: List[str] = []
        git = self._git(task) if task.spec.parse_specs else None
        cache_key = None
        if task.command and options.execute:
            if task.spec.cache and options.use_cache:
                cache_key = fingerprint(task)
                if self.cache.hit(task, cache_key) and self._reports_exist(task):
                    outcome.cached = True
                    outcome.message = "unchanged since last success: command skipped"
            if not outcome.cached:
                tail = self._execute(task, outcome)
        if options.verbose and outcome.log:
            tail = Path(outcome.log).read_text(encoding="utf-8", errors="replace").splitlines()
        for spec in task.spec.parse_specs:
            try:
                records, events = self._parse_and_publish(task, spec, git, outcome)
                outcome.records += records
                outcome.events += events
            except Exception as exc:
                message = f"parse '{spec.with_}': {exc}"
                if outcome.status == "success":
                    outcome.status, outcome.message = "error", message
                else:
                    outcome.message += f"; {message}"
        if cache_key and not outcome.cached and outcome.status == "success":
            self.cache.store(task, cache_key)
        return outcome, tail

    def _execute(self, task: Task, outcome: TaskOutcome) -> List[str]:
        if task.command is None:  # callers only execute tasks that have a command
            raise ValueError(f"{task.id} has no command to execute")
        if task.out and _mentions(task, task.out):
            task.out.mkdir(parents=True, exist_ok=True)
        log_path = self.log_path(task)
        result: ExecResult = execute(
            task.command,
            task.cwd,
            task.spec.env,
            task.timeout,
            log_path,
            task.spec.ok_exit_codes,
            labels=task.shell_commands,
        )
        outcome.exit_code, outcome.duration_sec = result.exit_code, result.duration_sec
        outcome.log = str(log_path)
        outcome.message = result.message
        if task.spec.copy_log:
            problem = _copy_log(log_path, task)
            if problem:
                outcome.message = f"{outcome.message}; {problem}" if outcome.message else problem
        if result.status != "success":
            outcome.status = "failed" if result.status == "failed" else "error"
            return result.tail
        return []

    def _reusable(self, task_id: str, key: str, reuse: str) -> Optional[str]:
        """Run id of the latest successful run of ``task_id`` with the same reuse key."""
        if self._reuse_index is None:
            self._reuse_index = {}
            for manifest in load_manifests(self.project.archive_dir):
                if manifest.get("run_id") == self.run_id:
                    continue
                for tid, entry in (manifest.get("tasks") or {}).items():
                    if entry.get("status") == "success" and entry.get("key"):
                        self._reuse_index.setdefault(tid, []).append(
                            (manifest["run_id"], entry["key"])
                        )
        for run_id, earlier_key in self._reuse_index.get(task_id, []):
            if earlier_key == key and (reuse == "any" or reuse == run_id):
                return run_id
        return None

    def _reports_exist(self, task: Task) -> bool:
        for spec in task.spec.parse_specs:
            parser = self.app.parser(spec.with_)
            patterns = spec.patterns or list(parser.default_files)
            required = parser.files_required if spec.required is None else spec.required
            if required and not resolve_files(patterns, task.cwd):
                return False
        return True

    def _git(self, task: Task) -> Optional[Dict[str, Any]]:
        from qualix.utils.git import collect_git_info

        source = task.spec.source_dir
        directory = (task.cwd / source) if source else task.cwd
        return collect_git_info(str(directory)) if directory.is_dir() else None

    def _context(self, task: Task, git, patterns: Sequence[str]) -> Context:
        resolved = [
            p if Path(p).expanduser().is_absolute() else str(task.cwd / p) for p in patterns
        ]
        return Context(
            project=self.project.name,
            component=task.component,
            task=task.name,
            task_id=task.id,
            cwd=task.cwd,
            config_dir=self.project.config_dir,
            out=task.out,
            metadata=dict(task.metadata),
            git=git,
            patterns=resolved,
        )

    def _parse_and_publish(self, task: Task, spec, git, outcome: TaskOutcome) -> Tuple[int, int]:
        parser_class = self.app.parser(spec.with_)
        try:
            parser_options = parser_class.Options.model_validate(spec.options)
        except ValidationError as exc:
            raise ValueError(format_validation_error(exc, "options")) from None
        patterns = spec.patterns or list(parser_class.default_files)
        if not patterns:
            raise ValueError("no 'files' configured and the parser has no default")
        ctx = self._context(task, git, patterns)
        files = resolve_files(patterns, task.cwd)
        required = parser_class.files_required if spec.required is None else spec.required
        if not files and required:
            raise FileNotFoundError(f"no report matches {', '.join(patterns)} (in {task.cwd})")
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
        errors, warnings = self.gates.check(task.id, event)
        outcome.gate_failures.extend(errors)
        for warning in warnings:
            self.reporter.message(f"{task.id}: {warning}")
        return len(records), 1

    def _event(self, task: Task, report_type: str, tool: str, records) -> Event:
        kind = self.app.report_type(report_type)
        data = kind.summarize(records)
        event: Event = {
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
        metrics = kind.metrics(data)
        if metrics is not None:
            event["metrics"] = list(metrics)
        return event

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
            event.pop("metrics", None)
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

    def _notify(self, call: Callable[[Sink], None]) -> None:
        with self._sink_lock:
            for name, sink in self.sinks.items():
                try:
                    call(sink)
                except Exception as exc:  # notifications never fail a task
                    self.reporter.message(f"sink '{name}' hook failed: {exc}")

    # -- gates history ------------------------------------------------------------------------
    def _previous_event(self, event: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
        with self._history_lock:
            if self._history is None:
                self._history = {}
                for sink in self.sinks.values():
                    store = getattr(sink, "store", None)
                    if store is not None and hasattr(store, "load"):
                        try:
                            events = store.load(self.project.name)
                        except Exception:
                            continue
                        self._history = latest_index(
                            [e for e in events if e.get("report_type") != "blocked"],
                            exclude_run=self.run_id,
                        )
                        break
            return self._history.get(
                (event.get("component"), event.get("module"), event.get("report_type"))
            )

    # -- hooks --------------------------------------------------------------------------------
    def _hook_env(self, **values: str) -> Dict[str, str]:
        env = {
            "QUALIX_PROJECT": self.project.name,
            "QUALIX_RUN_ID": self.run_id,
            "QUALIX_CONFIG": str(self.project.config_path),
        }
        env.update({f"QUALIX_{key.upper()}": value for key, value in values.items()})
        return env

    def _run_hook(self, name: str, command, env: Dict[str, str]) -> None:
        if not command:
            return
        hooks = self.project.spec.hooks
        lines = [command] if isinstance(command, str) else list(command)
        scope = _sink_scope(self.project)
        try:
            lines = [interpolate(line, scope, None, f"hooks.{name}") for line in lines]
        except InterpolationError as exc:
            self.reporter.message(f"hook {name}: {exc}")
            return
        prefix = shell_prefix(None) or (
            ["/bin/sh", "-c"] if os.name != "nt" else [os.environ.get("COMSPEC", "cmd.exe"), "/c"]
        )
        log = self.log_dir / "hooks" / f"{name}.log"
        result = execute(
            [prefix + [line] for line in lines],
            self.project.config_dir,
            env,
            parse_duration(hooks.timeout),
            log,
            labels=lines,
        )
        if result.status != "success":
            self.reporter.message(f"hook {name} failed ({result.message}); log: {log}")

    def _task_hooks(self, outcome: TaskOutcome) -> None:
        hooks = self.project.spec.hooks
        if not (hooks.on_task_end or hooks.on_task_failed):
            return
        env = self._hook_env(
            task=outcome.id,
            status=outcome.status,
            message=outcome.message,
            gates="; ".join(outcome.gate_failures),
        )
        self._run_hook("on_task_end", hooks.on_task_end, env)
        if not outcome.ok:
            self._run_hook("on_task_failed", hooks.on_task_failed, env)

    def _run_end_hooks(self, outcomes: Sequence[TaskOutcome]) -> None:
        hooks = self.project.spec.hooks
        if not hooks.on_run_end:
            return
        summary = self.log_dir / "summary.json"
        summary.parent.mkdir(parents=True, exist_ok=True)
        summary.write_text(
            json.dumps(
                {
                    "project": self.project.name,
                    "run_id": self.run_id,
                    "tasks": [vars(o) for o in outcomes],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        failed = [o.id for o in outcomes if not o.ok]
        env = self._hook_env(
            status="failed" if failed else "success", failed=" ".join(failed), summary=str(summary)
        )
        self._run_hook("on_run_end", hooks.on_run_end, env)

    # -- files --------------------------------------------------------------------------------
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
            snapshots.append(
                {
                    "path": str(target.relative_to(self.project.archive_dir)),
                    "name": path.name,
                    "sha256": digest,
                }
            )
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


def _copy_log(log_path: Path, task: Task) -> Optional[str]:
    """Copy a task's log to ``${out}/<task>.log`` (``copy_log``); the problem, if it failed.

    The copy replaces the one of the previous run, so ``${out}`` always holds the latest log next
    to the latest reports. A failed copy is reported but never changes the task's outcome."""
    target = task.out / f"{task.name}.log"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(log_path, target)
    except OSError as exc:
        return f"log not copied to {target}: {exc}"
    return None


def _mentions(task: Task, path: Path) -> bool:
    text = json.dumps(task.spec.model_dump(mode="json", by_alias=True))
    return str(path) in text


def executed_directories(project: Project, task_ids: Sequence[str]) -> List[Path]:
    """Working directories of the tasks that run a command (what a run locks)."""
    return sorted(
        {
            project.tasks[t].cwd
            for t in task_ids
            if project.tasks[t].command and project.tasks[t].enabled
        }
    )


def publish_only(
    project: Project, app: QualixApp, sinks: Dict[str, Sink], reporter: Optional[Reporter] = None
) -> List[str]:
    """Run the end-of-run step of ``sinks`` without running tasks (e.g. refresh a dashboard)."""
    return Runner(project, app, sinks, reporter).close_sinks()


# -- run manifests --------------------------------------------------------------------------------


class RunManifest:
    """``<archive_dir>/runs/<run_id>.json``: what a run did, updated after every task.

    Front ends list runs (also those started from a terminal) and ``--reuse`` finds earlier
    successes here. Written atomically; never needed for the run itself, so write errors are
    ignored."""

    def __init__(self, project: Project, run_id: str) -> None:
        self.path = project.archive_dir / "runs" / f"{run_id}.json"
        self.data: Dict[str, Any] = {
            "run_id": run_id,
            "project": project.name,
            "config": str(project.config_path),
            "profiles": list(project.profiles),
            "pid": os.getpid(),
            "status": "running",
            "started": _now(),
            "finished": None,
            "selection": [],
            "tasks": {},
        }
        self._lock = threading.Lock()

    def begin(self, task_ids: Sequence[str], options: RunOptions) -> None:
        self.data["selection"] = list(task_ids)
        self.data["execute"] = options.execute
        self._write()

    def started(self, task_id: str, log: Optional[str]) -> None:
        with self._lock:
            entry = self.data["tasks"].setdefault(task_id, {})
            entry.update({"status": "running", "started": _now(), "log": log})
        self._write()

    def set_key(self, task_id: str, key: str) -> None:
        with self._lock:
            self.data["tasks"].setdefault(task_id, {})["key"] = key

    def record(self, outcome: TaskOutcome) -> None:
        with self._lock:
            entry = self.data["tasks"].setdefault(outcome.id, {})
            entry.update(
                {
                    "status": outcome.status,
                    "ok": outcome.ok,
                    "exit_code": outcome.exit_code,
                    "duration_sec": outcome.duration_sec,
                    "message": outcome.message,
                    "log": outcome.log,
                    "records": outcome.records,
                    "events": outcome.events,
                    "gate_failures": list(outcome.gate_failures),
                    "cached": outcome.cached,
                    "reused_from": outcome.reused_from,
                    "finished": _now(),
                }
            )
            if outcome.reused_from:
                entry.pop("key", None)  # a reused result is found in its original run
        self._write()

    def finish(self, status: str) -> None:
        self.data["status"] = status
        self.data["finished"] = _now()
        self._write()

    def _write(self) -> None:
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temporary = self.path.with_suffix(".tmp")
                temporary.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
                os.replace(temporary, self.path)
            except OSError:
                pass


def load_manifests(archive_dir: Path, limit: int = 500) -> List[Dict[str, Any]]:
    """Run manifests, newest first."""
    directory = archive_dir / "runs"
    if not directory.is_dir():
        return []
    files = sorted(directory.glob("*.json"), key=lambda p: p.name, reverse=True)[:limit]
    manifests = []
    for path in files:
        try:
            manifests.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return manifests
