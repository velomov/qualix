"""Ctrl+C during `qualix run`: the process stops quickly and kills the running commands."""

import os
import signal
import subprocess
import sys
import time

import pytest
import yaml

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")


def wait_for(predicate, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return False


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_sigint_kills_running_commands(tmp_path):
    pidfiles = {name: tmp_path / f"{name}.pid" for name in ("first", "second")}
    config = tmp_path / "qualix.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "project": "demo",
                "autoload_plugins": False,
                "archive_dir": "archive",
                "jobs": 2,
                "components": {
                    name: {"tasks": {"slow": {"run": f'echo $$ > "{pidfile}"; exec sleep 60'}}}
                    for name, pidfile in pidfiles.items()
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    process = subprocess.Popen(
        [sys.executable, "-m", "qualix_cli", "run", "-c", str(config), "-j", "2", "--no-cache"],
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    pids = []
    try:
        logs = tmp_path / "archive" / "logs"
        started = wait_for(
            lambda: (
                len(list(logs.glob("*/*.log"))) >= 2
                and all(p.exists() and p.read_text().strip() for p in pidfiles.values())
            ),
            10,
        )
        assert started, f"tasks did not start (exit code {process.poll()})"
        pids = [int(p.read_text()) for p in pidfiles.values()]
        assert all(alive(pid) for pid in pids)

        process.send_signal(signal.SIGINT)
        try:
            output, _ = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            pytest.fail("qualix did not exit within 10 s after SIGINT")
        assert process.returncode != 0, output
        assert process.returncode in (130, -signal.SIGINT), (process.returncode, output)
        assert wait_for(lambda: not any(alive(pid) for pid in pids), 3), (
            f"commands survived: {[pid for pid in pids if alive(pid)]}"
        )
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        for pid in pids:
            if alive(pid):
                os.kill(pid, signal.SIGKILL)
