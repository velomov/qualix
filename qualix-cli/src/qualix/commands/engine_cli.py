"""Commands of the v3 engine: run, parse, list, show, check, plugins, publish, schema, init."""

from __future__ import annotations

import json
import signal
from pathlib import Path
from typing import List, Optional, Sequence

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from qualix.api import TaskOutcome
from qualix.engine import protocol
from qualix.engine import (
    ConfigError,
    Project,
    Reporter,
    RunOptions,
    Runner,
    Task,
    check,
    open_project,
    open_sinks,
    select,
)
from qualix.engine.lock import DirectoryLocks, LockError
from qualix.engine.run import executed_directories, plan, publish_only
from qualix.engine.config import find_config

console = Console()

STYLE = {"success": ("✓", "green"), "failed": ("✗", "red"), "error": ("✗", "red"),
         "blocked": ("⊘", "yellow"), "skipped": ("–", "dim")}


class ConsoleReporter(Reporter):
    def __init__(self, total: int, tail_lines: int = 20) -> None:
        self.total = total
        self.done = 0
        self.tail_lines = tail_lines

    def task_started(self, task: Task, log: Optional[str] = None) -> None:
        console.print(f"[dim]▶ {escape(task.id)}[/dim]")

    def sink_started(self, name: str) -> None:
        console.print(f"[cyan]Publishing {escape(name)}…[/cyan]")

    def sink_message(self, name: str, message: str) -> None:
        console.print(f"  [dim]{escape(name)}: {escape(message)}[/dim]")

    def sink_finished(self, name: str, seconds: float, error) -> None:
        if error:
            console.print(f"[red]✗ {escape(name)} failed after {seconds:.1f}s: {escape(error)}[/red]")
        else:
            console.print(f"[green]✓ {escape(name)}[/green] [dim]{seconds:.1f}s[/dim]")

    def message(self, text: str) -> None:
        console.print(f"[yellow]{escape(text)}[/yellow]")

    def task_finished(self, task: Task, outcome: TaskOutcome, tail: Sequence[str]) -> None:
        self.done += 1
        mark, color = STYLE.get(outcome.status, ("?", "white"))
        if outcome.allow_failure and outcome.status in ("failed", "error", "blocked"):
            color = "yellow"
        details = []
        if outcome.duration_sec:
            details.append(f"{outcome.duration_sec:.1f}s")
        if outcome.events:
            details.append(f"{outcome.records} records → {outcome.events} event(s)")
        if outcome.message:
            details.append(outcome.message)
        if outcome.gate_failures and outcome.status == "success":
            mark, color = "✗", "yellow" if outcome.allow_failure else "red"
        console.print(
            f"[{color}]{mark} [{self.done}/{self.total}] {escape(task.id)}[/{color}]"
            f"  [dim]{escape(' · '.join(details))}[/dim]"
        )
        for failure in outcome.gate_failures:
            console.print(f"    [{color}]{escape(failure)}[/{color}]")
        if tail and outcome.status in ("failed", "error"):
            for line in list(tail)[-self.tail_lines:]:
                console.print(f"    [dim]{escape(line)}[/dim]")
        if outcome.log and outcome.status in ("failed", "error"):
            console.print(f"    [dim]log: {escape(outcome.log)}[/dim]")


def _open(config: Optional[str], profile: Optional[List[str]]):
    from qualix.engine import find_config

    try:
        return open_project(find_config(config), profile or [],
                            warn=lambda message: console.print(f"[yellow]{escape(message)}[/yellow]"))
    except ConfigError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2)


class JsonlReporter(Reporter):
    """``--format jsonl``: protocol messages on stdout (see qualix.engine.protocol)."""

    def __init__(self, writer) -> None:
        self.writer = writer

    def task_started(self, task: Task, log: Optional[str] = None) -> None:
        self.writer.emit(protocol.TaskStarted, task=task.id, log=log)

    def task_finished(self, task: Task, outcome: TaskOutcome, tail: Sequence[str]) -> None:
        self.writer.emit(protocol.TaskFinished, **protocol.outcome_fields(outcome))

    def sink_started(self, name: str) -> None:
        self.writer.emit(protocol.SinkStarted, sink=name)

    def sink_message(self, name: str, message: str) -> None:
        self.writer.emit(protocol.SinkProgress, sink=name, message=message)

    def sink_finished(self, name: str, seconds: float, error) -> None:
        self.writer.emit(protocol.SinkFinished, sink=name, duration_sec=round(seconds, 3),
                         error=error)

    def message(self, text: str) -> None:
        self.writer.emit(protocol.Log, level="warning", text=text)


class _Stop(Exception):
    def __init__(self, code: int, message: str, status: str = "error") -> None:
        super().__init__(message)
        self.code, self.status = code, status


def _terminate(signum, frame):  # SIGTERM behaves like Ctrl+C: commands are killed cleanly
    raise KeyboardInterrupt


def run_command(config: Optional[str], selectors: Sequence[str], tags: Sequence[str],
                profiles: Sequence[str], jobs: Optional[int], deps: bool, dry_run: bool,
                fail_fast: bool, sinks: Optional[Sequence[str]], no_sinks: bool, verbose: bool,
                execute: bool = True, use_cache: bool = True, lock: bool = True,
                wait: bool = False, output: str = "text", run_id: Optional[str] = None,
                downstream: bool = False, reuse: Optional[str] = None) -> None:
    """``qualix run`` / ``qualix parse``. ``output``: ``text`` (console) or ``jsonl``."""
    if output not in ("text", "jsonl"):
        console.print(f"[red]Unknown format '{escape(output)}' (text, jsonl)[/red]")
        raise typer.Exit(code=2)
    jsonl = output == "jsonl"
    run_id = run_id or _new_run_id()
    writer = protocol.JsonlWriter(run_id) if jsonl else None
    human = Console(stderr=True) if jsonl else console
    signal.signal(signal.SIGTERM, _terminate)
    try:
        _run(config, selectors, tags, profiles, jobs, deps, dry_run, fail_fast, sinks,
             no_sinks, verbose, execute, use_cache, lock, wait, run_id, writer, human,
             "downstream" if downstream else ("deps" if deps else "only"), reuse)
    except _Stop as stop:
        if writer:
            if str(stop):
                writer.emit(protocol.Log, level="error", text=str(stop))
            writer.emit(protocol.RunFinished, status=stop.status, exit_code=stop.code,
                        message=str(stop))
        elif str(stop):
            human.print(f"[red]{escape(str(stop))}[/red]")
        raise typer.Exit(code=stop.code)


def _new_run_id() -> str:
    import uuid
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def _run(config, selectors, tags, profiles, jobs, deps, dry_run, fail_fast, sinks, no_sinks,
         verbose, execute, use_cache, lock, wait, run_id, writer, human, mode, reuse) -> None:
    try:
        path = find_config(config)
        project, app = open_project(path, list(profiles), warn=lambda m: (
            writer.emit(protocol.Log, level="warning", text=m) if writer
            else human.print(f"[yellow]{escape(m)}[/yellow]")))
        ids, explicit = plan(project, selectors, tags, mode)
    except ConfigError as exc:
        raise _Stop(2, str(exc))
    if not ids:
        raise _Stop(0, "No task selected.", "success")
    if dry_run:
        if writer:
            print(protocol.document("plan", run_id=run_id, tasks=_planned(project, ids, explicit,
                                                                        reuse)))
        else:
            _print_plan(project, ids, execute, explicit if reuse else None)
        return
    errors, warnings = check(project, app)
    for warning in warnings:
        if writer:
            writer.emit(protocol.Log, level="warning", text=warning)
        else:
            human.print(f"[yellow]warning: {escape(warning)}[/yellow]")
    if errors:
        raise _Stop(2, "\n".join(errors))
    reporter = JsonlReporter(writer) if writer else ConsoleReporter(len(ids))
    runner = Runner(project, app, {}, reporter, run_id=run_id)
    try:
        runner.sinks = {} if no_sinks else open_sinks(project, app, runner.run_id,
                                                      list(sinks) if sinks else None)
    except Exception as exc:
        raise _Stop(2, f"Cannot open sinks: {exc}")
    jobs = jobs or project.jobs
    if writer:
        writer.emit(protocol.RunStarted, project=project.name, config=str(project.config_path),
                    archive_dir=str(project.archive_dir), log_dir=str(runner.log_dir),
                    jobs=jobs, mode=mode, execute=execute, profiles=list(project.profiles),
                    tasks=_planned(project, ids, explicit, reuse))
    else:
        profile_note = f", profile {', '.join(project.profiles)}" if project.profiles else ""
        human.print(f"[bold]{escape(project.name)}[/bold]: {len(ids)} task(s), {jobs} job(s)"
                    f"{profile_note}")
    locks = DirectoryLocks(executed_directories(project, ids) if (lock and execute) else [],
                           f"{project.config_path}")
    try:
        locks.acquire(wait=wait, notify=reporter.message)
    except LockError as exc:
        raise _Stop(2, str(exc))
    options = RunOptions(jobs=jobs, execute=execute, fail_fast=fail_fast, verbose=verbose,
                         use_cache=use_cache, reuse=reuse,
                         reusable={t for t in ids if t not in explicit})
    try:
        outcomes = runner.run(ids, options)
    except KeyboardInterrupt:
        locks.release()
        done = list(runner.outcomes.values())
        if writer:
            writer.emit(protocol.RunFinished, status="cancelled", exit_code=130,
                        counts=protocol.counts(done), message="cancelled")
        else:
            human.print("\n[yellow]Cancelled.[/yellow]")
        raise typer.Exit(code=130)
    finally:
        locks.release()
    sink_errors = runner.close_sinks()
    failed = bool(sink_errors) or any(not outcome.ok for outcome in outcomes)
    if writer:
        for error in sink_errors:
            writer.emit(protocol.Log, level="error", text=error)
        writer.emit(protocol.RunFinished, status="failed" if failed else "success",
                    exit_code=1 if failed else 0, counts=protocol.counts(outcomes))
    else:
        for error in sink_errors:
            human.print(f"[red]{escape(error)}[/red]")
        _print_summary(outcomes)
    if failed:
        raise typer.Exit(code=1)


def _planned(project: Project, ids: Sequence[str], explicit, reuse) -> List[dict]:
    return [protocol.PlannedTask(
        id=t, component=project.tasks[t].component, name=project.tasks[t].name,
        needs=[d for d in project.tasks[t].needs if d in ids],
        after=[d for d in project.tasks[t].after if d in ids],
        explicit=t in explicit, reuse=bool(reuse) and t not in explicit,
    ).model_dump() for t in ids]


def _print_summary(outcomes: Sequence[TaskOutcome]) -> None:
    counts: dict = {}
    for outcome in outcomes:
        counts[outcome.status] = counts.get(outcome.status, 0) + 1
    parts = []
    for status, (_mark, color) in STYLE.items():
        if counts.get(status):
            parts.append(f"[{color}]{counts[status]} {status}[/{color}]")
    gated = sum(1 for outcome in outcomes if outcome.gate_failures)
    if gated:
        parts.append(f"[red]{gated} with failed gates[/red]")
    cached = sum(1 for outcome in outcomes if outcome.cached)
    if cached:
        parts.append(f"[dim]{cached} cached[/dim]")
    console.print("\n" + ", ".join(parts))
    failing = [o for o in outcomes if not o.ok]
    if failing:
        console.print("Re-run the failed tasks with: qualix run "
                      + " ".join(o.id for o in failing))


def _print_plan(project: Project, ids: Sequence[str], execute: bool,
                reusable_from: Optional[set] = None) -> None:
    console.print(f"[yellow]Plan ({len(ids)} task(s), in order):[/yellow]")
    for task_id in ids:
        task = project.tasks[task_id]
        state = "" if task.enabled else " [dim](disabled)[/dim]"
        if reusable_from is not None and task_id not in reusable_from:
            state += " [dim](reused if unchanged since a successful run)[/dim]"
        console.print(f"  [cyan]{escape(task_id)}[/cyan]{state}")
        if task.needs:
            console.print(f"      needs: {escape(', '.join(task.needs))}")
        if task.command and execute:
            for line in task.shell_commands:
                console.print(f"      $ {escape(line)}")
            console.print(f"      [dim]in {escape(str(task.cwd))}[/dim]")
        for spec in task.spec.parse_specs:
            console.print(f"      parse {escape(spec.with_)}: {escape(', '.join(spec.patterns) or '(default)')}")


def list_command(config: Optional[str], selectors: Sequence[str], tags: Sequence[str],
                 profiles: Sequence[str]) -> None:
    project, _app = _open(config, list(profiles))
    try:
        ids = select(project, selectors, tags, with_deps=False)
    except ConfigError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2)
    table = Table(title=f"{project.name} tasks", show_lines=False)
    for column in ("Task", "Command", "Parse", "Needs", "Tags"):
        table.add_column(column, overflow="fold")
    for task_id in ids:
        task = project.tasks[task_id]
        command = " && ".join(task.shell_commands)
        table.add_row(
            task_id if task.enabled else f"[dim]{task_id} (disabled)[/dim]",
            (command[:60] + "…") if len(command) > 61 else command,
            ", ".join(spec.with_ for spec in task.spec.parse_specs),
            ", ".join(task.needs),
            ", ".join(task.tags),
        )
    console.print(table)


def show_command(config: Optional[str], task_ids: Sequence[str], profiles: Sequence[str],
                 as_json: bool, provenance: bool = False) -> None:
    project, _app = _open(config, list(profiles))
    try:
        ids = select(project, task_ids, with_deps=False)
    except ConfigError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2)
    shown = {}
    for task_id in ids:
        task = project.tasks[task_id]
        data = task.spec.model_dump(mode="json", by_alias=True, exclude_defaults=True)
        data.pop("vars", None)
        shown[task_id] = {
            "cwd": str(task.cwd),
            "out": str(task.out),
            "timeout_sec": task.timeout,
            "needs": task.needs,
            "after": task.after,
            **{key: value for key, value in data.items() if key not in ("needs", "after", "cwd")},
        }
        if provenance:
            shown[task_id]["sources"] = dict(task.sources)
    if as_json:
        print(json.dumps(shown, indent=2))
        return
    import yaml

    print(yaml.safe_dump(shown, sort_keys=False, allow_unicode=True, width=1000), end="")


def check_command(config: Optional[str], profiles: Sequence[str], connect: bool = False) -> None:
    project, app = _open(config, list(profiles))
    errors, warnings = check(project, app)
    if connect and not errors:
        errors.extend(_check_connections(project, app))
    for warning in warnings:
        console.print(f"[yellow]warning: {escape(warning)}[/yellow]")
    for error in errors:
        console.print(f"[red]error: {escape(error)}[/red]")
    components = {task.component for task in project.tasks.values() if task.component}
    if errors:
        raise typer.Exit(code=1)
    console.print(f"[green]✓ {escape(str(project.config_path))} is valid[/green]: "
                  f"{len(components)} component(s), {len(project.tasks)} task(s), "
                  f"{len(project.sinks)} sink(s)")


def _check_connections(project: Project, app) -> List[str]:
    """Open every sink and read the history of each report store."""
    try:
        sinks = open_sinks(project, app, "check")
    except Exception as exc:
        return [f"sinks: {exc}"]
    errors = []
    for name, sink in sinks.items():
        store = getattr(sink, "store", None)
        if store is None:
            continue
        try:
            count = len(store.load(project.name))
            console.print(f"[green]✓ sink {escape(name)}: {count} event(s) stored[/green]")
        except Exception as exc:
            if "not found" in str(exc):
                console.print(f"[green]✓ sink {escape(name)}: empty (created on first run)[/green]")
            else:
                errors.append(f"sink {name}: {exc}")
    return errors


def plugins_command(config: Optional[str]) -> None:
    from qualix.engine.config import find_config, load_spec
    from qualix.engine.plugins import load_plugins

    references: List[str] = []
    base, autoload = None, True
    try:
        path = find_config(config)
        spec = load_spec(path)
        references, base, autoload = spec.plugins, path.resolve().parent, spec.autoload_plugins
    except ConfigError:
        pass  # no project: show what is installed
    app = load_plugins(references, base, autoload)
    table = Table(title="Plugins")
    table.add_column("Plugin")
    table.add_column("Version")
    for name, info in app.plugins.items():
        table.add_row(name, str(info.get("version")))
    console.print(table)
    table = Table(title="Parsers (parse.with)")
    for column in ("Name", "Report type", "Default files", "Description"):
        table.add_column(column, overflow="fold")
    for name, parser in sorted(app.parsers.items()):
        table.add_row(name, parser.report_type or "-", ", ".join(parser.default_files) or "-",
                      parser.description)
    console.print(table)
    table = Table(title="Sinks (sinks.<name>.use)")
    table.add_column("Name")
    table.add_column("Description")
    for name, sink in sorted(app.sinks.items()):
        table.add_row(name, sink.description)
    console.print(table)
    console.print("Report types: " + ", ".join(sorted(app.report_types)))
    if app.templates:
        console.print("Templates: " + ", ".join(sorted(app.templates)))
    for error in getattr(app, "load_errors", []):
        console.print(f"[yellow]warning: plugin failed to load: {escape(error)}[/yellow]")


def publish_command(config: Optional[str], names: Sequence[str], profiles: Sequence[str]) -> None:
    project, app = _open(config, list(profiles))
    reporter = ConsoleReporter(0)
    try:
        sinks = open_sinks(project, app, "publish", list(names) if names else None,
                           publish_only=True)
    except Exception as exc:
        console.print(f"[red]Cannot open sinks: {escape(str(exc))}[/red]")
        raise typer.Exit(code=2)
    errors = publish_only(project, app, sinks, reporter)
    if errors:
        raise typer.Exit(code=1)


def schema_command(config: Optional[str], output: Optional[str], events: bool = False) -> None:
    from qualix.engine.config import find_config, load_spec
    from qualix.engine.plugins import load_plugins
    from qualix.engine.schema import build_schema

    references: List[str] = []
    base, autoload = None, True
    try:
        path = find_config(config)
        spec = load_spec(path)
        references, base, autoload = spec.plugins, path.resolve().parent, spec.autoload_plugins
    except ConfigError:
        pass
    if events:
        from qualix.engine.schema import event_schema

        text = json.dumps(event_schema(), indent=2)
    else:
        text = json.dumps(build_schema(load_plugins(references, base, autoload)), indent=2)
    if output:
        Path(output).write_text(text + "\n", encoding="utf-8")
        console.print(f"[green]Wrote {output}[/green]")
    else:
        print(text)


INIT_TEMPLATE = '''# Qualix configuration. Reference: docs/CONFIGURATION.md
# Every task is just a command plus (optionally) report files to parse: use any build system,
# test runner or language. Paths are relative to this file unless absolute.
project = "{project}"

# Plugins providing parsers/sinks (installed ones are found automatically).
plugins = []

[vars]
# Reuse anywhere as ${{name}}; ${{env:NAME}} / ${{env:NAME:-default}} read the environment.

[defaults]          # applied to every task
timeout = "30m"

[sinks.history]     # where results go (JSON file or SQL URL such as "${{env:QUALIX_REPORT_DB}}")
use = "store"
target = ".qualix/history.json"

# A template is a reusable set of tasks; components pick one with `use`.
# [templates.make-c]
# tasks.build = {{ run = "make -j" }}
# tasks.test  = {{ run = "make test", needs = ["build"], parse = {{ with = "junit", files = "build/*.xml" }} }}

# [components.mylib]
# path = "libs/mylib"
# use = "make-c"

# [components.backend]          # no template: plain tasks
# path = "services/backend"
# tasks.test = {{ run = "pytest --junitxml=${{out}}/junit.xml", parse = {{ with = "junit", files = "${{out}}/junit.xml" }} }}

# [components.engine]
# path = "engine"
# tasks.test = {{ run = "cargo test", ok_exit_codes = [0, 101] }}

[profiles.ci]       # qualix run --profile ci
jobs = 4
'''


INIT_YAML = """# yaml-language-server: $schema=qualix.schema.json   (create it with: qualix schema -o qualix.schema.json)
# Qualix configuration. Reference: docs/CONFIGURATION.md
# Every task is just a command plus (optionally) report files to parse: use any build system,
# test runner or language. Paths are relative to this file unless absolute.
project: {project}

vars: {{}}          # reuse anywhere as ${{name}}; ${{env:NAME}} / ${{env:NAME:-default}} read the environment

defaults:          # applied to every task
  timeout: 30m

sinks:
  history:         # where results go (JSON file or SQL URL such as "${{env:QUALIX_REPORT_DB}}")
    use: store
    target: .qualix/history.json

# templates:       # reusable sets of tasks; components pick them with `use`
#   make-c:
#     tasks:
#       build: {{run: make -j}}
#       test:
#         run: make test
#         needs: [build]
#         parse: {{with: junit, files: build/*.xml}}

components: {{}}
#   mylib:
#     path: libs/mylib
#     use: make-c
#   backend:
#     path: services/backend
#     tasks:
#       test:
#         run: pytest --junitxml=${{out}}/junit.xml
#         ok_exit_codes: [0, 1]
#         parse: {{with: junit, files: "${{out}}/junit.xml"}}
#   engine:
#     path: engine
#     tasks:
#       test: {{run: cargo test}}

# gates:           # fail the run on quality limits
#   - {{report_type: unit_test, metric: tests.failed, max: 0}}
#   - {{report_type: coverage, metric: summary.line_percent, min: 80}}

profiles:
  ci:              # qualix run --profile ci
    jobs: 4
"""


def init_command(path: str, project: Optional[str], force: bool) -> None:
    target = Path(path)
    if target.exists() and not force:
        console.print(f"[red]{target} already exists (use --force to overwrite)[/red]")
        raise typer.Exit(code=1)
    name = project or Path.cwd().name
    suffix = target.suffix.lower()
    if suffix in (".yaml", ".yml"):
        text = INIT_YAML.format(project=name)
    elif suffix == ".toml":
        text = INIT_TEMPLATE.format(project=name)
    else:
        from qualix.engine.migrate import dump

        text = dump({"project": name, "sinks": {"history": {
            "use": "store", "target": ".qualix/history.json"}}, "components": {}}, target)
    target.write_text(text, encoding="utf-8")
    console.print(f"[green]Created {target}[/green]. Next: edit it, then 'qualix check' and "
                  f"'qualix run --dry-run'.")


# -- machine-readable read commands (--format json) -----------------------------------------------

def _load_or_fail(config: Optional[str], profiles: Sequence[str], output: str):
    """(project, app), or a JSON error document / console error and exit code 2."""
    try:
        path = find_config(config)
        return open_project(path, list(profiles), warn=lambda m: Console(stderr=True).print(
            f"[yellow]{escape(m)}[/yellow]"))
    except ConfigError as exc:
        if output == "json":
            print(protocol.document("error", valid=False, errors=_structured([str(exc)]),
                                    warnings=[]))
        else:
            console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2)


def _structured(messages: Sequence[str]) -> List[dict]:
    """Split validation messages into {location, message} (location: a dotted config path, a
    task id or a sink, when recognizable)."""
    import re

    result = []
    for text in messages:
        lines = text.splitlines()
        details = [line[4:] for line in lines[1:] if line.startswith("  - ")]
        if details:
            where = lines[0].split(": invalid configuration")[0]
            option = re.match(r"^(\S+): (parse '[^']+'|sinks\.\S+)$", where)
            task = re.match(r"^task '([^']+)'$", where)
            for detail in details:
                location, _, message = detail.partition(": ")
                if task:
                    result.append({"location": task.group(1), "field": location,
                                   "message": f"{location}: {message}"})
                elif option:  # a plugin option of a task: point at the task, name the field
                    result.append({"location": option.group(1), "field": location,
                                   "message": f"{option.group(2)}: {location}: {message}"})
                elif where.startswith("sinks."):
                    result.append({"location": where, "field": location,
                                   "message": f"{location}: {message}"})
                else:
                    result.append({"location": location, "message": message, "source": where})
            continue
        match = re.match(r"^(gate [^:]+|sinks\.[\w.-]+|[\w.-]+(?::[\w.-]+)?): (.*)$", text, re.S)
        if match:
            result.append({"location": match.group(1), "message": match.group(2)})
        else:
            result.append({"location": None, "message": text})
    return result


def task_document(task: Task) -> dict:
    data = task.spec.model_dump(mode="json", by_alias=True, exclude_defaults=True)
    data.pop("vars", None)
    return {
        "id": task.id, "name": task.name, "component": task.component,
        "description": task.spec.description, "enabled": task.enabled,
        "tags": list(task.tags), "commands": list(task.shell_commands),
        "has_command": task.command is not None, "cwd": str(task.cwd), "out": str(task.out),
        "timeout_sec": task.timeout, "needs": list(task.needs), "after": list(task.after),
        "parse": [{"with": p.with_, "files": p.patterns} for p in task.spec.parse_specs],
        "allow_failure": task.spec.allow_failure, "cache": task.spec.cache,
        "sinks": task.spec.sinks, "metadata": dict(task.metadata),
        "sources": dict(task.sources), "spec": data,
    }


def graph_command(config: Optional[str], selectors: Sequence[str], tags: Sequence[str],
                  profiles: Sequence[str], output: str) -> None:
    from qualix.engine.config import included_files

    project, _app = _load_or_fail(config, profiles, "json" if output == "json" else "text")
    try:
        ids = select(project, selectors, tags, with_deps=bool(selectors or tags))
    except ConfigError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2)
    chosen = set(ids)
    edges = [{"from": dep, "to": t, "kind": kind}
             for t in ids for kind, deps in (("needs", project.tasks[t].needs),
                                             ("after", project.tasks[t].after))
             for dep in deps if dep in chosen]
    if output == "json":
        components = [{"name": name, "description": spec.description, "path": spec.path,
                       "tags": list(spec.tags), "enabled": spec.enabled,
                       "use": [spec.use] if isinstance(spec.use, str) else list(spec.use)}
                      for name, spec in project.spec.components.items()]
        print(protocol.document(
            "graph", project=project.name, config=str(project.config_path),
            config_files=[str(p) for p in included_files(project.config_path)],
            archive_dir=str(project.archive_dir), jobs=project.jobs,
            profiles=list(project.profiles), components=components,
            sinks=[{"name": n, "use": s.use or n, "when": s.when}
                   for n, s in project.sinks.items()],
            tasks=[task_document(project.tasks[t]) for t in ids], edges=edges))
    elif output in ("dot", "mermaid"):
        print(_graph_text(project, ids, edges, output))
    else:
        console.print(f"[red]Unknown format '{escape(output)}' (json, dot, mermaid)[/red]")
        raise typer.Exit(code=2)


def _graph_text(project: Project, ids: Sequence[str], edges: Sequence[dict], output: str) -> str:
    def node(task_id: str) -> str:
        return "n_" + "".join(c if c.isalnum() else "_" for c in task_id)

    by_component: dict = {}
    for task_id in ids:
        by_component.setdefault(project.tasks[task_id].component, []).append(task_id)
    lines = []
    if output == "dot":
        lines.append("digraph qualix {\n  rankdir=LR;\n  node [shape=box, style=rounded];")
        for component, members in by_component.items():
            indent = "  "
            if component:
                lines.append(f'  subgraph "cluster_{component}" {{\n    label="{component}";')
                indent = "    "
            for task_id in members:
                lines.append(f'{indent}{node(task_id)} [label="{project.tasks[task_id].name}"];')
            if component:
                lines.append("  }")
        for edge in edges:
            style = "" if edge["kind"] == "needs" else " [style=dashed]"
            lines.append(f"  {node(edge['from'])} -> {node(edge['to'])}{style};")
        lines.append("}")
    else:
        lines.append("flowchart LR")
        for component, members in by_component.items():
            if component:
                lines.append(f'  subgraph {node(component)}["{component}"]')
            for task_id in members:
                lines.append(f'    {node(task_id)}["{project.tasks[task_id].name}"]')
            if component:
                lines.append("  end")
        for edge in edges:
            arrow = "-->" if edge["kind"] == "needs" else "-.->"
            lines.append(f"  {node(edge['from'])} {arrow} {node(edge['to'])}")
    return "\n".join(lines)


def list_json(config: Optional[str], selectors: Sequence[str], tags: Sequence[str],
              profiles: Sequence[str]) -> None:
    project, _app = _load_or_fail(config, profiles, "json")
    try:
        ids = select(project, selectors, tags, with_deps=False)
    except ConfigError as exc:
        print(protocol.document("error", valid=False, errors=_structured([str(exc)])))
        raise typer.Exit(code=2)
    print(protocol.document("tasks", project=project.name,
                            tasks=[task_document(project.tasks[t]) for t in ids]))


def check_json(config: Optional[str], profiles: Sequence[str], connect: bool) -> None:
    from qualix.engine.config import included_files

    project, app = _load_or_fail(config, profiles, "json")
    errors, warnings = check(project, app)
    if connect and not errors:
        errors.extend(_check_connections(project, app))
    components = {task.component for task in project.tasks.values() if task.component}
    print(protocol.document(
        "check", valid=not errors, errors=_structured(errors), warnings=_structured(warnings),
        project=project.name, config=str(project.config_path),
        config_files=[str(p) for p in included_files(project.config_path)],
        summary={"components": len(components), "tasks": len(project.tasks),
                 "sinks": len(project.sinks)}))
    if errors:
        raise typer.Exit(code=1)


def plugin_document(cls, kind: str) -> dict:
    from qualix.api import AnyOptions

    options = cls.Options
    schema = ({"type": "object", "additionalProperties": True} if options is AnyOptions
              else options.model_json_schema())
    document = {
        "name": cls.name, "kind": kind, "title": cls.title or cls.name,
        "description": cls.description, "category": cls.category, "icon": cls.icon,
        "docs_url": cls.docs_url, "examples": list(cls.examples), "options_schema": schema,
    }
    if kind == "parser":
        document.update(report_type=cls.report_type, default_files=list(cls.default_files),
                        files_required=cls.files_required)
    return document


def plugins_json(config: Optional[str]) -> None:
    from qualix.engine.config import load_spec
    from qualix.engine.plugins import load_plugins

    references: List[str] = []
    base, autoload = None, True
    try:
        path = find_config(config)
        spec = load_spec(path)
        references, base, autoload = spec.plugins, path.resolve().parent, spec.autoload_plugins
    except ConfigError:
        pass
    app = load_plugins(references, base, autoload)
    print(protocol.document(
        "plugins",
        plugins=[{"name": n, **info} for n, info in app.plugins.items()],
        parsers=[plugin_document(c, "parser") for _n, c in sorted(app.parsers.items())],
        sinks=[plugin_document(c, "sink") for _n, c in sorted(app.sinks.items())],
        report_types=[{"name": n, "description": r.description}
                      for n, r in sorted(app.report_types.items())],
        templates=app.templates,
        load_errors=list(getattr(app, "load_errors", []))))
