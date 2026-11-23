"""Extension interface and registry (formerly plugins)."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Mapping, Optional

from qualix.db.abstract import DatabaseConnection


class Extension(ABC):
    """Base class for all extensions (backward compatible with plugins)."""

    execute_on_run = False
    # Report event type the runner stores this action's results as (e.g. "static_analysis");
    # None keeps the legacy mapping by extension name (junit -> unit_test, gcov -> coverage).
    report_type: Optional[str] = None

    def __init__(self, name: str, config: Dict[str, Any]) -> None:
        self.name = name
        self.config = config
        self.extension_settings: Mapping[str, Any] = {}
        self.db_connection: Optional[DatabaseConnection] = None

    @property
    @abstractmethod
    def plugin_type(self) -> str:
        """Return extension type identifier."""
        pass

    @abstractmethod
    def validate_config(self) -> bool:
        """Validate extension configuration."""
        pass

    @abstractmethod
    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        """Execute extension logic."""
        pass

    @abstractmethod
    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        """Parse results from output directory."""
        pass

    def set_db_connection(self, connection: DatabaseConnection) -> None:
        self.db_connection = connection

    def publish_results(self, collection: str, results: List[Dict[str, Any]]) -> None:
        if self.db_connection:
            self.db_connection.insert_many(collection, results)


class ExtensionRegistry:
    """Registry for available extensions with action support (plugin-compatible)."""

    def __init__(self) -> None:
        self._extensions: Dict[str, type] = {}
        self._actions: Dict[str, type] = {}  # Maps "extension:action" -> handler class

    def register(self, extension_type: str, extension_class: type) -> None:
        """Register an extension (legacy method for backward compatibility)."""
        if not issubclass(extension_class, Extension):
            raise TypeError(f"{extension_class} must be a subclass of Extension")
        self._extensions[extension_type] = extension_class

    def register_action(
        self, 
        extension: str, 
        action: str, 
        handler_class: type,
        config_schema: Optional[type] = None
    ) -> None:
        """Register an action handler for an extension.
        
        Args:
            extension: Extension name (e.g., 'junit', 'gcov')
            action: Action name (e.g., 'parse', 'run', 'generate')
            handler_class: Extension class to handle this action
            config_schema: Optional Pydantic model for action-specific config validation
        """
        if not issubclass(handler_class, Extension):
            raise TypeError(f"{handler_class} must be a subclass of Extension")
        
        action_key = f"{extension}:{action}"
        self._actions[action_key] = handler_class
        
        # Also register the extension name for backward compatibility
        if extension not in self._extensions:
            self._extensions[extension] = handler_class

    def get(self, extension_type: str, name: str, config: Dict[str, Any]) -> Optional[Extension]:
        """Get an extension or action handler instance.
        
        Supports both legacy format ('junit') and new action format ('junit:parse').
        """
        # Try action-based lookup first (extension:action format)
        if ":" in extension_type:
            if extension_type in self._actions:
                handler_class = self._actions[extension_type]
                return handler_class(name, config)
            return None
        
        # Fall back to legacy extension lookup
        if extension_type not in self._extensions:
            return None
        extension_class = self._extensions[extension_type]
        return extension_class(name, config)

    def get_class(self, extension_type: str) -> Optional[type]:
        """Handler class for ``extension`` or ``extension:action``, without instantiating it."""
        if ":" in extension_type:
            return self._actions.get(extension_type)
        return self._extensions.get(extension_type)

    def list_extensions(self) -> List[str]:
        """List all registered extensions."""
        return list(self._extensions.keys())

    def list_actions(self) -> List[str]:
        """List all registered actions in 'extension:action' format."""
        return list(self._actions.keys())

    def is_registered(self, extension_type: str) -> bool:
        """Check if an extension or action is registered."""
        if ":" in extension_type:
            return extension_type in self._actions
        return extension_type in self._extensions


# Global extension registry (also used for legacy plugins)
_EXTENSION_REGISTRY = ExtensionRegistry()


def get_extension_registry() -> ExtensionRegistry:
    """Get global extension registry."""
    return _EXTENSION_REGISTRY


# Backward compatibility aliases
Plugin = Extension
PluginRegistry = ExtensionRegistry
get_plugin_registry = get_extension_registry
