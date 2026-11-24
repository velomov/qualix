"""Fixtures for the qualix command tests: a temporary project and the test plugin."""

import json
import os
import textwrap
from pathlib import Path
from typing import Any, Dict

import pytest
import yaml

# The tests read the command output as plain text. Rich decides on colours when the module-level
# consoles are created (at import), so drop the variables forcing them (set by CI) beforehand.
for _name in ("FORCE_COLOR", "CLICOLOR_FORCE", "TTY_COMPATIBLE", "TTY_INTERACTIVE"):
    os.environ.pop(_name, None)

DATA = Path(__file__).parent / "data"


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


class Workspace:
    """A temporary project: ``config(...)`` writes qualix.yaml."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def config(self, data: Dict[str, Any], name: str = "qualix.yaml") -> Path:
        data = {"project": "demo", "autoload_plugins": False, **data}
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".json":
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        else:
            path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return path

    def events(self, path: str = "history.json"):
        return json.loads((self.root / path).read_text(encoding="utf-8"))["reports"]


@pytest.fixture
def workspace(tmp_path, monkeypatch) -> Workspace:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))  # directory locks
    return Workspace(tmp_path)
