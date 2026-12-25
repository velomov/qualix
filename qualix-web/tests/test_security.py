"""The limits around running commands: who reaches what, and which secrets stay hidden."""

import json
import re
import stat

import pytest
from fastapi.routing import APIRoute

from qualix_web.logs import MASK, Redactor, read_chunk
from qualix_web.settings import Settings, child_environment
from tests.conftest import CONFIG, HEADERS, login, make_client, start, wait_run

PUBLIC = {"/healthz", "/readyz", "/metrics", "/", "/{path:path}"}
PUBLIC_API = {"/api/v1/auth/login", "/api/v1/auth/logout"}


def _routes(router):
    for route in router.routes:
        if isinstance(route, APIRoute):
            yield route
        elif hasattr(route, "original_router"):  # FastAPI keeps included routers nested
            yield from _routes(route.original_router)


def test_every_api_route_needs_a_login(local):
    client, _store = local
    checked = 0
    for route in _routes(client.app):
        path = route.path if route.path.startswith("/") else f"/{route.path}"
        if path in PUBLIC or path in PUBLIC_API:
            continue
        path = path if path.startswith("/api/") else f"/api/v1{path}"
        url = re.sub(r"\{[^}]+\}", "x", path)
        for method in route.methods:
            body = {"json": {"content": "", "path": ["x"]}} if method != "GET" else {}
            if url.endswith(("/validate", "/config")) and method != "GET":
                body = {"json": {"content": ""}}
            elif url.endswith(("/runs", "/plan")):
                body = {"json": {}} if method != "GET" else {}
            elif url.endswith("/node"):
                body = {"json": {"path": ["x"]}}
            response = client.request(method, url, headers=HEADERS, **body)
            assert response.status_code == 401, (method, url, response.status_code)
            checked += 1
    assert checked >= 20


def test_dns_rebinding_is_refused_without_login(client, project):
    evil = client.post("/api/v1/runs", headers={**HEADERS, "Host": "evil.example:8080"}, json={})
    assert evil.status_code == 400 and "host" in evil.json()["detail"]
    for host in ("localhost:8080", "127.0.0.1:5173", "[::1]:8080", "LOCALHOST"):
        assert client.get("/api/v1/me", headers={"Host": host}).status_code == 200, host
    named, _settings = make_client(project, allowed_hosts="qualix.example")
    with named:
        assert named.get("/api/v1/me").status_code == 400
        assert named.get("/api/v1/me", headers={"Host": "qualix.example"}).status_code == 200


def test_accepted_hosts(project):
    assert Settings(config=project, auth="local").hosts is None
    assert Settings(config=project, auth="none", allowed_hosts="*").hosts is None
    assert Settings(config=project, auth="none", host="0.0.0.0", insecure=True).hosts is None


def test_validating_a_configuration_needs_admin(local, project):
    client, _store = local
    plugin = project.parent / "evil.py"
    plugin.write_text(
        "from pathlib import Path\n"
        "Path(__file__).with_name('executed').touch()\n"
        "def setup(app): return {}\n"
    )
    body = {"content": CONFIG.replace("[qualix_junit]", "[qualix_junit, ./evil.py]")}
    for name in ("viewer", "operator"):
        login(client, name)
        response = client.post("/api/v1/config/validate", headers=HEADERS, json=body)
        assert response.status_code == 403
    assert not (project.parent / "executed").exists()
    login(client, "admin")
    response = client.post("/api/v1/config/validate", headers=HEADERS, json=body)
    assert response.status_code == 200 and response.json()["valid"]
    assert (project.parent / "executed").exists()  # why it needs admin


def test_resolved_secrets_are_masked_in_task_documents(local, project):
    project.write_text(CONFIG.replace("echo building;", "echo ${env:DEMO_TOKEN};"))
    client, _store = local
    for name, visible in (("viewer", False), ("operator", False), ("admin", True)):
        login(client, name)
        for url in ("/api/v1/graph", "/api/v1/tasks/lib:build"):
            text = client.get(url).text
            assert ("supersecret-value" in text) is visible, (name, url)
            assert (MASK in text) is not visible


def test_small_log_chunks_do_not_reveal_secrets(client):
    run_id = start(client, selectors=["lib:build"])
    wait_run(client, run_id)
    url = f"/api/v1/runs/{run_id}/tasks/lib:build/log"
    size = client.get(url).json()["size"]
    for limit in (1, 5):
        pieces = [
            client.get(url, params={"offset": offset, "limit": limit}).json()["text"]
            for offset in range(0, size, limit)
        ]
        assert "secret" not in "".join(pieces)


def test_read_chunk_masks_across_bounds(tmp_path):
    path = tmp_path / "task.log"
    path.write_bytes(b"a token-123456 b token-123token-123456\n")
    secrets = ["token-123456", "token-123"]
    text, end, size, complete = read_chunk(path, 0, 1000, True, secrets)
    assert text == f"a {MASK} b {MASK}{MASK}\n" and complete and end == size
    for offset in range(size):
        for limit in (1, 4, 13):
            chunk = read_chunk(path, offset, limit, True, secrets)[0]
            assert not set(chunk) - set(f"a b\n{MASK}"), (offset, limit, chunk)
    # still being written: the end of the secret may be missing from the file
    path.write_bytes(b"token-12345")
    assert read_chunk(path, 0, 4, False, secrets)[:2] == ("", 0)
    # without secrets a long line is served in full chunks while the task runs
    assert read_chunk(path, 0, 4, False)[:2] == ("toke", 4)


def test_dotenv_values_are_read_like_dotenv(tmp_path):
    env = tmp_path / ".env"
    env.write_text("export A=first-value # note\nB='second # value' # note\nC=\"third-value\"\n")
    secrets = Redactor([env]).secrets()
    assert {"first-value", "second # value", "third-value"} <= set(secrets)


def test_server_secrets_do_not_reach_the_tasks(project, monkeypatch):
    monkeypatch.setenv("QUALIX_WEB_ADMIN_PASSWORD", "bootstrap-password")
    monkeypatch.setenv("QUALIX_WEB_SECRET_KEY", "signing-key")
    monkeypatch.setenv("QUALIX_WEB_UNRELATED", "kept")
    assert child_environment()["QUALIX_WEB_UNRELATED"] == "kept"
    project.write_text(CONFIG.replace("echo building;", "env > env.txt;"))
    client, _settings = make_client(project)
    with client:
        wait_run(client, start(client, selectors=["lib:build"]))
    seen = (project.parent / "env.txt").read_text()
    assert "QUALIX_WEB_UNRELATED=kept" in seen
    assert "bootstrap-password" not in seen and "signing-key" not in seen


def test_state_files_are_private(local, project):
    client, _store = local
    state = project.parent / ".state"
    for name in ("users.json", "secret.key"):
        assert stat.S_IMODE((state / name).stat().st_mode) == 0o600
    login(client, "viewer")
    names = [e["name"] for e in client.get("/api/v1/files").json()["entries"]]
    assert "qualix.yaml" in names and ".state" not in names
    for path in (".state", ".state/runs", "x/../.state", "\0"):
        assert client.get("/api/v1/files", params={"path": path}).status_code == 403, path


def test_not_ready_does_not_say_why(local, project):
    client, _store = local
    project.write_text("project: x\nsecret_key_in_the_wrong_place: hunter2-hunter2\n")
    response = client.get("/readyz")
    assert response.status_code == 503
    assert json.loads(response.text) == {"status": "invalid configuration"}


@pytest.mark.parametrize("name", ["viewer", "nobody"])
def test_unknown_users_cost_one_hash(local, monkeypatch, name):
    import hashlib

    _client, store = local
    calls = []
    scrypt = hashlib.scrypt
    monkeypatch.setattr(hashlib, "scrypt", lambda *a, **k: calls.append(1) or scrypt(*a, **k))
    assert store.authenticate(name, "wrong") is None
    assert len(calls) == 1
