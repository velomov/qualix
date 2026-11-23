"""Qualix GCC plugin: compiler diagnostics as ``build_diagnostics`` events."""

from qualix_gcc.gcc import GccOptions, GccParser, build_target_of, parse_gcc_json


def setup(app):
    app.add_parser(GccParser)
    return {"version": "0.2.0", "api_version": 1}


__all__ = ["setup", "GccOptions", "GccParser", "build_target_of", "parse_gcc_json"]
