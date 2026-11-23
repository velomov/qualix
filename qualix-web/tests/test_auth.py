"""Authentication modes, roles, CSRF and security headers."""

import pytest
from pydantic import ValidationError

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
    assert response.json() == {"user": "local", "role": "admin", "auth": "none",
                               "can": {"run": True, "edit": True}}
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"


def test_local_login_roles_and_session(local):
    client, store = local
    assert client.get("/api/v1/me").status_code == 401
    bad = client.post("/api/v1/auth/login", headers=HEADERS,
                      json={"username": "viewer", "password": "nope"})
    assert bad.status_code == 401
    response = login(client, "viewer")
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert client.get("/api/v1/me").json()["can"] == {"run": False, "edit": False}
    assert client.post("/api/v1/runs", headers=HEADERS, json={}).status_code == 403
    assert client.put("/api/v1/config", headers=HEADERS,
                      json={"content": "x"}).status_code == 403
    store.set("viewer", None, "operator")  # role changes apply to existing sessions
    assert client.get("/api/v1/me").json()["role"] == "operator"
    store.remove("viewer")
    assert client.get("/api/v1/me").status_code == 401
    assert client.post("/api/v1/auth/logout", headers=HEADERS).status_code == 204


def test_login_rate_limit(local):
    client, _store = local
    codes = [client.post("/api/v1/auth/login", headers=HEADERS,
                         json={"username": "x", "password": "y"}).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429


def test_proxy_mode(project):
    client, _settings = make_client(
        project, auth="proxy", trusted_proxies="testclient",
        proxy_roles="qa-admins=admin,devs=operator", proxy_default_role="none")
    with client:
        assert client.get("/api/v1/me").status_code == 401  # no user header
        me = client.get("/api/v1/me", headers={"X-Forwarded-User": "ana",
                                                "X-Forwarded-Groups": "devs,qa-admins"}).json()
        assert me["user"] == "ana" and me["role"] == "admin"
        response = client.get("/api/v1/me", headers={"X-Forwarded-User": "bob",
                                                      "X-Forwarded-Groups": "sales"})
        assert response.status_code == 403  # no role and no default
    untrusted, _settings = make_client(project, auth="proxy", trusted_proxies="10.0.0.1")
    with untrusted:
        response = untrusted.get("/api/v1/me", headers={"X-Forwarded-User": "ana"})
        assert response.status_code == 401 and "proxy" in response.json()["detail"]
