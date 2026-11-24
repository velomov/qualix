# qualix-graphviz

Parser `graphviz`: loads a DOT dependency graph as a `dependencies` event: modules into
`report_dependency_nodes` (with fan-in / fan-out) and links into `report_dependency_edges`.
Both tables are independent of the tool that produced the graph. See
[docs/BUILD_DATA_MODEL.md](../../docs/BUILD_DATA_MODEL.md).

The file is parsed with [pydot](https://github.com/pydot/pydot) (installed by the `extensions`
extra), so Graphviz itself does not need to be installed.

## Producing the report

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

| Option | Default | Meaning |
|---|---|---|
| `with` | | `graphviz` |
| `files` | `*.dot` | Glob or list, relative to the task's `cwd`. |
| `required` | `true` | When `false`, no matching file is not an error. |
| `tool` | `cmake-graphviz` | Producer name stored in the tables. |
| `node_kinds` | cmake shapes (below) | `{shape: kind}` |
| `edge_scopes` | cmake styles (below) | `{style: scope}` |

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

Override them with `node_kinds` and `edge_scopes` for other producers. Unmapped values are
stored as `unknown`, and the raw value is kept in `tool_kind` / `tool_scope`. Nodes inside
subgraphs are ignored, which drops CMake's legend. The node `label` is the module name (the node
id when there is no label).

## Troubleshooting

* **Every kind is `unknown`**: the producer uses other shapes; set `node_kinds`.
* **cmake writes several files** (`deps.dot.<target>`): the default `*.dot` glob only matches the
  main graph; keep `files` pointing at it.
* **Parse error**: the file is not valid DOT (check it with `dot -Tsvg` if Graphviz is available).
