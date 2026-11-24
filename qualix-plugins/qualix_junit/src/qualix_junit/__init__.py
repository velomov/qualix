"""Qualix JUnit plugin: JUnit/xUnit XML test results as ``unit_test`` events."""

from qualix_junit.parser import JunitParser, parse_junit_xml


def _version(distribution: str) -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version(distribution)
    except PackageNotFoundError:  # running from a source tree
        return "0.3.0"


def setup(app):
    app.add_parser(JunitParser)
    return {"version": _version("qualix-junit"), "api_version": 1}


__all__ = ["setup", "JunitParser", "parse_junit_xml"]
