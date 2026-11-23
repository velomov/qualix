"""Commands of the v3 engine: run, parse, list, show, check, plugins, publish, schema, init."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional, Sequence

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from qualix.api import TaskOutcome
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
from qualix.engine.run import publish_only

console = Console()

STYLE = {"success": ("✓", "green"), "failed": ("✗", "red"), "error": ("✗", "red"),
         "blocked": ("⊘", "yellow"), "skipped": ("–", "dim")}


class ConsoleReporter(Reporter):
    def __init__(self, total: int, tail_lines: int = 20) -> None:
        self.total = total
        self.done = 0
        self.tail_lines = tail_lines

    def task_started(self, task: Task) -> None:
        console.print(f"[dim]▶ {escape(task.id)}[/dim]")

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
        console.print(
            f"[{color}]{mark} [{self.done}/{self.total}] {escape(task.id)}[/{color}]"
            f"  [dim]{escape(' · '.join(details))}[/dim]"
        )
        if tail and outcome.status in ("failed", "error"):
            for line in list(tail)[-self.tail_lines:]:
                console.print(f"    [dim]{escape(line)}[/dim]")
        if outcome.log and outcome.status in ("failed", "error"):
            console.print(f"    [dim]log: {escape(outcome.log)}[/dim]")


def _open(config: Optional[str], profile: Optional[List[str]]):
    from qualix.engine import find_config

    try:
        return open_project(find_config(config), profile or [])
    except ConfigError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2)


def run_command(config: Optional[str], selectors: Sequence[str], tags: Sequence[str],
                profiles: Sequence[str], jobs: Optional[int], deps: bool, dry_run: bool,
                fail_fast: bool, sinks: Optional[Sequence[str]], no_sinks: bool, verbose: bool,
                execute: bool = True) -> None:
    project, app = _open(config, list(profiles))
    try:
        ids = select(project, selectors, tags, with_deps=deps)
    except ConfigError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2)
    if not ids:
        console.print("[yellow]No task selected.[/yellow]")
        return
    if dry_run:
        _print_plan(project, ids, execute)
        return
    errors, warnings = check(project, app)
    for warning in warnings:
        console.print(f"[yellow]warning: {escape(warning)}[/yellow]")
    if errors:
        for error in errors:
            console.print(f"[red]{escape(error)}[/red]")
        raise typer.Exit(code=2)
    runner = Runner(project, app, {}, ConsoleReporter(len(ids)))
    try:
        runner.sinks = {} if no_sinks else open_sinks(project, app, runner.run_id,
                                                      list(sinks) if sinks else None)
    except Exception as exc:
        console.print(f"[red]Cannot open sinks: {escape(str(exc))}[/red]")
        raise typer.Exit(code=2)
    jobs = jobs or project.jobs
    profile_note = f", profile {', '.join(project.profiles)}" if project.profiles else ""
    console.print(f"[bold]{escape(project.name)}[/bold]: {len(ids)} task(s), {jobs} job(s)"
                  f"{profile_note}")
    outcomes = runner.run(ids, RunOptions(jobs=jobs, execute=execute, fail_fast=fail_fast,
                                          verbose=verbose))
    sink_errors = runner.close_sinks()
    for error in sink_errors:
        console.print(f"[red]{escape(error)}[/red]")
    _print_summary(outcomes)
    if sink_errors or any(not outcome.ok for outcome in outcomes):
        raise typer.Exit(code=1)


def _print_summary(outcomes: Sequence[TaskOutcome]) -> None:
    counts: dict = {}
    for outcome in outcomes:
        counts[outcome.status] = counts.get(outcome.status, 0) + 1
    parts = []
    for status, (_mark, color) in STYLE.items():
        if counts.get(status):
            parts.append(f"[{color}]{counts[status]} {status}[/{color}]")
    console.print("\n" + ", ".join(parts))
    failing = [o for o in outcomes if not o.ok]
    if failing:
        console.print("Re-run the failed tasks with: qualix run "
                      + " ".join(o.id for o in failing))


def _print_plan(project: Project, ids: Sequence[str], execute: bool) -> None:
    console.print(f"[yellow]Plan ({len(ids)} task(s), in order):[/yellow]")
    for task_id in ids:
        task = project.tasks[task_id]
        state = "" if task.enabled else " [dim](disabled)[/dim]"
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
                 as_json: bool) -> None:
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
    if as_json:
        print(json.dumps(shown, indent=2))
        return
    import yaml

    print(yaml.safe_dump(shown, sort_keys=False, allow_unicode=True, width=1000), end="")


def check_command(config: Optional[str], profiles: Sequence[str]) -> None:
    project, app = _open(config, list(profiles))
    errors, warnings = check(project, app)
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
    try:
        sinks = open_sinks(project, app, "publish", list(names) if names else None,
                           publish_only=True)
    except Exception as exc:
        console.print(f"[red]Cannot open sinks: {escape(str(exc))}[/red]")
        raise typer.Exit(code=2)
    errors = publish_only(project, app, sinks)
    for error in errors:
        console.print(f"[red]{escape(error)}[/red]")
    if errors:
        raise typer.Exit(code=1)
    console.print(f"[green]Published: {', '.join(sinks) or 'nothing'}[/green]")


def schema_command(config: Optional[str], output: Optional[str]) -> None:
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


def init_command(path: str, project: Optional[str], force: bool) -> None:
    target = Path(path)
    if target.exists() and not force:
        console.print(f"[red]{target} already exists (use --force to overwrite)[/red]")
        raise typer.Exit(code=1)
    name = project or Path.cwd().name
    target.write_text(INIT_TEMPLATE.format(project=name), encoding="utf-8")
    console.print(f"[green]Created {target}[/green]. Next: edit it, then 'qualix check' and "
                  f"'qualix run --dry-run'.")
