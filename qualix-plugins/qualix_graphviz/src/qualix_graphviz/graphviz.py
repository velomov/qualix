"""Graphviz DOT dependency-graph adapter (parsed with pydot; Graphviz itself is not needed).

Nodes become modules and edges ``source -> target`` ("source depends on target"). DOT has no
standard for node kinds or link scopes, so they are read from node ``shape`` and edge ``style``
through configurable maps. The defaults are the conventions of ``cmake --graphviz``:

* shapes: egg = executable, octagon = static library, doubleoctagon = shared library,
  tripleoctagon = module library, pentagon = interface library, hexagon = object library,
  septagon = external ("unknown library"), box = custom target.
* styles: no style / solid = public, dotted = private, dashed = interface.

Nodes and edges inside subgraphs are ignored (CMake puts its legend in ``clusterLegend``);
the node ``label`` is the module name (falls back to the node id).
"""

from typing import Any, Dict, List, Mapping, Optional

from pydantic import Field

from qualix.api import DependencyGraphParser, Options, ui
from qualix.api.records import (
    DEPENDENCIES,
    make_build_run,
    make_dependency_edge,
    make_dependency_node,
)

CMAKE_NODE_KINDS = {
    "egg": "executable",
    "octagon": "static_library",
    "doubleoctagon": "shared_library",
    "tripleoctagon": "module_library",
    "pentagon": "interface_library",
    "hexagon": "object_library",
    "septagon": "external",
    "box": "custom",
}
CMAKE_EDGE_SCOPES = {"": "public", "solid": "public", "dotted": "private", "dashed": "interface"}

# Attribute statements ("node [...]", "edge [...]") show up as nodes with these names.
_DEFAULT_STATEMENTS = {"node", "edge", "graph"}


def _unquote(value: Optional[str]) -> str:
    value = (value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        value = value[1:-1].replace('\\"', '"')
    return value


def parse_dot(
    path: str,
    node_kinds: Optional[Mapping[str, str]] = None,
    edge_scopes: Optional[Mapping[str, str]] = None,
    tool: str = "graphviz",
) -> List[Dict[str, Any]]:
    try:
        import pydot
    except ImportError as exc:
        raise RuntimeError("pydot is not installed (pip install pydot)") from exc
    node_kinds = CMAKE_NODE_KINDS if node_kinds is None else node_kinds
    edge_scopes = CMAKE_EDGE_SCOPES if edge_scopes is None else edge_scopes

    try:
        graphs = pydot.graph_from_dot_file(path)
    except Exception as exc:  # pydot raises pyparsing / OS errors
        raise ValueError(f"Cannot parse DOT file {path}: {exc}") from exc
    if not graphs:
        raise ValueError(f"{path} contains no DOT graph")
    graph = graphs[0]

    records = [make_build_run(DEPENDENCIES, tool, getattr(pydot, "__version__", None), path)]
    names: Dict[str, str] = {}
    for node in graph.get_nodes():
        node_id = _unquote(node.get_name())
        if node_id in _DEFAULT_STATEMENTS:
            continue
        attributes = node.get_attributes()
        name = _unquote(attributes.get("label")) or node_id
        names[node_id] = name
        shape = _unquote(attributes.get("shape"))
        records.append(make_dependency_node(tool, name, node_kinds.get(shape), shape or None))

    for edge in graph.get_edges():
        style = _unquote(edge.get_attributes().get("style"))
        source = _unquote(str(edge.get_source()))
        target = _unquote(str(edge.get_destination()))
        records.append(
            make_dependency_edge(
                tool,
                names.get(source, source),
                names.get(target, target),
                edge_scopes.get(style),
                style or None,
            )
        )
    return records


class GraphvizOptions(Options):
    tool: str = Field(default="cmake-graphviz", description="Producer name stored in the tables")
    node_kinds: Optional[Dict[str, str]] = Field(
        default=None,
        description="{shape: kind}; default: cmake --graphviz shapes (egg = executable, ...)",
        json_schema_extra=ui(widget="keyvalue", advanced=True),
    )
    edge_scopes: Optional[Dict[str, str]] = Field(
        default=None,
        description="{style: scope}; default: cmake --graphviz "
        "(dotted = private, dashed = interface)",
        json_schema_extra=ui(widget="keyvalue", advanced=True),
    )


class GraphvizParser(DependencyGraphParser):
    """A DOT dependency graph (e.g. ``cmake --graphviz=deps.dot``)."""

    name = "graphviz"
    description = "DOT dependency graphs (cmake --graphviz, ...)"
    title = "Dependency graph (DOT)"
    category = "build"
    icon = "hierarchy"
    examples = [{"with": "graphviz", "files": "build/deps.dot"}]
    Options = GraphvizOptions
    default_files = ["*.dot"]

    def parse_report(self, path: str, options: GraphvizOptions) -> List[Dict[str, Any]]:
        return parse_dot(
            path, node_kinds=options.node_kinds, edge_scopes=options.edge_scopes, tool=options.tool
        )
