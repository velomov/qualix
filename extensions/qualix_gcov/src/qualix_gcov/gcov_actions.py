"""Gcov extension with multiple action handlers (packaged)."""

import glob
import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from qualix.plugins.base import Extension
from qualix.reports.analysis import normalize_path, source_root_for


def function_coverage(file_info: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Per-function coverage of one gcovr JSON file entry.

    Line and branch counts come from the lines tagged with the function (``function_name``), the
    execution count and start line from the ``functions`` list. gcovr names C functions with
    ``name`` and C++ functions with ``demangled_name``; lines carry the same identifier.
    """
    per_function: Dict[str, Dict[str, Any]] = {}
    for line in file_info.get("lines", []):
        name = line.get("function_name")
        if not name:
            continue
        entry = per_function.setdefault(name, {
            "first_line": line.get("line_number"), "lines_total": 0, "lines_covered": 0,
            "branches_total": 0, "branches_covered": 0,
        })
        entry["lines_total"] += 1
        entry["lines_covered"] += 1 if line.get("count", 0) > 0 else 0
        for branch in line.get("branches", []):
            entry["branches_total"] += 1
            entry["branches_covered"] += 1 if branch.get("count", 0) > 0 else 0
    rows: List[Dict[str, Any]] = []
    listed = set()
    for function in file_info.get("functions", []):
        name = function.get("demangled_name") or function.get("name")
        if not name:
            continue
        listed.add(name)
        counts = per_function.get(name, {})
        rows.append({
            "name": name,
            "start_line": function.get("lineno") or counts.get("first_line"),
            "execution_count": function.get("execution_count"),
            **{key: counts.get(key, 0) for key in
               ("lines_total", "lines_covered", "branches_total", "branches_covered")},
        })
    for name, counts in per_function.items():  # older gcovr: no functions list
        if name not in listed:
            rows.append({
                "name": name,
                "start_line": counts["first_line"],
                "execution_count": None,
                **{key: counts[key] for key in
                   ("lines_total", "lines_covered", "branches_total", "branches_covered")},
            })
    return sorted(rows, key=lambda row: (row["start_line"] or 0, row["name"]))


class GcovParseAction(Extension):
    """Parse existing gcov coverage reports."""

    @property
    def plugin_type(self) -> str:
        return "gcov:parse"

    def validate_config(self) -> bool:
        required_keys = ["output_directory", "report_pattern"]
        return all(key in self.config for key in required_keys)

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        return {
            "status": "skipped",
            "message": "gcov:parse action does not execute commands",
            "timestamp": datetime.utcnow().isoformat()
        }

    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        pattern = self.config.get("report_pattern", "coverage.json")
        output_directory = self.config.get("output_directory", output_dir)
        search_pattern = str(Path(output_directory) / pattern)

        results: List[Dict[str, Any]] = []
        for coverage_file in glob.glob(search_pattern, recursive=True):
            results.extend(self._parse_gcov_file(coverage_file))

        return results

    def _parse_gcov_file(self, coverage_file: str) -> List[Dict[str, Any]]:
        try:
            with open(coverage_file, "r") as f:
                data = json.load(f)

            results: List[Dict[str, Any]] = []
            # gcovr paths are relative to its --root (coverage_root); stored paths are made
            # repository-relative so they match the static-analysis and complexity tables.
            base_dir = str(
                self.config.get("coverage_root") or self.config.get("working_directory") or "."
            )
            root = source_root_for(base_dir, self.config.get("source_root"))

            if "files" in data:
                for file_info in data.get("files", []):
                    file_path = file_info.get("file", "unknown")
                    # Derive coverage if gcovr output lacks precomputed totals
                    lines = file_info.get("lines", [])
                    lines_total = file_info.get("lines_total", len(lines))
                    lines_covered = file_info.get(
                        "lines_covered",
                        sum(1 for ln in lines if ln.get("count", 0) > 0)
                    )
                    line_coverage = file_info.get(
                        "line_coverage",
                        (lines_covered / lines_total) if lines_total else 0.0
                    )

                    branches_total = file_info.get(
                        "branches_total",
                        sum(len(ln.get("branches", [])) for ln in lines)
                    )
                    branches_covered = file_info.get(
                        "branches_covered",
                        sum(
                            1
                            for ln in lines
                            for br in ln.get("branches", [])
                            if br.get("count", 0) > 0
                        )
                    )
                    branch_coverage = file_info.get(
                        "branch_coverage",
                        (branches_covered / branches_total) if branches_total else 0.0
                    )

                    # Function metrics: derive by tracking runs of function_name across lines
                    functions_total = file_info.get("functions_total")
                    functions_covered = file_info.get("functions_covered")
                    function_rate = file_info.get("function_rate")

                    if functions_total is None or functions_covered is None:
                        functions_total = 0
                        functions_covered = 0
                        current_func = None
                        current_covered = False

                        for ln in lines:
                            fname = ln.get("function_name")
                            # Start a new function when the name changes (handles overloads with same name at different locations)
                            if fname and fname != current_func:
                                if current_func is not None:
                                    functions_total += 1
                                    if current_covered:
                                        functions_covered += 1
                                current_func = fname
                                current_covered = False

                            # Track coverage for the current function
                            if ln.get("count", 0) > 0:
                                current_covered = True

                        # Flush the last function
                        if current_func is not None:
                            functions_total += 1
                            if current_covered:
                                functions_covered += 1

                    if function_rate is None:
                        function_rate = (functions_covered / functions_total) if functions_total else 0.0

                    results.append({
                        "file": file_path,
                        "lines_covered": lines_covered,
                        "lines_total": lines_total,
                        "line_coverage": line_coverage,
                        "branches_covered": branches_covered,
                        "branches_total": branches_total,
                        "branch_coverage": branch_coverage,
                        "functions_covered": functions_covered,
                        "functions_total": functions_total,
                        "function_rate": function_rate,
                        "source_file": coverage_file,
                        "timestamp": datetime.utcnow().isoformat(),
                        # Per-file/per-function detail for the report_coverage table.
                        "coverage_path": normalize_path(file_path, base_dir, root),
                        "coverage_functions": function_coverage(file_info),
                    })

            return results

        except json.JSONDecodeError as e:
            return [{
                "error": f"Failed to parse gcov JSON: {str(e)}",
                "file": coverage_file,
                "timestamp": datetime.utcnow().isoformat()
            }]
        except Exception as e:  # pragma: no cover - resilience path
            return [{
                "error": f"Error processing coverage file: {str(e)}",
                "file": coverage_file,
                "timestamp": datetime.utcnow().isoformat()
            }]


class GcovGenerateAction(Extension):
    """Generate coverage reports from gcda/gcno files."""

    @property
    def plugin_type(self) -> str:
        return "gcov:generate"

    def validate_config(self) -> bool:
        required_keys = ["command", "working_directory", "output_directory"]
        return all(key in self.config for key in required_keys)

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        command = self.config.get("command")
        wd = self.config.get("working_directory", working_dir)
        timeout = self.config.get("timeout", 3600)
        env_vars = self.config.get("environment", {})

        try:
            import os
            env = os.environ.copy()
            env.update(env_vars)

            result = subprocess.run(
                command,
                shell=True,
                cwd=wd,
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

    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        parser = GcovParseAction(self.name, self.config)
        return parser.parse_results(output_dir)


class GcovReportAction(Extension):
    """Create coverage reports in various formats (HTML, XML, etc.)."""

    @property
    def plugin_type(self) -> str:
        return "gcov:report"

    def validate_config(self) -> bool:
        required_keys = ["command", "working_directory", "output_directory"]
        return all(key in self.config for key in required_keys)

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        command = self.config.get("command")
        wd = self.config.get("working_directory", working_dir)
        output_format = self.config.get("format", "html")
        timeout = self.config.get("timeout", 3600)

        try:
            result = subprocess.run(
                command,
                shell=True,
                cwd=wd,
                capture_output=True,
                text=True,
                timeout=timeout
            )

            return {
                "status": "success" if result.returncode == 0 else "failed",
                "returncode": result.returncode,
                "format": output_format,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "timestamp": datetime.utcnow().isoformat()
            }
        except subprocess.TimeoutExpired:
            return {
                "status": "timeout",
                "error": f"Report generation timed out after {timeout} seconds",
                "timestamp": datetime.utcnow().isoformat()
            }
        except Exception as e:
            return {
                "status": "error",
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }

    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        return [{
            "action": "gcov:report",
            "output_directory": output_dir,
            "format": self.config.get("format", "html"),
            "timestamp": datetime.utcnow().isoformat()
        }]


__all__ = [
    "GcovParseAction",
    "GcovGenerateAction",
    "GcovReportAction"
]