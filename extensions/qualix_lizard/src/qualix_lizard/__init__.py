"""Qualix lizard extension: complexity metrics as ``complexity`` events."""

from qualix.plugins.base import get_extension_registry
from qualix_lizard.config_models import EXTENSION_METADATA, LizardAnalyzeConfig
from qualix_lizard.lizard_actions import LizardAnalyzeAction, parse_lizard_report


def setup(registry=None):
    """Register the lizard actions."""
    registry = registry or get_extension_registry()
    registry.register_action("lizard", "analyze", LizardAnalyzeAction)
    return {"version": "0.1.0", "parallel_read_safe": True}


__all__ = [
    "setup",
    "LizardAnalyzeAction",
    "LizardAnalyzeConfig",
    "parse_lizard_report",
    "EXTENSION_METADATA",
]
