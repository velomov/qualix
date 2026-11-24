"""The command line: every command through typer's test runner."""

import json

import pytest
from typer.testing import CliRunner

from qualix.engine.lock import DirectoryLocks
from qualix_cli import __version__
from qualix_cli import app as cli
from tests.conftest import DATA, write

PLUGIN = str(DATA / "plugins" / "counting.py")
runner = CliRunner()


class Result:
    """Exit code and output with whitespace collapsed (rich wraps long lines)."""

    def __init__(self, result):
        self.exit_code = result.exit_code
        self.output = " ".join(result.output.split())


def invoke(*args):
    return Result(runner.invoke(cli.app, [str(a) for a in args]))


@pytest.fixture
def project(workspace, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(workspace.root / "cache"))
    (workspace.root / "libs" / "a").mkdir(parents=True)
    return workspace.config(
        {
            "plugins": [PLUGIN],
            "sinks": {"history": {"use": "store", "target": "history.json"}},
            "components": {
                "a": {
                    "path": "libs/a",
                    "tasks": {
                        "test": {
                            "run": "echo ok > result.txt",
                            "parse": {"with": "count"},
                            "tags": ["t"],
                        },
                        "fail": {"run": "exit 1"},
                    },
                }
            },
        }
    )


def test_version_and_help():
    assert invoke("--version").output.strip().startswith(f"qualix {__version__} (qualix-core ")
    assert "run" in invoke("--help").output


def test_check_show_list_and_plugins(project):
    result = invoke("check", "-c", project)
    assert result.exit_code == 0, result.output
    assert "1 component(s), 2 task(s), 1 sink(s)" in result.output
    result = invoke("check", "-c", project, "--connect")
    assert result.exit_code == 0 and "empty (created on first run)" in result.output
    shown = json.loads(invoke("show", "a:test", "-c", project, "--json").output)
    assert shown["a:test"]["cwd"] == str(project.parent / "libs" / "a")
    listing = invoke("list", "-c", project, "-t", "t").output
    assert "a:test" in listing and "a:fail" not in listing
    plugins = invoke("plugins", "-c", project).output
    assert "count" in plugins and "recorder" in plugins and "store" in plugins


def test_check_reports_errors(workspace):
    path = workspace.config(
        {
            "plugins": [PLUGIN],
            "sinks": {"history": {"use": "store"}},
            "gates": [{"report_type": "unit_test", "metric": "tests.failed"}],
            "tasks": {
                "t": {"run": "true", "parse": {"with": "count", "wrod": "x"}},
                "u": {"run": "true", "parse": {"with": "nope"}},
            },
        }
    )
    result = invoke("check", "-c", path)
    assert result.exit_code == 1
    for expected in ("wrod: unknown key", "Unknown parser 'nope'", "sinks.history", "set min, max"):
        assert expected in result.output


def test_run_selection_failures_and_dry_run(project):
    result = invoke("run", "a:test", "-c", project)
    assert result.exit_code == 0, result.output
    assert "1 records → 1 event(s)" in result.output
    result = invoke("run", "-c", project)
    assert result.exit_code == 1 and "qualix run a:fail" in result.output
    result = invoke("run", "--dry-run", "-c", project)
    assert result.exit_code == 0 and "echo ok > result.txt" in result.output
    result = invoke("run", "nothing", "-c", project)
    assert result.exit_code == 2 and "No task matches" in result.output


def test_run_refuses_directories_used_by_another_run(project):
    with DirectoryLocks([project.parent / "libs" / "a"], "other run") as lock:
        lock.acquire()
        result = invoke("run", "a:test", "-c", project)
        assert result.exit_code == 2 and "in use by another qualix run" in result.output
        assert invoke("run", "a:test", "-c", project, "--no-lock").exit_code == 0


def test_parse_and_publish(project):
    (project.parent / "libs" / "a" / "result.txt").write_text("ok ok")
    result = invoke("parse", "a:test", "-c", project)
    assert result.exit_code == 0 and "2 records" in result.output
    result = invoke("publish", "-c", project)
    assert result.exit_code == 0 and "Publishing history" in result.output


def test_gate_failure_fails_the_run(workspace, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(workspace.root / "cache"))
    path = workspace.config(
        {
            "plugins": [PLUGIN],
            "gates": [{"report_type": "unit_test", "metric": "tests.failed", "max": 0}],
            "tasks": {"test": {"run": "echo bad > result.txt", "parse": {"with": "count"}}},
        }
    )
    result = invoke("run", "-c", path)
    assert result.exit_code == 1
    assert "gate unit_test.tests.failed: 1 > max 0" in result.output
    assert "1 with failed gates" in result.output


def test_init_creates_valid_files(workspace, monkeypatch):
    monkeypatch.chdir(workspace.root)
    for name in ("qualix.yaml", "other.toml", "third.json"):
        assert invoke("init", name).exit_code == 0
        assert invoke("check", "-c", name).exit_code == 0
    assert invoke("init", "qualix.yaml").exit_code == 1  # no overwrite
    assert invoke("check").exit_code == 0  # found in the current directory


def test_convert_round_trip_and_optimize(workspace):
    source = write(
        workspace.root / "qualix.yaml",
        """
$schema: qualix.schema.json
project: demo
autoload_plugins: false
templates:
  t:
    tasks:
      build: {run: "make"}
      lint: {run: "make lint"}
components:
  a:
    use: t
    tasks:
      lint: null
""",
    )
    previous = source
    for name in ("out.toml", "out.json", "back.yaml"):
        target = workspace.root / name
        result = invoke("convert", previous, "-o", target)
        assert result.exit_code == 0, result.output
        assert "Check it with" in result.output
        previous = target
    assert invoke("show", "*", "-c", previous, "--json").output.count('"a:') == 1
    assert '"$schema": "qualix.schema.json"' in (workspace.root / "out.json").read_text()
    assert "--force" in invoke("convert", source, "-o", workspace.root / "out.toml").output
    assert invoke("convert", source, "-o", source).exit_code == 1
    result = invoke("convert", source, "-o", workspace.root / "opt.yaml", "--optimize")
    assert result.exit_code == 0, result.output


def test_migrate_previous_format(workspace):
    legacy = {
        "repository": "old",
        "subprojects": {
            "lib": {
                "name": "lib",
                "actions": [
                    {
                        "name": "lib-tests",
                        "extension": "junit:parse",
                        "config": {
                            "command": "make test",
                            "working_directory": "/src/lib",
                            "output_directory": "/src/lib/out",
                            "report_pattern": "*.xml",
                            "append_report_file": str(workspace.root / "history.json"),
                        },
                    }
                ],
            }
        },
    }
    source = workspace.root / "qualix.json"
    source.write_text(json.dumps(legacy))
    result = invoke("migrate", source, "-o", workspace.root / "qualix.yaml")
    assert result.exit_code == 0, result.output
    assert invoke("check", "-c", workspace.root / "qualix.yaml").exit_code == 0
    # running the old file directly still works (converted in memory, with a warning)
    result = invoke("list", "-c", source)
    assert "previous format" in result.output and "lib:tests" in result.output


def test_schema_commands(project, tmp_path):
    result = invoke("schema", "-c", project, "-o", tmp_path / "s.json")
    assert result.exit_code == 0
    schema = json.loads((tmp_path / "s.json").read_text())
    assert schema["title"] == "Qualix configuration"
    events = json.loads(invoke("schema", "--events").output)
    assert "report_type" in events["properties"]


def test_validate_is_a_deprecated_alias(project):
    assert invoke("validate", "-c", project).exit_code == 0
