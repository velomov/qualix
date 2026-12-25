"""Shared fixtures: a small real project, the app in each auth mode, helpers to wait for runs."""

import json
import sys
import textwrap
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from qualix_web.app import create_app
from qualix_web.auth import UserStore
from qualix_web.settings import Settings

HEADERS = {"X-Requested-With": "qualix"}

CONFIG = """\
# The test project: comments must survive edits made through the API.
project: webdemo
autoload_plugins: false
plugins: [qualix_junit]

sinks:
  history: {use: store, target: .qualix/history.json}   # kept here

components:
  lib:
    tasks:
      build: {run: "echo building; echo $DEMO_TOKEN; echo built > built.txt"}
      test:
        run: |
          cat > junit.xml <<'XML'
          <testsuite name="s"><testcase name="a"/></testsuite>
          XML
        needs: [build]
        parse: {with: junit, files: junit.xml}
  app:
    tasks:
      slow: {run: "echo $$ > slow.pid; exec sleep 60"}
      broken: {run: "echo failing; exit 3"}
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    (tmp_path / "work").mkdir()
    path = tmp_path / "work" / "qualix.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    (tmp_path / "work" / ".env").write_text("DEMO_TOKEN=supersecret-value\n", encoding="utf-8")
    return path


def make_client(project, auth="none", peer="testclient", **overrides):
    settings = Settings(
        config=project,
        auth=auth,
        state_dir=project.parent / ".state",
        qualix_command=f"{sys.executable} -m qualix_cli",
        **overrides,
    )
    app = create_app(settings)
    return TestClient(app, base_url="http://localhost", client=(peer, 50000)), settings


@pytest.fixture
def client(project):
    test_client, _settings = make_client(project)
    with test_client:
        yield test_client


@pytest.fixture
def local(project):
    """(client factory per role, settings) for auth=local."""
    test_client, settings = make_client(project, auth="local")
    store = UserStore(settings.users_file)
    for role in ("viewer", "operator", "admin"):
        store.set(role, f"{role}-password", role)
    with test_client:
        yield test_client, store


def login(client, name):
    response = client.post(
        "/api/v1/auth/login",
        headers=HEADERS,
        json={"username": name, "password": f"{name}-password"},
    )
    assert response.status_code == 200, response.text
    return response


def start(client, **body):
    response = client.post("/api/v1/runs", headers=HEADERS, json=body)
    assert response.status_code == 202, response.text
    return response.json()["run_id"]


def wait_run(client, run_id, timeout=60, status=None):
    deadline = time.time() + timeout
    while time.time() < deadline:
        detail = client.get(f"/api/v1/runs/{run_id}").json()
        if status and detail["run"]["status"] == status:
            return detail
        if not status and detail["run"]["status"] in ("success", "failed", "error", "cancelled"):
            return detail
        time.sleep(0.2)
    raise AssertionError(f"run {run_id} did not finish: {detail['run']}")


def wait_for(predicate, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    raise AssertionError("condition not reached")


def sse_events(response):
    events, current = [], {}
    for line in response.iter_lines():
        if not line:
            if current:
                events.append(current)
                current = {}
            continue
        if line.startswith(":"):
            continue
        key, _, value = line.partition(":")
        current[key] = value.strip()
    if current:
        events.append(current)
    return [
        {
            "id": e.get("id"),
            "event": e.get("event"),
            "data": json.loads(e["data"]) if e.get("data") else None,
        }
        for e in events
    ]


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path
