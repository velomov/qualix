"""JUnit extension with multiple action handlers (packaged)."""

import glob
import subprocess
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from qualix.plugins.base import Extension


class JunitParseAction(Extension):
    """Parse existing JUnit XML files without running tests."""

    @property
    def plugin_type(self) -> str:
        return "junit:parse"

    def validate_config(self) -> bool:
        required_keys = ["output_directory", "report_pattern"]
        return all(key in self.config for key in required_keys)

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        return {
            "status": "skipped",
            "message": "junit:parse action does not execute commands",
            "timestamp": datetime.utcnow().isoformat()
        }

    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        pattern = self.config.get("report_pattern", "*.xml")
        output_directory = self.config.get("output_directory", output_dir)
        search_pattern = str(Path(output_directory) / pattern)

        results: List[Dict[str, Any]] = []
        for xml_file in glob.glob(search_pattern, recursive=True):
            results.extend(self._parse_junit_file(xml_file))

        return results

    def _parse_junit_file(self, xml_file: str) -> List[Dict[str, Any]]:
        try:
            tree = ET.parse(xml_file)
            root = tree.getroot()

            results: List[Dict[str, Any]] = []
            
            # Handle both <testsuites> wrapper and direct <testsuite> root
            testsuites = root.findall(".//testsuite")
            if not testsuites and root.tag == "testsuite":
                # Root itself is a testsuite
                testsuites = [root]
            
            for testsuite in testsuites:
                suite_name = testsuite.get("name", "unknown")

                for testcase in testsuite.findall("testcase"):
                    test_name = testcase.get("name", "unknown")
                    classname = testcase.get("classname", "")
                    time = float(testcase.get("time", "0"))

                    failure = testcase.find("failure")
                    error = testcase.find("error")
                    skipped = testcase.find("skipped")

                    if failure is not None:
                        status = "failed"
                        message = failure.get("message", "")
                        details = failure.text or ""
                    elif error is not None:
                        status = "error"
                        message = error.get("message", "")
                        details = error.text or ""
                    elif skipped is not None:
                        status = "skipped"
                        message = skipped.get("message", "")
                        details = ""
                    else:
                        status = "passed"
                        message = ""
                        details = ""

                    results.append({
                        "suite": suite_name,
                        "test": test_name,
                        "classname": classname,
                        "status": status,
                        "time": time,
                        "message": message,
                        "details": details,
                        "source_file": xml_file,
                        "timestamp": datetime.utcnow().isoformat()
                    })

            return results

        except ET.ParseError as e:
            return [{
                "error": f"Failed to parse JUnit XML: {str(e)}",
                "file": xml_file,
                "timestamp": datetime.utcnow().isoformat()
            }]


class JunitRunAction(Extension):
    """Execute tests and parse JUnit results."""

    @property
    def plugin_type(self) -> str:
        return "junit:run"

    def validate_config(self) -> bool:
        required_keys = ["command", "working_directory", "output_directory", "report_pattern"]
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
        parser = JunitParseAction(self.name, self.config)
        return parser.parse_results(output_dir)


class JunitValidateAction(Extension):
    """Validate JUnit XML schema without parsing results."""

    @property
    def plugin_type(self) -> str:
        return "junit:validate"

    def validate_config(self) -> bool:
        required_keys = ["output_directory", "report_pattern"]
        return all(key in self.config for key in required_keys)

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        return {
            "status": "skipped",
            "message": "junit:validate action does not execute commands",
            "timestamp": datetime.utcnow().isoformat()
        }

    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        pattern = self.config.get("report_pattern", "*.xml")
        output_directory = self.config.get("output_directory", output_dir)
        search_pattern = str(Path(output_directory) / pattern)

        results: List[Dict[str, Any]] = []
        for xml_file in glob.glob(search_pattern, recursive=True):
            try:
                tree = ET.parse(xml_file)
                root = tree.getroot()

                is_valid = root.tag in ["testsuites", "testsuite"]

                results.append({
                    "file": xml_file,
                    "valid": is_valid,
                    "root_element": root.tag,
                    "timestamp": datetime.utcnow().isoformat()
                })
            except ET.ParseError as e:
                results.append({
                    "file": xml_file,
                    "valid": False,
                    "error": str(e),
                    "timestamp": datetime.utcnow().isoformat()
                })

        return results


__all__ = [
    "JunitParseAction",
    "JunitRunAction",
    "JunitValidateAction"
]