"""Running subprojects in parallel (qualix run --jobs N)."""

import json
import threading
import time

import pytest

import qualix_cppcheck
from qualix.core.config import ActionConfig
from qualix.core.runner import ActionGroup, ActionRunner
from qualix.plugins.base import ExtensionRegistry
from qualix.reports.store import SqlReportStore

from tests.test_analysis import CPPCHECK_XML, EMPTY_CPPCHECK_XML


def _action(name, depends=()):
    return ActionConfig(name=name, extension="custom:shell", config={}, depends=list(depends))


class FakeRunner(ActionRunner):
    """Records which action runs when, without executing anything."""

    def __init__(self, behaviour=None):
        super().__init__()
        self.behaviour = behaviour or {}
        self.log = []
        self.lock = threading.Lock()

    def _run_action(self, action, repository_name, subproject_name=None):
        with self.lock:
            self.log.append(("start", action.name))
        outcome = self.behaviour.get(action.name, lambda: "success")()
        with self.lock:
            self.log.append(("end", action.name))
        return {"status": outcome, "action": action.name, "subproject": subproject_name}


def test_groups_run_concurrently():
    barrier = threading.Barrier(3, timeout=10)

    def wait():  # only returns when all three groups are running at the same time
        barrier.wait()
        return "success"

    runner = FakeRunner({"a-1": wait, "b-1": wait, "c-1": wait})
    groups = [ActionGroup(n, [_action(f"{n}-1")]) for n in "abc"]
    results = runner.run_groups(groups, "repo", jobs=3)
    assert [r["status"] for r in results] == ["success"] * 3


def test_actions_of_a_group_stay_in_order_and_results_follow_config_order():
    def slow():
        time.sleep(0.2)
        return "success"

    runner = FakeRunner({"a-build": slow})
    groups = [
        ActionGroup("a", [_action("a-build"), _action("a-test", ["a-build"]), _action("a-cov", ["a-test"])]),
        ActionGroup("b", [_action("b-build"), _action("b-test", ["b-build"])]),
    ]
    results = runner.run_groups(groups, "repo", jobs=2)
    assert [r["action"] for r in results] == ["a-build", "a-test", "a-cov", "b-build", "b-test"]
    a_events = [e for e in runner.log if e[1].startswith("a-")]
    assert a_events == [("start", "a-build"), ("end", "a-build"), ("start", "a-test"),
                        ("end", "a-test"), ("start", "a-cov"), ("end", "a-cov")]
    # b did not wait for the slow a-build
    assert runner.log.index(("end", "b-test")) < runner.log.index(("end", "a-build"))


def test_failed_dependency_still_blocks_inside_a_parallel_group():
    runner = FakeRunner({"a-build": lambda: "failed"})
    groups = [ActionGroup("a", [_action("a-build"), _action("a-test", ["a-build"])]),
              ActionGroup("b", [_action("b-build"), _action("b-test", ["b-build"])])]
    results = {r["action"]: r for r in runner.run_groups(groups, "repo", jobs=2)}
    assert results["a-test"]["status"] == "skipped" and results["a-test"]["blocked_by"] == ["a-build"]
    assert results["b-test"]["status"] == "success"


def test_non_parallel_groups_run_after_all_others():
    def slow():
        time.sleep(0.2)
        return "success"

    runner = FakeRunner({"a-1": slow})
    groups = [ActionGroup("a", [_action("a-1")]),
              ActionGroup("publish", [_action("publish-1")], parallel=False),
              ActionGroup("b", [_action("b-1")])]
    results = runner.run_groups(groups, "repo", jobs=4)
    assert runner.log[-2:] == [("start", "publish-1"), ("end", "publish-1")]
    assert [r["action"] for r in results] == ["a-1", "publish-1", "b-1"]


def test_jobs_1_is_the_old_sequential_behaviour():
    runner = FakeRunner()
    groups = [ActionGroup("a", [_action("a-1"), _action("a-2")]),
              ActionGroup("p", [_action("p-1")], parallel=False),
              ActionGroup("b", [_action("b-1")])]
    runner.run_groups(groups, "repo", jobs=1)
    assert [name for kind, name in runner.log if kind == "start"] == ["a-1", "a-2", "p-1", "b-1"]


def test_an_unexpected_exception_does_not_stop_other_groups():
    class Boom(FakeRunner):
        def run_action(self, action, repository_name, subproject_name=None):
            if action.name == "a-1":
                raise RuntimeError("boom")
            return super().run_action(action, repository_name, subproject_name)

    results = Boom().run_groups([ActionGroup("a", [_action("a-1")]), ActionGroup("b", [_action("b-1")])],
                                "repo", jobs=2)
    assert [(r["action"], r["status"]) for r in results] == [("a-1", "error"), ("b-1", "success")]


def test_parallel_runs_write_every_event_to_shared_stores(tmp_path):
    """Many components appending to the same JSON file, SQL store and results file at once."""
    registry = ExtensionRegistry()
    qualix_cppcheck.setup(registry)
    db_url = f"sqlite:///{tmp_path / 'reports.db'}"
    runner = ActionRunner(results_output_file=str(tmp_path / "results.json"))
    runner.registry = registry

    groups = []
    for i in range(8):
        comp = f"comp{i}"
        out = tmp_path / comp / "out"
        out.mkdir(parents=True)
        # half identical (same raw-report snapshot written concurrently), half different
        (out / "cppcheck.xml").write_text(CPPCHECK_XML if i % 2 else EMPTY_CPPCHECK_XML)
        action = ActionConfig(
            name=f"{comp}-static-analysis", extension="cppcheck:parse", metadata={"component": comp},
            config={"command": "sleep 0.2", "working_directory": str(tmp_path / comp),
                    "output_directory": str(out), "report_pattern": "cppcheck.xml",
                    "source_root": str(tmp_path), "append_report_file": str(tmp_path / "reports.json"),
                    "report_store_url": db_url})
        groups.append(ActionGroup(comp, [action]))

    results = runner.run_groups(groups, "proj", jobs=8)

    assert [r["status"] for r in results] == ["success"] * 8
    events = json.loads((tmp_path / "reports.json").read_text())["reports"]
    assert sorted(e["component"] for e in events) == [f"comp{i}" for i in range(8)]
    assert len(SqlReportStore(db_url).load("proj")) == 8
    assert sorted(e["subproject"] for e in json.loads((tmp_path / "results.json").read_text())) == [
        f"comp{i}" for i in range(8)]


@pytest.mark.parametrize("jobs", [None, 3])
def test_cli_passes_jobs_and_subproject_parallel_flag(tmp_path, monkeypatch, jobs):
    from qualix import cli

    config = {
        "repository": "repo", "jobs": 2,
        "subprojects": {
            "a": {"name": "a", "actions": [{"name": "a-1", "extension": "custom:shell",
                                             "config": {"command": "true"}}]},
            "pub": {"name": "pub", "parallel": False,
                    "actions": [{"name": "pub-1", "extension": "custom:shell", "config": {"command": "true"}}]},
        },
    }
    path = tmp_path / "qualix.json"
    path.write_text(json.dumps(config))
    seen = {}

    def fake_run_groups(self, groups, repository_name, jobs=1):
        seen["jobs"] = jobs
        seen["groups"] = [(g.subproject, [a.name for a in g.actions], g.parallel) for g in groups]
        return [{"status": "success"} for g in groups for _ in g.actions]

    monkeypatch.setattr(ActionRunner, "run_groups", fake_run_groups)
    monkeypatch.chdir(tmp_path)
    args = ["--config", str(path)] + (["--jobs", str(jobs)] if jobs else [])
    from typer.testing import CliRunner
    result = CliRunner().invoke(cli.app, ["run", *args])
    assert result.exit_code == 0, result.output
    assert seen["jobs"] == (jobs or 2)
    assert seen["groups"] == [("a", ["a-1"], True), ("pub", ["pub-1"], False)]
