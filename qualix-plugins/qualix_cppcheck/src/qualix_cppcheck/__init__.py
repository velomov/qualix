"""Qualix cppcheck plugin: cppcheck findings as ``static_analysis`` events."""

from qualix_cppcheck.cppcheck import CppcheckParser, parse_cppcheck_xml


def _version(distribution: str) -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version(distribution)
    except PackageNotFoundError:  # running from a source tree
        return "0.3.0"


def setup(app):
    app.add_parser(CppcheckParser)
    return {"version": _version("qualix-cppcheck"), "api_version": 1}


__all__ = ["setup", "CppcheckParser", "parse_cppcheck_xml"]
