import type { ManifestTask, RunManifest } from "./protocol";

export type DisplayStatus =
  | "queued"
  | "running"
  | "success"
  | "gate_failed"
  | "failed"
  | "error"
  | "blocked"
  | "skipped"
  | "cancelled";

export interface TaskState {
  status: DisplayStatus;
  runId: string;
  log?: string | null;
  message?: string;
  durationSec?: number;
  exitCode?: number | null;
  gateFailures: string[];
  cached?: boolean;
  reusedFrom?: string | null;
  allowFailure?: boolean;
}

/** The status shown for a finished task: a success whose gates failed counts as gate_failed. */
export function displayStatus(status: string, ok: boolean | undefined): DisplayStatus {
  if (status === "success" && ok === false) {
    return "gate_failed";
  }
  switch (status) {
    case "success":
    case "failed":
    case "error":
    case "blocked":
    case "skipped":
    case "running":
    case "cancelled":
      return status;
    default:
      return "error";
  }
}

function fromManifest(
  runId: string,
  task: ManifestTask,
  runActive: boolean,
): TaskState | undefined {
  let status = displayStatus(task.status, task.ok);
  if (status === "running" && !runActive) {
    status = "cancelled"; // the run ended (or died) while the task was running
  }
  return {
    status,
    runId,
    log: task.log,
    message: task.message,
    durationSec: task.duration_sec,
    exitCode: task.exit_code,
    gateFailures: task.gate_failures ?? [],
    cached: task.cached,
    reusedFrom: task.reused_from,
  };
}

/**
 * The latest known state of every task across run manifests (also runs started in a terminal).
 * ``isAlive`` tells whether a manifest still marked running belongs to a live process.
 */
export function latestStates(
  manifests: RunManifest[],
  isAlive: (manifest: RunManifest) => boolean = () => true,
): Map<string, TaskState> {
  const states = new Map<string, TaskState>();
  const newestFirst = [...manifests].sort((a, b) => b.run_id.localeCompare(a.run_id));
  for (const manifest of newestFirst) {
    const active = manifest.status === "running" && isAlive(manifest);
    for (const [taskId, task] of Object.entries(manifest.tasks ?? {})) {
      if (states.has(taskId) || !task || typeof task.status !== "string") {
        continue;
      }
      const state = fromManifest(manifest.run_id, task, active);
      if (state) {
        states.set(taskId, state);
      }
    }
  }
  return states;
}

/** Task ids to run again: not passed in their latest run. */
export function failedTasks(states: Map<string, TaskState>): string[] {
  const failing: DisplayStatus[] = ["failed", "error", "blocked", "cancelled", "gate_failed"];
  return [...states.entries()]
    .filter(([, state]) => failing.includes(state.status) && !state.allowFailure)
    .map(([id]) => id)
    .sort();
}

/** The worst status of a group of tasks (a component). */
export function worstStatus(statuses: (DisplayStatus | undefined)[]): DisplayStatus | undefined {
  const order: DisplayStatus[] = [
    "running",
    "queued",
    "error",
    "failed",
    "gate_failed",
    "blocked",
    "cancelled",
    "success",
    "skipped",
  ];
  let best: DisplayStatus | undefined;
  for (const status of statuses) {
    if (status && (best === undefined || order.indexOf(status) < order.indexOf(best))) {
      best = status;
    }
  }
  return best;
}
