"""Task logs: paged reads, live tail, secret redaction."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

_SECRET_NAME = re.compile(r"(TOKEN|PASSWORD|PASSWD|SECRET|API_?KEY|PRIVATE_?KEY|CREDENTIAL)",
                          re.IGNORECASE)
MASK = "••••••"


def _dotenv_values(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        values[key.strip()] = value.strip().strip("'\"")
    return values


class Redactor:
    """Replaces secret values: every value of the project's .env, and environment variables
    whose name looks secret."""

    def __init__(self, env_files: Iterable[Path]) -> None:
        self.env_files = list(env_files)

    def secrets(self) -> List[str]:
        found = set()
        for path in self.env_files:
            found.update(v for v in _dotenv_values(path).values() if len(v) >= 6)
        found.update(v for k, v in os.environ.items() if _SECRET_NAME.search(k) and len(v) >= 6)
        return sorted(found, key=len, reverse=True)

    def __call__(self, text: str) -> str:
        for secret in self.secrets():
            text = text.replace(secret, MASK)
        return text


def safe_log_path(path: Optional[str], logs_root: Path) -> Optional[Path]:
    """The log file if it lies inside ``logs_root`` (manifests are workspace files: do not serve
    arbitrary paths written there)."""
    if not path:
        return None
    candidate = Path(path).resolve()
    try:
        candidate.relative_to(logs_root.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def read_chunk(path: Path, offset: int, limit: int, finished: bool) -> Tuple[str, int, int, bool]:
    """(text, next_offset, size, complete). While the task runs, only whole lines are returned so
    a secret is never split between two chunks."""
    size = path.stat().st_size
    offset = max(0, min(offset, size))
    with path.open("rb") as stream:
        stream.seek(offset)
        data = stream.read(max(0, min(limit, size - offset)))
    reached_end = offset + len(data) >= size
    if not (finished and reached_end):
        cut = data.rfind(b"\n")
        data = data[:cut + 1] if cut >= 0 else (data if len(data) >= limit else b"")
    next_offset = offset + len(data)
    complete = finished and next_offset >= size
    return data.decode("utf-8", errors="replace"), next_offset, size, complete
