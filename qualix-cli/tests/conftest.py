"""Shared fixtures: build a configuration in a temporary directory and run it with the engine."""

import json
import textwrap
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

import pytest
import yaml

from qualix.engine import RunOptions, Runner, open_project, open_sinks, select

DATA = Path(__file__).parent / "data"


def pytest_collection_modifyitems(items):
    for item in items:
        parts = Path(str(item.fspath)).parts
        if "unit" in parts:
            item.add_marker(pytest.mark.unit)
        elif "integration" in parts:
            item.add_marker(pytest.mark.integration)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


class Workspace:
    """A temporary project: ``config(...)`` writes qualix.yaml, ``run(...)`` runs it."""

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

    def run(self, path: Path, selectors: Sequence[str] = (), *, jobs: int = 1,
            execute: bool = True, profiles: Sequence[str] = (), use_cache: bool = True,
            fail_fast: bool = False, sinks: Optional[Sequence[str]] = None,
            reporter=None):
        """(project, {task id: outcome}, runner); sinks are closed (publishers run)."""
        project, app = open_project(path, profiles)
        runner = Runner(project, app, {}, reporter)
        runner.sinks = open_sinks(project, app, runner.run_id, sinks)
        outcomes = runner.run(select(project, selectors),
                              RunOptions(jobs=jobs, execute=execute, use_cache=use_cache,
                                         fail_fast=fail_fast))
        errors = runner.close_sinks()
        assert not errors, errors
        return project, {o.id: o for o in outcomes}, runner

    def events(self, path: str = "history.json"):
        return json.loads((self.root / path).read_text(encoding="utf-8"))["reports"]


@pytest.fixture
def workspace(tmp_path) -> Workspace:
    return Workspace(tmp_path)


@pytest.fixture
def data_dir() -> Path:
    return DATA
