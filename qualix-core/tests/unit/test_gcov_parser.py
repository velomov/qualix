"""gcovr JSON parsing (qualix_gcov) and the coverage summary (qualix.std)."""

import json
from pathlib import Path

import pytest

from qualix.std import summarize_coverage
from qualix_gcov import function_coverage, parse_gcovr_json

GCOVR = Path(__file__).resolve().parents[1] / "data" / "gcovr"


def load(name):
    return json.loads((GCOVR / name).read_text(encoding="utf-8"))


def test_function_coverage_c_names():
    rows = function_coverage(load("c_project.json")["files"][0])
    assert rows == [
        {
            "name": "util_add",
            "start_line": 3,
            "execution_count": 4,
            "lines_total": 3,
            "lines_covered": 3,
            "branches_total": 2,
            "branches_covered": 1,
        },
        {
            "name": "util_unused",
            "start_line": 8,
            "execution_count": 0,
            "lines_total": 2,
            "lines_covered": 0,
            "branches_total": 0,
            "branches_covered": 0,
        },
    ]


def test_function_coverage_cpp_demangled_names():
    rows = function_coverage(load("cpp_project.json")["files"][0])
    assert [r["name"] for r in rows] == ["Shape::area()", "Shape::scale(double)"]
    area, scale = rows
    assert (area["lines_total"], area["lines_covered"], area["branches_covered"]) == (2, 2, 2)
    assert (scale["lines_total"], scale["lines_covered"]) == (2, 1)
    assert (scale["branches_total"], scale["branches_covered"]) == (2, 1)
    assert scale["execution_count"] == 1 and scale["start_line"] == 20


def test_function_coverage_older_gcovr_without_functions_list():
    rows = function_coverage(load("old_gcovr.json")["files"][0])
    assert rows == [
        {
            "name": "main",
            "start_line": 1,
            "execution_count": None,
            "lines_total": 2,
            "lines_covered": 2,
            "branches_total": 2,
            "branches_covered": 1,
        },
        {
            "name": "helper",
            "start_line": 7,
            "execution_count": None,
            "lines_total": 1,
            "lines_covered": 0,
            "branches_total": 0,
            "branches_covered": 0,
        },
    ]


def test_parse_derives_totals(tmp_path):
    (record,) = parse_gcovr_json(str(GCOVR / "c_project.json"), str(tmp_path), str(tmp_path))
    assert (record["lines_total"], record["lines_covered"]) == (5, 3)
    assert record["line_coverage"] == pytest.approx(0.6)
    assert (record["branches_total"], record["branches_covered"]) == (2, 1)
    assert record["branch_coverage"] == pytest.approx(0.5)
    assert (record["functions_total"], record["functions_covered"]) == (2, 1)
    assert record["function_rate"] == pytest.approx(0.5)
    assert record["file"] == "src/util.c"
    assert record["source_file"] == str(GCOVR / "c_project.json")
    assert [f["name"] for f in record["coverage_functions"]] == ["util_add", "util_unused"]


def test_parse_keeps_precomputed_totals(tmp_path):
    records = parse_gcovr_json(str(GCOVR / "cpp_project.json"), str(tmp_path), str(tmp_path))
    header = {r["file"]: r for r in records}["lib/shape.h"]
    assert (header["lines_total"], header["lines_covered"]) == (10, 5)
    assert header["line_coverage"] == 50.0
    assert (header["functions_total"], header["functions_covered"]) == (1, 1)
    assert header["function_rate"] == 1.0
    assert header["coverage_functions"] == []


def test_paths_relative_to_source_root(tmp_path):
    repo = tmp_path / "repo"
    build = repo / "build"
    build.mkdir(parents=True)
    # gcovr ran with --root <repo>/build: "src/util.c" is <repo>/build/src/util.c
    (record,) = parse_gcovr_json(str(GCOVR / "c_project.json"), str(build), str(repo))
    assert record["coverage_path"] == "build/src/util.c"
    (record,) = parse_gcovr_json(str(GCOVR / "c_project.json"), str(repo), str(repo))
    assert record["coverage_path"] == "src/util.c"


def test_paths_outside_source_root_stay_absolute(tmp_path):
    root = tmp_path / "root"
    other = tmp_path / "elsewhere"
    root.mkdir()
    other.mkdir()
    (record,) = parse_gcovr_json(str(GCOVR / "c_project.json"), str(other), str(root))
    assert record["coverage_path"] == (other.resolve() / "src/util.c").as_posix()


def test_invalid_json_raises_value_error(tmp_path):
    with pytest.raises(ValueError, match="Failed to parse gcovr JSON"):
        parse_gcovr_json(str(GCOVR / "invalid.json"), str(tmp_path))
    with pytest.raises(ValueError):
        parse_gcovr_json(str(tmp_path / "missing.json"), str(tmp_path))


def test_no_files_key_gives_no_records(tmp_path):
    path = tmp_path / "empty.json"
    path.write_text("{}", encoding="utf-8")
    assert parse_gcovr_json(str(path), str(tmp_path)) == []


def test_summarize_counts_shape_with_detail(tmp_path):
    records = parse_gcovr_json(str(GCOVR / "cpp_project.json"), str(tmp_path), str(tmp_path))
    summary = summarize_coverage(records)
    # shape.cpp: 4 lines/3 covered, 4 branches/3 covered, 2 functions/2 covered; shape.h: 10/5, 0/0, 1/1
    assert summary["counts"] == {
        "lines_total": 14,
        "lines_covered": 8,
        "branches_total": 4,
        "branches_covered": 3,
        "functions_total": 3,
        "functions_covered": 3,
    }
    assert summary["summary"] == {
        "line_percent": 57.14,
        "branch_percent": 75.0,
        "function_percent": 100.0,
    }
    assert summary["files"][0] == {
        "file": "lib/shape.cpp",
        "lines_total": 4,
        "lines_covered": 3,
        "branches_total": 4,
        "branches_covered": 3,
        "functions_total": 2,
        "functions_covered": 2,
    }
    assert [f["file"] for f in summary["files"]] == ["lib/shape.cpp", "lib/shape.h"]
    assert [(f["file"], f["name"]) for f in summary["functions"]] == [
        ("lib/shape.cpp", "Shape::area()"),
        ("lib/shape.cpp", "Shape::scale(double)"),
    ]
    assert summary["functions"][1]["lines_covered"] == 1


def test_summarize_rate_and_valid_shape():
    summary = summarize_coverage(
        [
            {
                "line_rate": 0.5,
                "lines_valid": 10,
                "branch_rate": 0.25,
                "branches_valid": 4,
                "function_rate": 1.0,
                "functions_valid": 2,
            },
            {"line_rate": 1.0, "lines_valid": 10},
        ]
    )
    assert summary["counts"] == {
        "lines_total": 20,
        "lines_covered": 15,
        "branches_total": 4,
        "branches_covered": 1,
        "functions_total": 2,
        "functions_covered": 2,
    }
    assert summary["summary"] == {
        "line_percent": 75.0,
        "branch_percent": 25.0,
        "function_percent": 100.0,
    }
    assert "files" not in summary and "functions" not in summary


def test_summarize_empty():
    summary = summarize_coverage([])
    assert summary["summary"] == {
        "line_percent": 0.0,
        "branch_percent": 0.0,
        "function_percent": 0.0,
    }
    assert set(summary) == {"summary", "counts"}
