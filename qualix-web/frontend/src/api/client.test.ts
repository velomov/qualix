import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, buildUrl } from "./client";
import { applyRunEvent, applyTaskEvent, upsertRun } from "./queries";
import type { RunSummary, SessionDocument, TaskEventData } from "./types";

function mockFetch(status: number, body: unknown) {
  const fn = vi.fn(async () => new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => vi.unstubAllGlobals());

describe("api client", () => {
  it("builds URLs with repeated parameters", () => {
    expect(buildUrl("/graph", { profile: ["ci", "nightly"] })).toBe("/api/v1/graph?profile=ci&profile=nightly");
    expect(buildUrl("/config", { file: undefined })).toBe("/api/v1/config");
  });

  it("sends cookies, and the CSRF header on non-GET requests only", async () => {
    const fn = mockFetch(200, { user: "a" });
    await api.me();
    const [, getInit] = fn.mock.calls[0] as unknown as [string, RequestInit];
    expect(getInit.credentials).toBe("same-origin");
    expect((getInit.headers as Record<string, string>)["X-Requested-With"]).toBeUndefined();

    mockFetch(202, { run_id: "r" });
    const post = vi.mocked(fetch);
    await api.cancelRun("r:1");
    const [url, init] = post.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/v1/runs/r%3A1/cancel");
    expect(init.method).toBe("POST");
    expect((init.headers as Record<string, string>)["X-Requested-With"]).toBe("qualix");
  });

  it("encodes task ids", async () => {
    const fn = mockFetch(200, { task: {}, history: [] });
    await api.task("net:test");
    expect(fn.mock.calls[0]?.[0 as never]).toBe("/api/v1/tasks/net%3Atest");
  });

  it("raises ApiError with detail and check", async () => {
    mockFetch(422, { detail: "invalid", check: { valid: false, errors: [], warnings: [] } });
    const err = await api.saveConfig({ content: "", etag: "x" }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(422);
    expect((err as ApiError).message).toBe("invalid");
    expect((err as ApiError).check?.valid).toBe(false);
  });

  it("handles 204", async () => {
    mockFetch(204, undefined);
    await expect(api.logout()).resolves.toBeUndefined();
  });
});

describe("cache updates from the global stream", () => {
  const run = (id: string, status: RunSummary["status"]): RunSummary => ({
    run_id: id,
    status,
    source: "web",
    user: null,
    created: null,
    started: null,
    finished: null,
    request: null,
    selection: [],
    counts: {},
    exit_code: null,
  });
  it("upserts runs, newest first", () => {
    const list = [run("a", "success")];
    expect(upsertRun(list, run("b", "queued"))?.map((r) => r.run_id)).toEqual(["b", "a"]);
    expect(upsertRun(list, run("a", "failed"))?.[0]?.status).toBe("failed");
    expect(upsertRun(undefined, run("a", "failed"))).toBeUndefined();
  });
  it("tracks active runs and task states", () => {
    const s: SessionDocument = { tasks: {}, active_runs: [] };
    const s2 = applyRunEvent(s, run("a", "running"));
    expect(s2?.active_runs).toEqual(["a"]);
    expect(applyRunEvent(s2, run("a", "success"))?.active_runs).toEqual([]);
    const ev = { task: "x:y", status: "running", ok: false, run_id: "a" } as TaskEventData;
    expect(applyTaskEvent(s, ev)?.tasks["x:y"]?.status).toBe("running");
  });
});
