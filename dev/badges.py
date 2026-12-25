"""Write the data of the README badges from the reports of a CI run (the ``badges`` job of ci.yml).

Usage: ``python dev/badges.py REPORTS OUT``. REPORTS holds one folder per CI artifact
(``core-reports-py3.12/core-junit.xml``...). OUT receives one JSON file per badge, in the format
of https://shields.io/badges/endpoint-badge.
"""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# Every suite must have a report: without this, a suite that crashed would raise the pass rate
SUITES = ("core", "cli", "web", "frontend", "vscode")


def outcomes(junit: Path) -> dict:
    """The outcome (passed, failed or skipped) of every test of a JUnit report."""
    found = {}
    cases = (
        (group, case)
        for group in ET.parse(junit).getroot().iter()
        for case in group.findall("testcase")
    )
    for group, case in cases:
        test = (group.get("name"), case.get("classname"), case.get("name"))
        if case.find("failure") is not None or case.find("error") is not None:
            found[test] = "failed"
        elif case.find("skipped") is not None:
            found.setdefault(test, "skipped")
        elif found.get(test) != "failed":
            found[test] = "passed"
    return found


def tests_badge(reports: Path) -> dict:
    """Pass rate of all suites. A test that runs on several Python versions counts once, and
    passes only if it passes on all of them. Skipped tests do not count."""
    failed, passed, missing = set(), set(), []
    for suite in SUITES:
        files = sorted(reports.glob(f"{suite}-reports*/{suite}-junit.xml"))
        folders = list(reports.glob(f"{suite}-reports*"))
        if not files or len(files) < len(folders):
            missing.append(suite)
        for junit in files:
            for test, outcome in outcomes(junit).items():
                if outcome != "skipped":
                    (failed if outcome == "failed" else passed).add((suite, *test))
    passed -= failed
    total = len(passed) + len(failed)
    if missing or not total:
        return badge("tests", f"incomplete ({', '.join(missing) or 'no tests'})", "lightgrey")
    # Rounded down: 100% means that no test failed
    rate = 1000 * len(passed) // total / 10
    color = "brightgreen" if not failed else "orange" if rate >= 95 else "red"
    return badge("tests", f"{rate:g}% passed ({len(passed)}/{total})", color)


def coverage_badge(reports: Path) -> dict:
    """Line coverage of qualix-core and the plugins: the lowest of the Python versions."""
    label = "coverage (core + plugins)"
    rates = [
        float(ET.parse(xml).getroot().get("line-rate"))
        for xml in reports.glob("core-reports*/core-coverage.xml")
    ]
    if not rates:
        return badge(label, "unknown", "lightgrey")
    percent = int(100 * min(rates))
    limits = ((90, "brightgreen"), (80, "green"), (70, "yellowgreen"), (60, "yellow"))
    color = next((name for limit, name in limits if percent >= limit), "red")
    return badge(label, f"{percent}%", color)


def linux_badge(reports: Path) -> dict:
    """The Ubuntu versions where the qualix-core tests ran and none failed."""
    good, bad = set(), set()
    for file in reports.glob("core-reports*/os.txt"):
        junit = file.with_name("core-junit.xml")
        ok = junit.exists() and "failed" not in outcomes(junit).values()
        (good if ok else bad).add(file.read_text(encoding="utf-8").strip())
    versions = sorted(good - bad)
    if not versions:
        return badge("tested on", "unknown", "lightgrey")
    return {**badge("tested on", " | ".join(versions), "blue"), "namedLogo": "linux"}


def badge(label: str, message: str, color: str) -> dict:
    return {"schemaVersion": 1, "label": label, "message": message, "color": color}


def main() -> int:
    reports, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    for name, make in (
        ("tests", tests_badge),
        ("coverage", coverage_badge),
        ("linux", linux_badge),
    ):
        data = make(reports)
        (out / f"{name}.json").write_text(json.dumps(data) + "\n", encoding="utf-8")
        print(f"{data['label']}: {data['message']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
