"""Schema builder for Qualix configuration based on loaded extensions."""

import importlib
import logging
from typing import Any, Dict, List, Optional, Type
from pydantic import BaseModel

logger = logging.getLogger(__name__)


class ExtensionSchemaRegistry:
    """Registry for extension configuration schemas."""
    
    def __init__(self):
        self._extensions: Dict[str, Dict[str, Any]] = {}
        
    def register_extension(self, module_name: str) -> bool:
        """Load and register an extension's configuration metadata.
        
        Args:
            module_name: Name of the extension module (e.g., 'qualix_junit')
            
        Returns:
            True if registration successful, False otherwise
        """
        try:
            # Try to import the extension module
            module = importlib.import_module(module_name)
            
            # Check if extension has EXTENSION_METADATA
            if not hasattr(module, 'EXTENSION_METADATA'):
                logger.warning(f"Extension {module_name} has no EXTENSION_METADATA")
                return False
                
            metadata = module.EXTENSION_METADATA
            extension_name = metadata.get('name')
            
            if not extension_name:
                logger.error(f"Extension {module_name} metadata missing 'name' field")
                return False
                
            # Store the metadata
            self._extensions[extension_name] = {
                'module': module_name,
                'display_name': metadata.get('display_name', extension_name),
                'description': metadata.get('description', ''),
                'actions': metadata.get('actions', {})
            }
            
            logger.info(f"Registered extension: {extension_name} from {module_name}")
            return True
            
        except ImportError as e:
            logger.error(f"Failed to import extension {module_name}: {e}")
            return False
        except Exception as e:
            logger.error(f"Error registering extension {module_name}: {e}")
            return False
    
    def get_extension_info(self, extension_name: str) -> Optional[Dict[str, Any]]:
        """Get metadata for a specific extension."""
        return self._extensions.get(extension_name)
    
    def get_action_config_model(self, extension: str, action: str) -> Optional[Type[BaseModel]]:
        """Get the Pydantic model for a specific extension action.
        
        Args:
            extension: Extension name (e.g., 'junit')
            action: Action name (e.g., 'parse')
            
        Returns:
            Pydantic model class or None if not found
        """
        ext_info = self._extensions.get(extension)
        if not ext_info:
            return None
            
        actions = ext_info.get('actions', {})
        action_info = actions.get(action)
        if not action_info:
            return None
            
        return action_info.get('config_model')
    
    def list_extensions(self) -> List[str]:
        """List all registered extension names."""
        return list(self._extensions.keys())
    
    def list_actions(self, extension: str) -> List[str]:
        """List all actions for a given extension."""
        ext_info = self._extensions.get(extension)
        if not ext_info:
            return []
        return list(ext_info.get('actions', {}).keys())
    
    def get_action_display_info(self, extension: str, action: str) -> Optional[Dict[str, str]]:
        """Get display information for an action."""
        ext_info = self._extensions.get(extension)
        if not ext_info:
            return None
            
        actions = ext_info.get('actions', {})
        action_info = actions.get(action)
        if not action_info:
            return None
            
        return {
            'display_name': action_info.get('display_name', action),
            'description': action_info.get('description', '')
        }


def build_action_config_schema(
    extension_registry: ExtensionSchemaRegistry,
    extension: str,
    action: str
) -> Optional[Dict[str, Any]]:
    """Build JSON schema for an action's configuration.
    
    Args:
        extension_registry: Registry with extension metadata
        extension: Extension name
        action: Action name
        
    Returns:
        JSON schema dict or None if not found
    """
    model = extension_registry.get_action_config_model(extension, action)
    if not model:
        return None
        
    return model.schema()


def build_full_qualix_schema(
    extension_registry: ExtensionSchemaRegistry,
    available_extensions: List[str]
) -> Dict[str, Any]:
    """Build complete JSON schema for Qualix configuration.
    
    This creates a schema that includes:
    - Core Qualix configuration (repository, database, etc.)
    - Subprojects with actions
    - Dynamic action schemas based on loaded extensions
    
    Args:
        extension_registry: Registry with extension metadata
        available_extensions: List of extension names to include
        
    Returns:
        Complete JSON schema for configuration
    """
    from qualix.core.config import RepositoryConfig
    
    # Get base schema from RepositoryConfig
    base_schema = RepositoryConfig.schema()
    
    # Add extension-specific information
    base_schema['available_extensions'] = {}
    
    for ext_name in available_extensions:
        ext_info = extension_registry.get_extension_info(ext_name)
        if ext_info:
            base_schema['available_extensions'][ext_name] = {
                'display_name': ext_info['display_name'],
                'description': ext_info['description'],
                'actions': {}
            }
            
            for action_name in extension_registry.list_actions(ext_name):
                action_info = extension_registry.get_action_display_info(ext_name, action_name)
                action_schema = build_action_config_schema(extension_registry, ext_name, action_name)
                
                if action_info and action_schema:
                    base_schema['available_extensions'][ext_name]['actions'][action_name] = {
                        'display_name': action_info['display_name'],
                        'description': action_info['description'],
                        'config_schema': action_schema
                    }
    
    return base_schema


# Global registry instance
_global_registry = ExtensionSchemaRegistry()


def get_extension_schema_registry() -> ExtensionSchemaRegistry:
    """Get the global extension schema registry."""
    return _global_registry
