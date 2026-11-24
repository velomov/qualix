"""Qualix lizard plugin: complexity metrics as ``complexity`` events.

Measure with ``python -m qualix_lizard src -o lizard-metrics.json`` (a task command), then parse
with ``parse = { with = "lizard", files = "lizard-metrics.json" }``.
"""

from qualix_lizard.metrics import LizardParser, analyze, parse_lizard_report


def _version(distribution: str) -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version(distribution)
    except PackageNotFoundError:  # running from a source tree
        return "0.3.0"


def setup(app):
    app.add_parser(LizardParser)
    return {"version": _version("qualix-lizard"), "api_version": 1}


__all__ = ["setup", "LizardParser", "analyze", "parse_lizard_report"]
