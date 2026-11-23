"""Qualix CLI application using Typer."""

import json
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import importlib

import typer
from rich.console import Console
from rich.table import Table
from rich.progress import track

from qualix.core.config import DatabaseConfig, DatabaseType, RepositoryConfig
from qualix.core.runner import ActionGroup, ActionRunner
from qualix.db.manager import DatabaseContext, DatabaseManager
from qualix.plugins.base import get_extension_registry, get_plugin_registry
from qualix.utils.utils import load_repository_config, save_config

app = typer.Typer(help="Qualix - Testing and Quality Management CLI Tool")
console = Console()


def _normalize_db_url(
    db_type: DatabaseType,
    raw_url: str,
    user: Optional[str],
    password: Optional[str],
    db_name: Optional[str] = None
) -> str:
    """Best-effort builder for SQLAlchemy URLs when scheme is missing."""
    if "://" in raw_url:
        return raw_url

    if db_type == DatabaseType.SQLITE:
        # sqlite URLs should look like sqlite:///path.db or sqlite:///:memory:
        return f"sqlite:///{raw_url}"

    scheme_map = {
        DatabaseType.POSTGRESQL: "postgresql",
        DatabaseType.MYSQL: "mysql",
        DatabaseType.MONGODB: "mongodb",
    }
    scheme = scheme_map.get(db_type, db_type.value)

    creds = ""
    if user:
        creds = user
        if password:
            creds += f":{password}"
        creds += "@"

    host_part = raw_url
    # Ensure a database name for common SQL backends if none provided
    if db_type in (DatabaseType.POSTGRESQL, DatabaseType.MYSQL) and "/" not in raw_url:
        host_part = f"{raw_url}/{db_name or 'postgres'}"

    return f"{scheme}://{creds}{host_part}"


def _register_builtin_extensions() -> None:
    """No-op placeholder; extensions are loaded explicitly from config.

    Kept for backward compatibility so callers can still invoke this without side effects.
    """
    return


def _load_configured_extensions(extension_names: List[str]) -> None:
    """Dynamically load extensions listed in the config (Sphinx-style).

    Each extension should expose either:
      - register_extension(registry)
      - setup(registry)

    The name is imported as-is (pip-installable module path). As a convenience,
    if direct import fails, we retry with the "qualix_extensions." prefix.
    """
    registry = get_extension_registry()
    for ext_name in extension_names:
        module = None
        last_error = None
        for candidate in (ext_name, f"qualix_extensions.{ext_name}"):
            try:
                module = importlib.import_module(candidate)
                break
            except ImportError as e:
                last_error = e
                continue
        if module is None:
            console.print(f"[red]Extension '{ext_name}' not found: {last_error}[/red]")
            continue

        try:
            if hasattr(module, "register_extension"):
                module.register_extension(registry)
            elif hasattr(module, "setup"):
                module.setup(registry)
            else:
                console.print(f"[red]Extension '{ext_name}' missing register_extension()/setup()[/red]")
        except Exception as e:
            console.print(f"[red]Error loading extension '{ext_name}': {e}[/red]")


@app.command()
def run(
    config: str = typer.Option(
        "qualix.json",
        "--config",
        "-c",
        help="Path to qualix configuration file"
    ),
    action: Optional[List[str]] = typer.Option(
        None,
        "--action",
        "-a",
        help="Run specific action(s) by name (can be specified multiple times)"
    ),
    tag: Optional[List[str]] = typer.Option(
        None,
        "--tag",
        "-t",
        help="Filter actions by tag (can be specified multiple times, OR logic)"
    ),
    output_dir: Optional[str] = typer.Option(
        None,
        "--output",
        "-o",
        help="Override output directory"
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Show which actions would run without executing them"
    ),
    jobs: Optional[int] = typer.Option(
        None,
        "--jobs",
        "-j",
        min=1,
        help="Subprojects to run at the same time (default: 'jobs' in the config, else 1). "
        "Actions of one subproject always run in order."
    )
) -> None:
    """Run configured quality actions with optional filtering."""
    _register_builtin_extensions()

    try:
        # Load configuration
        config_path = Path(config)
        if not config_path.exists():
            console.print(f"[red]Error: Configuration file not found: {config}[/red]")
            raise typer.Exit(code=1)

        repo_config = load_repository_config(str(config_path))
        console.print(f"[green]Loaded configuration for repository: {repo_config.repository}[/green]")

        # Load requested extensions (pip-installable) before running actions
        if repo_config.extensions:
            _load_configured_extensions(repo_config.extensions)

        # Check if using new subproject-based config
        if repo_config.subprojects:
            _run_subproject_actions(repo_config, action, tag, output_dir, dry_run, jobs)
        # Check if using new action-based config
        elif repo_config.actions:
            console.print("[blue]Using action-based configuration[/blue]")
            _run_action_based(repo_config, action, tag, output_dir, dry_run)
        else:
            console.print("[yellow]Warning: No subprojects or actions configured. Using legacy plugin-based execution.[/yellow]")
            _run_legacy_plugins(repo_config, action, output_dir)

    except typer.Exit:
        raise
    except Exception as e:
        console.print(f"[red]Error: {str(e)}[/red]")
        raise typer.Exit(code=1)


def _run_subproject_actions(
    repo_config: RepositoryConfig,
    action_filter: Optional[List[str]],
    tag_filter: Optional[List[str]],
    output_dir: Optional[str],
    dry_run: bool,
    jobs: Optional[int] = None,
) -> None:
    """Run actions from subproject-based configuration."""
    console.print(f"[blue]Found {len(repo_config.subprojects)} subproject(s)[/blue]")
    
    # Collect all actions across all subprojects
    all_actions = []
    action_to_subproject = {}
    
    for subproject_name, subproject in repo_config.subprojects.items():
        console.print(f"[cyan]Subproject: {subproject_name}[/cyan]")
        if subproject.description:
            console.print(f"  Description: {subproject.description}")
        console.print(f"  Actions: {len(subproject.actions)}")
        
        for act in subproject.actions:
            all_actions.append(act)
            action_to_subproject[act.name] = subproject_name
    
    # Apply filters
    actions_to_run = all_actions
    if action_filter:
        actions_to_run = [a for a in actions_to_run if a.name in action_filter]
        console.print(f"[blue]Filtered to {len(actions_to_run)} actions by name[/blue]")
    
    if tag_filter:
        actions_to_run = [a for a in actions_to_run if any(t in a.tags for t in tag_filter)]
        console.print(f"[blue]Filtered to {len(actions_to_run)} actions by tags[/blue]")
    
    # Display actions
    if dry_run:
        console.print("\n[yellow]DRY RUN - Actions that would be executed:[/yellow]")
        for act in actions_to_run:
            subproject_name = action_to_subproject[act.name]
            status = "✓" if act.enabled else "✗"
            tags_str = f" [{', '.join(act.tags)}]" if act.tags else ""
            depends_str = f" depends on: {', '.join(act.depends)}" if act.depends else ""
            console.print(f"  {status} {subproject_name}::{act.name} ({act.extension}){tags_str}{depends_str}")
            console.print(f"    Command: {act.config.get('command', 'N/A')}")
            console.print(f"    Working dir: {act.config.get('working_directory', '.')}")
            console.print(f"    Output dir: {act.config.get('output_directory', 'output')}")
        return
    
    # Execute actions
    with DatabaseContext(repo_config.database) as db:
        runner = ActionRunner(
            db_connection=db,
            results_output_file=repo_config.results_output_file,
        )
        
        console.print(f"\n[cyan]Executing {len(actions_to_run)} action(s)...[/cyan]\n")
        selected = {id(a) for a in actions_to_run}
        groups = [
            ActionGroup(name, [a for a in sub.actions if id(a) in selected], sub.parallel)
            for name, sub in repo_config.subprojects.items()
        ]
        results = runner.run_groups(
            [g for g in groups if g.actions],
            repo_config.repository,
            jobs=jobs or repo_config.jobs,
        )
        
        # Summary
        console.print("\n[green]Execution Summary:[/green]")
        successful = sum(1 for r in results if r.get("status") == "success")
        failed = sum(1 for r in results if r.get("status") in ["failed", "error"])
        skipped = sum(1 for r in results if r.get("status") == "skipped")
        
        console.print(f"  Successful: {successful}")
        console.print(f"  Failed: {failed}")
        console.print(f"  Skipped: {skipped}")
        
        if failed > 0:
            raise typer.Exit(code=1)


def _run_action_based(
    repo_config: RepositoryConfig,
    action_filter: Optional[List[str]],
    tag_filter: Optional[List[str]],
    output_dir: Optional[str],
    dry_run: bool
) -> None:
    """Run legacy action-based configuration."""
    # Display actions to run
    console.print(f"[blue]Found {len(repo_config.actions)} total actions[/blue]")
    
    # Apply filters
    actions_to_run = repo_config.actions
    if action_filter:
        actions_to_run = [a for a in actions_to_run if a.name in action_filter]
        console.print(f"[blue]Filtered to {len(actions_to_run)} actions by name[/blue]")
    
    if tag_filter:
        actions_to_run = [a for a in actions_to_run if any(t in a.tags for t in tag_filter)]
        console.print(f"[blue]Filtered to {len(actions_to_run)} actions by tags[/blue]")
    
    # Display actions
    if dry_run:
        console.print("\n[yellow]DRY RUN - Actions that would be executed:[/yellow]")
        for act in actions_to_run:
            status = "✓" if act.enabled else "✗"
            tags_str = f" [{', '.join(act.tags)}]" if act.tags else ""
            console.print(f"  {status} {act.name} ({act.extension}){tags_str}")
            console.print(f"    Command: {act.config.get('command', 'N/A')}")
            console.print(f"    Working dir: {act.config.get('working_directory', '.')}")
            console.print(f"    Output dir: {act.config.get('output_directory', 'output')}")
        return
    
    # Execute actions
    with DatabaseContext(repo_config.database) as db:
        runner = ActionRunner(
            db_connection=db,
            results_output_file=repo_config.results_output_file,
        )
        
        console.print(f"\n[cyan]Executing {len(actions_to_run)} action(s)...[/cyan]\n")
        results = []
        
        for act in actions_to_run:
            result = runner.run_action(act, repo_config.repository)
            results.append(result)
        
        # Summary
        console.print("\n[green]Execution Summary:[/green]")
        successful = sum(1 for r in results if r.get("status") == "success")
        failed = sum(1 for r in results if r.get("status") in ["failed", "error"])
        skipped = sum(1 for r in results if r.get("status") == "skipped")
        
        console.print(f"  Successful: {successful}")
        console.print(f"  Failed: {failed}")
        console.print(f"  Skipped: {skipped}")
        
        if failed > 0:
            raise typer.Exit(code=1)


def _run_legacy_plugins(
    repo_config: RepositoryConfig,
    plugin_filter: Optional[List[str]],
    output_dir: Optional[str]
) -> None:
    """Run legacy plugin-based configuration."""
    with DatabaseContext(repo_config.database) as db:
        registry = get_plugin_registry()

        for plugin_config in repo_config.plugins:
            if plugin_filter and plugin_config.name not in plugin_filter:
                continue

            if not plugin_config.enabled:
                console.print(f"[yellow]Plugin disabled: {plugin_config.name}[/yellow]")
                continue

            console.print(f"[cyan]Executing plugin: {plugin_config.name}[/cyan]")

            plugin_instance = registry.get(
                plugin_config.name,
                plugin_config.name,
                plugin_config.config
            )

            if plugin_instance is None:
                console.print(f"[red]Plugin not found: {plugin_config.name}[/red]")
                continue

            plugin_instance.set_db_connection(db)

            if not plugin_instance.validate_config():
                console.print(f"[red]Invalid configuration for plugin: {plugin_config.name}[/red]")
                continue

            out_dir = output_dir or plugin_config.config.get("output_directory", "output")
            Path(out_dir).mkdir(parents=True, exist_ok=True)

            exec_result = plugin_instance.execute(".", out_dir)
            console.print(f"  Execution status: {exec_result.get('status')}")

            results = plugin_instance.parse_results(out_dir)
            console.print(f"  Parsed {len(results)} results")

            collection = f"{repo_config.repository}_{plugin_config.name}"
            plugin_instance.publish_results(collection, results)
            console.print(f"  Published to collection: {collection}")


@app.command()
def query(
    config: str = typer.Option(
        "qualix.json",
        "--config",
        "-c",
        help="Path to qualix configuration file"
    ),
    collection: str = typer.Option(
        ...,
        "--collection",
        "-col",
        help="Collection to query"
    ),
    limit: int = typer.Option(
        10,
        "--limit",
        "-l",
        help="Limit results"
    )
) -> None:
    """Query results from database."""
    _register_builtin_extensions()

    try:
        # Load configuration
        config_path = Path(config)
        if not config_path.exists():
            console.print(f"[red]Error: Configuration file not found: {config}[/red]")
            raise typer.Exit(code=1)

        repo_config = load_repository_config(str(config_path))

        # Query database
        with DatabaseContext(repo_config.database) as db:
            results = db.find(collection)
            results = results[:limit]

            if not results:
                console.print(f"[yellow]No results found in collection: {collection}[/yellow]")
                return

            # Display results in table
            table = Table(title=f"Results from {collection}")
            
            # Get all unique keys from results
            all_keys = set()
            for result in results:
                all_keys.update(result.keys())

            # Add columns
            for key in sorted(all_keys):
                table.add_column(key)

            # Add rows
            for result in results:
                row = []
                for key in sorted(all_keys):
                    value = result.get(key, "")
                    if isinstance(value, (dict, list)):
                        value = json.dumps(value)
                    row.append(str(value)[:50])  # Truncate long values
                table.add_row(*row)

            console.print(table)

    except Exception as e:
        console.print(f"[red]Error: {str(e)}[/red]")
        raise typer.Exit(code=1)


@app.command("test-db")
def test_db(
    config: Optional[str] = typer.Option(
        None,
        "--config",
        "-c",
        help="Optional path to qualix configuration file (overrides can be provided via flags/env vars)"
    ),
    db_type: Optional[str] = typer.Option(
        None,
        "--db-type",
        help="Override database type (sqlite, postgresql, mysql, mongodb)",
        envvar=["QUALIX_DB_TYPE"]
    ),
    db_url: Optional[str] = typer.Option(
        None,
        "--db-url",
        help="Override database connection string/URL",
        envvar=["QUALIX_DB_URL", "DATABASE_URL"]
    ),
    db_user: Optional[str] = typer.Option(
        None,
        "--db-user",
        help="Override database username",
        envvar=["QUALIX_DB_USER", "DB_USER"]
    ),
    db_password: Optional[str] = typer.Option(
        None,
        "--db-password",
        help="Override database password",
        envvar=["QUALIX_DB_PASSWORD", "DB_PASSWORD"]
    ),
    db_name: Optional[str] = typer.Option(
        None,
        "--db-name",
        help="Database name to use when db-url omits it",
        envvar=["QUALIX_DB_NAME", "DB_NAME"]
    ),
    db_timeout: Optional[int] = typer.Option(
        None,
        "--db-timeout",
        help="Override database timeout (seconds)",
        envvar=["QUALIX_DB_TIMEOUT"]
    )
) -> None:
    """Test database connectivity using the provided configuration file."""
    _register_builtin_extensions()

    try:
        base_db_config: Optional[DatabaseConfig] = None

        if config:
            config_path = Path(config)
            if config_path.exists():
                repo_config = load_repository_config(str(config_path))
                base_db_config = repo_config.database
            else:
                console.print(f"[yellow]Config file not found at {config}; proceeding with CLI/env overrides only[/yellow]")

        if base_db_config is None:
            # Fall back to defaults (sqlite:///qualix.db) so override-only usage works
            if not any([db_type, db_url, db_user, db_password, db_timeout]):
                console.print("[red]No configuration found and no overrides provided. Supply --db-url/--db-type or a config file.[/red]")
                raise typer.Exit(code=1)
            base_db_config = DatabaseConfig()

        db_updates = {}
        if db_type:
            try:
                db_updates["type"] = DatabaseType(db_type.lower())
            except ValueError:
                console.print("[red]Invalid db type. Use one of: sqlite, postgresql, mysql, mongodb[/red]")
                raise typer.Exit(code=1)
        if db_url:
            normalized = _normalize_db_url(
                db_updates.get("type", base_db_config.type),
                db_url,
                db_user,
                db_password,
                db_name,
            )
            if "://" not in db_url:
                console.print(f"[yellow]No scheme in db-url, using {normalized}[/yellow]")
            db_updates["connection_string"] = normalized
        if db_user is not None:
            db_updates["username"] = db_user
        if db_password is not None:
            db_updates["password"] = db_password
        if db_timeout is not None:
            db_updates["timeout"] = db_timeout

        db_config = base_db_config.copy(update=db_updates)

        if db_config.type != DatabaseType.SQLITE and not db_config.connection_string:
            console.print("[red]Database URL is required for non-sqlite databases. Provide --db-url or set it in config.[/red]")
            raise typer.Exit(code=1)

        console.print(f"[cyan]Testing {db_config.type} connection...[/cyan]")

        with DatabaseContext(db_config) as db:
            if db.is_connected():
                console.print("[green]✓ Database connection successful[/green]")
            else:
                console.print("[red]✗ Database connection failed[/red]")
                raise typer.Exit(code=1)

    except Exception as e:
        console.print(f"[red]Error testing database connection: {str(e)}[/red]")
        raise typer.Exit(code=1)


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


@app.command()
def validate(
    config: str = typer.Option(
        "qualix.json",
        "--config",
        "-c",
        help="Path to qualix configuration file"
    )
) -> None:
    """Validate configuration file."""
    _register_builtin_extensions()

    try:
        config_path = Path(config)
        if not config_path.exists():
            console.print(f"[red]Error: Configuration file not found: {config}[/red]")
            raise typer.Exit(code=1)

        repo_config = load_repository_config(str(config_path))
        console.print("[green]✓ Configuration is valid[/green]")
        console.print(f"  Repository: {repo_config.repository}")
        console.print(f"  Database: {repo_config.database.type}")
        console.print(f"  Plugins: {len(repo_config.plugins)}")

        for plugin_config in repo_config.plugins:
            status = "✓" if plugin_config.enabled else "✗"
            console.print(f"    {status} {plugin_config.name}")

    except Exception as e:
        console.print(f"[red]✗ Configuration is invalid: {str(e)}[/red]")
        raise typer.Exit(code=1)


@app.command()
def list_plugins() -> None:
    """List available plugins/extensions."""
    _register_builtin_extensions()

    # Try to load common extensions to populate the registry
    common_extensions = [
        "qualix_junit", "qualix_gcov", "qualix_custom", "qualix_confluence",
        "qualix_cppcheck", "qualix_lizard",
    ]
    _load_configured_extensions(common_extensions)

    registry = get_extension_registry()
    extensions = registry.list_extensions()
    actions = registry.list_actions()

    if not extensions and not actions:
        console.print("[yellow]No extensions registered[/yellow]")
        console.print("[dim]Install extensions with: pip install qualix-junit qualix-gcov qualix-custom[/dim]")
        return

    # Table for extensions
    if extensions:
        ext_table = Table(title="Available Extensions")
        ext_table.add_column("Extension Name")
        ext_table.add_column("Type")

        for ext_name in sorted(extensions):
            ext_table.add_row(ext_name, "Extension")

        console.print(ext_table)
        console.print()
    
    # Table for actions
    if actions:
        action_table = Table(title="Available Actions")
        action_table.add_column("Action", style="cyan")
        action_table.add_column("Extension", style="green")
        action_table.add_column("Action Name", style="yellow")

        for action_key in sorted(actions):
            parts = action_key.split(":", 1)
            if len(parts) == 2:
                ext, act = parts
                action_table.add_row(action_key, ext, act)
            else:
                action_table.add_row(action_key, action_key, "default")

        console.print(action_table)


@app.command()
def configure(
    config: str = typer.Option(
        "qualix.json",
        "--config",
        "-c",
        help="Path to configuration file to create or edit"
    )
) -> None:
    """Launch interactive GUI configuration editor."""
    try:
        from qualix.gui.config_editor import launch_config_editor
        
        console.print(f"[cyan]Launching configuration editor for: {config}[/cyan]")
        
        result = launch_config_editor(config)
        
        if result:
            console.print(f"[green]Configuration saved to {config}[/green]")
        else:
            console.print("[yellow]Configuration editor closed without saving[/yellow]")
            
    except ImportError as e:
        console.print("[red]GUI dependencies not installed![/red]")
        console.print("[yellow]Install with: pip install qualix[gui][/yellow]")
        raise typer.Exit(code=1)
    except Exception as e:
        console.print(f"[red]Error launching configuration editor: {str(e)}[/red]")
        raise typer.Exit(code=1)


@app.callback()
def main() -> None:
    """Qualix - Testing and Quality Management Tool."""
    pass


if __name__ == "__main__":
    app()
