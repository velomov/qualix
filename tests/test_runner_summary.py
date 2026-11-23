"""Unit-test summary built by the runner for the aggregated report."""

from qualix.core.runner import ActionRunner


def test_unit_test_summary_reports_each_test_duration():
    results = [
        # junit:parse / junit:run shape
        {"suite": "S1", "test": "a", "classname": "A", "status": "passed", "time": 0.25},
        {"suite": "S1", "test": "b", "classname": "B", "status": "failed", "time": 1.5},
        # legacy junit parser shape
        {"suite": "S2", "testcase": "c", "classname": "C", "status": "skipped", "time": 0.0},
        {"suite": "S2", "testcase": "d", "classname": "D", "status": "passed", "time": "bad"},
    ]

    summary = ActionRunner()._summarize_unit_tests(results)

    suites = {s["name"]: s for s in summary["suites"]}
    assert suites["S1"]["testcases"] == [
        {"name": "a", "classname": "A", "status": "passed", "duration_sec": 0.25},
        {"name": "b", "classname": "B", "status": "failed", "duration_sec": 1.5},
    ]
    assert [(t["name"], t["duration_sec"]) for t in suites["S2"]["testcases"]] == [
        ("c", 0.0), ("d", None),
    ]
    assert suites["S1"]["duration_sec"] == 1.75
    assert summary["duration_sec"] == 1.75
