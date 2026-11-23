"""Explicit Python extension defaults and environment loading."""

import json

import pytest
from qualix_confluence import ConfluencePublishAction
from typer.testing import CliRunner

from qualix import cli
from qualix.core.runner import ActionRunner
from qualix.plugins.base import ExtensionRegistry
from qualix.utils.utils import load_config, load_repository_config, save_config


def write_config(tmp_path, python_source, **updates):
    (tmp_path / "qualix_conf.py").write_text(python_source)
    config = {
        "repository": "demo",
        "extension_config_file": "qualix_conf.py",
        "actions": [
            {
                "name": "publish",
                "extension": "confluence:publish",
                "config": {"page_title": "JSON title"},
            }
        ],
        **updates,
    }
    path = tmp_path / "qualix.json"
    path.write_text(json.dumps(config))
    return path


def test_explicit_config_relative_to_json_and_merge_precedence(tmp_path, monkeypatch):
    path = write_config(
        tmp_path,
        """
confluence_server_url = "https://example.org/wiki"
confluence_page_title = "Python"
confluence_space_key = "QA"
unrelated_setting = "provided to every extension"
""",
        subprojects={
            "reports": {
                "name": "reports",
                "actions": [
                    {
                        "name": "second",
                        "extension": "confluence:publish",
                        "config": {},
                    }
                ],
            }
        },
    )
    monkeypatch.chdir(tmp_path.parent)
    loaded = load_repository_config(str(path))
    for action, title in (
        (loaded.actions[0], "JSON title"),
        (loaded.subprojects["reports"].actions[0], "Python"),
    ):
        plugin = ConfluencePublishAction(
            action.name,
            {
                "report_file": "reports.json",
                "project": "demo",
                "parent_page_id": "123",
                **action.config,
            },
        )
        plugin.extension_settings = action._extension_settings
        assert plugin.resolved_config().page_title == title
        assert plugin.resolved_config().space_key == "QA"
        assert plugin.extension_settings["unrelated_setting"] == "provided to every extension"
    assert loaded.actions[0].config == {"page_title": "JSON title"}
    assert "server_url" not in json.loads(path.read_text())["actions"][0]["config"]


def test_no_automatic_python_execution(tmp_path):
    path = write_config(tmp_path, "raise RuntimeError('must not execute')")
    raw = json.loads(path.read_text())
    del raw["extension_config_file"]
    path.write_text(json.dumps(raw))
    assert load_config(str(path)) == raw


@pytest.mark.parametrize(
    "source",
    [
        "extension_config = []",
        "extension_config = {'x': 1}",
        "extension_config = {1: {}}",
        "extension_config = {'x': {1: 2}}",
    ],
)
def test_legacy_dictionary_requires_migration(tmp_path, source):
    path = write_config(tmp_path, source)
    with pytest.raises(ValueError, match="plain variables"):
        load_config(str(path))


def test_missing_python_file_fails(tmp_path):
    path = write_config(tmp_path, "", extension_config_file="missing.py")
    with pytest.raises(ValueError, match="not a Python file"):
        load_config(str(path))


def test_python_exception_not_silently_ignored(tmp_path):
    path = write_config(tmp_path, "raise RuntimeError('broken configuration')")
    with pytest.raises(RuntimeError, match="broken configuration"):
        load_config(str(path))


def test_dotenv_loading_relative_path_and_environment_precedence(tmp_path, monkeypatch):
    monkeypatch.delenv("QUALIX_TEST_USER", raising=False)
    monkeypatch.setenv("QUALIX_TEST_TOKEN", "environment-test-value")
    (tmp_path / ".env").write_text(
        "QUALIX_TEST_USER=dotenv-test-user\nQUALIX_TEST_TOKEN=dotenv-test-value\n"
    )
    path = write_config(
        tmp_path,
        """
import os
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent / ".env", override=False)
confluence_server_user = os.getenv("QUALIX_TEST_USER")
confluence_api_token = os.getenv("QUALIX_TEST_TOKEN")
""",
    )
    # Track values introduced by dotenv so monkeypatch restores the test environment.
    monkeypatch.setenv("QUALIX_TEST_USER", "")
    monkeypatch.delenv("QUALIX_TEST_USER")
    monkeypatch.chdir(tmp_path.parent)
    action = load_repository_config(str(path)).actions[0]
    assert action._extension_settings["confluence_server_user"] == "dotenv-test-user"
    assert action._extension_settings["confluence_api_token"] == "environment-test-value"
    assert "os" not in action._extension_settings
    assert "Path" not in action._extension_settings


def test_cli_validate_and_run_resolve_shared_settings(tmp_path):
    report = tmp_path / "reports.json"
    report.write_text(json.dumps({"schema_version": "2.0", "project": "demo", "reports": []}))
    path = write_config(
        tmp_path,
        f"""
confluence_report_file = {str(report)!r}
confluence_project = "demo"
confluence_server_url = "https://example.org/wiki"
confluence_space_key = "QA"
confluence_parent_page_id = "123"
confluence_output_directory = {str(tmp_path / "python-preview")!r}
confluence_components = ["controller"]
confluence_preview = True
""",
        extensions=["qualix_confluence"],
        database={"type": "sqlite", "connection_string": "sqlite:///:memory:"},
    )
    result = CliRunner().invoke(cli.app, ["validate", "--config", str(path)])
    assert result.exit_code == 0, result.output
    result = CliRunner().invoke(cli.app, ["run", "--config", str(path)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "python-preview/summary.storage.xml").is_file()


def test_cli_validation_reports_python_error(tmp_path):
    path = write_config(tmp_path, "raise RuntimeError('invalid shared configuration')")
    result = CliRunner().invoke(cli.app, ["validate", "--config", str(path)])
    assert result.exit_code == 1
    assert "invalid shared configuration" in result.output


def test_cli_native_failure_does_not_add_empty_error_message(tmp_path, monkeypatch):
    monkeypatch.delenv("CONFLUENCE_USER", raising=False)
    report = tmp_path / "reports.json"
    report.write_text(json.dumps({"schema_version": "2.0", "project": "demo", "reports": []}))
    path = write_config(
        tmp_path,
        f"""
confluence_report_file = {str(report)!r}
confluence_project = "demo"
confluence_components = ["controller"]
confluence_server_url = "https://example.org/wiki"
confluence_space_key = "QA"
confluence_parent_page_id = "123"
confluence_output_directory = {str(tmp_path / 'output')!r}
""",
        extensions=["qualix_confluence"],
        database={"type": "sqlite", "connection_string": "sqlite:///:memory:"},
    )
    result = CliRunner().invoke(cli.app, ["run", "--config", str(path)])
    assert result.exit_code == 1, result.output
    assert "Set CONFLUENCE_USER" in result.output
    assert "\nError: \n" not in result.output


def test_shared_namespace_reaches_other_extensions_without_json_leaks(tmp_path):
    path = write_config(
        tmp_path,
        """
custom_setting = "custom value"
confluence_api_token = "fake-test-token"
""",
    )
    repository = load_repository_config(str(path))
    received = {}
    from qualix.plugins.base import Extension

    class OtherExtension(Extension):
        plugin_type = "confluence:publish"

        def validate_config(self):
            return True

        def execute(self, working_dir, output_dir):
            return {"status": "success"}

        def parse_results(self, output_dir):
            received.update(self.extension_settings)
            return []

    registry = ExtensionRegistry()
    registry.register_action("confluence", "publish", OtherExtension)
    runner = ActionRunner()
    runner.registry = registry
    assert runner.run_action(repository.actions[0], "demo")["status"] == "success"
    assert received["custom_setting"] == "custom value"
    assert received["confluence_api_token"] == "fake-test-token"
    assert "fake-test-token" not in repository.model_dump_json()
    assert "fake-test-token" not in repr(repository)
    output = tmp_path / "saved.json"
    save_config(str(output), load_config(str(path)))
    assert "fake-test-token" not in output.read_text()
    with pytest.raises(TypeError):
        repository.actions[0]._extension_settings["custom_setting"] = "changed"


def test_empty_python_config_is_valid(tmp_path):
    path = write_config(tmp_path, "")
    assert not load_repository_config(str(path)).actions[0]._extension_settings
