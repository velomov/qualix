"""Qualix GCC plugin: compiler diagnostics as ``build_diagnostics`` events."""

from qualix_gcc.gcc import GccOptions, GccParser, build_target_of, parse_gcc_json, parse_size_json


def _version(distribution: str) -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version(distribution)
    except PackageNotFoundError:  # running from a source tree
        return "0.3.0"


def setup(app):
    app.add_parser(GccParser)
    return {"version": _version("qualix-gcc"), "api_version": 1}


__all__ = [
    "setup",
    "GccOptions",
    "GccParser",
    "build_target_of",
    "parse_gcc_json",
    "parse_size_json",
]
