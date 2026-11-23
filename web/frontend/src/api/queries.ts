import { useQuery, type QueryClient } from "@tanstack/react-query";
import { api, isApiError, normalizeTaskState } from "./client";
import type { RunSummary, SessionDocument, TaskEventData } from "./types";

export const keys = {
  me: ["me"] as const,
  project: ["project"] as const,
  graph: (profiles: string[]) => ["graph", ...profiles] as const,
  graphAll: ["graph"] as const,
  task: (id: string) => ["task", id] as const,
  check: ["check"] as const,
  plugins: ["plugins"] as const,
  schema: ["schema"] as const,
  session: ["session"] as const,
  runs: ["runs"] as const,
  run: (id: string) => ["run", id] as const,
  config: (file?: string) => ["config", file ?? ""] as const,
  configAll: ["config"] as const,
  files: (path: string) => ["files", path] as const,
};

const noRetryOn4xx = (count: number, error: unknown) =>
  !(isApiError(error) && error.status >= 400 && error.status < 500) && count < 2;

export const useMe = () =>
  useQuery({ queryKey: keys.me, queryFn: api.me, retry: noRetryOn4xx, staleTime: 60_000 });
export const useProject = () => useQuery({ queryKey: keys.project, queryFn: api.project, staleTime: 60_000 });
export const useGraph = (profiles: string[] = []) =>
  useQuery({ queryKey: keys.graph(profiles), queryFn: () => api.graph(profiles), retry: noRetryOn4xx });
export const useTask = (id: string | null) =>
  useQuery({ queryKey: keys.task(id ?? ""), queryFn: () => api.task(id ?? ""), enabled: !!id, retry: noRetryOn4xx });
export const useCheck = () => useQuery({ queryKey: keys.check, queryFn: api.check, retry: noRetryOn4xx });
export const usePlugins = () =>
  useQuery({ queryKey: keys.plugins, queryFn: api.plugins, staleTime: 5 * 60_000, retry: noRetryOn4xx });
export const useSchema = () =>
  useQuery({ queryKey: keys.schema, queryFn: api.schema, staleTime: 5 * 60_000, retry: noRetryOn4xx });
export const useSession = () => useQuery({ queryKey: keys.session, queryFn: api.session });
export const useRuns = () => useQuery({ queryKey: keys.runs, queryFn: () => api.runs(50) });
export const useRun = (id: string) =>
  useQuery({ queryKey: keys.run(id), queryFn: () => api.run(id), retry: noRetryOn4xx });
export const useConfigFile = (file?: string, enabled = true) =>
  useQuery({ queryKey: keys.config(file), queryFn: () => api.config(file), enabled, retry: noRetryOn4xx, staleTime: Infinity });
export const useFiles = (path: string, enabled = true) =>
  useQuery({ queryKey: keys.files(path), queryFn: () => api.files(path), enabled, retry: noRetryOn4xx });

/* ---- cache updates from the global event stream ---- */

export function upsertRun(list: RunSummary[] | undefined, run: RunSummary): RunSummary[] | undefined {
  if (!list) return list;
  const index = list.findIndex((r) => r.run_id === run.run_id);
  if (index === -1) return [run, ...list];
  const copy = list.slice();
  copy[index] = { ...list[index], ...run };
  return copy;
}

export function applyTaskEvent(session: SessionDocument | undefined, event: TaskEventData): SessionDocument | undefined {
  if (!session) return session;
  const prev = session.tasks[event.task];
  // a task that starts again: forget the previous result
  const base = event.status === "running" || event.status === "queued" ? {} : prev;
  return { ...session, tasks: { ...session.tasks, [event.task]: normalizeTaskState({ ...base, ...event }) } };
}

export function applyRunEvent(session: SessionDocument | undefined, run: RunSummary): SessionDocument | undefined {
  if (!session) return session;
  const active = new Set(session.active_runs);
  if (run.status === "queued" || run.status === "running") active.add(run.run_id);
  else active.delete(run.run_id);
  return { ...session, active_runs: [...active] };
}

export function handleGlobalRun(client: QueryClient, run: RunSummary): void {
  client.setQueryData<RunSummary[]>(keys.runs, (list) => upsertRun(list, run));
  client.setQueryData<SessionDocument>(keys.session, (s) => applyRunEvent(s, run));
  if (run.status !== "queued" && run.status !== "running") {
    void client.invalidateQueries({ queryKey: keys.session });
    void client.invalidateQueries({ queryKey: ["task"] });
  }
}

export function handleGlobalTask(client: QueryClient, event: TaskEventData): void {
  client.setQueryData<SessionDocument>(keys.session, (s) => applyTaskEvent(s, event));
}
