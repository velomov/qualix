"""Shell selection and command construction of tasks (qualix.engine.config)."""

import pytest

from qualix.engine import config as cfg
from qualix.engine.config import ConfigError, TaskSpec, _build_task, _system_shell, shell_prefix


@pytest.mark.parametrize(
    "shell, expected",
    [
        (None, None),
        ("bash", ["bash", "-c"]),
        ("sh", ["sh", "-c"]),
        ("zsh", ["zsh", "-c"]),
        ("/usr/bin/bash", ["/usr/bin/bash", "-c"]),
        ("pwsh", ["pwsh", "-Command"]),
        ("powershell", ["powershell", "-Command"]),
        ("PowerShell.exe", ["PowerShell.exe", "-Command"]),
        ("cmd", ["cmd", "/c"]),
        ("cmd.exe", ["cmd.exe", "/c"]),
        ("bash -euo pipefail -c", ["bash", "-euo", "pipefail", "-c"]),
        (["bash", "-euo", "pipefail", "-c"], ["bash", "-euo", "pipefail", "-c"]),
    ],
)
def test_shell_prefix(shell, expected):
    assert shell_prefix(shell) == expected


def test_shell_prefix_list_is_copied():
    prefix = ["bash", "-c"]
    result = shell_prefix(prefix)
    result.append("x")
    assert prefix == ["bash", "-c"]


def test_system_shell_posix(monkeypatch):
    monkeypatch.setattr(cfg.os, "name", "posix")
    assert _system_shell() == ["/bin/sh", "-c"]


def test_system_shell_windows(monkeypatch):
    monkeypatch.setattr(cfg.os, "name", "nt")
    monkeypatch.setenv("COMSPEC", r"C:\Windows\System32\cmd.exe")
    assert _system_shell() == [r"C:\Windows\System32\cmd.exe", "/c"]
    monkeypatch.delenv("COMSPEC")
    assert _system_shell() == ["cmd.exe", "/c"]


def build(tmp_path, **spec):
    return _build_task("c:t", "t", "c", TaskSpec(**spec), tmp_path, tmp_path / "out")


def test_run_string_uses_system_shell(tmp_path):
    task = build(tmp_path, run="make all && make test")
    assert task.command == [_system_shell() + ["make all && make test"]]
    assert task.shell_commands == ["make all && make test"]
    assert task.cwd == tmp_path
    assert (task.id, task.name, task.component) == ("c:t", "t", "c")


def test_run_list_gives_one_command_per_entry(tmp_path):
    task = build(tmp_path, run=["cmake -S . -B build", "  ", "cmake --build build"], shell="bash")
    assert task.command == [
        ["bash", "-c", "cmake -S . -B build"],
        ["bash", "-c", "cmake --build build"],
    ]
    assert task.shell_commands == ["cmake -S . -B build", "cmake --build build"]


def test_shell_override_full_prefix(tmp_path):
    task = build(tmp_path, run="echo hi", shell=["bash", "-euo", "pipefail", "-c"])
    assert task.command == [["bash", "-euo", "pipefail", "-c", "echo hi"]]


def test_shell_override_pwsh(tmp_path):
    task = build(tmp_path, run="Get-ChildItem", shell="pwsh")
    assert task.command == [["pwsh", "-Command", "Get-ChildItem"]]


def test_argv_runs_without_shell(tmp_path):
    task = build(tmp_path, argv=["python", "-c", "print('a b')"], cwd="sub")
    assert task.command == [["python", "-c", "print('a b')"]]
    assert task.shell_commands == ["python -c 'print('\"'\"'a b'\"'\"')'"]
    assert task.cwd == (tmp_path / "sub").resolve()


def test_run_and_argv_together_is_an_error(tmp_path):
    with pytest.raises(ConfigError, match="either 'run' or 'argv'"):
        build(tmp_path, run="echo", argv=["echo"])


def test_nothing_to_do_is_an_error(tmp_path):
    with pytest.raises(ConfigError, match="nothing to do"):
        build(tmp_path)
    with pytest.raises(ConfigError, match="nothing to do"):
        build(tmp_path, run=["", "  "])
