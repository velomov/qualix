"""gcov JSON parser for code coverage results (packaged extension)."""

import glob
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from qualix.plugins.base import Extension


class GcovParser(Extension):
    """Parser for gcov JSON code coverage results."""

    @property
    def plugin_type(self) -> str:
        return "gcov"

    def validate_config(self) -> bool:
        required_keys = ["command", "working_directory", "output_directory", "report_pattern"]
        return all(key in self.config for key in required_keys)

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        import subprocess
        import os

        command = self.config.get("command")
        wd = self.config.get("working_directory", working_dir)
        timeout = self.config.get("timeout", 3600)
        env_vars = self.config.get("environment", {})

        try:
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
        pattern = self.config.get("report_pattern", "coverage.json")
        results: List[Dict[str, Any]] = []

        search_patterns = [str(Path(output_dir) / pattern), str(Path(output_dir) / "**" / pattern)]
        working_dir = self.config.get("working_directory")
        if working_dir:
            search_patterns.append(str(Path(working_dir) / "**" / pattern))

        matched_files: List[str] = []
        for sp in search_patterns:
            matched_files = glob.glob(sp, recursive=True)
            if matched_files:
                break

        for json_file in matched_files:
            results.extend(self._parse_gcov_file(json_file))

        return results

    def _parse_gcov_file(self, json_file: str) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        try:
            with open(json_file, "r") as f:
                data = json.load(f)

            files = data.get("files", [])
            summary = data.get("gcovr/summary", {})

            if summary:
                results.append({
                    "type": "gcov_summary",
                    "lines_valid": summary.get("lines_valid", 0),
                    "lines_covered": summary.get("lines_covered", 0),
                    "line_rate": summary.get("line_rate", 0),
                    "branches_valid": summary.get("branches_valid", 0),
                    "branches_covered": summary.get("branches_covered", 0),
                    "branch_rate": summary.get("branch_rate", 0),
                    "functions_valid": summary.get("functions_valid", 0),
                    "functions_covered": summary.get("functions_covered", 0),
                    "function_rate": summary.get("function_rate", 0),
                    "file": json_file,
                    "timestamp": datetime.utcnow().isoformat()
                })

            for file_data in files:
                lines = file_data.get("lines", [])

                # Derive function stats by tracking runs of function_name across lines
                functions_valid = file_data.get("functions_valid")
                functions_covered = file_data.get("functions_covered")
                function_rate = file_data.get("function_rate")

                if functions_valid is None or functions_covered is None:
                    functions_valid = 0
                    functions_covered = 0
                    current_func = None
                    current_covered = False

                    for ln in lines:
                        fname = ln.get("function_name")
                        if fname and fname != current_func:
                            if current_func is not None:
                                functions_valid += 1
                                if current_covered:
                                    functions_covered += 1
                            current_func = fname
                            current_covered = False

                        if ln.get("count", 0) > 0:
                            current_covered = True

                    if current_func is not None:
                        functions_valid += 1
                        if current_covered:
                            functions_covered += 1

                if function_rate is None:
                    function_rate = (functions_covered / functions_valid) if functions_valid else 0.0

                file_result: Dict[str, Any] = {
                    "type": "gcov_file",
                    "file": json_file,
                    "source_file": file_data.get("file", ""),
                    "lines_valid": file_data.get("lines_valid", len(lines)),
                    "lines_covered": file_data.get(
                        "lines_covered",
                        sum(1 for line in lines if line.get("count", 0) > 0)
                    ),
                    "line_rate": file_data.get(
                        "line_rate",
                        (sum(1 for line in lines if line.get("count", 0) > 0) / len(lines)) if lines else 0.0
                    ),
                    "branches_valid": file_data.get(
                        "branches_valid",
                        sum(len(line.get("branches", [])) for line in lines)
                    ),
                    "branches_covered": file_data.get(
                        "branches_covered",
                        sum(
                            1
                            for line in lines
                            for br in line.get("branches", [])
                            if br.get("count", 0) > 0
                        )
                    ),
                    "branch_rate": file_data.get(
                        "branch_rate",
                        (
                            sum(
                                1
                                for line in lines
                                for br in line.get("branches", [])
                                if br.get("count", 0) > 0
                            )
                            / max(1, sum(len(line.get("branches", [])) for line in lines))
                        ) if lines else 0.0
                    ),
                    "functions_valid": functions_valid,
                    "functions_covered": functions_covered,
                    "function_rate": function_rate,
                    "timestamp": datetime.utcnow().isoformat()
                }

                covered_lines = file_result["lines_covered"]
                uncovered_lines = len(lines) - covered_lines

                file_result["total_lines"] = len(lines)
                file_result["covered_lines"] = covered_lines
                file_result["uncovered_lines"] = uncovered_lines

                results.append(file_result)

        except json.JSONDecodeError as e:
            results.append({
                "type": "gcov_parse_error",
                "file": json_file,
                "error": f"JSON decode error: {str(e)}"
            })
        except Exception as e:  # pragma: no cover - resilience path
            results.append({
                "type": "gcov_parse_error",
                "file": json_file,
                "error": str(e)
            })

        return results


__all__ = ["GcovParser"]