"""Qualix gcov plugin: gcovr JSON coverage as ``coverage`` events."""

from qualix_gcov.parser import GcovrParser, function_coverage, parse_gcovr_json


def setup(app):
    app.add_parser(GcovrParser)
    return {"version": "0.4.0", "api_version": 1}


__all__ = ["setup", "GcovrParser", "function_coverage", "parse_gcovr_json"]
