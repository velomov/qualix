"""``gcov`` parser: gcovr JSON coverage (``gcovr --json``), per file and per function."""

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import Field

from qualix.api import Options, Parser, ui
from qualix.api.records import normalize_path, source_root_for


def function_coverage(file_info: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Per-function coverage of one gcovr JSON file entry.

    Line and branch counts come from the lines tagged with the function (``function_name``), the
    execution count and start line from the ``functions`` list. gcovr names C functions with
    ``name`` and C++ functions with ``demangled_name``; lines carry the same identifier.
    """
    per_function: Dict[str, Dict[str, Any]] = {}
    for line in file_info.get("lines", []):
        name = line.get("function_name")
        if not name:
            continue
        entry = per_function.setdefault(
            name,
            {
                "first_line": line.get("line_number"),
                "lines_total": 0,
                "lines_covered": 0,
                "branches_total": 0,
                "branches_covered": 0,
            },
        )
        entry["lines_total"] += 1
        entry["lines_covered"] += 1 if line.get("count", 0) > 0 else 0
        for branch in line.get("branches", []):
            entry["branches_total"] += 1
            entry["branches_covered"] += 1 if branch.get("count", 0) > 0 else 0
    rows: List[Dict[str, Any]] = []
    listed = set()
    for function in file_info.get("functions", []):
        name = function.get("demangled_name") or function.get("name")
        if not name:
            continue
        listed.add(name)
        counts = per_function.get(name, {})
        rows.append(
            {
                "name": name,
                "start_line": function.get("lineno") or counts.get("first_line"),
                "execution_count": function.get("execution_count"),
                **{
                    key: counts.get(key, 0)
                    for key in (
                        "lines_total",
                        "lines_covered",
                        "branches_total",
                        "branches_covered",
                    )
                },
            }
        )
    for name, counts in per_function.items():  # older gcovr: no functions list
        if name not in listed:
            rows.append(
                {
                    "name": name,
                    "start_line": counts["first_line"],
                    "execution_count": None,
                    **{
                        key: counts[key]
                        for key in (
                            "lines_total",
                            "lines_covered",
                            "branches_total",
                            "branches_covered",
                        )
                    },
                }
            )
    return sorted(rows, key=lambda row: (row["start_line"] or 0, row["name"]))


def parse_gcovr_json(
    coverage_file: str, coverage_root: str, source_root: Optional[str] = None
) -> List[Dict[str, Any]]:
    try:
        with open(coverage_file) as f:
            data = json.load(f)

        results: List[Dict[str, Any]] = []
        # gcovr paths are relative to its --root (coverage_root); stored paths are made
        # repository-relative so they match the static-analysis and complexity tables.
        base_dir = str(coverage_root)
        root = source_root_for(base_dir, source_root)

        if "files" in data:
            for file_info in data.get("files", []):
                file_path = file_info.get("file", "unknown")
                # Derive coverage if gcovr output lacks precomputed totals
                lines = file_info.get("lines", [])
                lines_total = file_info.get("lines_total", len(lines))
                lines_covered = file_info.get(
                    "lines_covered", sum(1 for ln in lines if ln.get("count", 0) > 0)
                )
                line_coverage = file_info.get(
                    "line_coverage", (lines_covered / lines_total) if lines_total else 0.0
                )

                branches_total = file_info.get(
                    "branches_total", sum(len(ln.get("branches", [])) for ln in lines)
                )
                branches_covered = file_info.get(
                    "branches_covered",
                    sum(
                        1 for ln in lines for br in ln.get("branches", []) if br.get("count", 0) > 0
                    ),
                )
                branch_coverage = file_info.get(
                    "branch_coverage",
                    (branches_covered / branches_total) if branches_total else 0.0,
                )

                # Function metrics: derive by tracking runs of function_name across lines
                functions_total = file_info.get("functions_total")
                functions_covered = file_info.get("functions_covered")
                function_rate = file_info.get("function_rate")

                if functions_total is None or functions_covered is None:
                    functions_total = 0
                    functions_covered = 0
                    current_func = None
                    current_covered = False

                    for ln in lines:
                        fname = ln.get("function_name")
                        # A new function starts when the name changes
                        if fname and fname != current_func:
                            if current_func is not None:
                                functions_total += 1
                                if current_covered:
                                    functions_covered += 1
                            current_func = fname
                            current_covered = False

                        # Track coverage for the current function
                        if ln.get("count", 0) > 0:
                            current_covered = True

                    # Flush the last function
                    if current_func is not None:
                        functions_total += 1
                        if current_covered:
                            functions_covered += 1

                if function_rate is None:
                    function_rate = (
                        (functions_covered / functions_total) if functions_total else 0.0
                    )

                results.append(
                    {
                        "file": file_path,
                        "lines_covered": lines_covered,
                        "lines_total": lines_total,
                        "line_coverage": line_coverage,
                        "branches_covered": branches_covered,
                        "branches_total": branches_total,
                        "branch_coverage": branch_coverage,
                        "functions_covered": functions_covered,
                        "functions_total": functions_total,
                        "function_rate": function_rate,
                        "source_file": coverage_file,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        # Per-file/per-function detail for the report_coverage table.
                        "coverage_path": normalize_path(file_path, base_dir, root),
                        "coverage_functions": function_coverage(file_info),
                    }
                )

        return results

    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"Failed to parse gcovr JSON {coverage_file}: {e}") from e


class GcovOptions(Options):
    coverage_root: Optional[str] = Field(
        default=None,
        description="gcovr --root used to produce the report (default: the task's cwd); file "
        "paths in the report are relative to it",
        json_schema_extra=ui(format="path", group="Paths"),
    )
    source_root: Optional[str] = Field(
        default=None,
        description="Stored paths are relative to it (default: the git work tree)",
        json_schema_extra=ui(format="path", group="Paths", advanced=True),
    )


class GcovrParser(Parser):
    name = "gcov"
    report_type = "coverage"
    description = "gcovr JSON coverage (lines, branches, functions per file)"
    title = "gcovr coverage"
    category = "coverage"
    icon = "chart-pie"
    examples = [{"with": "gcov", "files": "build/coverage/coverage.json", "coverage_root": "."}]
    Options = GcovOptions
    default_files = ["coverage.json"]

    def parse(self, files, options: GcovOptions, ctx) -> List[Dict[str, Any]]:
        root = str(ctx.resolve(options.coverage_root)) if options.coverage_root else str(ctx.cwd)
        records: List[Dict[str, Any]] = []
        for path in files:
            records.extend(parse_gcovr_json(str(path), root, options.source_root))
        return records
