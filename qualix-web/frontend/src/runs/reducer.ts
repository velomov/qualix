/** Applies protocol messages (the run's SSE stream) to a run state. Pure, unit tested. */
import type {
  PlannedTask,
  ProtocolMessage,
  RunDetail,
  RunMessage,
  RunStatus,
  RunSummary,
  SinkState,
  TaskState,
  TaskStatus,
} from "../api/types";

export interface RunLiveState {
  run: RunSummary;
  plan: PlannedTask[];
  tasks: Record<string, TaskState>;
  sinks: Record<string, SinkState>;
  messages: RunMessage[];
  /** last SSE id applied (events with an id ≤ this are duplicates after a reconnect) */
  lastSeq: number | null;
  /** the stream has delivered its first message (the GET snapshot was replaced) */
  streaming: boolean;
  /** `run_started.execute` false: parse only */
  execute: boolean | null;
  /** final message of the run */
  finalMessage: string;
}

export type RunAction =
  | { type: "snapshot"; detail: RunDetail }
  | { type: "message"; seq: number | null; message: ProtocolMessage }
  | { type: "summary"; run: RunSummary };

export function initialRunState(detail: RunDetail): RunLiveState {
  return {
    run: detail.run,
    plan: detail.plan ?? [],
    tasks: detail.tasks ?? {},
    sinks: detail.sinks ?? {},
    messages: detail.messages ?? [],
    lastSeq: null,
    streaming: false,
    execute: null,
    finalMessage: "",
  };
}

function emptyTask(id: string, runId: string, status: TaskStatus): TaskState {
  return {
    task: id,
    status,
    ok: false,
    run_id: runId,
    started: null,
    finished: null,
    duration_sec: null,
    exit_code: null,
    message: "",
    records: 0,
    events: 0,
    gate_failures: [],
    cached: false,
    reused_from: null,
    log: null,
  };
}

/** Replace the GET snapshot by what the stream replays from its beginning. */
function resetForStream(state: RunLiveState): RunLiveState {
  return { ...state, tasks: {}, sinks: {}, messages: [], plan: state.plan, streaming: true, run: { ...state.run, counts: {} } };
}

export function applyMessage(state: RunLiveState, message: ProtocolMessage): RunLiveState {
  const runId = state.run.run_id;
  switch (message.type) {
    case "run_queued":
      return { ...state, run: { ...state.run, status: "queued" } };
    case "run_started": {
      const tasks = { ...state.tasks };
      for (const t of message.tasks) if (!tasks[t.id]) tasks[t.id] = emptyTask(t.id, runId, "queued");
      return {
        ...state,
        plan: message.tasks,
        tasks,
        execute: message.execute,
        run: { ...state.run, status: "running", started: state.run.started ?? message.time },
      };
    }
    case "task_started": {
      const prev = state.tasks[message.task] ?? emptyTask(message.task, runId, "running");
      return {
        ...state,
        tasks: {
          ...state.tasks,
          [message.task]: { ...prev, status: "running", started: message.time, finished: null, log: message.log ?? prev.log },
        },
      };
    }
    case "task_finished": {
      const prev = state.tasks[message.task] ?? emptyTask(message.task, runId, message.status);
      const next: TaskState = {
        ...prev,
        task: message.task,
        status: message.status,
        ok: message.ok,
        run_id: runId,
        finished: message.time,
        duration_sec: message.duration_sec,
        exit_code: message.exit_code,
        message: message.message,
        records: message.records,
        events: message.events,
        gate_failures: message.gate_failures ?? [],
        cached: message.cached,
        reused_from: message.reused_from,
        log: message.log ?? prev.log,
        allow_failure: message.allow_failure,
      };
      const counts = { ...state.run.counts };
      if (prev.status !== "queued" && prev.status !== "running" && counts[prev.status]) {
        counts[prev.status] = (counts[prev.status] ?? 1) - 1;
      }
      counts[message.status] = (counts[message.status] ?? 0) + 1;
      return { ...state, tasks: { ...state.tasks, [message.task]: next }, run: { ...state.run, counts } };
    }
    case "sink_started":
      return {
        ...state,
        sinks: { ...state.sinks, [message.sink]: { status: "running", duration_sec: null, error: null, messages: [] } },
      };
    case "sink_progress": {
      const prev = state.sinks[message.sink] ?? { status: "running", duration_sec: null, error: null, messages: [] };
      return { ...state, sinks: { ...state.sinks, [message.sink]: { ...prev, messages: [...prev.messages, message.message] } } };
    }
    case "sink_finished": {
      const prev = state.sinks[message.sink] ?? { status: "running", duration_sec: null, error: null, messages: [] };
      return {
        ...state,
        sinks: {
          ...state.sinks,
          [message.sink]: { ...prev, status: message.error ? "error" : "success", duration_sec: message.duration_sec, error: message.error },
        },
      };
    }
    case "message":
      return {
        ...state,
        messages: [...state.messages, { time: message.time, level: message.level, text: message.text, task: message.task ?? null }],
      };
    case "run_finished": {
      // tasks still queued/running when the run ends (cancelled) are shown as cancelled
      const tasks = { ...state.tasks };
      for (const [id, t] of Object.entries(tasks)) {
        if (t.status === "queued" || t.status === "running") tasks[id] = { ...t, status: "cancelled" };
      }
      const status: RunStatus = message.status;
      return {
        ...state,
        tasks,
        finalMessage: message.message,
        run: { ...state.run, status, exit_code: message.exit_code, counts: message.counts, finished: message.time },
      };
    }
    default:
      return state;
  }
}

export function runReducer(state: RunLiveState, action: RunAction): RunLiveState {
  switch (action.type) {
    case "snapshot":
      // a fresh GET does not override what the stream already delivered
      return state.streaming ? { ...state, run: { ...state.run, ...action.detail.run, status: state.run.status } } : initialRunState(action.detail);
    case "summary":
      return { ...state, run: { ...state.run, ...action.run } };
    case "message": {
      if (action.seq !== null && state.lastSeq !== null && action.seq <= state.lastSeq) return state;
      let base = state;
      if (!state.streaming) {
        // the stream replays the whole run: start again from it, keeping the plan for display
        base = resetForStream(state);
      }
      const next = applyMessage(base, action.message);
      return { ...next, lastSeq: action.seq ?? state.lastSeq };
    }
    default:
      return state;
  }
}

export interface RunProgress {
  total: number;
  done: number;
  running: number;
  byStatus: Partial<Record<string, number>>;
}

export function runProgress(state: Pick<RunLiveState, "plan" | "tasks">): RunProgress {
  const ids = state.plan.length ? state.plan.map((t) => t.id) : Object.keys(state.tasks);
  const byStatus: Partial<Record<string, number>> = {};
  let done = 0;
  let running = 0;
  for (const id of ids) {
    const t = state.tasks[id];
    const s = t ? (t.status === "success" && !t.ok ? "gate_failed" : t.status) : "queued";
    byStatus[s] = (byStatus[s] ?? 0) + 1;
    if (s === "running") running += 1;
    else if (s !== "queued") done += 1;
  }
  return { total: ids.length, done, running, byStatus };
}
