"""Command implementations: argument handling, console output and exit codes.

All logic lives in the library (``qualix-core``): :mod:`qualix.engine.session` runs,
:mod:`qualix.engine.documents` builds what ``--format json`` prints.
"""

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
from qualix.engine import (
    ConfigError,
    Project,
    Reporter,
    Task,
    documents,
    open_project,
    protocol,
    select,
    session,
)
from qualix.engine.config import find_config

console = Console()
errors = Console(stderr=True)

STYLE = {
    "success": ("✓", "green"),
    "failed": ("✗", "red"),
    "error": ("✗", "red"),
    "blocked": ("⊘", "yellow"),
    "skipped": ("–", "dim"),
}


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
            console.print(
                f"[red]✗ {escape(name)} failed after {seconds:.1f}s: {escape(error)}[/red]"
            )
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
            for line in list(tail)[-self.tail_lines :]:
                console.print(f"    [dim]{escape(line)}[/dim]")
        if outcome.log and outcome.status in ("failed", "error"):
            console.print(f"    [dim]log: {escape(outcome.log)}[/dim]")


def _warn(message: str) -> None:
    errors.print(f"[yellow]{escape(message)}[/yellow]")


def _open(config: Optional[str], profiles: Sequence[str], output: str = "text"):
    """(project, app), or the error (console, or a JSON error document) and exit code 2."""
    try:
        return open_project(find_config(config), list(profiles), warn=_warn)
    except ConfigError as exc:
        if output == "json":
            print(protocol.document(**documents.error_document(exc)))
        else:
            console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2) from None


def _select(
    project: Project, selectors: Sequence[str], tags: Sequence[str] = (), with_deps: bool = False
) -> List[str]:
    try:
        return select(project, selectors, tags, with_deps=with_deps)
    except ConfigError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=2) from None


# -- run / parse ----------------------------------------------------------------------------------


def _terminate(signum, frame):  # SIGTERM behaves like Ctrl+C: commands are killed cleanly
    raise KeyboardInterrupt


def run_command(request: session.RunRequest, dry_run: bool = False, output: str = "text") -> None:
    """``qualix run`` / ``qualix parse``. ``output``: ``text`` (console) or ``jsonl``."""
    if output not in ("text", "jsonl"):
        console.print(f"[red]Unknown format '{escape(output)}' (text, jsonl)[/red]")
        raise typer.Exit(code=2)
    request.run_id = request.run_id or session.new_run_id()
    writer = protocol.JsonlWriter(request.run_id) if output == "jsonl" else None
    signal.signal(signal.SIGTERM, _terminate)

    def warn(message: str) -> None:
        if writer:
            writer.emit(protocol.Log, level="warning", text=message)
        else:
            _warn(message)

    try:
        prepared = session.prepare(request, warn=warn, validate=not dry_run)
        for warning in prepared.warnings:
            warn(f"warning: {warning}")
        if dry_run:
            _show_plan(prepared, writer)
            return
        if writer:
            reporter: Reporter = protocol.JsonlReporter(writer)

            def started(runner) -> None:
                writer.emit(
                    protocol.RunStarted,
                    project=prepared.project.name,
                    config=str(prepared.project.config_path),
                    archive_dir=str(prepared.project.archive_dir),
                    log_dir=str(runner.log_dir),
                    jobs=prepared.jobs,
                    mode=request.mode,
                    execute=request.execute,
                    profiles=list(prepared.project.profiles),
                    tasks=documents.planned_tasks(
                        prepared.project, prepared.ids, prepared.explicit, request.reuse
                    ),
                )
        else:
            reporter = ConsoleReporter(len(prepared.ids))

            def started(runner) -> None:
                project = prepared.project
                profile_note = (
                    f", profile {', '.join(project.profiles)}" if project.profiles else ""
                )
                console.print(
                    f"[bold]{escape(project.name)}[/bold]: {len(prepared.ids)} "
                    f"task(s), {prepared.jobs} job(s){profile_note}"
                )

        result = session.execute(prepared, reporter, on_start=started)
    except session.SessionError as stop:
        if writer:
            if str(stop) and stop.exit_code:
                writer.emit(protocol.Log, level="error", text=str(stop))
            writer.emit(
                protocol.RunFinished,
                status=stop.status,
                exit_code=stop.exit_code,
                message=str(stop),
            )
        elif str(stop):
            console.print(
                f"[red]{escape(str(stop))}[/red]"
                if stop.exit_code
                else f"[yellow]{escape(str(stop))}[/yellow]"
            )
        raise typer.Exit(code=stop.exit_code) from None
    if writer:
        for error in result.sink_errors:
            writer.emit(protocol.Log, level="error", text=error)
        writer.emit(
            protocol.RunFinished,
            status=result.status,
            exit_code=result.exit_code,
            counts=result.counts,
            message="cancelled" if result.status == "cancelled" else "",
        )
    elif result.status == "cancelled":
        console.print("\n[yellow]Cancelled.[/yellow]")
    else:
        for error in result.sink_errors:
            console.print(f"[red]{escape(error)}[/red]")
        _print_summary(result.outcomes)
    if result.exit_code:
        raise typer.Exit(code=result.exit_code)


def _show_plan(prepared: session.Prepared, writer) -> None:
    project, ids, request = prepared.project, prepared.ids, prepared.request
    if writer:
        print(
            protocol.document(
                "plan",
                run_id=prepared.run_id,
                tasks=documents.planned_tasks(project, ids, prepared.explicit, request.reuse),
            )
        )
        return
    console.print(f"[yellow]Plan ({len(ids)} task(s), in order):[/yellow]")
    for task_id in ids:
        task = project.tasks[task_id]
        state = "" if task.enabled else " [dim](disabled)[/dim]"
        if request.reuse and task_id not in prepared.explicit:
            state += " [dim](reused if unchanged since a successful run)[/dim]"
        console.print(f"  [cyan]{escape(task_id)}[/cyan]{state}")
        if task.needs:
            console.print(f"      needs: {escape(', '.join(task.needs))}")
        if task.command and request.execute:
            for line in task.shell_commands:
                console.print(f"      $ {escape(line)}")
            console.print(f"      [dim]in {escape(str(task.cwd))}[/dim]")
        for spec in task.spec.parse_specs:
            files = ", ".join(spec.patterns) or "(default)"
            console.print(f"      parse {escape(spec.with_)}: {escape(files)}")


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
        console.print("Re-run the failed tasks with: qualix run " + " ".join(o.id for o in failing))


# -- read commands --------------------------------------------------------------------------------


def list_command(
    config: Optional[str],
    selectors: Sequence[str],
    tags: Sequence[str],
    profiles: Sequence[str],
    output: str = "text",
) -> None:
    project, _app = _open(config, profiles, output)
    ids = _select(project, selectors, tags)
    if output == "json":
        print(
            protocol.document(
                "tasks",
                project=project.name,
                tasks=[documents.task_document(project.tasks[t]) for t in ids],
            )
        )
        return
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


def show_command(
    config: Optional[str],
    task_ids: Sequence[str],
    profiles: Sequence[str],
    as_json: bool,
    provenance: bool = False,
) -> None:
    project, _app = _open(config, profiles)
    shown = {
        task_id: documents.resolved_task(project.tasks[task_id], provenance)
        for task_id in _select(project, task_ids)
    }
    if as_json:
        print(json.dumps(shown, indent=2))
        return
    import yaml

    print(yaml.safe_dump(shown, sort_keys=False, allow_unicode=True, width=1000), end="")


def graph_command(
    config: Optional[str],
    selectors: Sequence[str],
    tags: Sequence[str],
    profiles: Sequence[str],
    output: str,
) -> None:
    if output not in ("json", "dot", "mermaid"):
        console.print(f"[red]Unknown format '{escape(output)}' (json, dot, mermaid)[/red]")
        raise typer.Exit(code=2)
    project, _app = _open(config, profiles, "json" if output == "json" else "text")
    ids = _select(project, selectors, tags, with_deps=bool(selectors or tags))
    if output == "json":
        print(protocol.document(**documents.graph_document(project, ids)))
    else:
        print(documents.graph_text(project, ids, output))


def check_command(
    config: Optional[str], profiles: Sequence[str], connect: bool = False, output: str = "text"
) -> None:
    project, app = _open(config, profiles, output)
    if output == "json":
        document = documents.check_document(project, app, connect)
        print(protocol.document(**document))
        if not document["valid"]:
            raise typer.Exit(code=1)
        return
    from qualix.engine import check

    problems, warnings = check(project, app)
    if connect and not problems:
        more, notes = documents.check_connections(project, app)
        problems.extend(more)
        for note in notes:
            console.print(f"[green]✓ {escape(note)}[/green]")
    for warning in warnings:
        console.print(f"[yellow]warning: {escape(warning)}[/yellow]")
    for problem in problems:
        console.print(f"[red]error: {escape(problem)}[/red]")
    if problems:
        raise typer.Exit(code=1)
    components = {task.component for task in project.tasks.values() if task.component}
    console.print(
        f"[green]✓ {escape(str(project.config_path))} is valid[/green]: "
        f"{len(components)} component(s), {len(project.tasks)} task(s), "
        f"{len(project.sinks)} sink(s)"
    )


def plugins_command(config: Optional[str], output: str = "text") -> None:
    app = documents.plugins_for(config)
    if output == "json":
        print(protocol.document(**documents.plugins_document(app)))
        return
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
        table.add_row(
            name,
            parser.report_type or "-",
            ", ".join(parser.default_files) or "-",
            parser.description,
        )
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
    project, app = _open(config, profiles)
    try:
        problems = session.publish(project, app, ConsoleReporter(0), list(names) or None)
    except session.SessionError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=exc.exit_code) from None
    if problems:
        raise typer.Exit(code=1)


def schema_command(config: Optional[str], output: Optional[str], kind: str = "config") -> None:
    from qualix.engine.protocol import protocol_schema
    from qualix.engine.schema import build_schema, event_schema

    if kind == "events":
        schema = event_schema()
    elif kind == "protocol":
        schema = protocol_schema()
    else:
        schema = build_schema(documents.plugins_for(config))
    text = json.dumps(schema, indent=2)
    if output:
        Path(output).write_text(text + "\n", encoding="utf-8")
        console.print(f"[green]Wrote {output}[/green]")
    else:
        print(text)


# -- files ----------------------------------------------------------------------------------------


def write_file(target: Path, text: str, force: bool) -> None:
    if target.exists() and not force:
        console.print(f"[red]{target} already exists (use --force to overwrite)[/red]")
        raise typer.Exit(code=1)
    target.write_text(text, encoding="utf-8")


def convert_command(
    source: str, output: str, force: bool, optimize: bool, migrate: bool = False
) -> None:
    from qualix.engine.migrate import convert_file, migrate_file

    source_path, target = Path(source), Path(output)
    if not force and target.exists():
        console.print(f"[red]{target} already exists (use --force to overwrite)[/red]")
        raise typer.Exit(code=1)
    try:
        text, notes = (migrate_file if migrate else convert_file)(source_path, target, optimize)
    except (ConfigError, ValueError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    write_file(target, text, force=True)
    console.print(
        f"[green]Wrote {target}[/green] ({source_path.stat().st_size:,} → "
        f"{target.stat().st_size:,} bytes)"
    )
    for note in notes:
        console.print(f"  [yellow]•[/yellow] {escape(note)}")
    if migrate:
        console.print(
            f"Review it with: qualix check -c {target}  and  qualix run -c {target} --dry-run"
        )
    else:
        console.print(f"Check it with: qualix check -c {target}")


INIT_TOML = """# Qualix configuration. Reference: docs/CONFIGURATION.md
# Every task is just a command plus (optionally) report files to parse: use any build system,
# test runner or language. Paths are relative to this file unless absolute.
project = "{project}"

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

[profiles.ci]       # qualix run --profile ci
jobs = 4
"""  # noqa: E501  (the generated file's comments)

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

# gates:           # fail the run on quality limits
#   - {{report_type: unit_test, metric: tests.failed, max: 0}}
#   - {{report_type: coverage, metric: summary.line_percent, min: 80}}

profiles:
  ci:              # qualix run --profile ci
    jobs: 4
"""  # noqa: E501  (the generated file's comments)


def init_command(path: str, project: Optional[str], force: bool) -> None:
    target = Path(path)
    name = project or Path.cwd().name
    suffix = target.suffix.lower()
    if suffix in (".yaml", ".yml"):
        text = INIT_YAML.format(project=name)
    elif suffix == ".toml":
        text = INIT_TOML.format(project=name)
    else:
        from qualix.engine.migrate import dump

        text = dump(
            {
                "project": name,
                "sinks": {"history": {"use": "store", "target": ".qualix/history.json"}},
                "components": {},
            },
            target,
        )
    write_file(target, text, force)
    console.print(
        f"[green]Created {target}[/green]. Next: edit it, then 'qualix check' and "
        f"'qualix run --dry-run'."
    )
