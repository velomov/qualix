"""Reading and changing the configuration files, validated by ``qualix check`` before saving."""

from __future__ import annotations

import hashlib
import io
import json
import os
import secrets
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from qualix_web.qualix_command import QualixCLI

FORMATS = {".yaml": "yaml", ".yml": "yaml", ".toml": "toml", ".json": "json"}


class Conflict(Exception):
    pass


class Invalid(Exception):
    def __init__(self, check: Dict[str, Any]) -> None:
        super().__init__("The configuration would be invalid")
        self.check = check


class Forbidden(Exception):
    pass


def etag(content: bytes) -> str:
    return '"' + hashlib.sha256(content).hexdigest()[:32] + '"'


class ConfigFiles:
    def __init__(
        self,
        cli: QualixCLI,
        git_commit: bool = False,
        on_change: Optional[Callable[[Path, str], None]] = None,
    ) -> None:
        self.cli = cli
        self.main = cli.config
        self.git_commit = git_commit
        self.on_change = on_change
        self._lock = threading.Lock()

    # -- access -------------------------------------------------------------------------------
    def allowed(self) -> List[Path]:
        files = [self.main, *self.cli.config_files]
        return list(dict.fromkeys(p.resolve() for p in files))

    def resolve(self, file: Optional[str]) -> Path:
        if not file:
            return self.main
        path = Path(file)
        path = (path if path.is_absolute() else self.main.parent / path).resolve()
        if path not in self.allowed():
            raise Forbidden(f"{file} is not a configuration file of this project")
        return path

    def read(self, file: Optional[str] = None) -> Dict[str, Any]:
        path = self.resolve(file)
        content = path.read_bytes()
        return {
            "file": str(path),
            "format": FORMATS.get(path.suffix.lower(), "yaml"),
            "content": content.decode("utf-8"),
            "etag": etag(content),
            "files": [str(p) for p in self.allowed()],
            "writable": os.access(path, os.W_OK),
        }

    # -- validation ---------------------------------------------------------------------------
    def validate(self, content: str, file: Optional[str] = None) -> Dict[str, Any]:
        path = self.resolve(file)
        with self._lock:
            return self._validate(path, content)

    def _validate(self, path: Path, content: str) -> Dict[str, Any]:
        if path == self.main:
            # A sibling file: includes and relative paths resolve exactly as for the real one.
            candidate = path.with_name(f".qualix-web-{secrets.token_hex(4)}{path.suffix}")
            try:
                candidate.write_text(content, encoding="utf-8")
                return self.cli.check_file(candidate)
            finally:
                candidate.unlink(missing_ok=True)
        # An included file: check the main file with the candidate in place, then restore.
        original = path.read_bytes()
        try:
            _atomic_write(path, content.encode("utf-8"))
            return self.cli.check_file(self.main)
        finally:
            _atomic_write(path, original)

    # -- changes ------------------------------------------------------------------------------
    def save(
        self,
        content: str,
        expected_etag: Optional[str],
        file: Optional[str] = None,
        user: str = "?",
        message: Optional[str] = None,
    ) -> Dict[str, Any]:
        path = self.resolve(file)
        with self._lock:
            current = path.read_bytes()
            if expected_etag is not None and expected_etag != etag(current):
                raise Conflict("The file changed since it was loaded")
            check = self._validate(path, content)
            if not check.get("valid"):
                raise Invalid(check)
            data = content.encode("utf-8")
            _atomic_write(path, data)
            self.cli.invalidate()
            if self.git_commit:
                self._commit(path, user, message)
        new_etag = etag(data)
        if self.on_change:
            self.on_change(path, new_etag)
        return {"etag": new_etag, "check": check}

    def patch(
        self,
        node_path: Sequence[Any],
        value: Any,
        expected_etag: Optional[str],
        file: Optional[str] = None,
        user: str = "?",
    ) -> Dict[str, Any]:
        path = self.resolve(file)
        content = path.read_text(encoding="utf-8")
        updated = set_node(content, FORMATS.get(path.suffix.lower(), "yaml"), node_path, value)
        result = self.save(
            updated, expected_etag, file, user, f"qualix-web: set {'.'.join(map(str, node_path))}"
        )
        result["content"] = updated
        return result

    def _commit(self, path: Path, user: str, message: Optional[str]) -> None:
        directory = path.parent
        if (
            subprocess.run(
                ["git", "-C", str(directory), "rev-parse"], capture_output=True
            ).returncode
            != 0
        ):
            return
        subprocess.run(["git", "-C", str(directory), "add", "--", str(path)], capture_output=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(directory),
                "-c",
                "user.name=qualix-web",
                "-c",
                "user.email=qualix-web@localhost",
                "commit",
                "-q",
                "-m",
                message or f"qualix-web: update {path.name}",
                "-m",
                f"Changed by {user} through qualix-web",
                "--",
                str(path),
            ],
            capture_output=True,
        )


def _atomic_write(path: Path, data: bytes) -> None:
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    temporary.write_bytes(data)
    try:
        os.chmod(temporary, path.stat().st_mode & 0o777)
    except OSError:
        pass
    os.replace(temporary, path)


# -- structured edits keeping comments and layout -------------------------------------------------


def set_node(content: str, fmt: str, node_path: Sequence[Any], value: Any) -> str:
    """Set (or with ``None`` delete) one node; the rest of the document is unchanged."""
    if not node_path:
        raise ValueError("path must not be empty")
    if fmt == "yaml":
        from ruamel.yaml import YAML

        yaml = YAML(typ="rt")
        yaml.preserve_quotes = True
        yaml.width = 4096
        yaml.indent(mapping=2, sequence=4, offset=2)
        document = yaml.load(content) or {}
        _apply(document, node_path, value)
        stream = io.StringIO()
        yaml.dump(document, stream)
        return keep_layout(content, stream.getvalue())
    if fmt == "toml":
        import tomlkit

        document = tomlkit.parse(content)
        _apply(document, node_path, value)
        return tomlkit.dumps(document)
    document = json.loads(content) if content.strip() else {}
    _apply(document, node_path, value)
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def keep_layout(original: str, rendered: str) -> str:
    """``rendered`` with every line whose content did not change taken back from ``original``,
    so alignment and spacing the YAML library normalizes (``net:     {use: x}``) survive an
    edit elsewhere in the file."""
    import difflib
    import re

    def key(line: str) -> str:
        indent = len(line) - len(line.lstrip(" "))
        return " " * indent + re.sub(r"\s+", " ", line.strip())

    before, after = original.splitlines(keepends=True), rendered.splitlines(keepends=True)
    matcher = difflib.SequenceMatcher(
        a=[key(line) for line in before], b=[key(line) for line in after], autojunk=False
    )
    result: List[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        result.extend(before[i1:i2] if tag == "equal" else after[j1:j2])
    text = "".join(result)
    if rendered.endswith("\n") and not text.endswith("\n"):
        text += "\n"
    return text


def _apply(document: Any, node_path: Sequence[Any], value: Any) -> None:
    target = document
    for key in node_path[:-1]:
        if isinstance(target, list):
            target = target[int(key)]
            continue
        if (
            key not in target
            or not hasattr(target[key], "__getitem__")
            or isinstance(target[key], str)
        ):
            target[key] = {}
        target = target[key]
    last = node_path[-1]
    if isinstance(target, list):
        index = int(last)
        if value is None:
            del target[index]
        else:
            target[index] = value
    elif value is None:
        if last in target:
            del target[last]
    else:
        target[last] = value
