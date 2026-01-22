"""Test runner and action executor."""

import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from rich.console import Console

from qualix.core.config import ActionConfig
from qualix.db.abstract import DatabaseConnection
from qualix.exceptions import QualixException
from qualix.plugins.base import get_extension_registry


console = Console()


class ActionRunner:
    """Execute configured actions and manage test orchestration."""

    def __init__(self, db_connection: Optional[DatabaseConnection] = None) -> None:
        """Initialize action runner.

        Args:
            db_connection: Optional database connection for result publishing
        """
        self.db_connection = db_connection
        self.registry = get_extension_registry()

    def run_action(
        self,
        action: ActionConfig,
        repository_name: str,
        subproject_name: Optional[str] = None
    ) -> Dict[str, Any]:
        """Run a single action.

        Args:
            action: Action configuration
            repository_name: Repository name for result tracking
            subproject_name: Optional subproject/module name

        Returns:
            Dictionary with execution results
        """
        if not action.enabled:
            console.print(f"[yellow]Skipping disabled action: {action.name}[/yellow]")
            return {"status": "skipped", "action": action.name}

        console.print(f"[cyan]Executing action: {action.name}[/cyan]")
        if subproject_name:
            console.print(f"  Subproject: {subproject_name}")
        console.print(f"  Extension: {action.extension}")
        
        # Display dependencies if any
        if action.depends:
            console.print(f"  Depends on: {', '.join(action.depends)}")
        
        # Show command if available in config
        command = action.config.get('command', '')
        if command:
            console.print(f"  Command: {command}")
            # Execute command only if present
            exec_result = self._execute_command(action)
            console.print(f"  Execution status: {exec_result.get('status')}")
        else:
            console.print(f"  Command: [dim](none - parse-only action)[/dim]")
            exec_result = {
                "status": "parse-only",
                "message": "No command to execute",
                "timestamp": datetime.utcnow().isoformat()
            }

        # Get plugin instance with the config dict
        plugin = self.registry.get(
            action.extension,
            action.name,
            action.config
        )

        if plugin is None:
            console.print(f"[red]Extension not found: {action.extension}[/red]")
            return {
                "status": "error",
                "action": action.name,
                "error": f"Extension not found: {action.extension}"
            }

        # Set database connection
        if self.db_connection:
            plugin.set_db_connection(self.db_connection)

        # Parse results
        try:
            output_dir = action.config.get('output_directory', 'output')
            results = plugin.parse_results(output_dir)
            console.print(f"  Parsed {len(results)} results")

            # Enrich results with action metadata
            for result in results:
                result["action_name"] = action.name
                result["repository"] = repository_name
                if subproject_name:
                    result["subproject"] = subproject_name
                result["execution_timestamp"] = exec_result.get("timestamp")
                result["tags"] = action.tags
                result.update(action.metadata)

            # Publish to database
            if self.db_connection and results:
                if subproject_name:
                    collection = f"{repository_name}_{subproject_name}_{action.extension}"
                else:
                    collection = f"{repository_name}_{action.extension}"
                plugin.publish_results(collection, results)
                console.print(f"  Published to collection: {collection}")

            return {
                "status": "success",
                "action": action.name,
                "subproject": subproject_name,
                "results_count": len(results),
                "execution": exec_result
            }

        except Exception as e:
            console.print(f"[red]Error parsing results: {str(e)}[/red]")
            return {
                "status": "error",
                "action": action.name,
                "subproject": subproject_name,
                "error": str(e),
                "execution": exec_result
            }

    def _execute_command(self, action: ActionConfig) -> Dict[str, Any]:
        """Execute action command.

        Args:
            action: Action configuration

        Returns:
            Execution result dictionary
        """
        import os

        # Extract values from config dict
        command = action.config.get('command', '')
        working_directory = action.config.get('working_directory', '.')
        output_directory = action.config.get('output_directory', 'output')
        timeout = action.config.get('timeout', 3600)
        environment = action.config.get('environment', {})

        if not command:
            return {
                "status": "skipped",
                "message": "No command specified in action config",
                "timestamp": datetime.utcnow().isoformat()
            }

        # Create output directory
        Path(output_directory).mkdir(parents=True, exist_ok=True)

        try:
            # Prepare environment
            env = os.environ.copy()
            env.update(environment)

            # Run command
            result = subprocess.run(
                command,
                shell=True,
                cwd=working_directory,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env
            )

            return {
                "status": "success" if result.returncode == 0 else "failed",
                "returncode": result.returncode,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "timestamp": datetime.utcnow().isoformat()
            }

        except subprocess.TimeoutExpired:
            return {
                "status": "timeout",
                "error": f"Command timed out after {timeout} seconds",
                "timestamp": datetime.utcnow().isoformat()
            }
        except Exception as e:
            return {
                "status": "error",
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }

    def run_actions(
        self,
        actions: List[ActionConfig],
        repository_name: str,
        filter_names: Optional[List[str]] = None,
        filter_tags: Optional[List[str]] = None
    ) -> List[Dict[str, Any]]:
        """Run multiple actions with filtering.

        Args:
            actions: List of action configurations
            repository_name: Repository name
            filter_names: Optional list of action names to include
            filter_tags: Optional list of tags to filter by (OR logic)

        Returns:
            List of execution results
        """
        results = []

        for action in actions:
            # Apply filters
            if filter_names and action.name not in filter_names:
                console.print(f"[yellow]Skipping action (name filter): {action.name}[/yellow]")
                continue

            if filter_tags:
                # Check if action has any of the filter tags
                if not any(tag in action.tags for tag in filter_tags):
                    console.print(f"[yellow]Skipping action (tag filter): {action.name}[/yellow]")
                    continue

            result = self.run_action(action, repository_name)
            results.append(result)

        return results
