"""Qualix JUnit plugin: JUnit/xUnit XML test results as ``unit_test`` events."""

from qualix_junit.parser import JunitParser, parse_junit_xml


def setup(app):
    app.add_parser(JunitParser)
    return {"version": "0.4.0", "api_version": 1}


__all__ = ["setup", "JunitParser", "parse_junit_xml"]
