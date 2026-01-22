"""Utility functions for Qualix."""

import json
from pathlib import Path
from typing import Any, Dict


def load_config(config_path: str) -> Dict[str, Any]:
    """Load configuration from JSON file.

    Args:
        config_path: Path to configuration file

    Returns:
        Configuration dictionary
    """
    with open(config_path) as f:
        return json.load(f)


def save_config(config_path: str, config: Dict[str, Any]) -> None:
    """Save configuration to JSON file.

    Args:
        config_path: Path to save configuration to
        config: Configuration dictionary
    """
    with open(config_path, 'w') as f:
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
