import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { LineSplitter, parseLine } from "../src/jsonl";
import type { RunManifest } from "../src/protocol";
import { displayStatus, failedTasks, latestStates, worstStatus } from "../src/status";

function manifest(runId: string, status: string, tasks: RunManifest["tasks"]): RunManifest {
  return { run_id: runId, project: "demo", config: "qualix.yaml", status, started: "", finished: null, selection: [], tasks };
}

describe("displayStatus", () => {
  it("tells a failed gate from a success", () => {
    assert.equal(displayStatus("success", true), "success");
    assert.equal(displayStatus("success", false), "gate_failed");
    assert.equal(displayStatus("blocked", false), "blocked");
    assert.equal(displayStatus("something-new", undefined), "error");
  });
});

describe("latestStates", () => {
  const older = manifest("20261130-100000-aaaaaa", "failed", {
    "core:build": { status: "success", ok: true, duration_sec: 2 },
    "core:test": { status: "failed", ok: false, log: "/logs/old/core__test.log" },
  });
  const newer = manifest("20261130-110000-bbbbbb", "running", {
    "core:test": { status: "running", log: "/logs/new/core__test.log" },
  });

  it("takes each task from its newest run", () => {
    const states = latestStates([older, newer]);
    assert.equal(states.get("core:build")?.status, "success");
    assert.equal(states.get("core:test")?.status, "running");
    assert.equal(states.get("core:test")?.log, "/logs/new/core__test.log");
  });

  it("shows a task of a dead run as cancelled", () => {
    const states = latestStates([newer, older], () => false);
    assert.equal(states.get("core:test")?.status, "cancelled");
  });

  it("lists tasks to retry", () => {
    const states = latestStates([older]);
    assert.deepEqual(failedTasks(states), ["core:test"]);
  });
});

describe("worstStatus", () => {
  it("shows running first, then failures", () => {
    assert.equal(worstStatus(["success", "failed", undefined]), "failed");
    assert.equal(worstStatus(["failed", "running"]), "running");
    assert.equal(worstStatus([undefined]), undefined);
  });
});

describe("jsonl", () => {
  it("splits chunks into lines", () => {
    const lines = new LineSplitter();
    assert.deepEqual(lines.push('{"type":"a"}\n{"ty'), ['{"type":"a"}']);
    assert.deepEqual(lines.push('pe":"b"}\r\n\n'), ['{"type":"b"}']);
    assert.deepEqual(lines.push("tail"), []);
    assert.deepEqual(lines.flush(), ["tail"]);
  });

  it("turns non-protocol output into a warning", () => {
    assert.equal(parseLine('{"type":"run_finished","status":"success"}', "r").type, "run_finished");
    const text = parseLine("Traceback (most recent call last):", "r1");
    assert.equal(text.type, "message");
    assert.equal(text.run_id, "r1");
    assert.equal(text.text, "Traceback (most recent call last):");
  });
});
