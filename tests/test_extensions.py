"""Regression tests for the extensions bundled with Qualix."""

import importlib

import pytest
from typer.testing import CliRunner

from qualix import cli
from qualix.plugins.base import ExtensionRegistry


@pytest.mark.parametrize(
    "module_name, extension_name, action_names",
    [
        ("qualix_junit", "junit", {"parse", "run", "validate"}),
        ("qualix_gcov", "gcov", {"parse", "generate", "report"}),
        ("qualix_custom", "custom", {"shell", "python", "docker"}),
        ("qualix_confluence", "confluence", {"publish"}),
        ("qualix_cppcheck", "cppcheck", {"parse"}),
        ("qualix_lizard", "lizard", {"analyze"}),
    ],
)
def test_bundled_extension_registration(module_name, extension_name, action_names):
    module = importlib.import_module(module_name)
    registry = ExtensionRegistry()

    module.setup(registry)

    assert registry.list_extensions() == [extension_name]
    assert set(registry.list_actions()) == {
        f"{extension_name}:{action}" for action in action_names
    }


def test_list_plugins_includes_bundled_extensions(monkeypatch):
    registry = ExtensionRegistry()
    monkeypatch.setattr(cli, "get_extension_registry", lambda: registry)

    result = CliRunner().invoke(cli.app, ["list-plugins"])

    assert result.exit_code == 0, result.output
    assert "not found" not in result.output
    assert "No extensions registered" not in result.output
    assert set(registry.list_extensions()) == {
        "junit", "gcov", "custom", "confluence", "cppcheck", "lizard"
    }
    for action in registry.list_actions():
        assert action in result.output
