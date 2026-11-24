"""A run from start to finish, independent of any user interface.

::

    prepared = prepare(RunRequest(selectors=["lib:test"], reuse="any"))
    result = execute(prepared, reporter=MyReporter())
    sys.exit(result.exit_code)

``prepare`` loads the configuration, plans and validates (no side effects). ``execute`` opens
the sinks, locks the working directories, runs, publishes and returns the result. Problems that
prevent a run raise :class:`SessionError` with the exit code to use (2: configuration, sinks,
locks). Ctrl+C or SIGTERM during the run gives a ``cancelled`` result (exit code 130).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Set, Union

from qualix.api import QualixApp, TaskOutcome
from qualix.engine import open_project
from qualix.engine.config import ConfigError, Project, find_config
from qualix.engine.lock import DirectoryLocks, LockError
from qualix.engine.run import (
    Reporter,
    Runner,
    RunOptions,
    check,
    executed_directories,
    new_run_id,
    open_sinks,
    plan,
)

EXIT_SUCCESS, EXIT_FAILED, EXIT_USAGE, EXIT_CANCELLED = 0, 1, 2, 130


class SessionError(Exception):
    """The run cannot start (or there is nothing to run). ``exit_code`` says how to exit."""

    def __init__(self, message: str, exit_code: int = EXIT_USAGE, status: str = "error") -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.status = status


@dataclass
class RunRequest:
    """What to run. ``mode``: ``deps`` (selected tasks and their needs), ``only``, ``downstream``.
    ``reuse``: None, ``"any"`` or a run id (skip unchanged dependencies that succeeded then)."""

    config: Optional[Union[str, Path]] = None
    selectors: Sequence[str] = ()
    tags: Sequence[str] = ()
    profiles: Sequence[str] = ()
    mode: str = "deps"
    execute: bool = True
    jobs: Optional[int] = None
    fail_fast: bool = False
    sinks: Optional[Sequence[str]] = None
    no_sinks: bool = False
    verbose: bool = False
    use_cache: bool = True
    lock: bool = True
    wait: bool = False
    reuse: Optional[str] = None
    run_id: Optional[str] = None


@dataclass
class Prepared:
    request: RunRequest
    project: Project
    app: QualixApp
    ids: List[str]
    explicit: Set[str]
    run_id: str
    warnings: List[str] = field(default_factory=list)

    @property
    def jobs(self) -> int:
        return self.request.jobs or self.project.jobs


@dataclass
class RunResult:
    run_id: str
    outcomes: List[TaskOutcome]
    sink_errors: List[str]
    status: str  # success | failed | cancelled
    exit_code: int
    log_dir: Optional[Path] = None

    @property
    def counts(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for outcome in self.outcomes:
            counts[outcome.status] = counts.get(outcome.status, 0) + 1
        return counts


def prepare(
    request: RunRequest, warn: Callable[[str], None] = lambda message: None, validate: bool = True
) -> Prepared:
    """Load, plan and (unless ``validate`` is false) check. Raises SessionError."""
    try:
        project, app = open_project(
            find_config(str(request.config) if request.config else None),
            list(request.profiles),
            warn=warn,
        )
        ids, explicit = plan(project, request.selectors, request.tags, request.mode)
    except ConfigError as exc:
        raise SessionError(str(exc)) from None
    if not ids:
        raise SessionError("No task selected.", EXIT_SUCCESS, "success")
    prepared = Prepared(request, project, app, ids, explicit, request.run_id or new_run_id())
    if validate:
        errors, warnings = check(project, app)
        prepared.warnings = list(warnings)
        if errors:
            raise SessionError("\n".join(errors))
    return prepared


def execute(
    prepared: Prepared, reporter: Reporter, on_start: Callable[[Runner], None] = lambda runner: None
) -> RunResult:
    """Open sinks, lock, run, publish. ``on_start`` is called once the run is about to begin
    (sinks open, before the locks are waited for)."""
    request, project, app = prepared.request, prepared.project, prepared.app
    runner = Runner(project, app, {}, reporter, run_id=prepared.run_id)
    try:
        runner.sinks = (
            {}
            if request.no_sinks
            else open_sinks(
                project, app, runner.run_id, list(request.sinks) if request.sinks else None
            )
        )
    except Exception as exc:
        raise SessionError(f"Cannot open sinks: {exc}") from None
    on_start(runner)
    directories = (
        executed_directories(project, prepared.ids) if (request.lock and request.execute) else []
    )
    locks = DirectoryLocks(directories, str(project.config_path))
    try:
        locks.acquire(wait=request.wait, notify=reporter.message)
    except LockError as exc:
        raise SessionError(str(exc)) from None
    options = RunOptions(
        jobs=prepared.jobs,
        execute=request.execute,
        fail_fast=request.fail_fast,
        verbose=request.verbose,
        use_cache=request.use_cache,
        reuse=request.reuse,
        reusable={t for t in prepared.ids if t not in prepared.explicit},
    )
    try:
        outcomes = runner.run(prepared.ids, options)
    except KeyboardInterrupt:
        return RunResult(
            runner.run_id,
            list(runner.outcomes.values()),
            [],
            "cancelled",
            EXIT_CANCELLED,
            runner.log_dir,
        )
    finally:
        locks.release()
    sink_errors = runner.close_sinks()
    failed = bool(sink_errors) or any(not outcome.ok for outcome in outcomes)
    return RunResult(
        runner.run_id,
        outcomes,
        sink_errors,
        "failed" if failed else "success",
        EXIT_FAILED if failed else EXIT_SUCCESS,
        runner.log_dir,
    )


def publish(
    project: Project, app: QualixApp, reporter: Reporter, names: Optional[Sequence[str]] = None
) -> List[str]:
    """Run the end-of-run step of sinks without running tasks; returns the errors."""
    from qualix.engine.run import publish_only

    try:
        sinks = open_sinks(
            project, app, "publish", list(names) if names else None, publish_only=True
        )
    except Exception as exc:
        raise SessionError(f"Cannot open sinks: {exc}") from None
    return publish_only(project, app, sinks, reporter)


__all__ = [
    "EXIT_CANCELLED",
    "EXIT_FAILED",
    "EXIT_SUCCESS",
    "EXIT_USAGE",
    "Prepared",
    "RunRequest",
    "RunResult",
    "SessionError",
    "execute",
    "new_run_id",
    "prepare",
    "publish",
]
