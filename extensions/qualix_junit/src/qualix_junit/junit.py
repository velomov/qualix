"""JUnit XML parser for test results (packaged extension)."""

import glob
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from qualix.plugins.base import Extension


class JunitParser(Extension):
    """Parser for JUnit XML test results."""

    @property
    def plugin_type(self) -> str:
        return "junit"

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
        pattern = self.config.get("report_pattern", "*.xml")
        search_pattern = str(Path(output_dir) / pattern)

        results: List[Dict[str, Any]] = []
        for xml_file in glob.glob(search_pattern, recursive=True):
            results.extend(self._parse_junit_file(xml_file))

        return results

    def _parse_junit_file(self, xml_file: str) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        try:
            tree = ET.parse(xml_file)
            root = tree.getroot()

            suite_name = root.get("name", "unknown")
            suite_timestamp = root.get("timestamp", "")
            tests = int(root.get("tests", 0))
            failures = int(root.get("failures", 0))
            errors = int(root.get("errors", 0))
            skipped = int(root.get("skipped", 0))
            time_taken = float(root.get("time", 0))

            for testcase in root.findall(".//testcase"):
                test_result: Dict[str, Any] = {
                    "type": "junit",
                    "suite": suite_name,
                    "testcase": testcase.get("name", ""),
                    "classname": testcase.get("classname", ""),
                    "time": float(testcase.get("time", 0)),
                    "status": "passed",
                    "file": xml_file
                }

                failure = testcase.find("failure")
                if failure is not None:
                    test_result["status"] = "failed"
                    test_result["failure_message"] = failure.get("message", "")
                    test_result["failure_text"] = failure.text or ""

                error = testcase.find("error")
                if error is not None:
                    test_result["status"] = "error"
                    test_result["error_message"] = error.get("message", "")
                    test_result["error_text"] = error.text or ""

                skipped_elem = testcase.find("skipped")
                if skipped_elem is not None:
                    test_result["status"] = "skipped"
                    test_result["skipped_message"] = skipped_elem.get("message", "")

                results.append(test_result)

            if not results:
                results.append({
                    "type": "junit_summary",
                    "suite": suite_name,
                    "tests": tests,
                    "failures": failures,
                    "errors": errors,
                    "skipped": skipped,
                    "time": time_taken,
                    "timestamp": suite_timestamp,
                    "file": xml_file
                })

        except Exception as e:  # pragma: no cover - resilience path
            results.append({
                "type": "junit_parse_error",
                "file": xml_file,
                "error": str(e)
            })

        return results


__all__ = ["JunitParser"]