"""Qualix cppcheck plugin: cppcheck findings as ``static_analysis`` events."""

from qualix_cppcheck.cppcheck import CppcheckParser, parse_cppcheck_xml


def setup(app):
    app.add_parser(CppcheckParser)
    return {"version": "0.2.0", "api_version": 1}


__all__ = ["setup", "CppcheckParser", "parse_cppcheck_xml"]
