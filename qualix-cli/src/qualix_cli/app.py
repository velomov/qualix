"""The ``qualix`` command (package ``qualix``, module ``qualix_cli``) on top of ``qualix-core``."""

from typing import List, Optional

import typer
from rich.console import Console

from qualix_cli import __version__

app = typer.Typer(
    help="Qualix - run quality tasks (tests, analysis, builds), parse their reports and publish "
    "the results.",
    no_args_is_help=True,
)
console = Console()

CONFIG_OPTION = typer.Option(
    None,
    "--config",
    "-c",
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
    no_deps: bool = typer.Option(
        False, "--no-deps", help="Do not add the 'needs' of selected tasks"
    ),
    fail_fast: bool = typer.Option(False, "--fail-fast", "-x", help="Stop at the first failure"),
    sink: Optional[List[str]] = typer.Option(None, "--sink", help="Only these sinks (repeatable)"),
    no_sinks: bool = typer.Option(False, "--no-sinks", help="Do not publish anything"),
    no_cache: bool = typer.Option(False, "--no-cache", help="Run cached tasks even if unchanged"),
    downstream: bool = typer.Option(
        False, "--downstream", help="Also run every task depending on the selected ones"
    ),
    reuse: bool = typer.Option(
        False,
        "--reuse",
        help="Skip dependencies (not the selected tasks) that succeeded in an earlier run and "
        "did not change since",
    ),
    reuse_from: Optional[str] = typer.Option(
        None, "--reuse-from", help="Like --reuse, but only results of this run id"
    ),
    output: str = typer.Option(
        "text", "--format", "-f", help="text, or jsonl (protocol messages on stdout)"
    ),
    run_id: Optional[str] = typer.Option(None, "--run-id", help="Run id (default: generated)"),
    wait: bool = typer.Option(
        False, "--wait", help="Wait for other runs using the same directories"
    ),
    no_lock: bool = typer.Option(False, "--no-lock", help="Do not lock working directories"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Print every task's full output"),
) -> None:
    """Run tasks: execute their commands, parse their reports and publish the results."""
    from qualix.engine.session import RunRequest
    from qualix_cli.commands import run_command

    run_command(
        RunRequest(
            config=config,
            selectors=selectors or [],
            tags=tag or [],
            profiles=profile or [],
            mode="downstream" if downstream else ("only" if no_deps else "deps"),
            jobs=jobs,
            fail_fast=fail_fast,
            sinks=sink,
            no_sinks=no_sinks,
            verbose=verbose,
            use_cache=not no_cache,
            lock=not no_lock,
            wait=wait,
            run_id=run_id,
            reuse=reuse_from or ("any" if reuse else None),
        ),
        dry_run=dry_run,
        output=output,
    )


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
    from qualix.engine.session import RunRequest
    from qualix_cli.commands import run_command

    run_command(
        RunRequest(
            config=config,
            selectors=selectors or [],
            tags=tag or [],
            profiles=profile or [],
            mode="only",
            execute=False,
            sinks=sink,
            no_sinks=no_sinks,
            lock=False,
            run_id=run_id,
        ),
        output=output,
    )


@app.command("list")
def list_tasks(
    selectors: Optional[List[str]] = typer.Argument(None, help="Filter (as for 'run')"),
    config: Optional[str] = CONFIG_OPTION,
    tag: Optional[List[str]] = TAG_OPTION,
    profile: Optional[List[str]] = PROFILE_OPTION,
    output: str = typer.Option("text", "--format", "-f", help="text or json"),
) -> None:
    """List tasks with their command, parser, needs and tags."""
    from qualix_cli.commands import list_command

    list_command(config, selectors or [], tag or [], profile or [], output)


@app.command()
def graph(
    selectors: Optional[List[str]] = typer.Argument(
        None, help="Only these tasks and their needs (as for 'run'). Default: all"
    ),
    config: Optional[str] = CONFIG_OPTION,
    tag: Optional[List[str]] = TAG_OPTION,
    profile: Optional[List[str]] = PROFILE_OPTION,
    output: str = typer.Option("json", "--format", "-f", help="json, dot or mermaid"),
) -> None:
    """The task graph (needs and after) as JSON, Graphviz DOT or Mermaid."""
    from qualix_cli.commands import graph_command

    graph_command(config, selectors or [], tag or [], profile or [], output)


@app.command()
def show(
    tasks: List[str] = typer.Argument(..., help="Tasks to show (as for 'run')"),
    config: Optional[str] = CONFIG_OPTION,
    profile: Optional[List[str]] = PROFILE_OPTION,
    as_json: bool = typer.Option(False, "--json", help="JSON instead of YAML"),
    output: str = typer.Option("yaml", "--format", "-f", help="yaml or json"),
    provenance: bool = typer.Option(
        False, "--provenance", help="Also show where each field was set (template, component...)"
    ),
) -> None:
    """Show tasks fully resolved (templates, defaults and variables applied)."""
    from qualix_cli.commands import show_command

    show_command(config, tasks, profile or [], as_json or output == "json", provenance)


@app.command()
def check(
    config: Optional[str] = CONFIG_OPTION,
    profile: Optional[List[str]] = PROFILE_OPTION,
    connect: bool = typer.Option(False, "--connect", help="Also open the sinks and report stores"),
    output: str = typer.Option("text", "--format", "-f", help="text or json"),
) -> None:
    """Validate the configuration, plugin options, gates and sinks without running anything."""
    from qualix_cli.commands import check_command

    check_command(config, profile or [], connect, output)


@app.command(hidden=True)
def validate(config: Optional[str] = CONFIG_OPTION) -> None:
    """Deprecated alias of 'check'."""
    from qualix_cli.commands import check_command

    check_command(config, [])


@app.command()
def plugins(
    config: Optional[str] = CONFIG_OPTION,
    output: str = typer.Option("text", "--format", "-f", help="text or json"),
) -> None:
    """List plugins, parsers, sinks, report types and templates (json: with option schemas)."""
    from qualix_cli.commands import plugins_command

    plugins_command(config, output)


@app.command()
def publish(
    sinks: Optional[List[str]] = typer.Argument(None, help="Sinks to run (default: all)"),
    config: Optional[str] = CONFIG_OPTION,
    profile: Optional[List[str]] = PROFILE_OPTION,
) -> None:
    """Run the end-of-run step of sinks (e.g. refresh a dashboard) without running tasks."""
    from qualix_cli.commands import publish_command

    publish_command(config, sinks or [], profile or [])


@app.command()
def schema(
    config: Optional[str] = CONFIG_OPTION,
    output: Optional[str] = typer.Option(None, "--output", "-o", help="Write to this file"),
    events: bool = typer.Option(False, "--events", help="Schema of the events instead"),
    protocol: bool = typer.Option(
        False, "--protocol", help="Schema of the 'run --format jsonl' messages instead"
    ),
) -> None:
    """JSON Schema of the configuration (with every loaded plugin's options), of the events or of
    the CLI protocol."""
    from qualix_cli.commands import schema_command

    schema_command(config, output, "protocol" if protocol else ("events" if events else "config"))


@app.command()
def init(
    path: str = typer.Argument("qualix.yaml", help="File to create (.yaml, .toml or .json)"),
    project: Optional[str] = typer.Option(None, "--project", help="Project name"),
    force: bool = typer.Option(False, "--force", help="Overwrite an existing file"),
) -> None:
    """Create a commented starter configuration."""
    from qualix_cli.commands import init_command

    init_command(path, project, force)


@app.command()
def convert(
    source: str = typer.Argument(..., help="Configuration in the current format"),
    output: str = typer.Option(..., "--output", "-o", help="New file: .toml, .yaml, .yml or .json"),
    force: bool = typer.Option(False, "--force", help="Overwrite an existing file"),
    optimize: bool = typer.Option(
        False,
        "--optimize",
        help="Also factor repetition into templates and variables (checked to expand identically)",
    ),
) -> None:
    """Convert a configuration between TOML, YAML and JSON (same content, comments are lost).

    Only this file is converted: 'include' and 'profiles' are kept as they are, not expanded.
    """
    from qualix_cli.commands import convert_command

    convert_command(source, output, force, optimize)


@app.command()
def migrate(
    source: str = typer.Argument("qualix.json", help="Configuration to convert"),
    output: str = typer.Option(
        "qualix.yaml", "--output", "-o", help="New file (.toml, .yaml, .yml or .json)"
    ),
    force: bool = typer.Option(False, "--force", help="Overwrite an existing file"),
    optimize: bool = typer.Option(
        True,
        "--optimize/--no-optimize",
        help="Factor repetition into templates and variables (checked to expand identically)",
    ),
) -> None:
    """Convert a previous-format configuration (repository/subprojects) to the current format.

    A file already in the current format is converted between TOML/YAML/JSON (see 'convert').
    """
    from qualix_cli.commands import convert_command

    convert_command(source, output, force, optimize, migrate=True)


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
        raise typer.Exit(code=1) from None
    console.print(
        f"[green]Imported {inserted} new event(s); "
        f"{len(events) - inserted} already present.[/green]"
    )


def _version(value: bool) -> None:
    if value:
        from qualix import __version__ as core_version

        console.print(f"qualix {__version__} (qualix-core {core_version})")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False, "--version", callback=_version, is_eager=True, help="Show the version and exit"
    ),
) -> None:
    """Qualix - Testing and Quality Management Tool."""


if __name__ == "__main__":
    app(prog_name="qualix")
