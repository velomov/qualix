"""Qualix Graphviz plugin: DOT dependency graphs as ``dependencies`` events."""

from qualix_graphviz.graphviz import (
    CMAKE_EDGE_SCOPES,
    CMAKE_NODE_KINDS,
    GraphvizOptions,
    GraphvizParser,
    parse_dot,
)


def setup(app):
    app.add_parser(GraphvizParser)
    return {"version": "0.2.0", "api_version": 1}


__all__ = ["setup", "GraphvizOptions", "GraphvizParser", "parse_dot", "CMAKE_NODE_KINDS",
           "CMAKE_EDGE_SCOPES"]
