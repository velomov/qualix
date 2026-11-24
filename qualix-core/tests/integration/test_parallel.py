"""Parallel scheduling under load: ordering, dependencies, failures, fail-fast, sink writes."""

from collections import Counter, defaultdict

TASKS = ("build", "test", "lint")

RECORDER = """\
import os, sys, time
task, log = sys.argv[1], sys.argv[2]
def note(what):
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"{task} {what} {time.time_ns()}\\n")
note("start")
time.sleep(float(sys.argv[3]) if len(sys.argv) > 3 else 0.05)
note("end")
"""


def recorder(workspace):
    script = workspace.root / "record.py"
    script.write_text(RECORDER, encoding="utf-8")
    return f'"${{python}}" "{script}" ${{task.id}} "{workspace.root / "trace.log"}"'


def components(workspace, count, *, fail=(), extra=None):
    cmd = recorder(workspace)
    result = {}
    for index in range(count):
        name = f"c{index:02d}"
        build = f"{cmd} && exit 1" if name in fail else cmd
        tasks = {
            "build": {"run": build},
            "test": {"run": cmd, "needs": ["build"]},
            "lint": {"run": cmd},
        }
        if extra:
            tasks.update(extra(name))
        result[name] = {"tasks": tasks}
    return result


def read_trace(workspace):
    lines = (workspace.root / "trace.log").read_text(encoding="utf-8").splitlines()
    return [line.split() for line in lines]


def intervals(trace):
    spans = defaultdict(dict)
    for position, (task, what, _) in enumerate(trace):
        assert what not in spans[task], f"{task} {what} twice"
        spans[task][what] = position
    return {task: (s["start"], s["end"]) for task, s in spans.items()}


def test_many_components_in_parallel(workspace):
    path = workspace.config({"components": components(workspace, 40)})
    _, outcomes, _ = workspace.run(path, jobs=8)

    expected = {f"c{i:02d}:{t}" for i in range(40) for t in TASKS}
    assert set(outcomes) == expected
    assert {o.status for o in outcomes.values()} == {"success"}, [
        (o.id, o.status, o.message) for o in outcomes.values() if o.status != "success"
    ]

    trace = read_trace(workspace)
    counts = Counter((task, what) for task, what, _ in trace)
    assert all(counts[(t, w)] == 1 for t in expected for w in ("start", "end"))
    assert len(trace) == 2 * len(expected)

    spans = intervals(trace)
    for i in range(40):
        build, test, lint = (spans[f"c{i:02d}:{t}"] for t in TASKS)
        # sequential component: declaration order, no overlap
        assert build[1] < test[0] and test[1] < lint[0]

    ordered = sorted(spans.values())
    overlapping = sum(1 for a, b in zip(ordered, ordered[1:]) if b[0] < a[1])
    assert overlapping > 0, "no task ran concurrently with another"
    running = max_running = 0
    for _, what, _ in trace:
        running += 1 if what == "start" else -1
        max_running = max(max_running, running)
    assert 1 < max_running <= 8


def test_failing_build_blocks_only_its_component(workspace):
    path = workspace.config({"components": components(workspace, 10, fail={"c03"})})
    _, outcomes, _ = workspace.run(path, jobs=4)

    assert outcomes["c03:build"].status == "failed"
    assert outcomes["c03:test"].status == "blocked"
    assert "c03:build" in outcomes["c03:test"].message
    # lint has no needs: the component order only waits, it does not block
    assert outcomes["c03:lint"].status == "success"
    others = [o for task_id, o in outcomes.items() if not task_id.startswith("c03:")]
    assert len(others) == 27
    assert all(o.status == "success" for o in others)
    started = {task for task, what, _ in read_trace(workspace) if what == "start"}
    assert "c03:test" not in started


def test_fail_fast_stops_scheduling(workspace):
    data = components(workspace, 20, fail={"c00"})
    path = workspace.config({"components": data})
    _, outcomes, _ = workspace.run(path, jobs=2, fail_fast=True)

    assert outcomes["c00:build"].status == "failed"
    skipped = [o for o in outcomes.values() if o.status == "skipped"]
    assert skipped, "fail-fast did not stop anything"
    assert all("fail-fast" in o.message for o in skipped)
    started = {task for task, what, _ in read_trace(workspace) if what == "start"}
    assert not started & {o.id for o in skipped}
    assert len(started) < 60
    assert len(outcomes) == 60


JUNIT = """<?xml version="1.0"?>
<testsuite name="{name}"><testcase classname="{name}" name="case_{i}" time="0.01"/>{fail}</testsuite>
"""


def test_store_sink_one_event_per_parsing_task(workspace):
    reports = workspace.root / "reports"
    reports.mkdir()
    count = 30
    for i in range(count):
        fail = '<testcase name="bad"><failure message="x"/></testcase>' if i % 3 == 0 else ""
        (reports / f"c{i:02d}-junit.xml").write_text(
            JUNIT.format(name=f"c{i:02d}", i=i, fail=fail), encoding="utf-8"
        )
    cmd = recorder(workspace)
    comps = {
        f"c{i:02d}": {
            "tasks": {
                "build": {"run": cmd},
                "test": {
                    "run": f"{cmd} 0.01",
                    "needs": ["build"],
                    "parse": {"with": "junit", "files": str(reports / f"c{i:02d}-junit.xml")},
                },
            }
        }
        for i in range(count)
    }
    path = workspace.config(
        {
            "plugins": ["qualix_junit"],
            "archive_dir": "archive",
            "sinks": {"history": {"use": "store", "target": "history.json"}},
            "components": comps,
        }
    )
    _, outcomes, _ = workspace.run(path, jobs=8)

    assert all(o.status == "success" for o in outcomes.values()), [
        (o.id, o.status, o.message) for o in outcomes.values() if o.status != "success"
    ]
    events = workspace.events("history.json")
    unit = [e for e in events if e["report_type"] == "unit_test"]
    assert len(unit) == count
    assert Counter(e["component"] for e in unit) == {f"c{i:02d}": 1 for i in range(count)}
    assert len({e["event_id"] for e in unit}) == count
    assert all(e["module"] == "test" for e in unit)
    failed = {e["component"] for e in unit if e["data"]["tests"]["failed"]}
    assert failed == {f"c{i:02d}" for i in range(0, count, 3)}
    assert all(outcomes[f"c{i:02d}:test"].events == 1 for i in range(count))
