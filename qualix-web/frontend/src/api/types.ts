/**
 * Types mirroring web/API.md (protocol v1). Readers ignore unknown fields, so every document
 * may carry more than declared here.
 */

export type Role = "viewer" | "operator" | "admin";
export type AuthMode = "none" | "local" | "proxy";

export interface Me {
  user: string;
  role: Role;
  auth: AuthMode;
  can: { run: boolean; edit: boolean };
}

export interface ProjectInfo {
  project: string;
  config: string;
  config_files: string[];
  archive_dir: string;
  profiles: string[];
  jobs: number;
  versions: { qualix?: string; qualix_web?: string; protocol?: number; [name: string]: string | number | undefined };
  limits?: { max_concurrent_runs?: number; [name: string]: number | undefined };
}

export type JsonValue = string | number | boolean | null | JsonValue[] | { [key: string]: JsonValue };
export type JsonObject = { [key: string]: JsonValue };

export interface ComponentDocument {
  name: string;
  description: string | null;
  path: string | null;
  tags: string[];
  enabled: boolean;
  use: string[];
}

export interface SinkDocument {
  name: string;
  use: string;
  when: string;
}

export interface ParseEntry {
  with: string;
  files: string[];
  required?: boolean;
  report_type?: string | null;
  [option: string]: JsonValue | undefined;
}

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
  timeout_sec: number | null;
  needs: string[];
  after: string[];
  parse: ParseEntry[];
  allow_failure: boolean;
  cache: boolean;
  sinks: string[] | null;
  metadata: JsonObject;
  /** field → where it comes from: `defaults`, `template:<name>`, `component:<name>`, `profile:<name>`… */
  sources: Record<string, string>;
  spec: JsonObject;
}

export type EdgeKind = "needs" | "after";

export interface GraphEdge {
  from: string;
  to: string;
  kind: EdgeKind;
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
  sinks: SinkDocument[];
  tasks: TaskDocument[];
  edges: GraphEdge[];
}

export interface CheckIssue {
  location: string | null;
  field?: string | null;
  message: string;
}

export interface CheckDocument {
  protocol_version: number;
  kind: "check" | "error";
  valid: boolean;
  errors: CheckIssue[];
  warnings: CheckIssue[];
  summary?: { components: number; tasks: number; sinks: number };
  config_files?: string[];
  message?: string;
}

/** JSON Schema subset used by plugin options and the configuration schema. */
export interface JsonSchema {
  $schema?: string;
  $ref?: string;
  $defs?: Record<string, JsonSchema>;
  definitions?: Record<string, JsonSchema>;
  type?: JsonSchemaType | JsonSchemaType[];
  title?: string;
  description?: string;
  default?: JsonValue;
  examples?: JsonValue[];
  enum?: JsonValue[];
  const?: JsonValue;
  format?: string;
  pattern?: string;
  minLength?: number;
  maxLength?: number;
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  exclusiveMaximum?: number;
  minItems?: number;
  maxItems?: number;
  items?: JsonSchema;
  properties?: Record<string, JsonSchema>;
  additionalProperties?: boolean | JsonSchema;
  required?: string[];
  anyOf?: JsonSchema[];
  oneOf?: JsonSchema[];
  allOf?: JsonSchema[];
  readOnly?: boolean;
  writeOnly?: boolean;
  "x-ui-group"?: string;
  "x-ui-order"?: number;
  "x-ui-advanced"?: boolean;
  "x-ui-widget"?: "textarea" | "code" | "keyvalue" | "tags" | string;
  "x-ui-options-from"?: OptionsSource;
  "x-ui-placeholder"?: string;
}

export type JsonSchemaType = "string" | "integer" | "number" | "boolean" | "object" | "array" | "null";
export type OptionsSource = "tasks" | "components" | "sinks" | "parsers" | "workspace-files";

export interface PluginEntry {
  name: string;
  version: string;
  api_version: number;
}

export interface ExtensionInfo {
  name: string;
  kind: "parser" | "sink";
  title: string;
  description: string;
  category: string;
  icon: string;
  docs_url: string;
  examples: JsonObject[];
  options_schema: JsonSchema;
  report_type?: string | null;
  default_files?: string[];
  files_required?: boolean;
}

export interface ReportTypeInfo {
  name: string;
  description: string;
}

export interface PluginsDocument {
  protocol_version?: number;
  kind?: "plugins";
  plugins: PluginEntry[];
  parsers: ExtensionInfo[];
  sinks: ExtensionInfo[];
  report_types: ReportTypeInfo[];
  templates: Record<string, JsonValue>;
  load_errors: (string | JsonObject)[];
}

export type TaskStatus =
  | "queued"
  | "running"
  | "success"
  | "failed"
  | "error"
  | "blocked"
  | "skipped"
  | "cancelled";

export interface TaskState {
  task: string;
  status: TaskStatus;
  ok: boolean;
  run_id: string | null;
  started: string | null;
  finished: string | null;
  duration_sec: number | null;
  exit_code: number | null;
  message: string;
  records: number;
  events: number;
  gate_failures: string[];
  cached: boolean;
  reused_from: string | null;
  log: string | null;
  allow_failure?: boolean;
}

export interface SessionDocument {
  tasks: Record<string, TaskState>;
  active_runs: string[];
}

export type RunStatus = "queued" | "running" | "success" | "failed" | "error" | "cancelled";
export type RunMode = "deps" | "only" | "downstream";

export interface RunRequest {
  selectors: string[];
  mode: RunMode;
  reuse: boolean | string;
  parse_only: boolean;
  tags: string[];
  profiles: string[];
  jobs: number | null;
  fail_fast: boolean;
  no_sinks: boolean;
  sinks: string[] | null;
}

export interface RunSummary {
  run_id: string;
  status: RunStatus;
  source: "web" | "cli";
  user: string | null;
  created: string | null;
  started: string | null;
  finished: string | null;
  request: RunRequest | null;
  selection: string[];
  counts: Partial<Record<TaskStatus, number>>;
  exit_code: number | null;
  message?: string;
}

export interface PlannedTask {
  id: string;
  component: string | null;
  name: string;
  needs: string[];
  after: string[];
  explicit: boolean;
  reuse: boolean;
}

export interface PlanDocument {
  kind: "plan";
  tasks: PlannedTask[];
}

export type SinkRunStatus = "running" | "success" | "error";

export interface SinkState {
  status: SinkRunStatus;
  duration_sec: number | null;
  error: string | null;
  messages: string[];
}

export type MessageLevel = "info" | "warning" | "error";

export interface RunMessage {
  time: string;
  level: MessageLevel;
  text: string;
  task: string | null;
}

export interface RunDetail {
  run: RunSummary;
  tasks: Record<string, TaskState>;
  plan: PlannedTask[];
  sinks: Record<string, SinkState>;
  messages: RunMessage[];
}

export interface LogChunk {
  text: string;
  offset: number;
  next_offset: number;
  size: number;
  complete: boolean;
}

export type ConfigFormat = "yaml" | "toml" | "json";

export interface ConfigDocument {
  file: string;
  format: ConfigFormat;
  content: string;
  etag: string;
  files: string[];
  writable: boolean;
}

export interface ConfigSaveResult {
  etag: string;
  check: CheckDocument;
  content?: string;
}

export interface FileEntry {
  name: string;
  type: "dir" | "file";
  size?: number;
}

export interface FilesDocument {
  path: string;
  entries: FileEntry[];
}

export interface ApiErrorBody {
  detail?: string | JsonValue;
  check?: CheckDocument;
}

/* ---- Protocol messages (qualix run --format jsonl) ---- */

interface MessageBase {
  time: string;
  run_id: string;
}

export interface RunQueuedMessage extends Partial<MessageBase> {
  type: "run_queued";
}

export interface RunStartedMessage extends MessageBase {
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

export interface TaskStartedMessage extends MessageBase {
  type: "task_started";
  task: string;
  log?: string | null;
}

export interface TaskFinishedMessage extends MessageBase {
  type: "task_finished";
  task: string;
  status: "success" | "failed" | "error" | "blocked" | "skipped" | "cancelled";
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

export interface SinkStartedMessage extends MessageBase {
  type: "sink_started";
  sink: string;
}

export interface SinkProgressMessage extends MessageBase {
  type: "sink_progress";
  sink: string;
  message: string;
}

export interface SinkFinishedMessage extends MessageBase {
  type: "sink_finished";
  sink: string;
  duration_sec: number;
  error: string | null;
}

export interface LogMessage extends MessageBase {
  type: "message";
  level: MessageLevel;
  text: string;
  task?: string | null;
}

export interface RunFinishedMessage extends MessageBase {
  type: "run_finished";
  status: "success" | "failed" | "error" | "cancelled";
  exit_code: number;
  counts: Partial<Record<TaskStatus, number>>;
  message: string;
}

export type ProtocolMessage =
  | RunQueuedMessage
  | RunStartedMessage
  | TaskStartedMessage
  | TaskFinishedMessage
  | SinkStartedMessage
  | SinkProgressMessage
  | SinkFinishedMessage
  | LogMessage
  | RunFinishedMessage;

/* ---- Global stream (/events) ---- */

export type TaskEventData = TaskState & { run_id: string };

export interface ConfigEventData {
  etag: string;
  file: string;
}

export interface LogStreamChunk {
  text: string;
  offset: number;
}
