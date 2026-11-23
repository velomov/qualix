import type { RunRequest } from "../api/types";

export function runRequest(partial: Partial<RunRequest> = {}): RunRequest {
  return {
    selectors: [],
    mode: "deps",
    reuse: true,
    parse_only: false,
    tags: [],
    profiles: [],
    jobs: null,
    fail_fast: false,
    no_sinks: false,
    sinks: null,
    ...partial,
  };
}

export function describeRequest(req: RunRequest | null | undefined, selection: string[] = []): string {
  if (!req) return selection.length ? `${selection.length} tasks` : "–";
  const what = req.selectors.length === 0 ? "all tasks" : req.selectors.length <= 2 ? req.selectors.join(", ") : `${req.selectors.length} selectors`;
  const mode = req.parse_only ? "parse only" : req.mode === "deps" ? "with deps" : req.mode === "only" ? "only" : "with downstream";
  const extras = [
    req.tags.length ? `tags ${req.tags.join(",")}` : null,
    req.profiles.length ? `profile ${req.profiles.join(",")}` : null,
    typeof req.reuse === "string" ? `reuse ${req.reuse}` : req.reuse === false ? "no reuse" : null,
  ].filter(Boolean);
  return [what, mode, ...extras].join(" · ");
}
