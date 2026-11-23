"""Qualix cppcheck extension: cppcheck findings as ``static_analysis`` events."""

from qualix.plugins.base import get_extension_registry
from qualix_cppcheck.config_models import EXTENSION_METADATA, CppcheckParseConfig
from qualix_cppcheck.cppcheck import CppcheckParseAction, parse_cppcheck_xml


def setup(registry=None):
    """Register the cppcheck actions."""
    registry = registry or get_extension_registry()
    registry.register_action("cppcheck", "parse", CppcheckParseAction)
    return {"version": "0.1.0", "parallel_read_safe": True}


__all__ = [
    "setup",
    "CppcheckParseAction",
    "CppcheckParseConfig",
    "parse_cppcheck_xml",
    "EXTENSION_METADATA",
]
