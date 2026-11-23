# qualix-graphviz

Loads a DOT dependency graph as a `dependencies` event: modules into
`report_dependency_nodes` (with fan-in / fan-out) and links into `report_dependency_edges`.
Both tables are independent of the tool that produced the graph. See
[docs/BUILD_DATA_MODEL.md](../../docs/BUILD_DATA_MODEL.md).

The file is parsed with [pydot](https://github.com/pydot/pydot), so Graphviz itself does not
need to be installed.

| Action | Input |
|---|---|
| `graphviz:parse` | A DOT file, e.g. from `cmake --graphviz=graph.dot <build-dir>` |

```json
{
  "name": "rsp-dependencies",
  "extension": "graphviz:parse",
  "config": {
    "output_directory": "/path/to/deploy/metrics",
    "report_pattern": "rsp-dependencies.dot",
    "tool": "cmake-graphviz",
    "append_report_file": "aggregated_reports.json",
    "report_store_url": "${QUALIX_REPORT_DB}"
  },
  "metadata": {"component": "rsp"}
}
```

DOT has no standard for module kinds or link scopes, so they are read from the node `shape` and
the edge `style`. The defaults follow `cmake --graphviz`:

| Shape | Kind | | Style | Scope |
|---|---|---|---|---|
| `egg` | `executable` | | none / `solid` | `public` |
| `octagon` | `static_library` | | `dotted` | `private` |
| `doubleoctagon` | `shared_library` | | `dashed` | `interface` |
| `tripleoctagon` | `module_library` | | | |
| `pentagon` | `interface_library` | | | |
| `hexagon` | `object_library` | | | |
| `septagon` | `external` | | | |
| `box` | `custom` | | | |

Override them with `node_kinds` (`{shape: kind}`) and `edge_scopes` (`{style: scope}`) for other
producers. Unmapped values are stored as `unknown`, and the raw value is kept in `tool_kind` /
`tool_scope`. Nodes inside subgraphs are ignored, which drops CMake's legend. The node `label` is
the module name.
