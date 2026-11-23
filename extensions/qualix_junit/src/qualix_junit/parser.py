"""``junit`` parser (qualix.api): JUnit/xUnit XML from any test runner.

Works with pytest (--junitxml), ctest (--output-junit), cargo2junit, gotestsum, Maven/Gradle
surefire, jest-junit, Catch2/GoogleTest XML reporters, ...
"""

from typing import Any, Dict, List

from qualix.api import Options, Parser
from qualix_junit.junit_actions import JunitParseAction


class JunitOptions(Options):
    pass


class JunitParser(Parser):
    name = "junit"
    report_type = "unit_test"
    description = "JUnit/xUnit XML test results (any test runner)"
    Options = JunitOptions
    default_files = ["**/*junit*.xml", "**/TEST-*.xml"]

    def parse(self, files, options, ctx) -> List[Dict[str, Any]]:
        reader = JunitParseAction(ctx.task, {})
        records: List[Dict[str, Any]] = []
        for path in files:
            parsed = reader._parse_junit_file(str(path))
            if len(parsed) == 1 and "error" in parsed[0] and "status" not in parsed[0]:
                raise ValueError(f"{parsed[0]['error']} ({path})")
            records.extend(parsed)
        return records
