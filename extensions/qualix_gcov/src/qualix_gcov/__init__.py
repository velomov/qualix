"""Qualix gcov/gcovr extension (installable package)."""

from qualix.plugins.base import get_extension_registry
from qualix_gcov.gcov import GcovParser
from qualix_gcov.gcov_actions import (
    GcovParseAction,
    GcovGenerateAction,
    GcovReportAction,
)
from qualix_gcov.config_models import (
    GcovParseConfig,
    GcovGenerateConfig,
    GcovReportConfig,
    EXTENSION_METADATA
)


def setup(registry=None):
    """Register gcov extension with multiple actions."""
    registry = registry or get_extension_registry()

    registry.register("gcov", GcovParser)
    registry.register_action("gcov", "parse", GcovParseAction)
    registry.register_action("gcov", "generate", GcovGenerateAction)
    registry.register_action("gcov", "report", GcovReportAction)

    return {"version": "0.2.0", "parallel_read_safe": True}


__all__ = [
    "setup",
    "GcovParser",
    "GcovParseAction",
    "GcovGenerateAction",
    "GcovReportAction",
    "GcovParseConfig",
    "GcovGenerateConfig",
    "GcovReportConfig",
    "EXTENSION_METADATA"
]
