"""The only coupling with Qualix: its command line and the JSON it prints (protocol v1)."""

from __future__ import annotations

import json
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from qualix_web.settings import child_environment

SUPPORTED_PROTOCOLS = (1,)


class CLIError(RuntimeError):
    def __init__(self, message: str, exit_code: Optional[int] = None, stderr: str = "") -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.stderr = stderr


class QualixCLI:
    """Runs read commands (``--format json``) and caches their documents until a configuration
    file changes."""

    def __init__(self, command: Sequence[str], config: Path, timeout: float = 120.0) -> None:
        self.command = list(command)
        self.config = config
        self.timeout = timeout
        self._cache: Dict[Tuple, Tuple[Tuple, Dict[str, Any]]] = {}
        self._files: List[Path] = [config]
        self._lock = threading.Lock()

    def args(self, *args: str) -> List[str]:
        return [*self.command, *args, "-c", str(self.config)]

    def call(self, *args: str, accept: Sequence[int] = (0,)) -> Dict[str, Any]:
        try:
            result = subprocess.run(
                self.args(*args),
                capture_output=True,
                text=True,
                timeout=self.timeout,
                cwd=self.config.parent,
                env=child_environment(),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise CLIError(f"qualix {' '.join(args)}: {exc}") from exc
        try:
            document = json.loads(result.stdout)
        except ValueError:
            raise CLIError(
                f"qualix {' '.join(args)} exited with {result.returncode} without JSON output",
                result.returncode,
                result.stderr[-4000:],
            ) from None
        version = document.get("protocol_version")
        if version is not None and version not in SUPPORTED_PROTOCOLS:
            raise CLIError(
                f"qualix speaks protocol {version}; qualix-web supports "
                f"{', '.join(map(str, SUPPORTED_PROTOCOLS))}"
            )
        if result.returncode not in accept and document.get("kind") != "error":
            raise CLIError(
                f"qualix {' '.join(args)} failed ({result.returncode})",
                result.returncode,
                result.stderr[-4000:],
            )
        return document

    def _signature(self) -> Tuple:
        signature: List[Tuple[str, Optional[int], Optional[int]]] = []
        for path in [*self._files, self.config.parent / ".env"]:
            try:
                stat = path.stat()
                signature.append((str(path), stat.st_mtime_ns, stat.st_size))
            except OSError:
                signature.append((str(path), None, None))
        return tuple(signature)

    def cached(self, *args: str, accept: Sequence[int] = (0,)) -> Dict[str, Any]:
        key = tuple(args)
        with self._lock:
            hit = self._cache.get(key)
            signature = self._signature()
            if hit and hit[0] == signature:
                return hit[1]
        document = self.call(*args, accept=accept)
        files = document.get("config_files")
        with self._lock:
            if files:
                self._files = [Path(f) for f in files]
                signature = self._signature()
            self._cache[key] = (signature, document)
        return document

    def invalidate(self) -> None:
        with self._lock:
            self._cache.clear()

    @property
    def config_files(self) -> List[Path]:
        return list(self._files)

    # -- documents ----------------------------------------------------------------------------
    def graph(self, profiles: Sequence[str] = ()) -> Dict[str, Any]:
        return self.cached("graph", "--format", "json", *_profiles(profiles), accept=(0,))

    def check(self) -> Dict[str, Any]:
        return self.cached("check", "--format", "json", accept=(0, 1, 2))

    def check_file(self, path: Path) -> Dict[str, Any]:
        """Check another configuration file (a candidate being edited); never cached."""
        try:
            result = subprocess.run(
                [*self.command, "check", "--format", "json", "-c", str(path)],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                cwd=path.parent,
                env=child_environment(),
            )
            return json.loads(result.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            return {
                "kind": "error",
                "valid": False,
                "errors": [{"location": None, "message": f"qualix check failed: {exc}"}],
                "warnings": [],
            }

    def plugins(self) -> Dict[str, Any]:
        return self.cached("plugins", "--format", "json")

    def schema(self) -> Dict[str, Any]:
        key = ("schema",)
        with self._lock:
            hit = self._cache.get(key)
            if hit and hit[0] == self._signature():
                return hit[1]
        result = subprocess.run(
            self.args("schema"),
            capture_output=True,
            text=True,
            timeout=self.timeout,
            cwd=self.config.parent,
            env=child_environment(),
        )
        try:
            document = json.loads(result.stdout)
        except ValueError:
            raise CLIError("qualix schema failed", result.returncode, result.stderr) from None
        with self._lock:
            self._cache[key] = (self._signature(), document)
        return document

    def plan(self, run_args: Sequence[str], selectors: Sequence[str]) -> Dict[str, Any]:
        """``qualix run --dry-run --format jsonl``: the plan document, or CLIError with the
        reasons (sent as protocol messages)."""
        command = [
            *self.command,
            *run_args,
            "--dry-run",
            "--format",
            "jsonl",
            "-c",
            str(self.config),
            *(["--", *selectors] if selectors else []),
        ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                cwd=self.config.parent,
                env=child_environment(),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise CLIError(f"qualix run --dry-run: {exc}") from exc
        text = result.stdout.strip()
        try:
            document = json.loads(text)
            if isinstance(document, dict) and document.get("kind") == "plan":
                return document
        except ValueError:
            pass
        reasons = []
        for line in text.splitlines():
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if message.get("type") == "message":
                reasons.append(message.get("text", ""))
        raise CLIError(
            "\n".join(reasons) or "the plan could not be computed",
            result.returncode,
            result.stderr[-4000:],
        )

    def version(self) -> str:
        result = subprocess.run(
            [*self.command, "--version"],
            capture_output=True,
            text=True,
            timeout=30,
            env=child_environment(),
        )
        return result.stdout.strip().split()[-1] if result.returncode == 0 else "unknown"


def _profiles(profiles: Sequence[str]) -> List[str]:
    args: List[str] = []
    for profile in profiles:
        args += ["-p", profile]
    return args
