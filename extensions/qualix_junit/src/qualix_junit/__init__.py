"""Qualix JUnit extension (installable package)."""

from qualix.plugins.base import get_extension_registry
from qualix_junit.parser import JunitParser as NativeParser
from qualix_junit.junit import JunitParser
from qualix_junit.junit_actions import (
    JunitParseAction,
    JunitRunAction,
    JunitValidateAction
)
from qualix_junit.config_models import (
    JunitParseConfig,
    JunitRunConfig,
    JunitValidateConfig,
    EXTENSION_METADATA
)


def setup(registry=None):
    """Register JUnit extension actions."""
    registry = registry or get_extension_registry()
    
    # Register legacy single action for backward compatibility
    registry.register("junit", JunitParser)
    
    # Register multiple action handlers
    registry.register_action("junit", "parse", JunitParseAction)
    registry.register_action("junit", "run", JunitRunAction)
    registry.register_action("junit", "validate", JunitValidateAction)
    
    if hasattr(registry, "add_parser"):  # qualix.api.QualixApp
        registry.add_parser(NativeParser)
    return {"version": "0.3.0", "api_version": 1, "parallel_read_safe": True}


__all__ = [
    "setup",
    "JunitParser",
    "JunitParseAction",
    "JunitRunAction",
    "JunitValidateAction",
    "JunitParseConfig",
    "JunitRunConfig",
    "JunitValidateConfig",
    "EXTENSION_METADATA"
]
