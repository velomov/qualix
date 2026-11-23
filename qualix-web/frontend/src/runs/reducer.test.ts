import { describe, expect, it } from "vitest";
import type { ProtocolMessage, RunDetail } from "../api/types";
import jsonl from "./__fixtures__/run.jsonl?raw";
import { initialRunState, runProgress, runReducer, type RunLiveState } from "./reducer";

const messages = jsonl
  .split("\n")
  .filter(Boolean)
  .map((l) => JSON.parse(l) as ProtocolMessage);
const runId = (messages[0] as { run_id: string }).run_id;

function detail(partial: Partial<RunDetail> = {}): RunDetail {
  return {
    run: {
      run_id: runId,
      status: "queued",
      source: "web",
      user: "ana",
      created: "2026-11-23T12:00:00Z",
      started: null,
      finished: null,
      request: null,
      selection: [],
      counts: {},
      exit_code: null,
    },
    tasks: {},
    plan: [],
    sinks: {},
    messages: [],
    ...partial,
  };
}

function replay(state: RunLiveState, list: ProtocolMessage[], firstSeq = 1): RunLiveState {
  return list.reduce((s, m, i) => runReducer(s, { type: "message", seq: firstSeq + i, message: m }), state);
}

describe("run reducer", () => {
  it("applies a whole run", () => {
    const start = initialRunState(detail());
    const s = replay(start, [{ type: "run_queued" }, ...messages]);
    expect(s.run.status).toBe("failed");
    expect(s.run.exit_code).toBe(1);
    expect(s.plan.map((t) => t.id)).toEqual(["backend:test", "firmware:build", "firmware:test", "firmware:static-analysis"]);
    expect(s.tasks["backend:test"]?.status).toBe("success");
    expect(s.tasks["backend:test"]?.ok).toBe(false);
    expect(s.tasks["backend:test"]?.gate_failures).toHaveLength(1);
    expect(s.tasks["backend:test"]?.started).not.toBeNull();
    expect(s.tasks["backend:test"]?.duration_sec).toBeCloseTo(0.696);
    expect(s.sinks.history?.status).toBe("success");
    expect(s.execute).toBe(true);
    expect(s.lastSeq).toBe(messages.length + 1);
    expect(runProgress(s)).toMatchObject({ total: 4, done: 4, running: 0 });
  });

  it("tracks intermediate states", () => {
    const start = initialRunState(detail());
    const s = replay(start, messages.slice(0, 2)); // run_started, task_started
    expect(s.run.status).toBe("running");
    expect(s.tasks["backend:test"]?.status).toBe("running");
    expect(s.tasks["firmware:build"]?.status).toBe("queued");
    expect(runProgress(s)).toMatchObject({ total: 4, done: 0, running: 1 });
  });

  it("ignores duplicates after a reconnect (ids already applied)", () => {
    const start = initialRunState(detail());
    const once = replay(start, messages);
    const twice = replay(once, messages.slice(-3), messages.length - 2);
    expect(twice).toBe(once);
  });

  it("replaces the GET snapshot by the replayed stream (no doubled counts or messages)", () => {
    const snap = initialRunState(
      detail({
        run: { ...detail().run, status: "failed", counts: { success: 4 } },
        messages: [{ time: "t", level: "info", text: "x", task: null }],
      }),
    );
    const s = replay(snap, [{ type: "run_queued" }, ...messages]);
    expect(s.run.counts).toEqual({ success: 4 });
    expect(s.messages).toHaveLength(0);
  });

  it("handles sink progress and errors, messages, and cancelled runs", () => {
    let s = initialRunState(detail());
    const base = { time: "2026-11-23T12:00:01Z", run_id: runId };
    s = replay(s, [
      { ...base, type: "run_started", protocol_version: 1, project: "p", config: "c", archive_dir: "a", log_dir: "l", jobs: 1, mode: "deps", execute: true, profiles: [], tasks: [{ id: "a:b", component: "a", name: "b", needs: [], after: [], explicit: true, reuse: false }] },
      { ...base, type: "task_started", task: "a:b" },
      { ...base, type: "sink_started", sink: "dash" },
      { ...base, type: "sink_progress", sink: "dash", message: "page 1/2" },
      { ...base, type: "sink_finished", sink: "dash", duration_sec: 0.5, error: "boom" },
      { ...base, type: "message", level: "warning", text: "careful", task: "a:b" },
      { ...base, type: "run_finished", status: "cancelled", exit_code: 130, counts: {}, message: "cancelled by ana" },
    ]);
    expect(s.sinks.dash).toEqual({ status: "error", duration_sec: 0.5, error: "boom", messages: ["page 1/2"] });
    expect(s.messages).toEqual([{ time: base.time, level: "warning", text: "careful", task: "a:b" }]);
    expect(s.tasks["a:b"]?.status).toBe("cancelled");
    expect(s.run.status).toBe("cancelled");
    expect(s.finalMessage).toBe("cancelled by ana");
  });

  it("keeps the stream state when a later GET snapshot arrives", () => {
    const s = replay(initialRunState(detail()), messages.slice(0, 2));
    const after = runReducer(s, { type: "snapshot", detail: detail({ run: { ...detail().run, status: "queued", user: "bob" } }) });
    expect(after.run.status).toBe("running");
    expect(after.run.user).toBe("bob");
    expect(after.tasks["backend:test"]?.status).toBe("running");
  });
});
