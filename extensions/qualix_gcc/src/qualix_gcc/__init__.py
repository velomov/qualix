"""Qualix GCC extension: compiler diagnostics as ``build_diagnostics`` events."""

from qualix.plugins.base import get_extension_registry
from qualix_gcc.config_models import EXTENSION_METADATA, GccParseConfig
from qualix_gcc.gcc import GccParseAction, build_target_of, parse_gcc_json


def setup(registry=None):
    """Register the GCC actions."""
    registry = registry or get_extension_registry()
    registry.register_action("gcc", "parse", GccParseAction)
    return {"version": "0.1.0", "parallel_read_safe": True}


__all__ = [
    "setup",
    "GccParseAction",
    "GccParseConfig",
    "build_target_of",
    "parse_gcc_json",
    "EXTENSION_METADATA",
]
