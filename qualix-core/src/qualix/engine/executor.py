"""The only place where qualix starts processes."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Union

_running: set[subprocess.Popen] = set()
_running_lock = threading.Lock()


def kill_all() -> None:
    """Kill every command still running (Ctrl+C on the run)."""
    with _running_lock:
        processes = list(_running)
    for process in processes:
        _kill(process)


@dataclass
class ExecResult:
    status: str  # success | failed | timeout | error
    exit_code: Optional[int] = None
    duration_sec: float = 0.0
    message: str = ""
    tail: List[str] = field(default_factory=list)


def execute(
    commands: Sequence[List[str]],
    cwd: Path,
    env: Mapping[str, str],
    timeout: Optional[float],
    log_path: Path,
    ok_exit_codes: Union[Sequence[int], str] = (0,),
    tail_lines: int = 40,
    labels: Sequence[str] = (),
) -> ExecResult:
    """Run ``commands`` in sequence (stopping at the first failure), stdout+stderr to
    ``log_path``. ``timeout`` covers all of them; on expiry the whole process group is killed."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if not cwd.is_dir():
        return ExecResult("error", message=f"Working directory not found: {cwd}")
    environment: Dict[str, str] = {**os.environ, **env}
    started = time.monotonic()
    result = ExecResult("success", exit_code=0)
    with log_path.open("w", encoding="utf-8", errors="replace") as log:
        for index, argv in enumerate(commands):
            log.write(f"$ {labels[index] if index < len(labels) else ' '.join(argv)}\n")
            log.flush()
            remaining = None if timeout is None else timeout - (time.monotonic() - started)
            if remaining is not None and remaining <= 0:
                result = ExecResult("timeout", message=f"Timed out after {timeout:g}s")
                break
            try:
                process = subprocess.Popen(
                    argv,
                    cwd=cwd,
                    env=environment,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    start_new_session=(os.name != "nt"),
                )
            except OSError as exc:
                result = ExecResult("error", message=f"Cannot start {argv[0]}: {exc}")
                break
            with _running_lock:
                _running.add(process)
            try:
                code = process.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                _kill(process)
                result = ExecResult("timeout", message=f"Timed out after {timeout:g}s")
                break
            except BaseException:  # Ctrl+C: do not leave the tool running
                _kill(process)
                raise
            finally:
                with _running_lock:
                    _running.discard(process)
            accepted = ok_exit_codes == "any" or code in ok_exit_codes
            result = ExecResult("success" if accepted else "failed", exit_code=code)
            if code and accepted:
                result.message = f"exit code {code} accepted"
            if result.status != "success":
                result.message = f"Exit code {code}"
                break
    result.duration_sec = round(time.monotonic() - started, 3)
    result.tail = _tail(log_path, tail_lines)
    return result


def _kill(process: subprocess.Popen) -> None:
    try:
        if os.name != "nt":
            os.killpg(process.pid, signal.SIGKILL)
        else:  # pragma: no cover
            process.kill()
    except (ProcessLookupError, PermissionError):
        pass
    process.wait()


def _tail(path: Path, lines: int) -> List[str]:
    with path.open("r", encoding="utf-8", errors="replace") as stream:
        return [line.rstrip("\n") for line in deque(stream, maxlen=lines)]
