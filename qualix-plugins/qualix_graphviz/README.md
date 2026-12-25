# qualix-graphviz

The parser `graphviz` reads a DOT dependency graph and makes a `dependencies` event. The modules go
into `report_dependency_nodes`, with their fan-in and fan-out. The links go into
`report_dependency_edges`. The two tables are independent of the tool that made the graph. Refer to
[docs/BUILD_DATA_MODEL.md](../../docs/BUILD_DATA_MODEL.md).

The plugin uses [pydot](https://github.com/pydot/pydot) to parse the file, and it installs pydot
automatically. It is not necessary to install Graphviz.

## How to make the report

```yaml
components:
  rsp:
    path: rsp
    tasks:
      dependencies:
        run: cmake --graphviz=${out}/deps.dot build
        parse: {with: graphviz, files: "${out}/deps.dot"}
```

## `parse:` options

| Option | Default | Description |
|---|---|---|
| `with` | | `graphviz` |
| `files` | `*.dot` | A glob or a list, relative to the `cwd` of the task. |
| `required` | `true` | If this is `false`, it is not an error when no file matches. |
| `tool` | `cmake-graphviz` | The name of the tool that Qualix writes in the tables. |
| `node_kinds` | cmake shapes (below) | `{shape: kind}` |
| `edge_scopes` | cmake styles (below) | `{style: scope}` |

DOT has no standard for the kind of a module or the scope of a link. Thus, the parser uses the
`shape` of the node and the `style` of the edge. The defaults are the values of `cmake --graphviz`:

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

For a different tool, set `node_kinds` and `edge_scopes`. If a value is not in these lists, Qualix
stores `unknown`. It keeps the initial value in `tool_kind` or `tool_scope`.

The parser ignores the nodes in subgraphs. This removes the legend of CMake. The name of a module is
the `label` of its node. If there is no label, the name is the identifier of the node.

## Troubleshooting

* **The kind of all the modules is `unknown`**: The tool uses different shapes. Set `node_kinds`.
* **cmake writes more than one file** (`deps.dot.<target>`): The default glob `*.dot` matches only
  the primary graph. Make sure that `files` gives this graph.
* **There is a parse error**: The file is not correct DOT. If Graphviz is available, examine the
  file with `dot -Tsvg`.
