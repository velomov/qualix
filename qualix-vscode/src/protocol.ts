// The CLI protocol, version 1 (qualix-core/src/qualix/engine/protocol.py and documents.py).
// Fields may be added within a version, so every reader ignores what it does not know.

export const PROTOCOL_VERSION = 1;

export type TaskStatus = "success" | "failed" | "error" | "blocked" | "skipped";

export interface PlannedTask {
  id: string;
  component: string | null;
  name: string;
  needs: string[];
  after: string[];
  explicit: boolean;
  reuse: boolean;
}

interface MessageBase {
  time: string;
  run_id: string;
}

export interface RunStarted extends MessageBase {
  type: "run_started";
  protocol_version: number;
  project: string;
  config: string;
  archive_dir: string;
  log_dir: string;
  jobs: number;
  mode: string;
  execute: boolean;
  profiles: string[];
  tasks: PlannedTask[];
}

export interface TaskStarted extends MessageBase {
  type: "task_started";
  task: string;
  log: string | null;
}

export interface TaskFinished extends MessageBase {
  type: "task_finished";
  task: string;
  status: TaskStatus;
  ok: boolean;
  exit_code: number | null;
  duration_sec: number;
  records: number;
  events: number;
  message: string;
  log: string | null;
  gate_failures: string[];
  cached: boolean;
  reused_from: string | null;
  allow_failure: boolean;
}

export interface SinkStarted extends MessageBase {
  type: "sink_started";
  sink: string;
}

export interface SinkProgress extends MessageBase {
  type: "sink_progress";
  sink: string;
  message: string;
}

export interface SinkFinished extends MessageBase {
  type: "sink_finished";
  sink: string;
  duration_sec: number;
  error: string | null;
}

export interface LogMessage extends MessageBase {
  type: "message";
  level: "info" | "warning" | "error";
  text: string;
  task?: string | null;
}

export interface RunFinished extends MessageBase {
  type: "run_finished";
  status: "success" | "failed" | "error" | "cancelled";
  exit_code: number;
  counts: Record<string, number>;
  message: string;
}

export type Message =
  | RunStarted
  | TaskStarted
  | TaskFinished
  | SinkStarted
  | SinkProgress
  | SinkFinished
  | LogMessage
  | RunFinished;

export interface TaskDocument {
  id: string;
  name: string;
  component: string | null;
  description: string | null;
  enabled: boolean;
  tags: string[];
  commands: string[];
  has_command: boolean;
  cwd: string;
  out: string;
  needs: string[];
  after: string[];
  parse: { with: string; files: string[] }[];
  allow_failure: boolean;
  sources: Record<string, string>;
}

export interface ComponentDocument {
  name: string;
  description: string | null;
  path: string | null;
  tags: string[];
  enabled: boolean;
  use: string[];
}

export interface GraphDocument {
  protocol_version: number;
  kind: "graph";
  project: string;
  config: string;
  config_files: string[];
  archive_dir: string;
  jobs: number;
  profiles: string[];
  components: ComponentDocument[];
  sinks: { name: string; use: string; when: string }[];
  tasks: TaskDocument[];
  edges: { from: string; to: string; kind: "needs" | "after" }[];
}

export interface CheckIssue {
  location: string | null;
  field?: string;
  message: string;
  /** The file, when the configuration cannot be loaded. */
  source?: string;
}

export interface CheckDocument {
  protocol_version: number;
  kind: "check" | "error";
  valid: boolean;
  errors: CheckIssue[];
  warnings: CheckIssue[];
  notes?: string[];
  config?: string;
  config_files?: string[];
}

/** ``<archive_dir>/runs/<run_id>.json`` */
export interface RunManifest {
  run_id: string;
  project: string;
  config: string;
  status: string;
  started: string;
  finished: string | null;
  selection: string[];
  tasks: Record<string, ManifestTask>;
}

export interface ManifestTask {
  status: string;
  ok?: boolean;
  exit_code?: number | null;
  duration_sec?: number;
  message?: string;
  log?: string | null;
  gate_failures?: string[];
  cached?: boolean;
  reused_from?: string | null;
  started?: string;
  finished?: string;
}
