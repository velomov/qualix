"""Server settings: environment variables ``QUALIX_WEB_*`` or ``qualix-web serve`` options."""

from __future__ import annotations

import ipaddress
import os
import secrets
import shlex
import sys
from pathlib import Path
from typing import Dict, List, Literal, Optional, Union

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROLES = ("viewer", "operator", "admin")
Address = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]
Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]


def is_loopback(host: str) -> bool:
    if host in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def parse_address(text: str) -> Optional[Address]:
    """An IP address, or None. An IPv4 peer of an IPv6 socket (``::ffff:10.0.0.1``) is IPv4."""
    try:
        address = ipaddress.ip_address(text.strip())
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


# Settings that are credentials: never passed on to qualix, hence to the tasks it runs
SECRET_VARIABLES = (
    "QUALIX_WEB_ADMIN_PASSWORD",
    "QUALIX_WEB_ADMIN_PASSWORD_FILE",
    "QUALIX_WEB_SECRET_KEY",
)


def child_environment() -> Dict[str, str]:
    """The environment of the qualix processes: this one without the server's own secrets."""
    return {key: value for key, value in os.environ.items() if key not in SECRET_VARIABLES}


def write_private(path: Path, text: str) -> None:
    """Write a file that is never readable by other users, not even while it is created."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with open(descriptor, "w", encoding="utf-8") as stream:
        path.chmod(0o600)  # the file may already have existed with another mode
        stream.write(text)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="QUALIX_WEB_", extra="ignore")

    config: Path = Field(description="Qualix configuration file served")
    host: str = Field(default="127.0.0.1", description="Address to bind (0.0.0.0 in containers)")
    port: int = 8080
    auth: Literal["auto", "none", "local", "proxy"] = Field(
        default="auto",
        description="none: no login (allowed on loopback only, unless insecure); local: users "
        "file and session cookie; proxy: user/groups headers of an authenticating proxy; auto: "
        "none on loopback, local otherwise",
    )
    insecure: bool = Field(default=False, description="Allow auth=none on a public address")
    allowed_hosts: str = Field(
        default="",
        description="Accepted Host headers, comma separated, or '*' (default: the loopback names "
        "with auth=none on loopback, any otherwise)",
    )
    state_dir: Optional[Path] = Field(
        default=None,
        description="Runs, events, audit log, secret key (default: <config dir>/.qualix-web)",
    )
    users_file: Optional[Path] = Field(default=None, description="Default: <state_dir>/users.json")
    secret_key: Optional[str] = Field(
        default=None, description="Session signing key (default: generated in state_dir)"
    )
    session_hours: float = 12.0
    cookie_secure: Optional[bool] = Field(
        default=None, description="Secure cookies (default: true unless bound to loopback)"
    )
    proxy_user_header: str = "X-Forwarded-User"
    proxy_groups_header: str = "X-Forwarded-Groups"
    proxy_roles: str = Field(
        default="", description="Group to role mapping, e.g. 'qa-admins=admin,devs=operator'"
    )
    proxy_default_role: Literal["none", "viewer", "operator", "admin"] = "viewer"
    trusted_proxies: str = Field(
        default="127.0.0.1,::1",
        description="Proxy mode: addresses and networks (CIDR) allowed to set the headers",
    )
    max_concurrent_runs: int = Field(default=2, ge=1)
    max_queued_runs: int = Field(default=20, ge=0)
    qualix_command: str = Field(
        default="", description="How to call qualix (default: this Python's 'qualix_cli' module)"
    )
    git_commit: bool = Field(default=False, description="Commit configuration changes with git")
    cli_timeout: float = Field(default=120.0, description="Seconds for read commands")

    @model_validator(mode="after")
    def resolve(self) -> Settings:
        self.config = self.config.expanduser().resolve()
        if self.auth == "auto":
            self.auth = "none" if is_loopback(self.host) else "local"
        if self.auth == "none" and not is_loopback(self.host) and not self.insecure:
            raise ValueError(
                "auth=none on a non-loopback address exposes command execution; "
                "use auth=local or proxy (or --insecure if a proxy protects it)"
            )
        if self.auth == "proxy":
            _ = self.trusted  # a wrong entry must stop the start, not reject every user later
        if self.state_dir is None:
            self.state_dir = self.config.parent / ".qualix-web"
        self.state_dir = self.state_dir.expanduser().resolve()
        if self.users_file is None:
            self.users_file = self.state_dir / "users.json"
        if self.cookie_secure is None:
            self.cookie_secure = not is_loopback(self.host)
        return self

    @property
    def state_path(self) -> Path:
        """``state_dir``, always set once the settings are validated."""
        if self.state_dir is None:
            raise RuntimeError("settings not validated: state_dir is unset")
        return self.state_dir

    @property
    def users_path(self) -> Path:
        """``users_file``, always set once the settings are validated."""
        if self.users_file is None:
            raise RuntimeError("settings not validated: users_file is unset")
        return self.users_file

    @property
    def command(self) -> List[str]:
        return (
            shlex.split(self.qualix_command)
            if self.qualix_command
            else [sys.executable, "-m", "qualix_cli"]
        )

    @property
    def role_map(self) -> Dict[str, str]:
        mapping = {}
        for item in self.proxy_roles.split(","):
            if "=" in item:
                group, role = (part.strip() for part in item.split("=", 1))
                if role in ROLES:
                    mapping[group] = role
        return mapping

    @property
    def trusted(self) -> List[Network]:
        networks: List[Network] = []
        for item in self.trusted_proxies.split(","):
            if item.strip():
                try:
                    networks.append(ipaddress.ip_network(item.strip()))
                except ValueError as exc:
                    raise ValueError(
                        f"QUALIX_WEB_TRUSTED_PROXIES: {exc} (use addresses or networks such as "
                        "10.0.0.5 or 10.0.0.0/24)"
                    ) from None
        return networks

    @property
    def hosts(self) -> Optional[List[str]]:
        """Accepted host names, or None for any. Without a login the Host header is the only thing
        telling this server from an attacker's name resolving to 127.0.0.1 (DNS rebinding)."""
        names = [item.strip().lower() for item in self.allowed_hosts.split(",") if item.strip()]
        if "*" in names:
            return None
        if names:
            return names
        if self.auth == "none" and is_loopback(self.host):
            return ["localhost", "127.0.0.1", "::1", self.host.lower()]
        return None

    def session_key(self) -> str:
        if self.secret_key:
            return self.secret_key
        path = self.state_path / "secret.key"
        if path.is_file():
            return path.read_text(encoding="utf-8").strip()
        key = secrets.token_urlsafe(48)
        write_private(path, key)
        return key
