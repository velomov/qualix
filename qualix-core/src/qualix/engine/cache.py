"""Skip commands whose inputs did not change since their last success (``cache: true``).

The fingerprint covers the fully resolved task (command, environment, parse settings...) and
either the ``inputs`` files (path, size, modification time) or, without ``inputs``, the git state
of the working directory (HEAD plus uncommitted changes below it). Reports are still parsed and
published on a hit, so dashboards keep a data point for every run.
"""

from __future__ import annotations

import glob
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Optional

from qualix.engine.config import Task


def _git_state(directory: Path) -> Optional[str]:
    def git(*args: str) -> Optional[str]:
        try:
            result = subprocess.run(["git", "-C", str(directory), *args], capture_output=True,
                                    text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return result.stdout if result.returncode == 0 else None

    head = git("rev-parse", "HEAD")
    if head is None:
        return None
    changes = git("diff", "HEAD", "--", ".") or ""
    untracked = git("ls-files", "--others", "--exclude-standard", "--", ".") or ""
    return head + changes + untracked


def fingerprint(task: Task) -> Optional[str]:
    """None when changes cannot be detected (no inputs and not in a git work tree)."""
    digest = hashlib.sha256()
    digest.update(json.dumps(task.spec.model_dump(mode="json", by_alias=True),
                             sort_keys=True).encode())
    digest.update(str(task.cwd).encode())
    if task.spec.inputs:
        for pattern in task.spec.inputs:
            full = Path(pattern) if Path(pattern).is_absolute() else task.cwd / pattern
            for match in sorted(glob.glob(str(full), recursive=True)):
                path = Path(match)
                if path.is_file():
                    stat = path.stat()
                    digest.update(f"{match}\0{stat.st_size}\0{stat.st_mtime_ns}\n".encode())
        return digest.hexdigest()
    state = _git_state(task.cwd)
    if state is None:
        return None
    digest.update(state.encode())
    return digest.hexdigest()


class TaskCache:
    def __init__(self, archive_dir: Path) -> None:
        self.directory = archive_dir / "cache"

    def _path(self, task: Task) -> Path:
        return self.directory / (task.id.replace(":", "__").replace("/", "_") + ".json")

    def hit(self, task: Task, key: Optional[str]) -> bool:
        if key is None:
            return False
        try:
            return json.loads(self._path(task).read_text(encoding="utf-8")).get("key") == key
        except (OSError, ValueError):
            return False

    def store(self, task: Task, key: Optional[str]) -> None:
        if key is None:
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        self._path(task).write_text(json.dumps({"key": key}), encoding="utf-8")


def definition_hash(task: Task) -> str:
    digest = hashlib.sha256()
    digest.update(json.dumps(task.spec.model_dump(mode="json", by_alias=True),
                             sort_keys=True).encode())
    digest.update(str(task.cwd).encode())
    return digest.hexdigest()


def reuse_key(task: Task) -> str:
    """Identity of a task's result for ``--reuse``: its fingerprint (definition plus inputs or
    git state) or, when changes cannot be detected, its definition only (prefix ``def:``)."""
    return fingerprint(task) or "def:" + definition_hash(task)
