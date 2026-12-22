"""Build results model: compiler severity, path maps, per-target merging, fan-in/out, and the GCC
and DOT adapters."""

import json

import pytest

from qualix.reports.build import (
    BUILD_DIAGNOSTICS,
    DEPENDENCIES,
    apply_path_map,
    finalize_build_diagnostics,
    finalize_dependencies,
    make_build_artifact,
    make_build_diagnostic,
    make_build_run,
    make_dependency_edge,
    make_dependency_node,
    normalize_compiler_severity,
)
from qualix_gcc import build_target_of, parse_gcc_json, parse_size_json
from qualix_graphviz import parse_dot

WORKDIR = "/build/tmp/work/rsp/1.0-r0"


def _gcc_diag(
    file, line, kind="warning", option="-Wunused-function", message="'f' defined but not used"
):
    return {
        "kind": kind,
        "message": message,
        "option": option,
        "column-origin": 1,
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


def _build_dir(tmp_path):
    """A CMake build tree with GCC JSON next to two objects of one target and one of another."""
    build = tmp_path / "build"
    a = build / "src" / "a" / "CMakeFiles" / "vsat_rsp_a.dir"
    b = build / "src" / "b" / "CMakeFiles" / "vsat_rsp_b.dir"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    # The header warning is reported by both TUs of vsat_rsp_a and by vsat_rsp_b.
    (a / "a.c.o.diag.json").write_text(
        json.dumps(
            [
                _gcc_diag(HEADER, 3),
                _gcc_diag(SOURCE, 10, "error", None, "'x' undeclared"),
            ]
        )
    )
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
    assert (
        apply_path_map(f"{WORKDIR}/recipe-sysroot/usr/include/x.h", mapping)
        == "/sysroot/usr/include/x.h"
    )
    assert apply_path_map(f"{WORKDIR}-other/a.c", mapping) == f"{WORKDIR}-other/a.c"
    assert apply_path_map("/elsewhere/a.c", None) == "/elsewhere/a.c"


def test_header_diagnostics_are_merged_per_target_with_occurrences(tmp_path):
    repo = tmp_path / "repo"
    records = [make_build_run(BUILD_DIAGNOSTICS, "gcc", None, "x.json")]
    for target in ("t1", "t1", "t2"):
        records.append(
            make_build_diagnostic(
                "gcc",
                "unused",
                "warning",
                rule_id="-Wunused",
                file=HEADER,
                line=3,
                column=1,
                build_target=target,
            )
        )
    result = finalize_build_diagnostics(
        records, base_dir=str(repo), source_root=str(repo), path_map={WORKDIR: str(repo)}
    )
    diagnostics = [r for r in result if r["record_type"] == "build_diagnostic"]
    assert [(d["build_target"], d["occurrences"], d["file"]) for d in diagnostics] == [
        ("t1", 2, "access/app/rsp/src/a/a.h"),
        ("t2", 1, "access/app/rsp/src/a/a.h"),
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
        "app": ("executable", 0, 1),
        "lib": ("unknown", 1, 1),
        "ext": ("unknown", 1, 0),
    }
    assert sum(1 for r in result if r["record_type"] == "dependency_edge") == 2


# --------------------------------------------------------------------------- adapters


def test_gcc_adapter_reads_kind_option_location_and_cmake_target(tmp_path):
    build = _build_dir(tmp_path)
    path = build / "src" / "a" / "CMakeFiles" / "vsat_rsp_a.dir" / "a.c.o.diag.json"
    run, warning, error = parse_gcc_json(str(path))
    assert run["record_type"] == "analysis_run" and run["source_file"] == str(path)
    assert (
        warning["severity"],
        warning["rule_id"],
        warning["file"],
        warning["line"],
        warning["column"],
    ) == ("warning", "-Wunused-function", HEADER, 3, 13)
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
    edges = [
        (r["source"], r["target"], r["scope"])
        for r in records
        if r["record_type"] == "dependency_edge"
    ]
    assert {name: n["kind"] for name, n in nodes.items()} == {
        "rsp": "executable",
        "vsat_rsp_chain": "static_library",
        "logger::logger": "interface_library",
        "Threads::Threads": "interface_library",
        "m": "external",
        "isolated_lib": "static_library",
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
    dot.write_text("digraph g { a [shape=box]; a -> b [style=bold]; }")
    records = parse_dot(
        str(dot), node_kinds={"box": "static_library"}, edge_scopes={"bold": "public"}
    )
    assert [(r.get("name"), r.get("kind"), r.get("scope")) for r in records[1:]] == [
        ("a", "static_library", None),
        (None, None, "public"),
    ]


SIZE = {
    "file": "/yocto/work/rsp/1.0-r0/build/rsp",
    "file_size": 31684496,
    "stripped_size": 6065168,
    "text": 5632887,
    "data": 426440,
    "bss": 2488144,
    "sections": {".text": 4100000, ".rodata": 900000},
}


def test_size_report_reads_binutils_sizes_from_metrics_json(tmp_path):
    report = tmp_path / "metrics.json"
    report.write_text(json.dumps({"generated": "x", "diagnostics": {}, "size": SIZE}))
    [artifact] = parse_size_json(str(report))
    assert (artifact["record_type"], artifact["tool"], artifact["name"]) == (
        "build_artifact",
        "binutils-size",
        "rsp",
    )
    assert (
        artifact["file_size"],
        artifact["stripped_size"],
        artifact["text_size"],
        artifact["data_size"],
        artifact["bss_size"],
    ) == (31684496, 6065168, 5632887, 426440, 2488144)
    assert artifact["sections"][".text"] == 4100000

    bare = tmp_path / "size.json"
    bare.write_text(json.dumps(SIZE))
    assert parse_size_json(str(bare))[0]["name"] == "rsp"


def test_size_report_without_sizes_is_rejected(tmp_path):
    report = tmp_path / "metrics.json"
    report.write_text(json.dumps({"diagnostics": {}}))
    with pytest.raises(ValueError, match="no binary size"):
        parse_size_json(str(report))


def test_artifacts_are_kept_next_to_diagnostics(tmp_path):
    records = [
        make_build_run(BUILD_DIAGNOSTICS, "gcc", None, "x.json"),
        make_build_artifact("binutils-size", "rsp", file_size=10, stripped_size=4),
        make_build_diagnostic("gcc", "unused", "warning", rule_id="-Wunused", file="a.c", line=1),
    ]
    result = finalize_build_diagnostics(records, base_dir=str(tmp_path), source_root=str(tmp_path))
    assert [r["record_type"] for r in result] == [
        "analysis_run",
        "build_diagnostic",
        "build_artifact",
    ]
    assert result[-1]["stripped_size"] == 4 and result[-1]["text_size"] is None
