"""Read endpoints, runs, live events, logs, cancellation, retry, CLI runs."""

import json
import os
import subprocess
import sys

from tests.conftest import HEADERS, make_client, sse_events, start, wait_for, wait_run


def test_project_graph_plugins_check_schema(client):
    project = client.get("/api/v1/project").json()
    assert project["project"] == "webdemo" and project["versions"]["protocol"] == 1
    graph = client.get("/api/v1/graph").json()
    assert {"from": "lib:build", "to": "lib:test", "kind": "needs"} in graph["edges"]
    assert [c["name"] for c in graph["components"]] == ["lib", "app"]
    task = client.get("/api/v1/tasks/lib:test").json()
    assert task["task"]["parse"][0]["with"] == "junit" and task["history"] == []
    assert client.get("/api/v1/tasks/nope:x").status_code == 404
    assert client.get("/api/v1/check").json()["valid"] is True
    plugins = client.get("/api/v1/plugins").json()
    assert any(p["name"] == "junit" for p in plugins["parsers"])
    assert client.get("/api/v1/schema").json()["title"] == "Qualix configuration"


def test_plan_and_request_validation(client):
    plan = client.post(
        "/api/v1/runs/plan", headers=HEADERS, json={"selectors": ["lib:test"], "reuse": True}
    ).json()
    assert [(t["id"], t["reuse"]) for t in plan["tasks"]] == [
        ("lib:build", True),
        ("lib:test", False),
    ]
    response = client.post("/api/v1/runs/plan", headers=HEADERS, json={"selectors": ["nope"]})
    assert response.status_code == 422 and "No task matches" in response.json()["detail"]
    for body in (
        {"selectors": ["--no-lock"]},
        {"reuse": "../x"},
        {"mode": "everything"},
        {"extra": 1},
    ):
        assert client.post("/api/v1/runs", headers=HEADERS, json=body).status_code == 422


def test_run_lifecycle_events_logs_and_session(client):
    run_id = start(client, selectors=["lib:test"])
    detail = wait_run(client, run_id)
    assert detail["run"]["status"] == "success" and detail["run"]["source"] == "web"
    assert {k: v["status"] for k, v in detail["tasks"].items()} == {
        "lib:build": "success",
        "lib:test": "success",
    }
    assert detail["tasks"]["lib:test"]["records"] == 1
    assert detail["sinks"]["history"]["status"] == "success"
    # the event stream replays everything for a finished run, ids increasing from 1
    with client.stream("GET", f"/api/v1/runs/{run_id}/events") as response:
        events = sse_events(response)
    assert [e["event"] for e in events][:2] == ["run_queued", "run_started"]
    assert events[-1]["event"] == "run_finished"
    assert [int(e["id"]) for e in events] == list(range(1, len(events) + 1))
    with client.stream(
        "GET", f"/api/v1/runs/{run_id}/events", headers={"Last-Event-ID": str(len(events) - 1)}
    ) as response:
        assert [e["event"] for e in sse_events(response)] == ["run_finished"]
    # logs are redacted (the token comes from the project's .env)
    log = client.get(f"/api/v1/runs/{run_id}/tasks/lib:build/log").json()
    assert "building" in log["text"] and "supersecret-value" not in log["text"]
    assert "••••••" in log["text"] and log["complete"]
    partial = client.get(f"/api/v1/runs/{run_id}/tasks/lib:build/log?offset=2&limit=5").json()
    assert partial["offset"] == 2 and partial["next_offset"] <= 7
    with client.stream("GET", f"/api/v1/runs/{run_id}/tasks/lib:build/log/stream") as response:
        streamed = sse_events(response)
    assert streamed[-1]["event"] == "end" and "building" in streamed[0]["data"]["text"]
    session = client.get("/api/v1/session").json()
    assert session["tasks"]["lib:test"]["run_id"] == run_id and session["active_runs"] == []
    history = client.get("/api/v1/tasks/lib:test").json()["history"]
    assert history[0]["run_id"] == run_id


def test_reuse_retry_and_failures(client):
    first = start(client, selectors=["lib:test"])
    wait_run(client, first)
    second = start(client, selectors=["lib:test"], reuse=True)
    detail = wait_run(client, second)
    assert detail["tasks"]["lib:build"]["reused_from"] == first
    failing = start(client, selectors=["app:broken"])
    detail = wait_run(client, failing)
    assert detail["run"]["status"] == "failed" and detail["tasks"]["app:broken"]["exit_code"] == 3
    response = client.post(f"/api/v1/runs/{failing}/retry", headers=HEADERS)
    assert response.status_code == 202
    assert response.json()["request"]["selectors"] == ["app:broken"]
    assert response.json()["request"]["reuse"] == failing
    assert client.post(f"/api/v1/runs/{first}/retry", headers=HEADERS).status_code == 409


def test_cancel_kills_the_commands(client, project):
    run_id = start(client, selectors=["app:slow"])
    pid_file = project.parent / "slow.pid"
    wait_for(pid_file.exists)
    pid = int(pid_file.read_text())
    assert client.get("/api/v1/session").json()["tasks"]["app:slow"]["status"] == "running"
    assert client.post(f"/api/v1/runs/{run_id}/cancel", headers=HEADERS).status_code == 202
    detail = wait_run(client, run_id)
    assert detail["run"]["status"] == "cancelled" and detail["run"]["exit_code"] == 130
    wait_for(lambda: not _alive(pid))
    assert client.post(f"/api/v1/runs/{run_id}/cancel", headers=HEADERS).status_code == 409


def test_queue_limits_and_cancelling_queued_runs(project):
    client, _settings = make_client(project, max_concurrent_runs=1, max_queued_runs=1)
    with client:
        running = start(client, selectors=["app:slow"])
        queued = start(client, selectors=["lib:build"])
        assert client.post("/api/v1/runs", headers=HEADERS, json={}).status_code == 429
        assert client.get(f"/api/v1/runs/{queued}").json()["run"]["status"] == "queued"
        client.post(f"/api/v1/runs/{queued}/cancel", headers=HEADERS)
        assert wait_run(client, queued)["run"]["status"] == "cancelled"
        client.post(f"/api/v1/runs/{running}/cancel", headers=HEADERS)
        wait_run(client, running)


def test_runs_started_from_a_terminal_are_listed(client, project):
    subprocess.run(
        [
            sys.executable,
            "-m",
            "qualix_cli",
            "run",
            "lib:build",
            "-c",
            str(project),
            "--run-id",
            "20000101-000000-cli000",
            "--no-sinks",
        ],
        check=True,
        capture_output=True,
        cwd=project.parent,
        env=os.environ,
    )
    runs = client.get("/api/v1/runs").json()
    cli_run = next(r for r in runs if r["run_id"] == "20000101-000000-cli000")
    assert cli_run["source"] == "cli" and cli_run["status"] == "success"
    detail = client.get("/api/v1/runs/20000101-000000-cli000").json()
    assert detail["tasks"]["lib:build"]["status"] == "success"
    log = client.get("/api/v1/runs/20000101-000000-cli000/tasks/lib:build/log")
    assert log.status_code == 200
    assert client.get("/api/v1/runs/20000101-000000-cli000/events").status_code == 404


def test_logs_outside_the_archive_are_not_served(client, project):
    subprocess.run(
        [
            sys.executable,
            "-m",
            "qualix_cli",
            "run",
            "lib:build",
            "-c",
            str(project),
            "--run-id",
            "20000101-000000-evil00",
            "--no-sinks",
        ],
        check=True,
        capture_output=True,
        cwd=project.parent,
    )
    manifest = project.parent / ".qualix" / "runs" / "20000101-000000-evil00.json"
    data = json.loads(manifest.read_text())
    data["tasks"]["lib:build"]["log"] = "/etc/passwd"
    manifest.write_text(json.dumps(data))
    response = client.get("/api/v1/runs/20000101-000000-evil00/tasks/lib:build/log")
    assert response.status_code == 404


def test_global_events_and_restart_recovery(project):
    client, _settings = make_client(project)
    with client:
        run_id = start(client, selectors=["lib:build"])
        wait_run(client, run_id)
    # a new server process reloads the web runs from the state directory
    again, _settings = make_client(project)
    with again:
        assert again.get(f"/api/v1/runs/{run_id}").json()["run"]["status"] == "success"
        assert again.get("/api/v1/runs").json()[0]["user"] == "local"


def test_operations_endpoints(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").json()["status"] == "ready"
    run_id = start(client, selectors=["lib:build"])
    wait_run(client, run_id)
    wait_for(
        lambda: (
            'qualix_web_runs_total{status="success"} 1' in client.get("/metrics").text
            and "qualix_web_runs_active 0" in client.get("/metrics").text
        )
    )
    assert "qualix_web_http_requests_total" in client.get("/metrics").text


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True
