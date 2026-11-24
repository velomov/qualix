"""Shared fixtures: build a configuration in a temporary directory and run it with the engine."""

import json
import os
import textwrap
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

import pytest
import yaml
from sqlalchemy import text

from qualix.engine import Runner, RunOptions, open_project, open_sinks, select
from qualix.reports.store import DETAIL_ROWS, SqlReportStore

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

    def run(
        self,
        path: Path,
        selectors: Sequence[str] = (),
        *,
        jobs: int = 1,
        execute: bool = True,
        profiles: Sequence[str] = (),
        use_cache: bool = True,
        fail_fast: bool = False,
        sinks: Optional[Sequence[str]] = None,
        reporter=None,
    ):
        """(project, {task id: outcome}, runner); sinks are closed (publishers run)."""
        project, app = open_project(path, profiles)
        runner = Runner(project, app, {}, reporter)
        runner.sinks = open_sinks(project, app, runner.run_id, sinks)
        outcomes = runner.run(
            select(project, selectors),
            RunOptions(jobs=jobs, execute=execute, use_cache=use_cache, fail_fast=fail_fast),
        )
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


# History store backends: SQLite always, the server databases when their URL is set (CI sets both).
BACKENDS = ["sqlite"] + [
    name
    for name, env in (
        ("mariadb", "QUALIX_TEST_MARIADB_URL"),
        ("postgres", "QUALIX_TEST_POSTGRES_URL"),
    )
    if os.environ.get(env)
]


@pytest.fixture(params=BACKENDS)
def db_url(request, tmp_path):
    if request.param == "sqlite":
        return f"sqlite:///{tmp_path / 'reports.db'}"
    env = {"mariadb": "QUALIX_TEST_MARIADB_URL", "postgres": "QUALIX_TEST_POSTGRES_URL"}
    return os.environ[env[request.param]]


@pytest.fixture
def project(db_url):
    """A unique project per test, removed afterwards (server databases are shared)."""
    name = "test-" + uuid.uuid4().hex[:12]
    yield name
    store = SqlReportStore(db_url)
    store.create_schema()
    with store.engine.begin() as connection:
        # Detail rows first: they reference report_events (enforced by MariaDB and PostgreSQL)
        for table in [row.__tablename__ for row in DETAIL_ROWS]:
            connection.execute(
                text(
                    f"DELETE FROM {table} WHERE event_id IN "
                    "(SELECT event_id FROM report_events WHERE project = :p)"
                ),
                {"p": name},
            )
        connection.execute(text("DELETE FROM report_events WHERE project = :p"), {"p": name})
    store.engine.dispose()
