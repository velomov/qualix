"""Authentication modes, roles, CSRF and security headers."""

import json

import pytest
import uvicorn
from fastapi.testclient import TestClient
from pydantic import ValidationError

from qualix_web import cli
from qualix_web.auth import hash_password, verify_password
from qualix_web.settings import Settings
from tests.conftest import HEADERS, login, make_client


def test_password_hashing():
    stored = hash_password("correct horse")
    assert stored.startswith("scrypt$") and verify_password("correct horse", stored)
    assert not verify_password("wrong", stored) and not verify_password("x", "garbage")


def test_no_auth_only_on_loopback(project):
    with pytest.raises(ValidationError, match="exposes command execution"):
        Settings(config=project, auth="none", host="0.0.0.0")
    assert Settings(config=project, host="0.0.0.0").auth == "local"  # auto
    assert Settings(config=project).auth == "none"


def test_csrf_header_and_security_headers(client):
    response = client.post("/api/v1/runs", json={})
    assert response.status_code == 403 and "X-Requested-With" in response.json()["detail"]
    response = client.get("/api/v1/me")
    assert response.json() == {
        "user": "local",
        "role": "admin",
        "auth": "none",
        "can": {"run": True, "edit": True},
    }
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"


def test_local_login_roles_and_session(local):
    client, store = local
    assert client.get("/api/v1/me").status_code == 401
    bad = client.post(
        "/api/v1/auth/login", headers=HEADERS, json={"username": "viewer", "password": "nope"}
    )
    assert bad.status_code == 401
    response = login(client, "viewer")
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert client.get("/api/v1/me").json()["can"] == {"run": False, "edit": False}
    assert client.post("/api/v1/runs", headers=HEADERS, json={}).status_code == 403
    assert client.put("/api/v1/config", headers=HEADERS, json={"content": "x"}).status_code == 403
    store.set("viewer", None, "operator")  # role changes apply to existing sessions
    assert client.get("/api/v1/me").json()["role"] == "operator"
    store.remove("viewer")
    assert client.get("/api/v1/me").status_code == 401
    assert client.post("/api/v1/auth/logout", headers=HEADERS).status_code == 204


def test_login_rate_limit(local):
    client, _store = local
    codes = [
        client.post(
            "/api/v1/auth/login", headers=HEADERS, json={"username": "x", "password": "y"}
        ).status_code
        for _ in range(11)
    ]
    assert codes[:10] == [401] * 10 and codes[10] == 429


def test_proxy_mode(project):
    client, _settings = make_client(
        project,
        auth="proxy",
        peer="127.0.0.1",
        proxy_roles="qa-admins=admin,devs=operator",
        proxy_default_role="none",
    )
    with client:
        assert client.get("/api/v1/me").status_code == 401  # no user header
        me = client.get(
            "/api/v1/me",
            headers={"X-Forwarded-User": "ana", "X-Forwarded-Groups": "devs,qa-admins"},
        ).json()
        assert me["user"] == "ana" and me["role"] == "admin"
        response = client.get(
            "/api/v1/me", headers={"X-Forwarded-User": "bob", "X-Forwarded-Groups": "sales"}
        )
        assert response.status_code == 403  # no role and no default
    untrusted, _settings = make_client(project, auth="proxy", trusted_proxies="10.0.0.1")
    with untrusted:
        response = untrusted.get("/api/v1/me", headers={"X-Forwarded-User": "ana"})
        assert response.status_code == 401 and "proxy" in response.json()["detail"]


def test_proxy_mode_as_served_with_forwarded_for(project, monkeypatch):
    """The user's own address in X-Forwarded-For must not be taken for the address of the proxy."""
    served = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: served.update(options, app=app))
    cli.main(["serve", "--config", str(project), "--auth", "proxy"])
    config = uvicorn.Config(**served)
    config.load()
    headers = {"X-Forwarded-User": "ana", "X-Forwarded-For": "203.0.113.7"}
    trusted = TestClient(config.loaded_app, client=("127.0.0.1", 50000))
    assert trusted.get("/api/v1/me", headers=headers).json()["user"] == "ana"
    untrusted = TestClient(config.loaded_app, client=("203.0.113.7", 50000))
    headers["X-Forwarded-For"] = "127.0.0.1"
    assert untrusted.get("/api/v1/me", headers=headers).status_code == 401


@pytest.mark.parametrize(
    ("peer", "status"),
    [
        ("10.1.2.3", 200),
        ("::ffff:10.1.2.3", 200),
        ("fd00::5", 200),
        ("192.0.2.1", 200),
        ("192.0.2.2", 401),
        ("10.2.0.1", 401),
        ("testclient", 401),
    ],
)
def test_trusted_networks(project, peer, status):
    client, _settings = make_client(
        project, auth="proxy", peer=peer, trusted_proxies="10.1.0.0/16, fd00::/64, 192.0.2.1"
    )
    with client:
        response = client.get("/api/v1/me", headers={"X-Forwarded-User": "ana"})
        assert response.status_code == status


@pytest.mark.parametrize("value", ["*", "oauth2-proxy", "10.0.0.5/24"])
def test_wrong_trusted_proxies_stop_the_start(project, value):
    with pytest.raises(ValidationError, match="QUALIX_WEB_TRUSTED_PROXIES"):
        Settings(config=project, auth="proxy", trusted_proxies=value)
    assert Settings(config=project, trusted_proxies=value).auth == "none"  # not used


@pytest.mark.parametrize(
    ("forwarded", "logged"),
    [
        (None, "10.0.0.2"),
        ("203.0.113.7", "203.0.113.7"),
        ("203.0.113.7, 10.0.0.3", "203.0.113.7"),  # through two trusted proxies
        ("1.2.3.4, 203.0.113.7", "203.0.113.7"),  # the first one was sent by the user
        ("1.2.3.4, garbage, 10.0.0.3", "10.0.0.3"),
    ],
)
def test_audit_log_has_the_address_of_the_user(project, forwarded, logged):
    client, settings = make_client(
        project,
        auth="proxy",
        peer="10.0.0.2",
        trusted_proxies="10.0.0.0/24",
        proxy_default_role="admin",
    )
    headers = {**HEADERS, "X-Forwarded-User": "ana"}
    if forwarded:
        headers["X-Forwarded-For"] = forwarded
    with client:
        run = client.post("/api/v1/runs", headers=headers, json={"selectors": ["lib:build"]})
        assert run.status_code == 202, run.text
    entry = json.loads((settings.state_dir / "audit.jsonl").read_text().splitlines()[-1])
    assert entry["user"] == "ana" and entry["ip"] == logged


def test_forwarded_for_is_ignored_without_a_trusted_proxy(local):
    client, store = local
    client.headers["X-Forwarded-For"] = "203.0.113.7"
    login(client, "viewer")
    log = store.path.parent / "audit.jsonl"
    assert json.loads(log.read_text().splitlines()[-1])["ip"] == "testclient"
