"""Qualix command line."""

from pathlib import Path
from typing import List, Optional

import typer
from rich.console import Console

from qualix.version import __version__

app = typer.Typer(
    help="Qualix - run quality tasks (tests, analysis, builds), parse their reports and publish "
    "the results.",
    no_args_is_help=True,
)
console = Console()

CONFIG_OPTION = typer.Option(
    None, "--config", "-c",
    help="Configuration file (default: qualix.toml/.yaml/.yml/.json here or in a parent directory)",
)
PROFILE_OPTION = typer.Option(None, "--profile", "-p", help="Apply a profile (repeatable)")
TAG_OPTION = typer.Option(None, "--tag", "-t", help="Only tasks with this tag (repeatable, OR)")
SELECTORS = typer.Argument(
    None, help="Tasks: 'comp:task', a component, a task name or a glob ('*:test'). Default: all"
)


@app.command()
def run(
    selectors: Optional[List[str]] = SELECTORS,
    config: Optional[str] = CONFIG_OPTION,
    tag: Optional[List[str]] = TAG_OPTION,
    profile: Optional[List[str]] = PROFILE_OPTION,
    dry_run: bool = typer.Option(False, "--dry-run", "-n", help="Show the plan without running"),
    jobs: Optional[int] = typer.Option(
        None, "--jobs", "-j", min=1, help="Tasks run at the same time (default: 'jobs' in config)"
    ),
    no_deps: bool = typer.Option(False, "--no-deps", help="Do not add the 'needs' of selected tasks"),
    fail_fast: bool = typer.Option(False, "--fail-fast", "-x", help="Stop at the first failure"),
    sink: Optional[List[str]] = typer.Option(None, "--sink", help="Only these sinks (repeatable)"),
    no_sinks: bool = typer.Option(False, "--no-sinks", help="Do not publish anything"),
    no_cache: bool = typer.Option(False, "--no-cache", help="Run cached tasks even if unchanged"),
    downstream: bool = typer.Option(
        False, "--downstream", help="Also run every task depending on the selected ones"),
    reuse: bool = typer.Option(
        False, "--reuse",
        help="Skip dependencies (not the selected tasks) that succeeded in an earlier run and "
        "did not change since"),
    reuse_from: Optional[str] = typer.Option(
        None, "--reuse-from", help="Like --reuse, but only results of this run id"),
    output: str = typer.Option(
        "text", "--format", "-f", help="text, or jsonl (protocol messages on stdout)"),
    run_id: Optional[str] = typer.Option(None, "--run-id", help="Run id (default: generated)"),
    wait: bool = typer.Option(False, "--wait", help="Wait for other runs using the same directories"),
    no_lock: bool = typer.Option(False, "--no-lock", help="Do not lock working directories"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Print every task's full output"),
) -> None:
    """Run tasks: execute their commands, parse their reports and publish the results."""
    from qualix.commands.engine_cli import run_command

    run_command(config, selectors or [], tag or [], profile or [], jobs, not no_deps, dry_run,
                fail_fast, sink, no_sinks, verbose, use_cache=not no_cache, lock=not no_lock,
                wait=wait, output=output, run_id=run_id, downstream=downstream,
                reuse=reuse_from or ("any" if reuse else None))


@app.command("parse")
def parse_reports(
    selectors: Optional[List[str]] = SELECTORS,
    config: Optional[str] = CONFIG_OPTION,
    tag: Optional[List[str]] = TAG_OPTION,
    profile: Optional[List[str]] = PROFILE_OPTION,
    sink: Optional[List[str]] = typer.Option(None, "--sink", help="Only these sinks"),
    no_sinks: bool = typer.Option(False, "--no-sinks", help="Parse only, publish nothing"),
    output: str = typer.Option("text", "--format", "-f", help="text or jsonl"),
    run_id: Optional[str] = typer.Option(None, "--run-id", help="Run id (default: generated)"),
) -> None:
    """Parse the existing reports of tasks without running their commands."""
    from qualix.commands.engine_cli import run_command

    run_command(config, selectors or [], tag or [], profile or [], None, False, False, False,
                sink, no_sinks, False, execute=False, lock=False, output=output, run_id=run_id)


@app.command("list")
def list_tasks(
    selectors: Optional[List[str]] = typer.Argument(None, help="Filter (as for 'run')"),
    config: Optional[str] = CONFIG_OPTION,
    tag: Optional[List[str]] = TAG_OPTION,
    profile: Optional[List[str]] = PROFILE_OPTION,
    output: str = typer.Option("text", "--format", "-f", help="text or json"),
) -> None:
    """List tasks with their command, parser, needs and tags."""
    from qualix.commands.engine_cli import list_command, list_json

    if output == "json":
        list_json(config, selectors or [], tag or [], profile or [])
    else:
        list_command(config, selectors or [], tag or [], profile or [])


@app.command()
def graph(
    selectors: Optional[List[str]] = typer.Argument(
        None, help="Only these tasks and their needs (as for 'run'). Default: all"),
    config: Optional[str] = CONFIG_OPTION,
    tag: Optional[List[str]] = TAG_OPTION,
    profile: Optional[List[str]] = PROFILE_OPTION,
    output: str = typer.Option("json", "--format", "-f", help="json, dot or mermaid"),
) -> None:
    """The task graph (needs and after) as JSON, Graphviz DOT or Mermaid."""
    from qualix.commands.engine_cli import graph_command

    graph_command(config, selectors or [], tag or [], profile or [], output)


@app.command()
def show(
    tasks: List[str] = typer.Argument(..., help="Tasks to show (as for 'run')"),
    config: Optional[str] = CONFIG_OPTION,
    profile: Optional[List[str]] = PROFILE_OPTION,
    as_json: bool = typer.Option(False, "--json", help="JSON instead of YAML"),
    output: str = typer.Option("yaml", "--format", "-f", help="yaml or json"),
    provenance: bool = typer.Option(
        False, "--provenance", help="Also show where each field was set (template, component...)"),
) -> None:
    """Show tasks fully resolved (templates, defaults and variables applied)."""
    from qualix.commands.engine_cli import show_command

    show_command(config, tasks, profile or [], as_json or output == "json", provenance)


@app.command()
def check(
    config: Optional[str] = CONFIG_OPTION,
    profile: Optional[List[str]] = PROFILE_OPTION,
    connect: bool = typer.Option(False, "--connect", help="Also open the sinks and report stores"),
    output: str = typer.Option("text", "--format", "-f", help="text or json"),
) -> None:
    """Validate the configuration, plugin options, gates and sinks without running anything."""
    from qualix.commands.engine_cli import check_command, check_json

    if output == "json":
        check_json(config, profile or [], connect)
    else:
        check_command(config, profile or [], connect)


@app.command(hidden=True)
def validate(config: Optional[str] = CONFIG_OPTION) -> None:
    """Deprecated alias of 'check'."""
    from qualix.commands.engine_cli import check_command

    check_command(config, [])


@app.command()
def plugins(
    config: Optional[str] = CONFIG_OPTION,
    output: str = typer.Option("text", "--format", "-f", help="text or json"),
) -> None:
    """List plugins, parsers, sinks, report types and templates (json: with option schemas)."""
    from qualix.commands.engine_cli import plugins_command, plugins_json

    if output == "json":
        plugins_json(config)
    else:
        plugins_command(config)


@app.command()
def publish(
    sinks: Optional[List[str]] = typer.Argument(None, help="Sinks to run (default: all)"),
    config: Optional[str] = CONFIG_OPTION,
    profile: Optional[List[str]] = PROFILE_OPTION,
) -> None:
    """Run the end-of-run step of sinks (e.g. refresh a dashboard) without running tasks."""
    from qualix.commands.engine_cli import publish_command

    publish_command(config, sinks or [], profile or [])


@app.command()
def schema(
    config: Optional[str] = CONFIG_OPTION,
    output: Optional[str] = typer.Option(None, "--output", "-o", help="Write to this file"),
    events: bool = typer.Option(False, "--events", help="Schema of the events instead"),
    protocol: bool = typer.Option(
        False, "--protocol", help="Schema of the 'run --format jsonl' messages instead"),
) -> None:
    """JSON Schema of the configuration (with every loaded plugin's options), of the events or of
    the CLI protocol."""
    from qualix.commands.engine_cli import schema_command

    if protocol:
        import json

        from qualix.engine.protocol import protocol_schema

        text = json.dumps(protocol_schema(), indent=2)
        if output:
            Path(output).write_text(text + "\n", encoding="utf-8")
        else:
            print(text)
        return
    schema_command(config, output, events)


@app.command()
def init(
    path: str = typer.Argument("qualix.yaml", help="File to create (.yaml, .toml or .json)"),
    project: Optional[str] = typer.Option(None, "--project", help="Project name"),
    force: bool = typer.Option(False, "--force", help="Overwrite an existing file"),
) -> None:
    """Create a commented starter configuration."""
    from qualix.commands.engine_cli import init_command

    init_command(path, project, force)


def _write_config(target: Path, text: str, force: bool) -> None:
    if target.exists() and not force:
        console.print(f"[red]{target} already exists (use --force to overwrite)[/red]")
        raise typer.Exit(code=1)
    target.write_text(text, encoding="utf-8")


@app.command()
def convert(
    source: str = typer.Argument(..., help="Configuration in the current format"),
    output: str = typer.Option(..., "--output", "-o", help="New file: .toml, .yaml, .yml or .json"),
    force: bool = typer.Option(False, "--force", help="Overwrite an existing file"),
    optimize: bool = typer.Option(
        False, "--optimize",
        help="Also factor repetition into templates and variables (checked to expand identically)",
    ),
) -> None:
    """Convert a configuration between TOML, YAML and JSON (same content, comments are lost).

    Only this file is converted: 'include' and 'profiles' are kept as they are, not expanded.
    """
    from qualix.engine.config import ConfigError, is_legacy, read_file, validate_spec
    from qualix.engine.migrate import dump

    source_path, target = Path(source), Path(output)
    if source_path.resolve() == target.resolve():
        console.print("[red]Source and output are the same file[/red]")
        raise typer.Exit(code=1)
    try:
        data = read_file(source_path)
        if is_legacy(data):
            raise ConfigError(f"{source} uses the previous format: use 'qualix migrate {source}'")
        if "include" not in data:  # included fragments are partial: validated once assembled
            validate_spec(data, source_path)
        notes: List[str] = []
        if optimize:
            from qualix.engine.optimize import optimize_config

            data, notes = optimize_config(data, source_path)
        text = dump(data, target)
    except (ConfigError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    _write_config(target, text, force)
    console.print(f"[green]Wrote {target}[/green] ({source_path.stat().st_size:,} → "
                  f"{target.stat().st_size:,} bytes)")
    for note in notes:
        console.print(f"  [yellow]•[/yellow] {note}")
    console.print(f"Check it with: qualix check -c {target}")


@app.command()
def migrate(
    source: str = typer.Argument("qualix.json", help="Configuration to convert"),
    output: str = typer.Option("qualix.yaml", "--output", "-o",
                               help="New file (.toml, .yaml, .yml or .json)"),
    force: bool = typer.Option(False, "--force", help="Overwrite an existing file"),
    optimize: bool = typer.Option(
        True, "--optimize/--no-optimize",
        help="Factor repetition into templates and variables (checked to expand identically)",
    ),
) -> None:
    """Convert a previous-format configuration (repository/subprojects) to the current format.

    A file already in the current format is converted between TOML/YAML/JSON (see 'convert').
    """
    from qualix.engine.config import is_legacy, read_file
    from qualix.engine.migrate import dump, migrate as upgrade, read_legacy

    if not is_legacy(read_file(Path(source))):
        convert(source, output, force, optimize)
        return
    target = Path(output)
    if target.exists() and not force:
        console.print(f"[red]{target} already exists (use --force to overwrite)[/red]")
        raise typer.Exit(code=1)
    data, settings = read_legacy(Path(source))
    same_directory = Path(source).resolve().parent == target.resolve().parent
    result, notes = upgrade(data, settings, Path(source).resolve().parent if same_directory else None)
    if optimize:
        from qualix.engine.optimize import optimize_config

        result, more = optimize_config(result, target)
        notes.extend(more)
    _write_config(target, dump(result, target), force)
    before, after = Path(source).stat().st_size, target.stat().st_size
    console.print(f"[green]Wrote {target}[/green] ({before:,} → {after:,} bytes)")
    for note in notes:
        console.print(f"  [yellow]•[/yellow] {note}")
    console.print(f"Review it with: qualix check -c {target}  and  qualix run -c {target} --dry-run")


@app.command("import-reports")
def import_reports(
    source: str = typer.Option(..., "--from", help="Aggregated reports JSON file to import"),
    target: str = typer.Option(
        ..., "--to", help="Report database URL (${VAR} expanded), e.g. mysql+pymysql://…"
    ),
    project: str = typer.Option(..., "--project", "-p", help="Project name in the report file"),
) -> None:
    """Copy aggregated report events into a report database (idempotent; safe to re-run)."""
    from qualix.reports.store import JsonReportStore, ReportStoreError, SqlReportStore, open_store

    try:
        events = JsonReportStore(source).load(project)
        store = open_store(target)
        if not isinstance(store, SqlReportStore):
            raise ReportStoreError("--to must be a database URL")
        inserted = store.append_many(events)
    except ReportStoreError as exc:
        console.print(f"[red]Import failed: {exc}[/red]")
        raise typer.Exit(code=1)
    console.print(
        f"[green]Imported {inserted} new event(s); {len(events) - inserted} already present.[/green]"
    )


def _version(value: bool) -> None:
    if value:
        console.print(f"qualix {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(False, "--version", callback=_version, is_eager=True,
                                 help="Show the version and exit"),
) -> None:
    """Qualix - Testing and Quality Management Tool."""


if __name__ == "__main__":
    app()
