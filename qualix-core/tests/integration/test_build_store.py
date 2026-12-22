"""GCC diagnostics and DOT dependency graph tasks run by the engine: events, tables and views,
and the Confluence dashboard ignoring them."""

import json
import uuid

import pytest
from sqlalchemy import text

from qualix.reports.build import BUILD_DIAGNOSTICS, DEPENDENCIES
from qualix.reports.store import SqlReportStore
from qualix_confluence.reports import rendered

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


RUSTC_PLUGIN = '''
from qualix.api import BuildDiagnosticsParser
from qualix.api.records import BUILD_DIAGNOSTICS, make_build_diagnostic, make_build_run


class RustcStandIn(BuildDiagnosticsParser):
    """What a future qualix_rustc extension would look like."""

    name = "rustc"
    tool_name = "rustc"
    default_files = ["rustc.json"]

    def parse_report(self, path, options):
        return [
            make_build_run(BUILD_DIAGNOSTICS, "rustc", "1.80", path),
            make_build_diagnostic("rustc", "unused variable: `x`", "warning",
                                  rule_id="unused_variables", file="src/main.rs", line=2,
                                  build_target="my_crate"),
        ]


def setup(app):
    app.add_parser(RustcStandIn)
'''


def _config(workspace, tmp_path, project, db_url, build, plugins=(), extra_tasks=None):
    repo = tmp_path / "repo"
    repo.mkdir(exist_ok=True)
    dot_dir = tmp_path / "deploy"
    dot_dir.mkdir(exist_ok=True)
    (dot_dir / "rsp-dependencies.dot").write_text(CMAKE_DOT)
    common = {"cwd": str(repo), "metadata": {"component": "rsp"}}
    return workspace.config(
        {
            "project": project,
            "plugins": ["qualix_gcc", "qualix_graphviz", *plugins],
            "archive_dir": str(tmp_path),
            "sinks": {
                "history": {"use": "store", "target": str(tmp_path / "reports.json")},
                "db": {"use": "store", "target": db_url},
            },
            "tasks": {
                "rsp-build-diagnostics": {
                    **common,
                    "parse": {
                        "with": "gcc",
                        "files": f"{build}/**/*.diag.json",
                        "source_root": str(repo),
                        "path_map": {WORKDIR: str(repo)},
                    },
                },
                "rsp-dependencies": {
                    **common,
                    "parse": {"with": "graphviz", "files": str(dot_dir / "rsp-dependencies.dot")},
                },
                **(extra_tasks or {}),
            },
        }
    )


def _run(workspace, config, task):
    _, outcomes, _ = workspace.run(config, [task])
    return outcomes[task]


def _ok(workspace, config, task):
    outcome = _run(workspace, config, task)
    assert outcome.status == "success", outcome.message


def test_runner_stores_build_events_rows_and_views(db_url, project, workspace, tmp_path):
    config = _config(workspace, tmp_path, project, db_url, _build_dir(tmp_path))
    _ok(workspace, config, "rsp-build-diagnostics")
    _ok(workspace, config, "rsp-dependencies")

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

    rows = _rows(
        db_url,
        "SELECT * FROM build_diagnostics_flat WHERE project = :p ORDER BY line_no, build_target",
        p=project,
    )
    assert [
        (r["build_target"], r["file"], r["line_no"], r["severity"], r["occurrences"]) for r in rows
    ] == [
        ("vsat_rsp_a", "access/app/rsp/src/a/a.h", 3, "warning", 2),
        ("vsat_rsp_b", "access/app/rsp/src/a/a.h", 3, "warning", 1),
        ("vsat_rsp_a", "access/app/rsp/src/a/a.c", 10, "error", 1),
    ]
    assert rows[0]["component"] == "rsp" and rows[0]["rule_id"] == "-Wunused-function"
    nodes = _rows(
        db_url,
        "SELECT name, kind, fan_in, fan_out FROM dependency_nodes_flat "
        "WHERE project = :p ORDER BY name",
        p=project,
    )
    assert ("rsp", "executable", 0, 2) in [tuple(n.values()) for n in nodes]
    # A second build of the graph: only the latest one is in dependency_nodes_latest.
    _ok(workspace, config, "rsp-dependencies")
    latest = _rows(
        db_url,
        "SELECT name, dependents_count, dependencies_count FROM dependency_nodes_latest "
        "WHERE project = :p ORDER BY name",
        p=project,
    )
    assert len(latest) == 6
    assert ("logger::logger", 1, 1) in [tuple(r.values()) for r in latest]
    assert ("rsp", 0, 2) in [tuple(r.values()) for r in latest]
    [rsp] = _rows(
        db_url,
        "SELECT module_key FROM dependency_nodes_latest WHERE project = :p AND name = 'rsp'",
        p=project,
    )
    links = _rows(
        db_url,
        "SELECT direction, linked_name, linked_kind, scope FROM dependency_links_latest "
        "WHERE module_key = :k ORDER BY direction, linked_name",
        k=rsp["module_key"],
    )
    assert [tuple(r.values()) for r in links] == [
        ("depends_on", "m", "external", "private"),
        ("depends_on", "vsat_rsp_chain", "static_library", "private"),
    ]
    [logger] = _rows(
        db_url,
        "SELECT module_key FROM dependency_nodes_latest WHERE project = :p "
        "AND name = 'logger::logger'",
        p=project,
    )
    links = _rows(
        db_url,
        "SELECT direction, linked_name FROM dependency_links_latest "
        "WHERE module_key = :k ORDER BY direction",
        k=logger["module_key"],
    )
    assert [tuple(r.values()) for r in links] == [
        ("depends_on", "Threads::Threads"),
        ("used_by", "vsat_rsp_chain"),
    ]
    edges = _rows(
        db_url,
        "SELECT source, target, scope FROM dependency_edges_flat WHERE project = :p",
        p=project,
    )
    assert len(edges) == 8  # two builds of the same 4 links
    # Build events never reach the analysis or the test/coverage views.
    assert (
        _rows(db_url, "SELECT * FROM component_analysis_daily WHERE project = :p", p=project) == []
    )
    assert _rows(db_url, "SELECT * FROM component_daily WHERE project = :p", p=project) == []
    assert not any(rendered(event) for event in events)


def test_clean_build_is_recorded_and_missing_build_dir_fails(db_url, project, workspace, tmp_path):
    build = tmp_path / "build"
    build.mkdir()
    config = _config(workspace, tmp_path, project, db_url, build)
    _ok(workspace, config, "rsp-build-diagnostics")
    [event] = SqlReportStore(db_url).load(project)
    assert event["data"]["diagnostics_summary"]["total"] == 0
    assert event["data"]["tools"] == [{"name": "gcc", "version": None}]

    config = _config(workspace, tmp_path, project, db_url, tmp_path / "missing")
    assert _run(workspace, config, "rsp-build-diagnostics").status != "success"


def test_another_compiler_shares_the_diagnostics_table(db_url, project, workspace, tmp_path):
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "rustc.py").write_text(RUSTC_PLUGIN)
    out = tmp_path / "rust"
    out.mkdir()
    (out / "rustc.json").write_text("{}")
    config = _config(
        workspace,
        tmp_path,
        project,
        db_url,
        _build_dir(tmp_path),
        plugins=["tools/rustc.py"],
        extra_tasks={
            "crate-build-diagnostics": {
                "cwd": str(tmp_path / "repo"),
                "metadata": {"component": "crate"},
                "parse": {
                    "with": "rustc",
                    "files": str(out / "rustc.json"),
                    "source_root": str(tmp_path / "repo"),
                },
            }
        },
    )
    _ok(workspace, config, "rsp-build-diagnostics")
    _ok(workspace, config, "crate-build-diagnostics")
    tools = _rows(
        db_url,
        "SELECT tool, COUNT(*) AS n FROM build_diagnostics_flat WHERE project = :p "
        "GROUP BY tool ORDER BY tool",
        p=project,
    )
    assert [(t["tool"], t["n"]) for t in tools] == [("gcc", 3), ("rustc", 1)]


def test_image_size_is_stored_with_the_build_diagnostics(db_url, project, workspace, tmp_path):
    build = _build_dir(tmp_path)
    metrics = tmp_path / "deploy" / "metrics.json"
    metrics.parent.mkdir(exist_ok=True)
    metrics.write_text(
        json.dumps(
            {
                "size": {
                    "file": "/yocto/build/rsp",
                    "file_size": 31684496,
                    "stripped_size": 6065168,
                    "text": 5632887,
                    "data": 426440,
                    "bss": 2488144,
                    "sections": {".text": 1},
                }
            }
        )
    )
    repo = tmp_path / "repo"
    extra = {
        "rsp-image": {
            "cwd": str(repo),
            "metadata": {"component": "rsp"},
            "parse": {
                "with": "gcc",
                "files": f"{build}/**/*.diag.json",
                "source_root": str(repo),
                "path_map": {WORKDIR: str(repo)},
                "size_reports": [str(metrics)],
            },
        },
        "rsp-image-no-size": {
            "cwd": str(repo),
            "parse": {
                "with": "gcc",
                "files": f"{build}/**/*.diag.json",
                "size_reports": [str(tmp_path / "missing.json")],
            },
        },
    }
    config = _config(workspace, tmp_path, project, db_url, build, extra_tasks=extra)
    _ok(workspace, config, "rsp-image")

    [event] = SqlReportStore(db_url).load(project)
    assert event["data"]["diagnostics_summary"]["total"] == 3
    assert event["data"]["artifact_sizes"] == {
        "rsp": {
            "file_size": 31684496,
            "stripped_size": 6065168,
            "text_size": 5632887,
            "data_size": 426440,
            "bss_size": 2488144,
        }
    }
    [row] = _rows(db_url, "SELECT * FROM build_artifacts_flat WHERE project = :p", p=project)
    assert (row["name"], row["tool"], row["file_size"], row["stripped_size"], row["bss_size"]) == (
        "rsp",
        "binutils-size",
        31684496,
        6065168,
        2488144,
    )
    assert row["component"] == "rsp"
    # The sizes also reach the generic metrics table, for trends.
    [metric] = _rows(
        db_url,
        "SELECT value FROM report_metrics_flat WHERE project = :p "
        "AND name = 'artifact_sizes.rsp.stripped_size'",
        p=project,
    )
    assert metric["value"] == 6065168

    assert _run(workspace, config, "rsp-image-no-size").status != "success"


def test_latest_and_daily_views_count_each_build_once(db_url, project, workspace, tmp_path):
    build = _build_dir(tmp_path)
    config = _config(workspace, tmp_path, project, db_url, build)
    _ok(workspace, config, "rsp-build-diagnostics")
    _ok(workspace, config, "rsp-build-diagnostics")

    def count(view):
        [row] = _rows(db_url, f"SELECT COUNT(*) AS n FROM {view} WHERE project = :p", p=project)
        return row["n"]

    # Two runs of the same build: every run is in the flat view, each build once in the others.
    assert count("build_diagnostics_flat") == 6
    assert count("build_diagnostics_latest") == 3
    assert count("build_diagnostics_daily") == 3

    # The first run happened a day earlier; a newer build then fixes the error.
    [first] = _rows(
        db_url,
        "SELECT event_id, report_day FROM report_events WHERE project = :p "
        "ORDER BY reported_at LIMIT 1",
        p=project,
    )
    store = SqlReportStore(db_url)
    with store.engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE report_events SET report_day = :d, "
                "reported_at = datetime(reported_at, '-1 day') WHERE event_id = :e"
            ),
            {"d": "2000-01-01", "e": first["event_id"]},
        )
    (build / "src" / "a" / "CMakeFiles" / "vsat_rsp_a.dir" / "a.c.o.diag.json").write_text(
        json.dumps([_gcc_diag(HEADER, 3)])
    )
    _ok(workspace, config, "rsp-build-diagnostics")

    latest = _rows(
        db_url,
        "SELECT severity, build_target FROM build_diagnostics_latest WHERE project = :p "
        "ORDER BY build_target",
        p=project,
    )
    assert [tuple(r.values()) for r in latest] == [
        ("warning", "vsat_rsp_a"),
        ("warning", "vsat_rsp_b"),
    ]
    daily = _rows(
        db_url,
        "SELECT report_day, COUNT(*) AS n FROM build_diagnostics_daily WHERE project = :p "
        "GROUP BY report_day ORDER BY report_day",
        p=project,
    )
    # The earlier day keeps its build with the error; today only the last build counts.
    assert [(str(r["report_day"]), r["n"]) for r in daily] == [
        ("2000-01-01", 3),
        (str(first["report_day"]), 2),
    ]
