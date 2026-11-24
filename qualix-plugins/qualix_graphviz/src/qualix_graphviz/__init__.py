"""Qualix Graphviz plugin: DOT dependency graphs as ``dependencies`` events."""

from qualix_graphviz.graphviz import (
    CMAKE_EDGE_SCOPES,
    CMAKE_NODE_KINDS,
    GraphvizOptions,
    GraphvizParser,
    parse_dot,
)


def _version(distribution: str) -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version(distribution)
    except PackageNotFoundError:  # running from a source tree
        return "0.3.0"


def setup(app):
    app.add_parser(GraphvizParser)
    return {"version": _version("qualix-graphviz"), "api_version": 1}


__all__ = [
    "setup",
    "GraphvizOptions",
    "GraphvizParser",
    "parse_dot",
    "CMAKE_NODE_KINDS",
    "CMAKE_EDGE_SCOPES",
]
