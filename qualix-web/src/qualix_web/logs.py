"""Task logs: paged reads, live tail, secret redaction."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

_SECRET_NAME = re.compile(
    r"(TOKEN|PASSWORD|PASSWD|SECRET|API_?KEY|PRIVATE_?KEY|CREDENTIAL)", re.IGNORECASE
)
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
        value = value.strip()
        if value[:1] in ("'", '"'):
            value = value[1:].split(value[0], 1)[0]
        else:
            value = re.split(r"\s#", value, maxsplit=1)[0].rstrip()  # an inline comment
        values[key.strip()] = value
    return values


class Redactor:
    """Replaces secret values: every value of the project's .env, and environment variables
    whose name looks secret."""

    def __init__(self, env_files: Iterable[Path]) -> None:
        self.env_files = list(env_files)

    def secrets(self) -> List[str]:
        found: Set[str] = set()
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


def _mask(raw: bytes, secrets: Iterable[bytes], start: int, end: int) -> bytes:
    """``raw[start:end]`` with every secret of ``raw`` masked, also those cut by the bounds."""
    spans: List[Tuple[int, int]] = []
    for secret in secrets:
        found = raw.find(secret)
        while found >= 0:
            spans.append((found, found + len(secret)))
            found = raw.find(secret, found + 1)
    result, position = [], start
    covered = 0  # end of the last masked span: overlapping secrets share one mask
    for first, last in sorted(spans):
        if last <= start or first >= end:
            continue
        if first >= covered:
            result += [raw[position:first], MASK.encode()]
        covered = max(covered, last)
        position = max(position, covered)
    result.append(raw[position:end])
    return b"".join(result)


def read_chunk(
    path: Path, offset: int, limit: int, finished: bool, secrets: Iterable[str] = ()
) -> Tuple[str, int, int, bool]:
    """(text, next_offset, size, complete), with ``secrets`` masked. The caller chooses the bounds,
    so secrets are searched in the file around them: asking for a few bytes at a time does not
    reveal one. While the task runs, only whole lines are returned (or full chunks whose
    surroundings are already written)."""
    needles = [secret.encode("utf-8", "surrogateescape") for secret in secrets if secret]
    margin = max((len(needle) for needle in needles), default=1) - 1
    size = path.stat().st_size
    offset = max(0, min(offset, size))
    before = min(offset, margin)
    wanted = max(0, min(limit, size - offset))
    with path.open("rb") as stream:
        stream.seek(offset - before)
        raw = stream.read(before + wanted + margin)
    length = min(wanted, len(raw) - before)
    if not (finished and offset + length >= size):
        cut = raw.rfind(b"\n", before, before + length)
        if cut >= 0:
            length = cut + 1 - before
        elif length < limit or (not finished and offset + length + margin > size):
            length = 0
    next_offset = offset + length
    complete = finished and next_offset >= size
    text = _mask(raw, needles, before, before + length).decode("utf-8", errors="replace")
    return text, next_offset, size, complete
