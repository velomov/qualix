import type { RunStatus, TaskState, TaskStatus } from "../api/types";

/** What the UI shows for a task: the protocol status refined by `ok` (gate failures). */
export type DisplayStatus =
  | "success"
  | "gate_failed"
  | "failed"
  | "error"
  | "running"
  | "blocked"
  | "queued"
  | "skipped"
  | "cancelled"
  | "never";

/** Colour family: green, red, orange, yellow, grey. */
export type Tone = "green" | "red" | "orange" | "yellow" | "grey";

export interface StatusInfo {
  status: DisplayStatus;
  label: string;
  tone: Tone;
  /** Mantine colour name */
  color: string;
  /** Severity for "worst of": higher is worse / more urgent. */
  rank: number;
  /** Outline instead of a filled colour (gate failure) */
  outline: boolean;
}

const INFO: Record<DisplayStatus, Omit<StatusInfo, "status">> = {
  error: { label: "Error", tone: "red", color: "red", rank: 9, outline: false },
  failed: { label: "Failed", tone: "red", color: "red", rank: 8, outline: false },
  gate_failed: { label: "Gate failed", tone: "red", color: "red", rank: 7, outline: true },
  blocked: { label: "Blocked", tone: "orange", color: "orange", rank: 6, outline: false },
  running: { label: "Running", tone: "yellow", color: "yellow", rank: 5, outline: false },
  queued: { label: "Queued", tone: "grey", color: "gray", rank: 4, outline: false },
  cancelled: { label: "Cancelled", tone: "grey", color: "gray", rank: 3, outline: false },
  never: { label: "Not run", tone: "grey", color: "gray", rank: 2, outline: false },
  success: { label: "Success", tone: "green", color: "green", rank: 1, outline: false },
  skipped: { label: "Skipped", tone: "grey", color: "gray", rank: 0, outline: false },
};

export const DISPLAY_STATUSES = Object.keys(INFO) as DisplayStatus[];

export function displayStatus(state: Pick<TaskState, "status" | "ok"> | null | undefined): DisplayStatus {
  if (!state) return "never";
  const status: TaskStatus = state.status;
  if (status === "success") return state.ok === false ? "gate_failed" : "success";
  return status;
}

export function statusInfo(status: DisplayStatus): StatusInfo {
  return { status, ...INFO[status] };
}

export function taskStatusInfo(state: Pick<TaskState, "status" | "ok"> | null | undefined): StatusInfo {
  return statusInfo(displayStatus(state));
}

/** A task is green when it succeeded and is ok. */
export function isGreen(state: Pick<TaskState, "status" | "ok"> | null | undefined): boolean {
  return displayStatus(state) === "success";
}

export function isRed(status: DisplayStatus): boolean {
  return INFO[status].tone === "red";
}

export function isFinished(status: DisplayStatus): boolean {
  return status !== "running" && status !== "queued" && status !== "never";
}

/** The worst status of a set (e.g. a collapsed component); `never` for an empty set. */
export function worstStatus(statuses: Iterable<DisplayStatus>): DisplayStatus {
  let worst: DisplayStatus | null = null;
  for (const s of statuses) {
    if (worst === null || INFO[s].rank > INFO[worst].rank) worst = s;
  }
  return worst ?? "never";
}

export function runStatusInfo(status: RunStatus): StatusInfo {
  return statusInfo(status);
}

export function isRunActive(status: RunStatus): boolean {
  return status === "queued" || status === "running";
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "–";
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`;
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 1 : 0)} s`;
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  if (m < 60) return `${m}m ${s.toString().padStart(2, "0")}s`;
  const h = Math.floor(m / 60);
  return `${h}h ${(m % 60).toString().padStart(2, "0")}m`;
}

export function secondsBetween(start: string | null | undefined, end: string | null | undefined, now = Date.now()): number | null {
  if (!start) return null;
  const a = Date.parse(start);
  const b = end ? Date.parse(end) : now;
  if (Number.isNaN(a) || Number.isNaN(b)) return null;
  return Math.max(0, (b - a) / 1000);
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const today = new Date();
  const sameDay = d.toDateString() === today.toDateString();
  return sameDay
    ? d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" })
    : d.toLocaleString(undefined, { dateStyle: "short", timeStyle: "medium" });
}

/** Counts like {success: 3, failed: 1} → "3/4 ✓" summary for a component header. */
export function summarize(statuses: DisplayStatus[]): { green: number; total: number; text: string } {
  const green = statuses.filter((s) => s === "success").length;
  return { green, total: statuses.length, text: `${green}/${statuses.length} ✓` };
}
