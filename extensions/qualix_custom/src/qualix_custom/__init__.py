"""Qualix custom (noop parser) extension."""

from datetime import datetime
from typing import Any, Dict, List

from qualix.plugins.base import Extension, get_extension_registry
from qualix_custom.custom_actions import (
    CustomShellAction,
    CustomPythonAction,
    CustomDockerAction
)
from qualix_custom.config_models import (
    CustomShellConfig,
    CustomPythonConfig,
    CustomDockerConfig,
    EXTENSION_METADATA
)


class CustomExtension(Extension):
    @property
    def plugin_type(self) -> str:
        return "custom"

    def validate_config(self) -> bool:
        return True

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        return {
            "status": "handled-by-runner",
            "working_dir": working_dir,
            "output_dir": output_dir,
            "timestamp": datetime.utcnow().isoformat(),
        }

    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        return []


def setup(registry=None):
    """Register custom extension with multiple actions."""
    registry = registry or get_extension_registry()
    
    # Register legacy single action for backward compatibility
    registry.register("custom", CustomExtension)
    
    # Register multiple action handlers
    registry.register_action("custom", "shell", CustomShellAction)
    registry.register_action("custom", "python", CustomPythonAction)
    registry.register_action("custom", "docker", CustomDockerAction)
    
    return {"version": "0.2.0", "parallel_read_safe": True}


__all__ = [
    "setup",
    "CustomExtension",
    "CustomShellAction",
    "CustomPythonAction",
    "CustomDockerAction",
    "CustomShellConfig",
    "CustomPythonConfig",
    "CustomDockerConfig",
    "EXTENSION_METADATA",
    "CustomExtension",
    "CustomShellAction",
    "CustomPythonAction",
    "CustomDockerAction"
]
