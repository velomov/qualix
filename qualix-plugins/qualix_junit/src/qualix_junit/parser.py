"""``junit`` parser: JUnit/xUnit XML from any test runner.

Works with pytest (--junitxml), ctest (--output-junit), cargo2junit, gotestsum, Maven/Gradle
surefire, jest-junit, Catch2/GoogleTest XML reporters, ...
"""

import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List

from qualix.api import Options, Parser


def parse_junit_xml(xml_file: str) -> List[Dict[str, Any]]:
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
                try:
                    time = float(testcase.get("time") or 0)
                except ValueError:
                    raise ValueError(
                        f"Failed to parse JUnit XML {xml_file}: invalid time "
                        f"{testcase.get('time')!r} of {test_name}"
                    ) from None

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

                results.append(
                    {
                        "suite": suite_name,
                        "test": test_name,
                        "classname": classname,
                        "status": status,
                        "time": time,
                        "message": message,
                        "details": details,
                        "source_file": xml_file,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    }
                )

        return results

    except ET.ParseError as e:
        raise ValueError(f"Failed to parse JUnit XML {xml_file}: {e}") from e


class JunitOptions(Options):
    pass


class JunitParser(Parser):
    name = "junit"
    report_type = "unit_test"
    description = "JUnit/xUnit XML test results (any test runner)"
    title = "JUnit / xUnit tests"
    category = "test"
    icon = "test-pipe"
    examples = [{"with": "junit", "files": "${out}/junit.xml"}]
    Options = JunitOptions
    default_files = ["**/*junit*.xml", "**/TEST-*.xml"]

    def parse(self, files, options, ctx) -> List[Dict[str, Any]]:
        records: List[Dict[str, Any]] = []
        for path in files:
            records.extend(parse_junit_xml(str(path)))
        return records
