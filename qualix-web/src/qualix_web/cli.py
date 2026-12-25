"""``qualix-web``: serve the web interface, manage local users."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path
from typing import List, Optional

from qualix_web import __version__


def _settings(args: argparse.Namespace):
    from pydantic import ValidationError

    from qualix_web.settings import Settings

    overrides = {
        key: value
        for key, value in vars(args).items()
        if key in Settings.model_fields and value is not None
    }
    try:
        return Settings(**overrides)
    except ValidationError as exc:
        messages = "; ".join(error["msg"].removeprefix("Value error, ") for error in exc.errors())
        sys.exit(f"qualix-web: {messages}")


def serve(args: argparse.Namespace) -> None:
    import uvicorn

    from qualix_web.app import create_app

    settings = _settings(args)
    if settings.auth == "local":
        _bootstrap_admin(settings)
    print(
        f"qualix-web {__version__}: {settings.config} on http://{settings.host}:"
        f"{settings.port} (auth: {settings.auth})",
        file=sys.stderr,
    )
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        # The authenticator needs the address of the proxy itself: uvicorn would replace it with
        # the one in X-Forwarded-For (see Authenticator.client_address)
        proxy_headers=False,
        log_level="info",
    )


def _bootstrap_admin(settings) -> None:
    """First start: create an admin from QUALIX_WEB_ADMIN_PASSWORD (or ..._FILE, e.g. a Docker
    secret) when there is no user yet; otherwise explain how to create one. Never overwrites."""
    from qualix_web.auth import UserStore

    store = UserStore(settings.users_path)
    if store.list():
        return
    password = os.environ.get("QUALIX_WEB_ADMIN_PASSWORD")
    secret_file = os.environ.get("QUALIX_WEB_ADMIN_PASSWORD_FILE")
    if not password and secret_file and Path(secret_file).is_file():
        password = Path(secret_file).read_text(encoding="utf-8").strip()
    name = os.environ.get("QUALIX_WEB_ADMIN_USER", "admin")
    if password:
        try:
            store.set(name, password, "admin")
        except ValueError as exc:
            sys.exit(f"qualix-web: cannot create the first admin: {exc}")
        print(f"qualix-web: created the first admin '{name}'", file=sys.stderr)
        return
    print(
        "qualix-web: no users yet, nobody can log in. Create one with:\n"
        "  qualix-web user add NAME --role admin   (in a container: docker compose exec "
        "qualix-web qualix-web user add NAME --role admin)\n"
        "or start with QUALIX_WEB_ADMIN_PASSWORD set.",
        file=sys.stderr,
    )


def user(args: argparse.Namespace) -> None:
    from qualix_web.auth import UserStore

    settings = _settings(args)
    store = UserStore(settings.users_path)
    if args.action == "list":
        for entry in store.list():
            print(f"{entry['user']}\t{entry['role']}")
        return
    if args.action == "remove":
        if not store.remove(args.name):
            sys.exit(f"qualix-web: no user {args.name}")
        print(f"Removed {args.name}")
        return
    password: Optional[str] = None
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\n")
    elif not args.keep_password:
        password = getpass.getpass(f"Password for {args.name}: ")
        if getpass.getpass("Again: ") != password:
            sys.exit("qualix-web: the passwords differ")
    try:
        store.set(args.name, password, args.role)
    except ValueError as exc:
        sys.exit(f"qualix-web: {exc}")
    print(f"{args.name}: {args.role} (users file: {settings.users_file})")


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        prog="qualix-web",
        description="Web interface for Qualix. Every option can also be set "
        "with an environment variable QUALIX_WEB_<OPTION> (e.g. QUALIX_WEB_CONFIG).",
    )
    parser.add_argument("--version", action="version", version=f"qualix-web {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    def common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument(
            "--config",
            "-c",
            type=Path,
            default=os.environ.get("QUALIX_WEB_CONFIG"),
            help="Qualix configuration file (QUALIX_WEB_CONFIG)",
        )
        sub.add_argument("--state-dir", type=Path, help="Default: <config dir>/.qualix-web")
        sub.add_argument("--users-file", type=Path)

    run = commands.add_parser("serve", help="Start the web server")
    common(run)
    run.add_argument("--host", help="Default 127.0.0.1 (use 0.0.0.0 in a container)")
    run.add_argument("--port", type=int, help="Default 8080")
    run.add_argument(
        "--auth",
        choices=["auto", "none", "local", "proxy"],
        help="Default auto: none on loopback, local otherwise",
    )
    run.add_argument(
        "--insecure",
        action="store_true",
        default=None,
        help="Allow --auth none on a public address",
    )
    run.add_argument("--max-concurrent-runs", type=int)
    run.add_argument(
        "--git-commit",
        action="store_true",
        default=None,
        help="Commit configuration changes made in the UI",
    )
    run.add_argument("--qualix-command", help="How to call qualix (default: python -m qualix_cli)")
    run.set_defaults(handler=serve)

    users = commands.add_parser("user", help="Manage local users (auth=local)")
    common(users)
    users.add_argument("action", choices=["add", "set", "remove", "list"])
    users.add_argument("name", nargs="?")
    users.add_argument("--role", choices=["viewer", "operator", "admin"], default="viewer")
    users.add_argument(
        "--password-stdin", action="store_true", help="Read the password from standard input"
    )
    users.add_argument("--keep-password", action="store_true", help="'set': change only the role")
    users.set_defaults(handler=user)

    args = parser.parse_args(argv)
    if args.config is None:
        parser.error("--config (or QUALIX_WEB_CONFIG) is required")
    if args.command == "user" and args.action != "list" and not args.name:
        parser.error("a user name is required")
    args.handler(args)
