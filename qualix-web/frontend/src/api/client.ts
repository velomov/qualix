import type {
  ApiErrorBody,
  CheckDocument,
  ConfigDocument,
  ConfigSaveResult,
  FilesDocument,
  GraphDocument,
  JsonValue,
  LogChunk,
  Me,
  PlanDocument,
  PluginsDocument,
  ProjectInfo,
  RunDetail,
  RunRequest,
  RunSummary,
  SessionDocument,
  TaskDocument,
  TaskState,
  JsonSchema,
} from "./types";

export const API_BASE = "/api/v1";

export class ApiError extends Error {
  readonly status: number;
  readonly body: ApiErrorBody | null;

  constructor(status: number, message: string, body: ApiErrorBody | null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }

  get check(): CheckDocument | undefined {
    return this.body?.check;
  }
}

export function isApiError(error: unknown, status?: number): error is ApiError {
  return error instanceof ApiError && (status === undefined || error.status === status);
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return String(error);
}

type Query = Record<string, string | number | boolean | null | undefined | (string | number)[]>;

export function buildUrl(path: string, query?: Query): string {
  const params = new URLSearchParams();
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value === undefined || value === null) continue;
      if (Array.isArray(value)) value.forEach((v) => params.append(key, String(v)));
      else params.append(key, String(value));
    }
  }
  const qs = params.toString();
  return `${API_BASE}${path}${qs ? `?${qs}` : ""}`;
}

function detailText(body: ApiErrorBody | null, fallback: string): string {
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // FastAPI-style validation errors: [{loc, msg}]
    return detail
      .map((d) => (d && typeof d === "object" && !Array.isArray(d) && typeof d.msg === "string" ? d.msg : JSON.stringify(d)))
      .join("; ");
  }
  if (detail !== undefined && detail !== null) return JSON.stringify(detail);
  return fallback;
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  query?: Query;
  body?: unknown;
  signal?: AbortSignal;
}

/** Listener notified of 401 responses (session expired), so the shell can show the login page. */
let unauthorizedListener: (() => void) | null = null;
export function onUnauthorized(listener: (() => void) | null): void {
  unauthorizedListener = listener;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET") headers["X-Requested-With"] = "qualix";
  let body: string | undefined;
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }
  const response = await fetch(buildUrl(path, options.query), {
    method,
    headers,
    body,
    credentials: "same-origin",
    signal: options.signal,
  });
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
  }
  if (!response.ok) {
    const errBody = parsed && typeof parsed === "object" ? (parsed as ApiErrorBody) : null;
    if (response.status === 401 && path !== "/me" && path !== "/auth/login") unauthorizedListener?.();
    throw new ApiError(response.status, detailText(errBody, `${response.status} ${response.statusText}`), errBody);
  }
  if (parsed === null && text) throw new ApiError(response.status, "Invalid JSON response", null);
  return parsed as T;
}

const enc = encodeURIComponent;

/**
 * Task states of running/queued tasks carry only some fields (`task`, `status`, `started`, `log`):
 * fill the others so that the UI can rely on the declared type.
 */
export function normalizeTaskState(raw: Partial<TaskState> & { task: string; status: TaskState["status"] }): TaskState {
  return {
    ok: false,
    run_id: null,
    started: null,
    finished: null,
    duration_sec: null,
    exit_code: null,
    message: "",
    records: 0,
    events: 0,
    cached: false,
    reused_from: null,
    log: null,
    ...raw,
    gate_failures: Array.isArray(raw.gate_failures) ? raw.gate_failures : [],
  };
}

function normalizeStates(states: Record<string, TaskState> | undefined): Record<string, TaskState> {
  const out: Record<string, TaskState> = {};
  for (const [id, s] of Object.entries(states ?? {})) out[id] = normalizeTaskState({ ...s, task: s.task ?? id });
  return out;
}

export const api = {
  me: () => request<Me>("/me"),
  login: (username: string, password: string) =>
    request<Me>("/auth/login", { method: "POST", body: { username, password } }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),

  project: () => request<ProjectInfo>("/project"),
  graph: (profiles: string[] = []) => request<GraphDocument>("/graph", { query: { profile: profiles } }),
  task: (id: string) =>
    request<{ task: TaskDocument; history: TaskState[] }>(`/tasks/${enc(id)}`).then((d) => ({
      ...d,
      history: (d.history ?? []).map((h) => normalizeTaskState({ ...h, task: h.task ?? id })),
    })),
  check: () => request<CheckDocument>("/check"),
  plugins: () => request<PluginsDocument>("/plugins"),
  schema: () => request<JsonSchema>("/schema"),

  session: () =>
    request<SessionDocument>("/session").then((d) => ({ ...d, tasks: normalizeStates(d.tasks), active_runs: d.active_runs ?? [] })),
  runs: (limit = 50) => request<RunSummary[]>("/runs", { query: { limit } }),
  run: (id: string) =>
    request<RunDetail>(`/runs/${enc(id)}`).then((d) => ({
      ...d,
      tasks: normalizeStates(d.tasks),
      plan: d.plan ?? [],
      sinks: d.sinks ?? {},
      messages: d.messages ?? [],
    })),
  startRun: (req: RunRequest) => request<RunSummary>("/runs", { method: "POST", body: req }),
  planRun: (req: RunRequest) => request<PlanDocument>("/runs/plan", { method: "POST", body: req }),
  cancelRun: (id: string) => request<unknown>(`/runs/${enc(id)}/cancel`, { method: "POST" }),
  retryRun: (id: string) => request<RunSummary>(`/runs/${enc(id)}/retry`, { method: "POST" }),
  log: (runId: string, taskId: string, offset = 0, limit = 65536) =>
    request<LogChunk>(`/runs/${enc(runId)}/tasks/${enc(taskId)}/log`, { query: { offset, limit } }),

  config: (file?: string) => request<ConfigDocument>("/config", { query: { file } }),
  validateConfig: (content: string, file?: string) =>
    request<CheckDocument>("/config/validate", { method: "POST", body: { file, content } }),
  saveConfig: (body: { file?: string; content: string; etag: string; message?: string }) =>
    request<ConfigSaveResult>("/config", { method: "PUT", body }),
  patchConfigNode: (body: { file?: string; path: (string | number)[]; value: JsonValue; etag: string }) =>
    request<ConfigSaveResult>("/config/node", { method: "PATCH", body }),

  files: (path = "") => request<FilesDocument>("/files", { query: { path: path || undefined } }),
};

export const sseUrl = {
  global: () => buildUrl("/events"),
  run: (id: string, after?: number) => buildUrl(`/runs/${enc(id)}/events`, { after }),
  log: (runId: string, taskId: string) => buildUrl(`/runs/${enc(runId)}/tasks/${enc(taskId)}/log/stream`),
};

export function logDownloadUrl(runId: string, taskId: string, size: number): string {
  return buildUrl(`/runs/${enc(runId)}/tasks/${enc(taskId)}/log`, { offset: 0, limit: Math.max(size, 1) });
}
