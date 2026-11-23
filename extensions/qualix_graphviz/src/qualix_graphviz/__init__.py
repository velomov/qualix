"""Qualix Graphviz extension: DOT dependency graphs as ``dependencies`` events."""

from qualix.plugins.base import get_extension_registry
from qualix_graphviz.config_models import EXTENSION_METADATA, GraphvizParseConfig
from qualix_graphviz.graphviz import (
    CMAKE_EDGE_SCOPES,
    CMAKE_NODE_KINDS,
    GraphvizParseAction,
    parse_dot,
)


def setup(registry=None):
    """Register the Graphviz actions."""
    registry = registry or get_extension_registry()
    registry.register_action("graphviz", "parse", GraphvizParseAction)
    return {"version": "0.1.0", "parallel_read_safe": True}


__all__ = [
    "setup",
    "GraphvizParseAction",
    "GraphvizParseConfig",
    "parse_dot",
    "CMAKE_NODE_KINDS",
    "CMAKE_EDGE_SCOPES",
    "EXTENSION_METADATA",
]
