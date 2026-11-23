"""Capture the git revision of the source tree an action runs against."""

import subprocess
from pathlib import Path
from typing import Any, Dict, Optional


def _git(directory: Path, *args: str) -> Optional[str]:
    try:
        result = subprocess.run(
            ["git", "-C", str(directory), *args],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def git_toplevel(directory: str) -> Optional[str]:
    """Root of the git work tree containing ``directory``, or None outside a work tree."""
    path = Path(directory)
    if not path.is_dir():
        return None
    return _git(path, "rev-parse", "--show-toplevel") or None


def collect_git_info(directory: str) -> Optional[Dict[str, Any]]:
    """Return branch/commit information for ``directory``, or None if it is not in a git work tree.

    ``dirty`` only considers tracked files, so untracked build output does not mark every run dirty.
    ``branch`` is None when HEAD is detached (typical in CI checkouts).
    """
    path = Path(directory)
    if not path.is_dir():
        return None
    commit = _git(path, "rev-parse", "HEAD")
    if not commit:
        return None
    branch = _git(path, "rev-parse", "--abbrev-ref", "HEAD")
    status = _git(path, "status", "--porcelain", "--untracked-files=no")
    return {
        "branch": None if branch in (None, "", "HEAD") else branch,
        "commit": commit,
        "describe": _git(path, "describe", "--tags", "--always", "--dirty"),
        "commit_date": _git(path, "show", "-s", "--format=%cI", "HEAD"),
        "dirty": bool(status) if status is not None else None,
    }
