"""The CLI protocol: 'run --format jsonl' messages and the JSON documents of read commands."""

import json
import os
import signal
import subprocess
import sys
import time

import pytest
from typer.testing import CliRunner

from qualix.engine.protocol import PROTOCOL_VERSION, ProtocolMessage, protocol_schema
from qualix_cli import app as cli
from tests.conftest import DATA, write

PLUGIN = str(DATA / "plugins" / "counting.py")
runner = CliRunner()


def invoke(*args):
    return runner.invoke(cli.app, [str(a) for a in args])


def messages(output: str):
    parsed = [json.loads(line) for line in output.splitlines() if line.strip()]
    for message in parsed:  # every line matches the published protocol
        ProtocolMessage.model_validate({"message": message})
    return parsed


@pytest.fixture
def project(workspace, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(workspace.root / "cache"))
    return workspace.config(
        {
            "plugins": [PLUGIN],
            "components": {
                "a": {
                    "tasks": {
                        "build": {"run": "echo built >> builds.txt"},
                        "test": {
                            "run": "echo ok > result.txt",
                            "needs": ["build"],
                            "parse": {"with": "count"},
                        },
                        "package": {"run": "true", "needs": ["test"]},
                        "lint": {"run": "exit 1"},
                    }
                }
            },
        }
    )


def run_jsonl(project, *args):
    result = invoke("run", "-c", project, "--format", "jsonl", *args)
    return result.exit_code, messages(result.stdout)


def test_run_stream_is_complete_and_valid(project):
    code, stream = run_jsonl(project, "--run-id", "20260101-000000-abcdef")
    assert code == 1  # a:lint fails
    types = [m["type"] for m in stream]
    assert types[0] == "run_started" and types[-1] == "run_finished"
    started = stream[0]
    assert started["protocol_version"] == PROTOCOL_VERSION
    assert started["run_id"] == "20260101-000000-abcdef"
    assert [t["id"] for t in started["tasks"]] == ["a:build", "a:test", "a:package", "a:lint"]
    finished = {m["task"]: m for m in stream if m["type"] == "task_finished"}
    assert finished["a:test"]["records"] == 1 and finished["a:test"]["ok"]
    assert finished["a:lint"]["status"] == "failed" and not finished["a:lint"]["ok"]
    for m in stream:
        if m["type"] == "task_started":
            assert m["log"].endswith(m["task"].replace(":", "__") + ".log")
    assert stream[-1]["status"] == "failed" and stream[-1]["counts"] == {"success": 3, "failed": 1}


def test_errors_are_reported_in_the_stream(workspace):
    path = workspace.config({"tasks": {"t": {"run": "true", "needs": ["nope"]}}})
    code, stream = run_jsonl(path)
    assert code == 2
    assert [m["type"] for m in stream] == ["message", "run_finished"]
    assert "unknown task 'nope'" in stream[0]["text"]
    assert stream[1]["status"] == "error" and stream[1]["exit_code"] == 2


def test_selection_modes(project):
    _code, only = run_jsonl(project, "a:test", "--no-deps")
    assert [t["id"] for t in only[0]["tasks"]] == ["a:test"]
    _code, down = run_jsonl(project, "a:build", "--downstream")
    plan = {t["id"]: t["explicit"] for t in down[0]["tasks"]}
    assert plan == {"a:build": True, "a:test": True, "a:package": True}


def test_reuse_skips_unchanged_dependencies_only(project, workspace):
    (workspace.root / "inputs.c").write_text("int a;")
    run_jsonl(project, "a:test")
    _code, stream = run_jsonl(project, "a:test", "--reuse")
    finished = {m["task"]: m for m in stream if m["type"] == "task_finished"}
    assert finished["a:build"]["reused_from"]  # dependency: reused
    assert finished["a:test"]["reused_from"] is None  # explicitly selected: runs
    assert (workspace.root / "builds.txt").read_text().count("built") == 1
    first_run = finished["a:build"]["reused_from"]
    _code, stream = run_jsonl(project, "a:test", "--reuse-from", "20000101-000000-000000")
    finished = {m["task"]: m for m in stream if m["type"] == "task_finished"}
    assert finished["a:build"]["reused_from"] is None  # not in that run
    manifest = json.loads((workspace.root / ".qualix" / "runs" / f"{first_run}.json").read_text())
    assert manifest["status"] == "success" and manifest["tasks"]["a:build"]["key"]


def test_run_manifests(project, workspace):
    run_jsonl(project, "--run-id", "20260101-000000-000001")
    manifest = json.loads(
        (workspace.root / ".qualix" / "runs" / "20260101-000000-000001.json").read_text()
    )
    assert manifest["status"] == "failed" and manifest["project"] == "demo"
    assert manifest["selection"] == ["a:build", "a:test", "a:package", "a:lint"]
    assert manifest["tasks"]["a:lint"]["status"] == "failed" and manifest["finished"]


def test_dry_run_json_plan(project):
    result = invoke("run", "-c", project, "a:test", "--dry-run", "--format", "jsonl", "--reuse")
    document = json.loads(result.stdout)
    assert document["kind"] == "plan"
    assert [(t["id"], t["reuse"]) for t in document["tasks"]] == [
        ("a:build", True),
        ("a:test", False),
    ]


def test_graph_formats(project):
    document = json.loads(invoke("graph", "-c", project).stdout)
    assert document["protocol_version"] == PROTOCOL_VERSION and document["kind"] == "graph"
    assert {"from": "a:build", "to": "a:test", "kind": "needs"} in document["edges"]
    assert {"from": "a:package", "to": "a:lint", "kind": "after"} in document["edges"]
    assert document["components"][0]["name"] == "a"
    assert document["config_files"] == [str(project.resolve())]
    task = next(t for t in document["tasks"] if t["id"] == "a:test")
    assert task["parse"] == [{"with": "count", "files": []}] and task["sources"]["needs"]
    assert "a:package" not in json.dumps(
        json.loads(invoke("graph", "a:test", "-c", project).stdout)["tasks"]
    )
    assert "n_a_build -> n_a_test;" in invoke("graph", "-c", project, "-f", "dot").stdout
    assert "n_a_package -.-> n_a_lint" in invoke("graph", "-c", project, "-f", "mermaid").stdout


def test_check_json_structured_errors(workspace):
    path = workspace.config(
        {
            "plugins": [PLUGIN],
            "tasks": {"t": {"run": "true", "parse": {"with": "count", "wrod": 1}}},
        }
    )
    result = invoke("check", "-c", path, "-f", "json")
    document = json.loads(result.stdout)
    assert result.exit_code == 1 and document["valid"] is False
    assert document["errors"][0]["location"] == "t"
    assert document["errors"][0]["field"] == "wrod"
    assert "unknown key" in document["errors"][0]["message"]
    bad = workspace.config({"tasks": {"t": {"run": "true", "timout": 1}}}, name="bad.yaml")
    document = json.loads(invoke("check", "-c", bad, "-f", "json").stdout)
    assert document["kind"] == "error"
    assert (document["errors"][0]["location"], document["errors"][0]["field"]) == ("t", "timout")
    top = write(workspace.root / "top.yaml", "project: p\nautoload_plugins: false\njbos: 2\n")
    document = json.loads(invoke("check", "-c", top, "-f", "json").stdout)
    assert document["errors"][0]["location"] == "jbos"


def test_list_show_plugins_and_schema(project):
    tasks = json.loads(invoke("list", "-c", project, "-f", "json").stdout)["tasks"]
    assert [t["id"] for t in tasks] == ["a:build", "a:test", "a:package", "a:lint"]
    shown = json.loads(invoke("show", "a:test", "-c", project, "-f", "json", "--provenance").stdout)
    assert shown["a:test"]["sources"]["parse"] == "component:a"
    plugins = json.loads(invoke("plugins", "-c", project, "-f", "json").stdout)
    count = next(p for p in plugins["parsers"] if p["name"] == "count")
    assert "word" in count["options_schema"]["properties"]
    store = next(p for p in plugins["sinks"] if p["name"] == "store")
    assert store["category"] == "publish" and store["examples"]
    schema = json.loads(invoke("schema", "--protocol").stdout)
    assert schema == json.loads(json.dumps(protocol_schema()))


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
def test_sigterm_cancels_cleanly(workspace):
    path = workspace.config({"tasks": {"slow": {"run": "echo $$ > pid; exec sleep 60"}}})
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "qualix_cli",
            "run",
            "-c",
            str(path),
            "--format",
            "jsonl",
            "--no-lock",
        ],
        stdout=subprocess.PIPE,
        text=True,
        cwd=workspace.root,
        env={**os.environ, "XDG_CACHE_HOME": str(workspace.root / "cache")},
    )
    pid_file = workspace.root / "pid"
    deadline = time.time() + 15
    while not pid_file.exists() and time.time() < deadline:
        time.sleep(0.1)
    process.send_signal(signal.SIGTERM)
    out, _ = process.communicate(timeout=15)
    assert process.returncode == 130
    assert messages(out)[-1]["status"] == "cancelled"
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)
