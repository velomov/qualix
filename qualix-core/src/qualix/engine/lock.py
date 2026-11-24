"""Cross-process locks on the directories tasks run in.

Two qualix runs building in the same directory (``cmake --build --clean-first``, report files
overwritten...) corrupt each other's results. Every run locks the working directories of the
tasks it executes, in a fixed order (no deadlock); a second run waits or stops with a message
naming the owner.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Callable, Iterable, List, Optional

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows: locking is skipped
    fcntl = None  # type: ignore[assignment]


class LockError(RuntimeError):
    pass


def lock_directory() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "qualix" / "locks"


class DirectoryLocks:
    def __init__(self, directories: Iterable[Path], owner: str) -> None:
        self.directories = sorted({str(Path(d).resolve()) for d in directories})
        self.owner = owner
        self._handles: List = []

    def acquire(self, wait: bool = False, notify: Callable[[str], None] = lambda m: None) -> None:
        if fcntl is None:
            return
        root = lock_directory()
        root.mkdir(parents=True, exist_ok=True)
        try:
            for directory in self.directories:
                path = root / (hashlib.sha1(directory.encode()).hexdigest() + ".lock")
                handle = open(path, "a+", encoding="utf-8")
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    owner = _read_owner(path)
                    if not wait:
                        handle.close()
                        raise LockError(
                            f"{directory} is in use by another qualix run ({owner}). "
                            "Wait for it, or use --wait / --no-lock."
                        ) from None
                    notify(f"waiting for {directory} ({owner})")
                    fcntl.flock(handle, fcntl.LOCK_EX)
                handle.seek(0)
                handle.truncate()
                handle.write(
                    json.dumps(
                        {
                            "pid": os.getpid(),
                            "owner": self.owner,
                            "directory": directory,
                            "since": time.time(),
                        }
                    )
                )
                handle.flush()
                self._handles.append(handle)
        except BaseException:
            self.release()
            raise

    def release(self) -> None:
        for handle in self._handles:
            try:
                handle.seek(0)
                handle.truncate()
                fcntl.flock(handle, fcntl.LOCK_UN)
            finally:
                handle.close()
        self._handles = []

    def __enter__(self) -> DirectoryLocks:
        return self

    def __exit__(self, *exc) -> None:
        self.release()


def _read_owner(path: Path) -> str:
    try:
        info = json.loads(path.read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        info = {}
    if not info:
        return "unknown owner"
    since = time.strftime("%H:%M:%S", time.localtime(info.get("since", 0)))
    return f"pid {info.get('pid')}, {info.get('owner')}, since {since}"


def held_by(directory: Path) -> Optional[str]:
    """Owner of ``directory``'s lock, or None (used by tests and diagnostics)."""
    path = lock_directory() / (
        hashlib.sha1(str(directory.resolve()).encode()).hexdigest() + ".lock"
    )
    return _read_owner(path) if path.exists() and path.read_text(encoding="utf-8") else None
