"""Test runner and action executor."""

import hashlib
import io
import json
import subprocess
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from rich.console import Console

from qualix.core.config import ActionConfig
from qualix.db.abstract import DatabaseConnection
from qualix.exceptions import QualixException
from qualix.plugins.base import get_extension_registry
from qualix.reports.analysis import SUMMARIZERS as ANALYSIS_SUMMARIZERS, event_tool
from qualix.reports.build import SUMMARIZERS as BUILD_SUMMARIZERS
from qualix.reports.store import open_store
from qualix.utils.git import collect_git_info


_terminal = Console()
_print_lock = threading.Lock()
_capture = threading.local()


class _ConsoleProxy:
    """Prints to the terminal, or into the calling thread's buffer while an action runs in
    parallel, so each action's output is shown as one block instead of interleaved lines."""

    def print(self, *args: Any, **kwargs: Any) -> None:
        buffer = getattr(_capture, "console", None)
        if buffer is not None:
            buffer.print(*args, **kwargs)
        else:
            with _print_lock:
                _terminal.print(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(_terminal, name)


console = _ConsoleProxy()


@dataclass
class ActionGroup:
    """Actions of one subproject. They always run in order (``depends`` refer to earlier
    actions of the same subproject); different groups may run concurrently."""

    subproject: Optional[str]
    actions: List[ActionConfig]
    parallel: bool = True


# Report formats snapshotted verbatim: JUnit/cppcheck XML, gcov/lizard JSON, and the formats
# clang tooling emits (SARIF, plist, clang-tidy text and --export-fixes YAML).
RAW_REPORT_SUFFIXES = (".xml", ".json", ".sarif", ".plist", ".txt", ".yaml", ".yml", ".dot", ".gv")
SUMMARIZERS = {**ANALYSIS_SUMMARIZERS, **BUILD_SUMMARIZERS}


class ActionRunner:
    """Execute configured actions and manage test orchestration."""

    def __init__(
        self,
        db_connection: Optional[DatabaseConnection] = None,
        results_output_file: Optional[str] = None,
    ) -> None:
        """Initialize action runner.

        Args:
            db_connection: Optional database connection for result publishing
            results_output_file: Optional default path to write parsed results JSON
        """
        self.db_connection = db_connection
        self.default_results_output_file = results_output_file
        self.registry = get_extension_registry()
        # Outcome of every action run by this runner, keyed by (subproject, action name)
        self.outcomes: Dict[Tuple[Optional[str], str], Dict[str, Any]] = {}
        # Commands and parsing run concurrently; every write to a shared target (the results
        # database, results file, report stores, raw-report snapshots) is serialized.
        self._io_lock = threading.RLock()

    def run_action(
        self,
        action: ActionConfig,
        repository_name: str,
        subproject_name: Optional[str] = None
    ) -> Dict[str, Any]:
        """Run a single action, enforcing ``depends`` and recording its outcome.

        A dependency that ran earlier in this session and did not succeed blocks the action: its
        command is not executed (so it cannot pick up stale artifacts left by a previous build) and,
        for reporting actions, a ``blocked`` event is appended instead of results. Dependencies that
        did not run in this session (e.g. filtered out by tag) do not block.
        """
        blocked_by = [
            dep for dep in action.depends
            if self.outcomes.get((subproject_name, dep), {}).get("status", "success") != "success"
        ]
        if blocked_by and action.enabled:
            reason = f"dependency did not succeed: {', '.join(blocked_by)}"
            console.print(f"[red]Skipping action {action.name}: {reason}[/red]")
            result = {
                "status": "skipped",
                "action": action.name,
                "subproject": subproject_name,
                "blocked_by": blocked_by,
                "reason": reason,
            }
            try:
                with self._io_lock:
                    self._append_blocked_if_configured(
                        action, repository_name, subproject_name, blocked_by
                    )
            except Exception as exc:  # the store is unreachable: surface it, don't crash the run
                console.print(f"[red]Failed to record blocked report: {exc}[/red]")
                result.update(status="error", error=str(exc))
        else:
            result = self._run_action(action, repository_name, subproject_name)
        self.outcomes[(subproject_name, action.name)] = result
        return result

    def _run_action(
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

        plugin = self.registry.get(action.extension, action.name, action.config)
        if plugin is None:
            console.print(f"[red]Extension not found: {action.extension}[/red]")
            return {
                "status": "error",
                "action": action.name,
                "error": f"Extension not found: {action.extension}"
            }
        plugin.extension_settings = action._extension_settings

        # Record the source revision before the command runs, so it matches what gets tested
        source_directory = action.config.get(
            "source_directory", action.config.get("working_directory", ".")
        )
        git_info = collect_git_info(source_directory)
        if git_info:
            console.print(
                f"  Source: {git_info['branch'] or '(detached)'} @ {git_info['commit'][:12]}"
                + (" (dirty)" if git_info["dirty"] else "")
            )

        # Show command if available in config
        command = action.config.get('command', '')
        if command and plugin.execute_on_run:
            message = "Native execution actions cannot also specify a shell command"
            console.print(f"[red]{message}[/red]")
            return {"status": "error", "action": action.name, "error": message}
        if command:
            console.print(f"  Command: {command}")
            # Execute command only if present
            exec_result = self._execute_command(action)
            console.print(f"  Execution status: {exec_result.get('status')}")
        else:
            mode = "native extension action" if plugin.execute_on_run else "parse-only action"
            console.print(f"  Command: [dim](none - {mode})[/dim]")
            exec_result = {
                "status": "parse-only",
                "message": "No command to execute",
                "timestamp": datetime.utcnow().isoformat()
            }

        # Set database connection
        if self.db_connection:
            plugin.set_db_connection(self.db_connection)

        # Parse results
        try:
            output_dir = action.config.get('output_directory', 'output')
            if plugin.execute_on_run:
                if not plugin.validate_config():
                    raise ValueError(f"Invalid extension configuration: {action.name}")
                exec_result = plugin.execute(
                    action.config.get("working_directory", "."), output_dir
                )
                if exec_result.get("status") != "success":
                    raise QualixException(
                        f"Extension execution failed: {exec_result.get('error', action.name)}"
                    )
                console.print("  Extension execution status: success")
                for page in exec_result.get("pages", []):
                    console.print(f"  Published page: {page['url']}")
            results = plugin.parse_results(output_dir)
            console.print(f"  Parsed {len(results)} results")

            if not results and not plugin.execute_on_run:
                console.print(
                    "[yellow]No parsed results found; verify output_directory and report_pattern[/yellow]"
                )

            # Enrich results with action metadata
            for result in results:
                result["action_name"] = action.name
                result["repository"] = repository_name
                if subproject_name:
                    result["subproject"] = subproject_name
                result["execution_timestamp"] = exec_result.get("timestamp")
                result["tags"] = action.tags
                if git_info:
                    result["git"] = git_info
                result.update(action.metadata)

            collection: Optional[str] = None
            with self._io_lock:
                # Publish to database
                if self.db_connection and results:
                    if subproject_name:
                        collection = f"{repository_name}_{subproject_name}_{action.extension}"
                    else:
                        collection = f"{repository_name}_{action.extension}"
                    plugin.publish_results(collection, results)
                    console.print(f"  Published to collection: {collection}")

                # Optionally mirror results to JSON file for dual reporting
                self._write_results_file_if_configured(
                    action=action,
                    repository_name=repository_name,
                    subproject_name=subproject_name,
                    results=results,
                    collection=collection if self.db_connection else None
                )

                # Optionally append to on-disk aggregated report
                self._append_report_if_configured(
                    action=action,
                    repository_name=repository_name,
                    subproject_name=subproject_name,
                    results=results,
                    git_info=git_info,
                )

            command_failed = exec_result.get("status") in ("timeout", "error") or (
                exec_result.get("status") == "failed" and not results
            )
            if command_failed:
                console.print(f"[red]Action failed: command status {exec_result.get('status')}[/red]")
            return {
                "status": "failed" if command_failed else "success",
                "action": action.name,
                "subproject": subproject_name,
                "results_count": len(results),
                "execution": exec_result
            }

        except Exception as e:
            console.print(f"[red]Error processing action: {str(e)}[/red]")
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

    def run_groups(
        self,
        groups: Sequence[ActionGroup],
        repository_name: str,
        jobs: int = 1,
    ) -> List[Dict[str, Any]]:
        """Run subproject groups, up to ``jobs`` of them at the same time.

        Actions inside a group always run in order, so ``depends`` keep working. Groups with
        ``parallel=False`` (e.g. publishing, which reads what the others wrote) run afterwards,
        one at a time. With ``jobs <= 1`` everything runs sequentially in configuration order,
        exactly as before. Results are returned in configuration order.
        """
        if jobs <= 1:
            return [
                self.run_action(action, repository_name, group.subproject)
                for group in groups for action in group.actions
            ]

        order = {id(a): i for i, a in enumerate(a for g in groups for a in g.actions)}
        total = len(order)
        done: List[Tuple[int, Dict[str, Any]]] = []
        counter = iter(range(1, total + 1))
        counter_lock = threading.Lock()

        def run_group(group: ActionGroup) -> None:
            for action in group.actions:
                with counter_lock:
                    number = next(counter)
                result = self._run_captured(action, repository_name, group.subproject, number, total)
                done.append((order[id(action)], result))

        concurrent = [g for g in groups if g.parallel]
        console.print(
            f"[cyan]Running {len(concurrent)} subproject(s) with up to {jobs} in parallel[/cyan]"
        )
        executor = ThreadPoolExecutor(max_workers=jobs, thread_name_prefix="qualix")
        try:
            for future in [executor.submit(run_group, g) for g in concurrent]:
                future.result()
        except BaseException:
            # Ctrl+C: do not start further actions; running commands finish on their own
            executor.shutdown(wait=False, cancel_futures=True)
            raise
        executor.shutdown()

        for group in groups:
            if not group.parallel:
                run_group(group)
        return [result for _, result in sorted(done, key=lambda item: item[0])]

    def _run_captured(
        self,
        action: ActionConfig,
        repository_name: str,
        subproject_name: Optional[str],
        number: int,
        total: int,
    ) -> Dict[str, Any]:
        """Run one action with its output buffered, then print it as one block."""
        label = f"[{number}/{total}] {action.name}"
        if action.enabled:
            console.print(f"[dim]{label} started[/dim]")
        buffer = io.StringIO()
        _capture.console = Console(
            file=buffer,
            force_terminal=_terminal.is_terminal,
            color_system=_terminal.color_system,
            width=_terminal.width,
        )
        try:
            result = self.run_action(action, repository_name, subproject_name)
        except Exception as exc:  # never lose the other groups because of one action
            _capture.console.print(f"[red]Unexpected error in {action.name}: {exc}[/red]")
            result = {"status": "error", "action": action.name, "subproject": subproject_name,
                      "error": str(exc)}
        finally:
            _capture.console = None
        with _print_lock:
            _terminal.print(f"[bold]{label} → {result.get('status')}[/bold]")
            _terminal.file.write(buffer.getvalue())
            _terminal.file.flush()
        return result

    def _append_report_if_configured(
        self,
        action: ActionConfig,
        repository_name: str,
        subproject_name: Optional[str],
        results: List[Dict[str, Any]],
        git_info: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Append a normalized report event to every configured report store.

        Targets (either or both, see ``_report_targets``): ``append_report_file`` (legacy alias
        ``aggregate_report_file``), a JSON file; and ``report_store_url``, a SQLAlchemy database
        URL (``${VAR}`` expanded from the environment). Raw report snapshots are written under
        ``raw_reports_directory`` (default: the JSON file's directory).
        """

        if not results:
            return

        targets = self._report_targets(action)
        if not targets:
            return

        extension_name = (action.extension or "").split(":", 1)[0]
        report_type = self._report_type(action)

        if report_type is None:
            # Only reporting extensions (junit, gcov, analysis actions) produce events
            return

        event = self._build_report_envelope(
            action=action,
            repository_name=repository_name,
            subproject_name=subproject_name,
            report_type=report_type,
            tool=extension_name,
            results=results
        )
        if git_info:
            event["git"] = git_info
        # Preserve the bytes belonging to this event before the next build overwrites them.
        report_directory = self._raw_reports_root(action)
        raw_reports = []
        for source in sorted({r["source_file"] for r in results if r.get("source_file")}):
            source_path = Path(source)
            content = source_path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            suffix = source_path.suffix.lower()
            if suffix not in RAW_REPORT_SUFFIXES:
                raise ValueError(f"Unsupported raw report format: {source_path}")
            snapshot = report_directory / "raw-reports" / (digest + suffix)
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            if not snapshot.exists():
                snapshot.write_bytes(content)
            elif snapshot.read_bytes() != content:
                raise ValueError(f"Raw report snapshot integrity check failed: {snapshot}")
            raw_reports.append(
                {
                    "path": str(snapshot.relative_to(report_directory)),
                    "name": source_path.name,
                    "sha256": digest,
                }
            )
        if raw_reports:
            event["raw_reports"] = raw_reports
        self._append_event(action, event)

    @staticmethod
    def _report_targets(action: ActionConfig) -> List[str]:
        targets = [
            action.config.get("append_report_file") or action.config.get("aggregate_report_file"),
            action.config.get("report_store_url"),
        ]
        return [target for target in targets if target]

    @staticmethod
    def _raw_reports_root(action: ActionConfig) -> Path:
        configured = action.config.get("raw_reports_directory")
        if configured:
            return Path(configured).resolve()
        report_file = action.config.get("append_report_file") or action.config.get("aggregate_report_file")
        if report_file:
            return Path(report_file).resolve().parent
        raise ValueError("raw_reports_directory is required when only report_store_url is configured")

    def _report_type(self, action: ActionConfig) -> Optional[str]:
        """Event type of a reporting action: declared by its handler class (``report_type``), or
        the legacy mapping by extension name."""
        handler = self.registry.get_class(action.extension or "")
        declared = getattr(handler, "report_type", None) if handler else None
        if declared:
            return declared
        extension_name = (action.extension or "").split(":", 1)[0]
        return {"junit": "unit_test", "gcov": "coverage"}.get(extension_name)

    def _append_blocked_if_configured(
        self,
        action: ActionConfig,
        repository_name: str,
        subproject_name: Optional[str],
        blocked_by: List[str],
    ) -> None:
        """Record that a reporting action could not run, so the dashboard shows it for that day."""
        report_type = self._report_type(action)
        if not self._report_targets(action) or report_type is None:
            return
        event = self._build_report_envelope(
            action=action,
            repository_name=repository_name,
            subproject_name=subproject_name,
            report_type="blocked",
            tool=(action.extension or "").split(":", 1)[0],
            results=[],
        )
        event["data"] = {"blocked_report_type": report_type, "blocked_by": blocked_by}
        source_directory = action.config.get(
            "source_directory", action.config.get("working_directory", ".")
        )
        git_info = collect_git_info(source_directory)
        if git_info:
            event["git"] = git_info
        self._append_event(action, event)

    def _append_event(self, action: ActionConfig, event: Dict[str, Any]) -> None:
        """Write the event to every target. A failure raises (the action is reported as an error)
        instead of being swallowed, so a report can never be lost silently."""
        raw_root = None
        if action.config.get("raw_reports_directory"):
            raw_root = str(self._raw_reports_root(action))
        for target in self._report_targets(action):
            store = open_store(target, raw_root)
            store.append(event)
            shown = target if not store.__class__.__name__.startswith("Sql") else target.split("://", 1)[0] + "://…"
            console.print(f"  Appended aggregated report to {shown}")

    def _write_results_file_if_configured(
        self,
        action: ActionConfig,
        repository_name: str,
        subproject_name: Optional[str],
        results: List[Dict[str, Any]],
        collection: Optional[str],
    ) -> None:
        """Persist full parsed results to JSON when configured.

        Users can set `results_output_file` (or legacy alias `results_json`) in the
        action config. If the file exists and contains a list, new entries are
        appended; otherwise the file is created with a list payload. Each entry
        includes action metadata plus the parsed `results`.
        """

        path_value = (
            action.config.get("results_output_file")
            or action.config.get("results_json")
            or self.default_results_output_file
        )
        if not path_value or not results:
            return

        entry = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "repository": repository_name,
            "subproject": subproject_name,
            "action": action.name,
            "extension": action.extension,
            "collection": collection,
            "results": results,
        }

        try:
            path = Path(path_value)
            path.parent.mkdir(parents=True, exist_ok=True)

            payload: Any
            if path.exists():
                try:
                    with path.open("r", encoding="utf-8") as f:
                        payload = json.load(f)
                except Exception:
                    payload = []
            else:
                payload = []

            if isinstance(payload, list):
                payload.append(entry)
            else:
                payload = [payload, entry] if payload else [entry]

            with path.open("w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)

            console.print(f"  Wrote results to {path}")

        except Exception as e:
            console.print(f"[red]Failed to write results file: {e}[/red]")

    def _build_report_envelope(
        self,
        action: ActionConfig,
        repository_name: str,
        subproject_name: Optional[str],
        report_type: str,
        tool: str,
        results: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Build a minimal event record for Power BI-friendly JSON."""

        base_component = action.metadata.get("component") or subproject_name or "unknown"
        base_module = action.metadata.get("module") or action.name

        envelope: Dict[str, Any] = {
            "event_id": str(uuid.uuid4()),
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "project": repository_name,
            "component": base_component,
            "module": base_module,
            "report_type": report_type,
            "tool": tool,
            "schema_version": "1.0",
        }

        if report_type == "unit_test":
            envelope["data"] = self._summarize_unit_tests(results)
        elif report_type == "coverage":
            envelope["data"] = self._summarize_coverage(results)
        elif report_type in SUMMARIZERS:
            envelope["data"] = SUMMARIZERS[report_type](results)
            envelope["tool"] = event_tool(envelope["data"], tool)
        else:
            envelope["data"] = {"raw_count": len(results)}

        return envelope

    def _summarize_unit_tests(self, results: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Summarize JUnit parsed results into totals."""

        total = len(results)
        passed = sum(1 for r in results if r.get("status") == "passed")
        failed = sum(1 for r in results if r.get("status") == "failed")
        skipped = sum(1 for r in results if r.get("status") == "skipped")
        errored = sum(1 for r in results if r.get("status") == "error")

        # Per-suite aggregation
        suites: Dict[str, Dict[str, Any]] = {}
        for r in results:
            suite_name = r.get("suite") or r.get("classname") or "unknown"
            suite = suites.setdefault(suite_name, {
                "name": suite_name,
                "tests": 0,
                "failures": 0,
                "errors": 0,
                "skipped": 0,
                "duration_sec": 0.0,
                "testcases": [],
            })
            suite["tests"] += 1
            status = r.get("status")
            if status == "failed":
                suite["failures"] += 1
            elif status == "error":
                suite["errors"] += 1
            elif status == "skipped":
                suite["skipped"] += 1
            try:
                duration: Optional[float] = float(r.get("time", 0.0))
            except (TypeError, ValueError):
                duration = None
            if duration is not None:
                suite["duration_sec"] += duration
            # Per-test entry; junit:parse/run name it "test", the legacy junit parser "testcase".
            suite["testcases"].append({
                "name": r.get("test") or r.get("testcase") or "unknown",
                "classname": r.get("classname", ""),
                "status": status,
                "duration_sec": duration,
            })

        return {
            "tests": {
                "total": total,
                "passed": passed,
                "failed": failed,
                "skipped": skipped,
                "error": errored,
            },
            "duration_sec": round(sum(s.get("duration_sec", 0.0) for s in suites.values()), 3),
            "suites": list(suites.values())
        }

    def _summarize_coverage(self, results: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Summarize gcov results into coverage percentages."""

        line_covered = 0.0
        line_total = 0.0
        branch_covered = 0.0
        branch_total = 0.0
        func_covered = 0.0
        func_total = 0.0

        # Accumulate using whichever shape the gcov parser produced (lines_* totals or *_rate with *_valid)
        for r in results:
            lc = r.get("lines_covered")
            lt = r.get("lines_total")
            lv = r.get("lines_valid")
            lr = r.get("line_rate")

            if lc is not None:
                line_covered += float(lc)
            elif lr is not None and lv is not None:
                line_covered += float(lr) * float(lv)
            if lt is not None:
                line_total += float(lt)
            elif lv is not None:
                line_total += float(lv)

            bc = r.get("branches_covered")
            bt = r.get("branches_total")
            bv = r.get("branches_valid")
            br = r.get("branch_rate")

            if bc is not None:
                branch_covered += float(bc)
            elif br is not None and bv is not None:
                branch_covered += float(br) * float(bv)
            if bt is not None:
                branch_total += float(bt)
            elif bv is not None:
                branch_total += float(bv)

            fc = r.get("functions_covered")
            ft = r.get("functions_valid") or r.get("functions_total")
            fr = r.get("function_rate")

            if fc is not None:
                func_covered += float(fc)
            elif fr is not None and ft is not None:
                func_covered += float(fr) * float(ft)
            if ft is not None:
                func_total += float(ft)

        def pct(covered: float, total: float) -> float:
            return round((covered / total * 100.0), 2) if total else 0.0

        summary = {
            "summary": {
                "line_percent": pct(line_covered, line_total),
                "branch_percent": pct(branch_covered, branch_total),
                "function_percent": pct(func_covered, func_total),
            },
            "counts": {
                "lines_total": int(line_total),
                "lines_covered": int(line_covered),
                "branches_total": int(branch_total),
                "branches_covered": int(branch_covered),
                "functions_total": int(func_total),
                "functions_covered": int(func_covered),
            }
        }

        # Per-file and per-function detail (gcov:parse), projected onto report_coverage.
        detailed = [r for r in results if r.get("coverage_path")]
        if detailed:
            summary["files"] = [
                {
                    "file": r["coverage_path"],
                    **{key: int(r.get(key) or 0) for key in (
                        "lines_total", "lines_covered", "branches_total", "branches_covered",
                        "functions_total", "functions_covered",
                    )},
                }
                for r in detailed
            ]
            summary["functions"] = [
                {"file": r["coverage_path"], **function}
                for r in detailed
                for function in r.get("coverage_functions") or []
            ]

        return summary
