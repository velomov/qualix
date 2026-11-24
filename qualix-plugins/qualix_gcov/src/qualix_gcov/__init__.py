"""Qualix gcov plugin: gcovr JSON coverage as ``coverage`` events."""

from qualix_gcov.parser import GcovrParser, function_coverage, parse_gcovr_json


def _version(distribution: str) -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version(distribution)
    except PackageNotFoundError:  # running from a source tree
        return "0.3.0"


def setup(app):
    app.add_parser(GcovrParser)
    return {"version": _version("qualix-gcov"), "api_version": 1}


__all__ = ["setup", "GcovrParser", "function_coverage", "parse_gcovr_json"]
