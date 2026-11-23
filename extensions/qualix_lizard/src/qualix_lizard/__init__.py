"""Qualix lizard extension: complexity metrics as ``complexity`` events."""

from qualix.plugins.base import get_extension_registry
from qualix_lizard.config_models import EXTENSION_METADATA, LizardAnalyzeConfig
from qualix_lizard.lizard_actions import LizardAnalyzeAction, LizardParser, parse_lizard_report


def setup(registry=None):
    """Register the lizard actions."""
    registry = registry or get_extension_registry()
    registry.register_action("lizard", "analyze", LizardAnalyzeAction)
    if hasattr(registry, "add_parser"):  # qualix.api.QualixApp
        registry.add_parser(LizardParser)
    return {"version": "0.2.0", "api_version": 1, "parallel_read_safe": True}


__all__ = [
    "setup",
    "LizardAnalyzeAction",
    "LizardParser",
    "LizardAnalyzeConfig",
    "parse_lizard_report",
    "EXTENSION_METADATA",
]
