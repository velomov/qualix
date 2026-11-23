import { describe, expect, it } from "vitest";
import {
  displayStatus,
  formatDuration,
  isGreen,
  runStatusInfo,
  statusInfo,
  summarize,
  taskStatusInfo,
  worstStatus,
  DISPLAY_STATUSES,
} from "./status";

describe("displayStatus", () => {
  it("maps the protocol status refined by ok", () => {
    expect(displayStatus({ status: "success", ok: true })).toBe("success");
    expect(displayStatus({ status: "success", ok: false })).toBe("gate_failed");
    expect(displayStatus({ status: "failed", ok: false })).toBe("failed");
    expect(displayStatus({ status: "failed", ok: true })).toBe("failed"); // allow_failure: still shown as failed
    expect(displayStatus({ status: "blocked", ok: false })).toBe("blocked");
    expect(displayStatus(undefined)).toBe("never");
    expect(displayStatus(null)).toBe("never");
  });

  it("is green only for success and ok", () => {
    expect(isGreen({ status: "success", ok: true })).toBe(true);
    expect(isGreen({ status: "success", ok: false })).toBe(false);
    expect(isGreen(undefined)).toBe(false);
  });
});

describe("statusInfo", () => {
  it("follows the colour rules of the API", () => {
    expect(taskStatusInfo({ status: "success", ok: true }).tone).toBe("green");
    expect(taskStatusInfo({ status: "failed", ok: false }).tone).toBe("red");
    expect(taskStatusInfo({ status: "error", ok: false }).tone).toBe("red");
    const gate = taskStatusInfo({ status: "success", ok: false });
    expect(gate.tone).toBe("red");
    expect(gate.outline).toBe(true);
    expect(taskStatusInfo({ status: "blocked", ok: false }).tone).toBe("orange");
    expect(taskStatusInfo({ status: "running", ok: false }).tone).toBe("yellow");
    for (const s of ["queued", "skipped", "cancelled"] as const) expect(taskStatusInfo({ status: s, ok: false }).tone).toBe("grey");
    expect(statusInfo("never").tone).toBe("grey");
  });

  it("has a text label for every status (never colour alone)", () => {
    for (const s of DISPLAY_STATUSES) expect(statusInfo(s).label.length).toBeGreaterThan(2);
  });

  it("maps run statuses", () => {
    expect(runStatusInfo("running").tone).toBe("yellow");
    expect(runStatusInfo("failed").tone).toBe("red");
    expect(runStatusInfo("cancelled").tone).toBe("grey");
  });
});

describe("worstStatus", () => {
  it("prefers failures over gates over blocked over running over grey over green", () => {
    expect(worstStatus(["success", "failed", "blocked"])).toBe("failed");
    expect(worstStatus(["success", "error", "failed"])).toBe("error");
    expect(worstStatus(["success", "gate_failed", "blocked"])).toBe("gate_failed");
    expect(worstStatus(["success", "blocked", "running"])).toBe("blocked");
    expect(worstStatus(["success", "running", "queued"])).toBe("running");
    expect(worstStatus(["success", "never"])).toBe("never");
    expect(worstStatus(["success", "skipped"])).toBe("success");
    expect(worstStatus([])).toBe("never");
  });
});

describe("helpers", () => {
  it("summarizes", () => {
    expect(summarize(["success", "success", "failed", "success", "success"]).text).toBe("4/5 ✓");
  });
  it("formats durations", () => {
    expect(formatDuration(null)).toBe("–");
    expect(formatDuration(0.25)).toBe("250 ms");
    expect(formatDuration(3.21)).toBe("3.2 s");
    expect(formatDuration(42)).toBe("42 s");
    expect(formatDuration(125)).toBe("2m 05s");
    expect(formatDuration(3 * 3600 + 120)).toBe("3h 02m");
  });
});
