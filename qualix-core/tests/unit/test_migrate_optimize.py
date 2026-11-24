"""Migration from the previous format, format conversion, optimization and schemas."""

import json
from pathlib import Path

import pytest
import yaml

from qualix.engine.config import load_project, validate_spec
from qualix.engine.migrate import dump, migrate, read_legacy
from qualix.engine.optimize import optimize_config
from qualix.engine.plugins import load_plugins
from qualix.engine.schema import build_schema, event_schema
from tests.conftest import DATA, write


def legacy(tmp_path):
    return {
        "repository": "repo",
        "extensions": ["qualix_custom", "qualix_junit"],
        "subprojects": {
            name: {
                "name": name,
                "actions": [
                    {
                        "name": f"{name}-build",
                        "extension": "custom:shell",
                        "config": {"command": "make", "working_directory": f"/src/libs/{name}"},
                    },
                    {
                        "name": f"{name}-tests",
                        "extension": "junit:parse",
                        "depends": [f"{name}-build"],
                        "config": {
                            "command": "make test",
                            "working_directory": f"/src/libs/{name}",
                            "output_directory": f"/src/libs/{name}/out",
                            "report_pattern": "*.xml",
                            "append_report_file": str(tmp_path / "events.json"),
                        },
                    },
                ],
            }
            for name in ("liba", "libb")
        },
    }


def test_migrate_previous_format(tmp_path):
    result, _notes = migrate(legacy(tmp_path), {}, tmp_path)
    assert result["plugins"] == ["qualix_junit"]
    assert result["vars"] == {"root": "/src/libs"}
    assert result["sinks"]["history"] == {"use": "store", "target": "events.json"}
    assert result["components"]["liba"] == {"path": "${root}/liba", "use": ["build", "tests"]}
    test = result["templates"]["tests"]["tasks"]["tests"]
    assert test["parse"] == {"with": "junit", "files": "out/*.xml"}
    assert test["needs"] == ["build"] and test["ok_exit_codes"] == "any"
    assert test["metadata"] == {"module": "${component.name}-tests"}  # history stays continuous
    path = tmp_path / "qualix.json"
    path.write_text(json.dumps({**result, "autoload_plugins": False, "plugins": []}))
    project = load_project(path)
    assert project.tasks["libb:tests"].metadata["module"] == "libb-tests"


def test_python_settings_feed_the_confluence_sink(tmp_path, monkeypatch):
    write(
        tmp_path / "conf.py",
        """
import os
confluence_server_url = "https://example.atlassian.net/wiki"
confluence_space_key = "QA"
confluence_api_token = os.getenv("TOKEN")
_private = 1
""",
    )
    data = {
        "repository": "r",
        "extension_config_file": "conf.py",
        "subprojects": {
            "c": {
                "name": "c",
                "actions": [
                    {
                        "name": "publish",
                        "extension": "confluence:publish",
                        "config": {"parent_page_id": "1", "project": "r", "report_file": "h.json"},
                    }
                ],
            }
        },
    }
    write(tmp_path / "qualix.json", json.dumps(data))
    loaded, settings = read_legacy(tmp_path / "qualix.json")
    assert settings["confluence_space_key"] == "QA" and "_private" not in settings
    result, notes = migrate(loaded, settings, tmp_path)
    sink = result["sinks"]["confluence"]
    assert sink["server_url"] == "https://example.atlassian.net/wiki"
    assert sink["space_key"] == "QA" and "api_token" not in sink  # never written to the file
    assert any("CONFLUENCE_API_TOKEN" in note for note in notes)


def test_read_legacy_rejects_missing_python_file(tmp_path):
    write(
        tmp_path / "qualix.json", json.dumps({"repository": "r", "extension_config_file": "x.py"})
    )
    with pytest.raises(ValueError, match="not a Python file"):
        read_legacy(tmp_path / "qualix.json")


@pytest.mark.parametrize("suffix", [".toml", ".yaml", ".json"])
def test_dump_round_trips(tmp_path, suffix):
    data = {"project": "p", "components": {"a": {"tasks": {"x": None, "y": {"run": "make"}}}}}
    path = tmp_path / f"out{suffix}"
    path.write_text(dump(data, path))
    loaded = load_project(path)
    assert list(loaded.tasks) == ["a:y"]


def test_optimizer_factors_near_identical_tasks(tmp_path):
    components = {}
    for name, extra, build in (
        ("a", "", "build"),
        ("b", "", "build"),
        ("c", " --timeout 300", "build/qualix"),
    ):
        components[name] = {
            "path": f"libs/{name}",
            "tasks": {
                "build": {"run": f"cmake -B {build}", "tags": ["build", "lib"]},
                "test": {
                    "run": f"ctest --test-dir {build}{extra} --output-junit "
                    f"${{config_dir}}/reports/{name}/junit.xml",
                    "needs": ["build"],
                    "tags": ["test", "lib"],
                    "parse": {
                        "with": "junit",
                        "files": f"${{config_dir}}/reports/{name}/junit.xml",
                    },
                },
            },
        }
    data = {"project": "p", "autoload_plugins": False, "components": components}
    path = tmp_path / "qualix.yaml"
    path.write_text(yaml.safe_dump(data))
    optimized, notes = optimize_config(data, path)
    assert any("${out}" in note for note in notes)
    assert set(optimized["templates"]) == {"build", "test"}
    test_template = optimized["templates"]["test"]
    assert "${out}/junit.xml" in test_template["tasks"]["test"]["run"]
    assert optimized["components"]["a"]["tags"] == ["lib"]  # shared tags moved up
    assert optimized["components"]["c"]["vars"]  # its differences are variables
    assert "vars" not in optimized["components"]["a"]
    out = tmp_path / "optimized.yaml"
    out.write_text(dump(optimized, out))
    before, after = load_project(path), load_project(out)
    assert after.tasks["c:test"].shell_commands == [
        "ctest --test-dir build/qualix --timeout 300 --output-junit "
        f"{tmp_path}/.qualix/out/c/test/junit.xml"
    ]
    assert before.tasks["a:build"].shell_commands == after.tasks["a:build"].shell_commands
    assert sorted(after.tasks["c:test"].tags) == ["lib", "test"]


def test_optimizer_leaves_files_with_includes_alone(tmp_path):
    data = {"project": "p", "include": ["x/*.yaml"]}
    assert optimize_config(data, tmp_path / "q.yaml")[0] is data


def test_configuration_schema_contains_plugin_options():
    app = load_plugins([str(DATA / "plugins" / "counting.py")], autoload=False)
    schema = build_schema(app)
    variants = schema["$defs"]["ParseSpec"]["anyOf"]
    count = next(v for v in variants if v["properties"]["with"] == {"const": "count"})
    assert "word" in count["properties"] and count["additionalProperties"] is False
    sinks = schema["$defs"]["SinkSpec"]["anyOf"]
    assert any(v.get("properties", {}).get("use") == {"const": "store"} for v in sinks)
    assert validate_spec({"project": "p", "$schema": "x.json"}, Path("qualix.yaml"))


def test_event_schema_documents_the_envelope():
    schema = event_schema()
    for field in (
        "event_id",
        "timestamp",
        "project",
        "component",
        "module",
        "report_type",
        "tool",
        "schema_version",
        "data",
    ):
        assert field in schema["required"]
    assert {"task", "run_id", "git", "raw_reports", "metrics"} <= set(schema["properties"])


def test_configuration_schema_validates_real_files_and_catches_typos():
    jsonschema = pytest.importorskip("jsonschema")
    import yaml

    app = load_plugins([str(DATA / "plugins" / "counting.py")], autoload=False)
    validator = jsonschema.Draft202012Validator(build_schema(app))
    jsonschema.Draft202012Validator.check_schema(validator.schema)
    config = yaml.safe_load("""
project: p
defaults: {timeout: 5m}
templates:
  t:
    tasks:
      test: {run: make test, parse: {with: count, files: out.txt, required: false, word: ok}}
components:
  a: {use: t, tasks: {test: {timeout: 1h}, lint: null}}
""")
    assert list(validator.iter_errors(config)) == []
    config["templates"]["t"]["tasks"]["test"]["parse"]["wrod"] = "ok"
    assert list(validator.iter_errors(config))
