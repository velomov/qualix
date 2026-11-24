"""Quality gates, task cache fingerprints and directory locks."""

import subprocess

import pytest

from qualix.engine.cache import TaskCache, fingerprint
from qualix.engine.config import GateSpec, load_project
from qualix.engine.gates import Gates, latest_index, metric_value
from qualix.engine.lock import DirectoryLocks, LockError, held_by
from tests.conftest import write


def event(report_type="coverage", data=None, **extra):
    return {
        "report_type": report_type,
        "component": "c",
        "module": "m",
        "data": data or {"summary": {"line_percent": 75.0}},
        **extra,
    }


# -- gates ----------------------------------------------------------------------------------------


def test_metric_paths():
    data = {"tests": {"failed": 2, "ok": True}, "name": "x"}
    assert metric_value(data, "tests.failed") == 2.0
    assert metric_value(data, "tests.ok") is None  # booleans are not numbers
    assert metric_value(data, "name") is None and metric_value(data, "tests.nope") is None


def test_absolute_limits_and_levels():
    gates = Gates(
        [
            GateSpec(report_type="coverage", metric="summary.line_percent", min=80),
            GateSpec(
                name="soft",
                report_type="coverage",
                metric="summary.line_percent",
                max=70,
                level="warning",
            ),
            GateSpec(report_type="unit_test", metric="tests.failed", max=0),
        ],
        previous=lambda e: None,
    )
    errors, warnings = gates.check("lib:coverage", event())
    assert errors == ["gate coverage.summary.line_percent: 75 < min 80"]
    assert warnings == ["gate soft: 75 > max 70"]
    assert gates.check("lib:coverage", event(data={"summary": {"line_percent": 90}})) == (
        [],
        ["gate soft: 90 > max 70"],
    )


def test_gates_filter_by_task_and_report_missing_metrics():
    gates = Gates(
        [
            GateSpec(
                report_type="coverage", metric="summary.branch_percent", min=50, tasks=["core:*"]
            )
        ],
        previous=lambda e: None,
    )
    assert gates.check("other:coverage", event()) == ([], [])
    errors, _ = gates.check("core:coverage", event())
    assert errors == [
        "gate coverage.summary.branch_percent: 'summary.branch_percent' not found in the event"
    ]


def test_regression_gates_compare_with_previous_event():
    before = event(data={"summary": {"line_percent": 80.0}})
    gates = Gates(
        [GateSpec(report_type="coverage", metric="summary.line_percent", max_decrease=1)],
        previous=lambda e: before,
    )
    errors, _ = gates.check("c:coverage", event())
    assert errors == ["gate coverage.summary.line_percent: 80 -> 75 (-5, max decrease 1)"]
    assert Gates(gates.gates, previous=lambda e: None).check("c:coverage", event()) == ([], [])


def test_latest_index_ignores_the_current_run():
    events = [
        event(timestamp="1", run_id="old", data={"v": 1}),
        event(timestamp="2", run_id="old", data={"v": 2}),
        event(timestamp="3", run_id="now", data={"v": 3}),
    ]
    assert latest_index(events, "now")[("c", "m", "coverage")]["data"] == {"v": 2}


# -- cache ----------------------------------------------------------------------------------------


def _task(tmp_path, body):
    path = write(tmp_path / "qualix.yaml", "project: p\nautoload_plugins: false\n" + body)
    return load_project(path).tasks["t"]


def test_fingerprint_follows_inputs_and_the_task_itself(tmp_path):
    (tmp_path / "src").mkdir()
    source = write(tmp_path / "src" / "a.c", "int a;")
    body = "tasks:\n  t: {run: make, cache: true, inputs: ['src/**/*.c']}\n"
    first = fingerprint(_task(tmp_path, body))
    assert first == fingerprint(_task(tmp_path, body))
    source.write_text("int a; int b;")
    assert fingerprint(_task(tmp_path, body)) != first
    changed = "tasks:\n  t: {run: make -j, cache: true, inputs: ['src/**/*.c']}\n"
    assert fingerprint(_task(tmp_path, changed)) != fingerprint(_task(tmp_path, body))


def test_fingerprint_from_git_state(tmp_path):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    write(tmp_path / "a.c", "int a;")
    subprocess.run([*git, "-C", str(tmp_path), "add", "."], check=True)
    subprocess.run([*git, "-C", str(tmp_path), "commit", "-qm", "init"], check=True)
    body = "tasks:\n  t: {run: make, cache: true}\n"
    clean = fingerprint(_task(tmp_path, body))
    assert clean is not None and clean == fingerprint(_task(tmp_path, body))
    write(tmp_path / "a.c", "int a; int b;")
    assert fingerprint(_task(tmp_path, body)) != clean  # uncommitted change
    write(tmp_path / "a.c", "int a;")
    write(tmp_path / "new.c", "")
    assert fingerprint(_task(tmp_path, body)) != clean  # untracked file


def test_no_fingerprint_outside_git_without_inputs(tmp_path):
    assert fingerprint(_task(tmp_path, "tasks:\n  t: {run: make, cache: true}\n")) is None


def test_cache_store_and_hit(tmp_path):
    task = _task(tmp_path, "tasks:\n  t: {run: make}\n")
    cache = TaskCache(tmp_path / ".qualix")
    assert not cache.hit(task, "k1")
    cache.store(task, "k1")
    assert cache.hit(task, "k1") and not cache.hit(task, "k2") and not cache.hit(task, None)


# -- locks ----------------------------------------------------------------------------------------


@pytest.fixture
def lock_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return tmp_path


def test_second_run_on_the_same_directory_is_refused(lock_home):
    work = lock_home / "work"
    work.mkdir()
    with DirectoryLocks([work], "first.yaml") as first:
        first.acquire()
        assert "first.yaml" in held_by(work)
        with pytest.raises(LockError, match="in use by another qualix run.*first.yaml"):
            DirectoryLocks([work], "second.yaml").acquire()
        other = lock_home / "other"
        other.mkdir()
        DirectoryLocks([other], "second.yaml").acquire()  # a different directory is fine
    assert held_by(work) is None
    with DirectoryLocks([work], "second.yaml") as second:
        second.acquire()


def test_failed_acquisition_releases_what_was_taken(lock_home):
    a, b = lock_home / "a", lock_home / "b"
    a.mkdir()
    b.mkdir()
    with DirectoryLocks([b], "holder") as holder:
        holder.acquire()
        with pytest.raises(LockError):
            DirectoryLocks([a, b], "late").acquire()
        assert held_by(a) is None
