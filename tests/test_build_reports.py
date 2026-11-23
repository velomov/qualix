"""Build results: GCC diagnostics and DOT dependency graphs, shared model, runner events, tables
and views, and the Confluence dashboard ignoring them."""

import json
import uuid

import pytest
from sqlalchemy import text

import qualix_gcc
import qualix_graphviz
from qualix.core.config import ActionConfig
from qualix.core.runner import ActionRunner
from qualix.plugins.base import ExtensionRegistry
from qualix.plugins.build import BuildDiagnosticsParseAction
from qualix.reports.build import (
    BUILD_DIAGNOSTICS,
    DEPENDENCIES,
    apply_path_map,
    finalize_build_diagnostics,
    finalize_dependencies,
    make_build_diagnostic,
    make_build_run,
    make_dependency_edge,
    make_dependency_node,
    normalize_compiler_severity,
)
from qualix.reports.store import SqlReportStore
from qualix_confluence.reports import rendered
from qualix_gcc import build_target_of, parse_gcc_json
from qualix_graphviz import parse_dot

WORKDIR = "/build/tmp/work/rsp/1.0-r0"


def _gcc_diag(file, line, kind="warning", option="-Wunused-function", message="'f' defined but not used"):
    return {
        "kind": kind, "message": message, "option": option, "column-origin": 1,
        "children": [{"kind": "note", "message": "declared here", "locations": []}],
        "locations": [{"caret": {"file": file, "line": line, "column": 13, "display-column": 13}}],
    }


HEADER = f"{WORKDIR}/access/app/rsp/src/a/a.h"
SOURCE = f"{WORKDIR}/access/app/rsp/src/a/a.c"

# CMake writes the legend in a cluster and attribute statements as "node [...]".
CMAKE_DOT = """digraph "rsp" {
node [
  fontsize = "12"
];
subgraph clusterLegend {
  label = "Legend";
  legendNode0 [ label = "Executable", shape = egg ];
  legendNode1 [ label = "Static Library", shape = octagon ];
  legendNode0 -> legendNode1 [ style = solid ];
}
    "node0" [ label = "rsp", shape = egg ];
    "node1" [ label = "vsat_rsp_chain", shape = octagon ];
    "node0" -> "node1" [ style = dotted ] // rsp -> vsat_rsp_chain
    "node2" [ label = "logger::logger", shape = pentagon ];
    "node1" -> "node2"  // vsat_rsp_chain -> logger::logger
    "node3" [ label = "Threads::Threads", shape = pentagon ];
    "node2" -> "node3" [ style = dashed ] // logger::logger -> Threads::Threads
    "node4" [ label = "m", shape = septagon ];
    "node0" -> "node4" [ style = dotted ] // rsp -> m
    "node5" [ label = "isolated_lib", shape = octagon ];
}
"""


@pytest.fixture
def registry():
    registry = ExtensionRegistry()
    qualix_gcc.setup(registry)
    qualix_graphviz.setup(registry)
    return registry


@pytest.fixture
def db_url(tmp_path):
    return f"sqlite:///{tmp_path / 'reports.db'}"


@pytest.fixture
def project():
    return "test-" + uuid.uuid4().hex[:12]


def _rows(url, query, **params):
    store = SqlReportStore(url)
    store.create_schema()
    with store.engine.connect() as connection:
        return [dict(row._mapping) for row in connection.execute(text(query), params)]


def _build_dir(tmp_path):
    """A CMake build tree with GCC JSON next to two objects of one target and one of another."""
    build = tmp_path / "build"
    a = build / "src" / "a" / "CMakeFiles" / "vsat_rsp_a.dir"
    b = build / "src" / "b" / "CMakeFiles" / "vsat_rsp_b.dir"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    # The header warning is reported by both TUs of vsat_rsp_a and by vsat_rsp_b.
    (a / "a.c.o.diag.json").write_text(json.dumps([
        _gcc_diag(HEADER, 3), _gcc_diag(SOURCE, 10, "error", None, "'x' undeclared"),
    ]))
    (a / "a2.c.o.diag.json").write_text(json.dumps([_gcc_diag(HEADER, 3)]))
    (b / "b.c.o.diag.json").write_text(json.dumps([_gcc_diag(HEADER, 3)]))
    (b / "empty.c.o.diag.json").write_text("")
    return build


# --------------------------------------------------------------------------- model


def test_compiler_severity_normalization():
    assert normalize_compiler_severity("fatal error") == "error"
    assert normalize_compiler_severity("sorry, unimplemented") == "error"
    assert normalize_compiler_severity("pedantic warning") == "warning"
    assert normalize_compiler_severity("note") == "note"
    assert normalize_compiler_severity(None) == "note"


def test_path_map_uses_longest_prefix_like_file_prefix_map():
    mapping = {WORKDIR: "/repo", f"{WORKDIR}/recipe-sysroot": "/sysroot"}
    assert apply_path_map(f"{WORKDIR}/access/a.c", mapping) == "/repo/access/a.c"
    assert apply_path_map(f"{WORKDIR}/recipe-sysroot/usr/include/x.h", mapping) == "/sysroot/usr/include/x.h"
    assert apply_path_map(f"{WORKDIR}-other/a.c", mapping) == f"{WORKDIR}-other/a.c"
    assert apply_path_map("/elsewhere/a.c", None) == "/elsewhere/a.c"


def test_header_diagnostics_are_merged_per_target_with_occurrences(tmp_path):
    repo = tmp_path / "repo"
    records = [make_build_run(BUILD_DIAGNOSTICS, "gcc", None, "x.json")]
    for target in ("t1", "t1", "t2"):
        records.append(make_build_diagnostic(
            "gcc", "unused", "warning", rule_id="-Wunused", file=HEADER, line=3, column=1,
            build_target=target,
        ))
    result = finalize_build_diagnostics(
        records, base_dir=str(repo), source_root=str(repo), path_map={WORKDIR: str(repo)}
    )
    diagnostics = [r for r in result if r["record_type"] == "build_diagnostic"]
    assert [(d["build_target"], d["occurrences"], d["file"]) for d in diagnostics] == [
        ("t1", 2, "access/app/rsp/src/a/a.h"), ("t2", 1, "access/app/rsp/src/a/a.h"),
    ]
    assert diagnostics[0]["fingerprint"] != diagnostics[1]["fingerprint"]


def test_fan_in_out_and_nodes_only_referenced_by_edges():
    records = [
        make_build_run(DEPENDENCIES, "x", None, "g.dot"),
        make_dependency_node("x", "app", "executable"),
        make_dependency_edge("x", "app", "lib", "private"),
        make_dependency_edge("x", "app", "lib", "private"),  # duplicate link
        make_dependency_edge("x", "lib", "ext", "public"),
    ]
    result = finalize_dependencies(records)
    nodes = {r["name"]: r for r in result if r["record_type"] == "dependency_node"}
    assert {name: (n["kind"], n["fan_in"], n["fan_out"]) for name, n in nodes.items()} == {
        "app": ("executable", 0, 1), "lib": ("unknown", 1, 1), "ext": ("unknown", 1, 0),
    }
    assert sum(1 for r in result if r["record_type"] == "dependency_edge") == 2


# --------------------------------------------------------------------------- adapters


def test_gcc_adapter_reads_kind_option_location_and_cmake_target(tmp_path):
    build = _build_dir(tmp_path)
    path = build / "src" / "a" / "CMakeFiles" / "vsat_rsp_a.dir" / "a.c.o.diag.json"
    run, warning, error = parse_gcc_json(str(path))
    assert run["record_type"] == "analysis_run" and run["source_file"] == str(path)
    assert (warning["severity"], warning["rule_id"], warning["file"], warning["line"], warning["column"]) == (
        "warning", "-Wunused-function", HEADER, 3, 13)
    assert warning["build_target"] == "vsat_rsp_a"
    assert (error["severity"], error["tool_severity"], error["rule_id"]) == ("error", "error", None)
    assert build_target_of(str(path), None) is None


def test_gcc_adapter_rejects_non_gcc_json(tmp_path):
    report = tmp_path / "x.diag.json"
    report.write_text('{"not": "a list"}')
    with pytest.raises(ValueError, match="fdiagnostics-format=json"):
        parse_gcc_json(str(report))


def test_dot_adapter_maps_cmake_shapes_and_styles_and_skips_legend(tmp_path):
    dot = tmp_path / "graph.dot"
    dot.write_text(CMAKE_DOT)
    records = finalize_dependencies(parse_dot(str(dot), tool="cmake-graphviz"))
    nodes = {r["name"]: r for r in records if r["record_type"] == "dependency_node"}
    edges = [(r["source"], r["target"], r["scope"]) for r in records if r["record_type"] == "dependency_edge"]
    assert {name: n["kind"] for name, n in nodes.items()} == {
        "rsp": "executable", "vsat_rsp_chain": "static_library", "logger::logger": "interface_library",
        "Threads::Threads": "interface_library", "m": "external", "isolated_lib": "static_library",
    }
    assert sorted(edges) == [
        ("logger::logger", "Threads::Threads", "interface"),
        ("rsp", "m", "private"),
        ("rsp", "vsat_rsp_chain", "private"),
        ("vsat_rsp_chain", "logger::logger", "public"),
    ]
    assert (nodes["rsp"]["fan_out"], nodes["logger::logger"]["fan_in"]) == (2, 1)


def test_dot_adapter_maps_are_configurable(tmp_path):
    dot = tmp_path / "graph.dot"
    dot.write_text('digraph g { a [shape=box]; a -> b [style=bold]; }')
    records = parse_dot(str(dot), node_kinds={"box": "static_library"}, edge_scopes={"bold": "public"})
    assert [(r.get("name"), r.get("kind"), r.get("scope")) for r in records[1:]] == [
        ("a", "static_library", None), (None, None, "public"),
    ]


# --------------------------------------------------------------------------- runner and store


def _actions(tmp_path, db_url, build):
    repo = tmp_path / "repo"
    repo.mkdir(exist_ok=True)
    dot_dir = tmp_path / "deploy"
    dot_dir.mkdir(exist_ok=True)
    (dot_dir / "rsp-dependencies.dot").write_text(CMAKE_DOT)
    common = {"append_report_file": str(tmp_path / "reports.json"), "report_store_url": db_url,
              "working_directory": str(repo), "source_root": str(repo)}
    gcc = ActionConfig(name="rsp-build-diagnostics", extension="gcc:parse",
                       metadata={"component": "rsp"}, config={
                           **common, "output_directory": str(build),
                           "path_map": {WORKDIR: str(repo)}})
    deps = ActionConfig(name="rsp-dependencies", extension="graphviz:parse",
                        metadata={"component": "rsp"}, config={
                            **common, "output_directory": str(dot_dir),
                            "report_pattern": "rsp-dependencies.dot"})
    return gcc, deps


def test_runner_stores_build_events_rows_and_views(db_url, project, tmp_path, registry):
    runner = ActionRunner()
    runner.registry = registry
    gcc, deps = _actions(tmp_path, db_url, _build_dir(tmp_path))
    assert runner.run_action(gcc, project, "rsp")["status"] == "success"
    assert runner.run_action(deps, project, "rsp")["status"] == "success"

    events = json.loads((tmp_path / "reports.json").read_text())["reports"]
    assert SqlReportStore(db_url).load(project) == events
    diag, graph = events
    assert (diag["report_type"], diag["tool"]) == (BUILD_DIAGNOSTICS, "gcc")
    assert diag["data"]["diagnostics_summary"] == {"total": 3, "error": 1, "warning": 2, "note": 0}
    assert diag["data"]["by_build_target"] == {"vsat_rsp_a": 2, "vsat_rsp_b": 1}
    assert len(diag["raw_reports"]) == 4
    assert (graph["report_type"], graph["tool"]) == (DEPENDENCIES, "cmake-graphviz")
    assert graph["data"]["dependency_summary"]["nodes"] == 6
    assert graph["raw_reports"][0]["name"] == "rsp-dependencies.dot"

    rows = _rows(db_url, "SELECT * FROM build_diagnostics_flat WHERE project = :p "
                         "ORDER BY line_no, build_target", p=project)
    assert [(r["build_target"], r["file"], r["line_no"], r["severity"], r["occurrences"]) for r in rows] == [
        ("vsat_rsp_a", "access/app/rsp/src/a/a.h", 3, "warning", 2),
        ("vsat_rsp_b", "access/app/rsp/src/a/a.h", 3, "warning", 1),
        ("vsat_rsp_a", "access/app/rsp/src/a/a.c", 10, "error", 1),
    ]
    assert rows[0]["component"] == "rsp" and rows[0]["rule_id"] == "-Wunused-function"
    nodes = _rows(db_url, "SELECT name, kind, fan_in, fan_out FROM dependency_nodes_flat "
                          "WHERE project = :p ORDER BY name", p=project)
    assert ("rsp", "executable", 0, 2) in [tuple(n.values()) for n in nodes]
    # A second build of the graph: only the latest one is in dependency_nodes_latest.
    assert runner.run_action(deps, project, "rsp")["status"] == "success"
    latest = _rows(db_url, "SELECT name, dependents_count, dependencies_count FROM dependency_nodes_latest "
                           "WHERE project = :p ORDER BY name", p=project)
    assert len(latest) == 6
    assert ("logger::logger", 1, 1) in [tuple(r.values()) for r in latest]
    assert ("rsp", 0, 2) in [tuple(r.values()) for r in latest]
    [rsp] = _rows(db_url, "SELECT module_key FROM dependency_nodes_latest WHERE project = :p "
                          "AND name = 'rsp'", p=project)
    links = _rows(db_url, "SELECT direction, linked_name, linked_kind, scope FROM dependency_links_latest "
                          "WHERE module_key = :k ORDER BY direction, linked_name", k=rsp["module_key"])
    assert [tuple(r.values()) for r in links] == [
        ("depends_on", "m", "external", "private"),
        ("depends_on", "vsat_rsp_chain", "static_library", "private"),
    ]
    [logger] = _rows(db_url, "SELECT module_key FROM dependency_nodes_latest WHERE project = :p "
                             "AND name = 'logger::logger'", p=project)
    links = _rows(db_url, "SELECT direction, linked_name FROM dependency_links_latest "
                          "WHERE module_key = :k ORDER BY direction", k=logger["module_key"])
    assert [tuple(r.values()) for r in links] == [
        ("depends_on", "Threads::Threads"), ("used_by", "vsat_rsp_chain"),
    ]
    edges = _rows(db_url, "SELECT source, target, scope FROM dependency_edges_flat WHERE project = :p",
                  p=project)
    assert len(edges) == 8  # two builds of the same 4 links
    # Build events never reach the analysis or the test/coverage views.
    assert _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project) == []
    assert _rows(db_url, "SELECT * FROM component_daily WHERE project = :p", p=project) == []
    assert not any(rendered(event) for event in events)


def test_clean_build_is_recorded_and_missing_build_dir_fails(db_url, project, tmp_path, registry):
    runner = ActionRunner()
    runner.registry = registry
    build = tmp_path / "build"
    build.mkdir()
    gcc, _ = _actions(tmp_path, db_url, build)
    assert runner.run_action(gcc, project, "rsp")["status"] == "success"
    [event] = SqlReportStore(db_url).load(project)
    assert event["data"]["diagnostics_summary"]["total"] == 0
    assert event["data"]["tools"] == [{"name": "gcc", "version": None}]

    gcc.config["output_directory"] = str(tmp_path / "missing")
    assert runner.run_action(gcc, project, "rsp")["status"] != "success"


def test_another_compiler_shares_the_diagnostics_table(db_url, project, tmp_path, registry):
    class RustcStandIn(BuildDiagnosticsParseAction):
        """What a future qualix_rustc extension would look like."""

        default_report_pattern = "rustc.json"
        tool_name = "rustc"

        @property
        def plugin_type(self):
            return "rustc:parse"

        def parse_report(self, path):
            return [
                make_build_run(BUILD_DIAGNOSTICS, "rustc", "1.80", path),
                make_build_diagnostic("rustc", "unused variable: `x`", "warning",
                                      rule_id="unused_variables", file="src/main.rs", line=2,
                                      build_target="my_crate"),
            ]

    registry.register_action("rustc", "parse", RustcStandIn)
    runner = ActionRunner()
    runner.registry = registry
    gcc, _ = _actions(tmp_path, db_url, _build_dir(tmp_path))
    out = tmp_path / "rust"
    out.mkdir()
    (out / "rustc.json").write_text("{}")
    rust = ActionConfig(name="crate-build-diagnostics", extension="rustc:parse",
                        metadata={"component": "crate"}, config={
                            **{k: gcc.config[k] for k in ("append_report_file", "report_store_url",
                                                         "working_directory", "source_root")},
                            "output_directory": str(out)})
    assert runner.run_action(gcc, project, "rsp")["status"] == "success"
    assert runner.run_action(rust, project, "crate")["status"] == "success"
    tools = _rows(db_url, "SELECT tool, COUNT(*) AS n FROM build_diagnostics_flat WHERE project = :p "
                          "GROUP BY tool ORDER BY tool", p=project)
    assert [(t["tool"], t["n"]) for t in tools] == [("gcc", 3), ("rustc", 1)]
