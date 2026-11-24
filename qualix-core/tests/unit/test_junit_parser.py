"""JUnit XML parsing (qualix_junit) and the unit_test summary (qualix.std)."""

from pathlib import Path

import pytest

from qualix.std import summarize_unit_tests
from qualix_junit import JunitParser, parse_junit_xml

JUNIT = Path(__file__).resolve().parents[1] / "data" / "junit"


def by_name(records):
    return {r["test"]: r for r in records}


def test_pytest_junitxml():
    records = parse_junit_xml(str(JUNIT / "pytest.xml"))
    assert len(records) == 5
    tests = by_name(records)
    assert tests["test_add"]["status"] == "passed"
    assert tests["test_add"]["classname"] == "tests.test_math"
    assert tests["test_add"]["suite"] == "pytest"
    assert tests["test_add"]["time"] == pytest.approx(0.010)
    assert tests["test_div"]["status"] == "failed"
    assert tests["test_div"]["message"] == "AssertionError: assert 1 == 2"
    assert "assert 1 == 2" in tests["test_div"]["details"]
    assert tests["test_read"]["status"] == "error"
    assert tests["test_read"]["message"] == 'failed on setup with "FileNotFoundError"'
    assert tests["test_read"]["details"] == "fixture error"
    assert tests["test_win_only"]["status"] == "skipped"
    assert tests["test_win_only"]["message"] == "windows only"
    assert tests["test_win_only"]["details"] == ""
    assert all(r["source_file"] == str(JUNIT / "pytest.xml") for r in records)
    assert all(r["timestamp"] for r in records)


def test_ctest_output_junit_root_testsuite():
    records = parse_junit_xml(str(JUNIT / "ctest.xml"))
    tests = by_name(records)
    assert [r["test"] for r in records] == ["unit_parser", "unit_net", "unit_gpu"]
    assert {r["suite"] for r in records} == {"Linux-c++"}
    assert tests["unit_parser"]["status"] == "passed"
    assert tests["unit_net"]["status"] == "failed"
    assert tests["unit_net"]["details"] == "assertion failed at net.cpp:42"
    assert tests["unit_gpu"]["status"] == "skipped"
    assert tests["unit_net"]["time"] == pytest.approx(1.25)


def test_testsuites_wrapper_and_missing_time():
    records = parse_junit_xml(str(JUNIT / "multi_suites.xml"))
    assert [(r["suite"], r["test"]) for r in records] == [
        ("core", "push"),
        ("core", "pop"),
        ("net", "connect"),
        ("net", "timeout"),
    ]
    tests = by_name(records)
    assert tests["pop"]["time"] == 0.0
    assert tests["timeout"]["status"] == "failed"
    assert tests["timeout"]["message"] == "timed out"
    assert tests["timeout"]["details"] == ""


def test_invalid_xml_raises_value_error():
    with pytest.raises(ValueError, match="Failed to parse JUnit XML"):
        parse_junit_xml(str(JUNIT / "invalid.xml"))


def test_junit_parser_parses_every_file():
    parser = JunitParser()
    assert parser.name == "junit"
    assert parser.report_type == "unit_test"
    files = [JUNIT / "pytest.xml", JUNIT / "multi_suites.xml"]
    records = parser.parse(files, parser.Options(), None)
    assert len(records) == 9


def test_summarize_pytest():
    summary = summarize_unit_tests(parse_junit_xml(str(JUNIT / "pytest.xml")))
    assert summary["tests"] == {"total": 5, "passed": 2, "failed": 1, "skipped": 1, "error": 1}
    assert summary["duration_sec"] == pytest.approx(0.42)
    (suite,) = summary["suites"]
    assert suite["name"] == "pytest"
    assert (suite["tests"], suite["failures"], suite["errors"], suite["skipped"]) == (5, 1, 1, 1)
    assert [c["name"] for c in suite["testcases"]] == [
        "test_add",
        "test_div",
        "test_read",
        "test_win_only",
        "test_write",
    ]
    assert suite["testcases"][1] == {
        "name": "test_div",
        "classname": "tests.test_math",
        "status": "failed",
        "duration_sec": pytest.approx(0.02),
    }


def test_summarize_several_suites():
    summary = summarize_unit_tests(parse_junit_xml(str(JUNIT / "multi_suites.xml")))
    assert summary["tests"] == {"total": 4, "passed": 3, "failed": 1, "skipped": 0, "error": 0}
    suites = {s["name"]: s for s in summary["suites"]}
    assert suites["core"]["tests"] == 2 and suites["core"]["failures"] == 0
    assert suites["core"]["duration_sec"] == pytest.approx(0.1)
    assert suites["net"]["tests"] == 2 and suites["net"]["failures"] == 1
    assert suites["net"]["duration_sec"] == pytest.approx(1.75)
    assert summary["duration_sec"] == pytest.approx(1.85)


def test_summarize_legacy_testcase_key_and_fallbacks():
    summary = summarize_unit_tests(
        [
            {"testcase": "legacy_case", "classname": "Legacy", "status": "passed", "time": "0.5"},
            {"status": "error", "time": "n/a"},
        ]
    )
    suites = {s["name"]: s for s in summary["suites"]}
    assert suites["Legacy"]["testcases"][0]["name"] == "legacy_case"
    assert suites["Legacy"]["duration_sec"] == pytest.approx(0.5)
    unknown = suites["unknown"]["testcases"][0]
    assert unknown["name"] == "unknown" and unknown["duration_sec"] is None
    assert suites["unknown"]["errors"] == 1
    assert summary["tests"]["total"] == 2


def test_summarize_empty():
    assert summarize_unit_tests([]) == {
        "tests": {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "error": 0},
        "duration_sec": 0,
        "suites": [],
    }
