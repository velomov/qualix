"""Check that every package of the repository has the same version and that their requirements on
each other match it (``qualix-core==X.Y.*``). Run from the repository root; exits 1 on mismatch.
"""

import re
import sys
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = [
    ROOT / "qualix-core",
    ROOT / "qualix-cli",
    ROOT / "qualix-web",
    *sorted((ROOT / "qualix-plugins").iterdir()),
]


def main() -> int:
    versions = {}
    requirements = []
    for project in PROJECTS:
        data = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        versions[data["name"]] = data["version"]
        deps = list(data.get("dependencies", []))
        for extra in data.get("optional-dependencies", {}).values():
            deps.extend(extra)
        requirements += [(data["name"], dep) for dep in deps]
    problems = []
    if len(set(versions.values())) != 1:
        problems.append(f"different versions: {versions}")
    version = next(iter(versions.values()))
    major_minor = ".".join(version.split(".")[:2])
    core_version = re.search(
        r'__version__ = "([^"]+)"', (ROOT / "qualix-core/src/qualix/version.py").read_text()
    ).group(1)
    if core_version != versions["qualix-core"]:
        problems.append(
            f"qualix/version.py says {core_version}, pyproject {versions['qualix-core']}"
        )
    for owner, requirement in requirements:
        match = re.match(r"^(qualix(?:-[a-z]+)?)(\[[^\]]*\])?\s*(.*)$", requirement)
        if not match or match.group(1) not in versions or match.group(1) == owner:
            continue
        spec = match.group(3).split(";")[0].strip()
        if spec and f"{major_minor}" not in spec:
            problems.append(f"{owner} requires {requirement!r}, packages are {version}")
    for problem in problems:
        print(f"error: {problem}")
    if not problems:
        print(f"{len(versions)} packages at {version}, requirements aligned")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
