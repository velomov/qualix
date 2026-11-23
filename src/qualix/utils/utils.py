"""Utility functions for Qualix."""

import json
import runpy
from pathlib import Path
from types import MappingProxyType, ModuleType
from typing import Any, Dict

from qualix.core.config import RepositoryConfig


class LoadedConfig(dict):
    """Keep Python settings separate from serializable workflow data."""

    def __init__(self, data, settings=None):
        super().__init__(data)
        self.extension_settings = MappingProxyType(settings or {})


def load_config(config_path: str) -> Dict[str, Any]:
    """Load JSON and an explicitly selected, trusted Python configuration.

    Args:
        config_path: Path to configuration file

    Returns:
        Configuration dictionary
    """
    path = Path(config_path)
    with path.open() as f:
        config = json.load(f)
    if not isinstance(config, dict):
        raise ValueError("Qualix configuration must be a JSON object")
    filename = config.get("extension_config_file")
    if filename is None:
        return LoadedConfig(config)
    if not isinstance(filename, str) or not filename.strip():
        raise ValueError("extension_config_file must be a nonempty Python file path")
    python_path = (path.resolve().parent / filename).resolve()
    if python_path.suffix != ".py" or not python_path.is_file():
        raise ValueError(f"Extension configuration is not a Python file: {python_path}")
    namespace = runpy.run_path(str(python_path))
    if "extension_config" in namespace:
        raise ValueError(
            "Replace the extension_config dictionary with plain variables, "
            "for example confluence_server_url = 'https://example.atlassian.net/wiki'"
        )
    settings = {
        key: value
        for key, value in namespace.items()
        if not key.startswith("_") and not isinstance(value, ModuleType) and not callable(value)
    }
    return LoadedConfig(config, settings)


def load_repository_config(config_path: str) -> RepositoryConfig:
    """Attach the full Python namespace privately to every configured action."""
    data = load_config(config_path)
    repository = RepositoryConfig(**data)
    settings = data.extension_settings if isinstance(data, LoadedConfig) else MappingProxyType({})
    actions = list(repository.actions)
    for subproject in repository.subprojects.values():
        actions.extend(subproject.actions)
    for action in actions:
        action._extension_settings = settings
    return repository


def save_config(config_path: str, config: Dict[str, Any]) -> None:
    """Save configuration to JSON file.

    Args:
        config_path: Path to save configuration to
        config: Configuration dictionary
    """
    with open(config_path, "w") as f:
        json.dump(config, f, indent=2)


def create_output_dir(output_dir: str) -> Path:
    """Create output directory if it doesn't exist.

    Args:
        output_dir: Output directory path

    Returns:
        Path object for output directory
    """
    path = Path(output_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path
