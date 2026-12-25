"""Authentication and roles.

Modes: ``none`` (local use, everyone is admin), ``local`` (users file with scrypt password
hashes and a signed, HttpOnly, SameSite=Strict session cookie), ``proxy`` (an authenticating
reverse proxy such as oauth2-proxy passes the user and groups in headers; they are believed only
when the direct peer is a trusted proxy).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from qualix_web.settings import ROLES, Address, Settings, parse_address, write_private

COOKIE = "qualix_session"
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}


@dataclass(frozen=True)
class User:
    name: str
    role: str

    def has(self, role: str) -> bool:
        return ROLES.index(self.role) >= ROLES.index(role)

    def document(self, mode: str) -> Dict[str, object]:
        return {
            "user": self.name,
            "role": self.role,
            "auth": mode,
            "can": {"run": self.has("operator"), "edit": self.has("admin")},
        }


# -- passwords ------------------------------------------------------------------------------------


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **_SCRYPT)
    return "scrypt${n}${r}${p}${salt}${digest}".format(
        **_SCRYPT, salt=base64.b64encode(salt).decode(), digest=base64.b64encode(digest).decode()
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        computed = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt), dklen=32, n=int(n), r=int(r), p=int(p)
        )
        return hmac.compare_digest(computed, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


class UserStore:
    """``{"users": {"name": {"password": "scrypt$...", "role": "operator"}}}`` (mode 0600)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._unknown = hash_password(secrets.token_hex(16))
        self._lock = threading.Lock()

    def _read(self) -> Dict[str, Dict[str, str]]:
        if not self.path.is_file():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8")).get("users", {})

    def _write(self, users: Dict[str, Dict[str, str]]) -> None:
        temporary = self.path.with_suffix(".tmp")
        write_private(temporary, json.dumps({"users": users}, indent=2))
        os.replace(temporary, self.path)

    def set(self, name: str, password: Optional[str], role: str) -> None:
        if role not in ROLES:
            raise ValueError(f"role must be one of {', '.join(ROLES)}")
        if (
            not name
            or len(name) > 64
            or not name.replace("-", "")
            .replace(".", "")
            .replace("_", "")
            .replace("@", "")
            .isalnum()
        ):
            raise ValueError("invalid user name")
        with self._lock:
            users = self._read()
            entry = users.get(name, {})
            if password is not None:
                if len(password) < 8:
                    raise ValueError("password: at least 8 characters")
                entry["password"] = hash_password(password)
            elif "password" not in entry:
                raise ValueError("a new user needs a password")
            entry["role"] = role
            users[name] = entry
            self._write(users)

    def remove(self, name: str) -> bool:
        with self._lock:
            users = self._read()
            if name not in users:
                return False
            del users[name]
            self._write(users)
            return True

    def list(self) -> List[Dict[str, str]]:
        return [
            {"user": name, "role": entry.get("role", "viewer")}
            for name, entry in sorted(self._read().items())
        ]

    def authenticate(self, name: str, password: str) -> Optional[User]:
        entry = self._read().get(name)
        if entry is None:
            verify_password(password, self._unknown)  # same cost for unknown users
            return None
        if verify_password(password, entry.get("password", "")):
            return User(name, entry.get("role", "viewer"))
        return None

    def role(self, name: str) -> Optional[str]:
        entry = self._read().get(name)
        return entry.get("role", "viewer") if entry else None


# -- requests -------------------------------------------------------------------------------------


class Authenticator:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.mode = settings.auth
        self.trusted = settings.trusted if self.mode == "proxy" else []
        self.users = UserStore(settings.users_path)
        self.serializer = URLSafeTimedSerializer(settings.session_key(), salt="qualix-session")
        self._attempts: Dict[str, List[float]] = {}
        self._attempts_lock = threading.Lock()

    def current(self, request: Request) -> User:
        if self.mode == "none":
            return User("local", "admin")
        if self.mode == "proxy":
            return self._proxy_user(request)
        token = request.cookies.get(COOKIE)
        if not token:
            raise HTTPException(401, "Not logged in")
        try:
            data = self.serializer.loads(token, max_age=int(self.settings.session_hours * 3600))
        except SignatureExpired:
            raise HTTPException(401, "Session expired") from None
        except BadSignature:
            raise HTTPException(401, "Invalid session") from None
        role = self.users.role(data.get("u", ""))  # removed users and role changes apply now
        if role is None:
            raise HTTPException(401, "Unknown user")
        return User(data["u"], role)

    def _is_trusted(self, address: Optional[Address]) -> bool:
        return address is not None and any(address in network for network in self.trusted)

    def client_address(self, request: Request) -> Optional[str]:
        """The address of the user, for the audit log only: never use it to grant access.

        Each proxy appends the address of its peer to X-Forwarded-For, so the list is read from
        the end and only as far as trusted proxies wrote it; the rest can be made up.
        """
        peer = request.client.host if request.client else None
        if not self._is_trusted(parse_address(peer or "")):
            return peer
        client = peer
        hops = ",".join(request.headers.getlist("x-forwarded-for")).split(",")
        for hop in reversed(hops):
            address = parse_address(hop)
            if address is None:
                break
            client = str(address)
            if not self._is_trusted(address):
                break
        return client

    def _proxy_user(self, request: Request) -> User:
        peer = request.client.host if request.client else ""
        if not self._is_trusted(parse_address(peer)):
            raise HTTPException(401, "Requests must come through the authenticating proxy")
        name = request.headers.get(self.settings.proxy_user_header, "").strip()
        if not name:
            raise HTTPException(401, "No user from the proxy")
        groups = [
            g.strip()
            for g in request.headers.get(self.settings.proxy_groups_header, "")
            .replace(";", ",")
            .split(",")
            if g.strip()
        ]
        roles = [self.settings.role_map[g] for g in groups if g in self.settings.role_map]
        if self.settings.proxy_default_role != "none":
            roles.append(self.settings.proxy_default_role)
        if not roles:
            raise HTTPException(403, "No qualix role for this user")
        return User(name, max(roles, key=ROLES.index))

    def login(self, request: Request, name: str, password: str) -> User:
        if self.mode != "local":
            raise HTTPException(400, f"Login is not used with auth={self.mode}")
        client = request.client.host if request.client else "?"
        with self._attempts_lock:
            recent = [t for t in self._attempts.get(client, []) if t > time.time() - 60]
            if len(recent) >= 10:
                raise HTTPException(429, "Too many login attempts; wait a minute")
            recent.append(time.time())
            self._attempts[client] = recent
        if not self.users.list():
            raise HTTPException(
                401,
                "No users yet: create one on the server with "
                "'qualix-web user add NAME --role admin'",
            )
        user = self.users.authenticate(name, password)
        if user is None:
            raise HTTPException(401, "Wrong user name or password")
        return user

    def cookie(self, user: User) -> str:
        return self.serializer.dumps({"u": user.name})
