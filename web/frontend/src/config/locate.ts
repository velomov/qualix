/** Reading configuration files in the browser: parse, find nodes, map check locations to text. */
import { isMap, isScalar, isSeq, parseDocument, type Node as YamlNode } from "yaml";
import { parse as parseToml } from "smol-toml";
import type { ConfigFormat, JsonValue, TaskDocument } from "../api/types";

export type ConfigPath = (string | number)[];

export function parseConfig(content: string, format: ConfigFormat): unknown {
  if (format === "toml") return parseToml(content) as unknown;
  if (format === "json") return JSON.parse(content) as unknown;
  const doc = parseDocument(content);
  if (doc.errors.length) throw new Error(doc.errors[0]?.message ?? "Invalid YAML");
  return doc.toJS() as unknown;
}

export function tryParseConfig(content: string, format: ConfigFormat): unknown {
  try {
    return parseConfig(content, format);
  } catch {
    return undefined;
  }
}

export function getIn(value: unknown, path: ConfigPath): unknown {
  let node = value;
  for (const key of path) {
    if (node === null || typeof node !== "object") return undefined;
    node = (node as Record<string | number, unknown>)[key];
  }
  return node;
}

/** Task id → configuration path of the task: `net:test` → components.net.tasks.test. */
export function taskPath(taskId: string): ConfigPath {
  const i = taskId.indexOf(":");
  if (i === -1) return ["tasks", taskId];
  return ["components", taskId.slice(0, i), "tasks", taskId.slice(i + 1)];
}

/**
 * Check locations are task ids (`net:test`), dotted configuration paths (`components.net.path`)
 * or null.
 */
export function locationPath(location: string | null | undefined, field?: string | null, taskIds?: Set<string>): ConfigPath | null {
  if (!location) return null;
  let path: ConfigPath;
  if (taskIds?.has(location) || (location.includes(":") && !location.includes("."))) path = taskPath(location);
  else path = location.split(".").map((p) => (/^\d+$/.test(p) ? Number(p) : p));
  if (field) path = [...path, ...field.split(".")];
  return path;
}

/**
 * Offset in the text of the deepest existing node along `path` (YAML and JSON files).
 * Returns null when not even the first key exists, or for TOML.
 */
export function findOffset(content: string, format: ConfigFormat, path: ConfigPath): number | null {
  if (format === "toml") return findTomlOffset(content, path);
  const doc = parseDocument(content, { keepSourceTokens: false });
  let node: YamlNode | null = doc.contents as YamlNode | null;
  let offset: number | null = null;
  for (const key of path) {
    if (isMap(node)) {
      const pair = node.items.find((p) => isScalar(p.key) && String(p.key.value) === String(key));
      if (!pair) break;
      offset = isScalar(pair.key) && pair.key.range ? pair.key.range[0] : offset;
      node = (pair.value as YamlNode | null) ?? null;
    } else if (isSeq(node) && typeof key === "number") {
      const item = node.items[key] as YamlNode | undefined;
      if (!item) break;
      offset = item.range ? item.range[0] : offset;
      node = item;
    } else break;
  }
  return offset;
}

/** Best effort for TOML: the `[a.b.c]` table header, or a `key =` line. */
function findTomlOffset(content: string, path: ConfigPath): number | null {
  const keys = path.map(String);
  for (let n = keys.length; n > 0; n--) {
    const header = keys.slice(0, n).join(".");
    const re = new RegExp(`^\\s*\\[\\[?\\s*${header.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*\\]`, "m");
    const m = re.exec(content);
    if (m) return m.index;
  }
  return null;
}

export interface ParseTarget {
  /** where to PATCH the parse list */
  path: ConfigPath;
  /** the parse settings come from this template */
  template: string | null;
  /** component of the task (to offer an override there) */
  component: string | null;
  /** path of a component-level override */
  overridePath: ConfigPath | null;
  /** provenance as given in `task.sources.parse` */
  source: string | null;
}

/** Where the `parse` of a task is defined (template, component, or top-level task). */
export function parseTarget(task: Pick<TaskDocument, "id" | "name" | "component" | "sources">): ParseTarget {
  const source = task.sources?.parse ?? null;
  const own: ConfigPath = [...taskPath(task.id), "parse"];
  if (source?.startsWith("template:")) {
    const template = source.slice("template:".length);
    return { path: ["templates", template, "tasks", task.name, "parse"], template, component: task.component, overridePath: own, source };
  }
  return { path: own, template: null, component: task.component, overridePath: null, source };
}

/** First file (index) whose parsed content contains `path`, else the one containing its longest prefix. */
export function fileContaining(parsed: unknown[], path: ConfigPath): number {
  for (let n = path.length; n > 0; n--) {
    const prefix = path.slice(0, n);
    const index = parsed.findIndex((p) => getIn(p, prefix) !== undefined);
    if (index !== -1) return index;
  }
  return 0;
}

export function asEntries(value: unknown): Record<string, JsonValue>[] {
  if (Array.isArray(value)) return value.filter((v): v is Record<string, JsonValue> => !!v && typeof v === "object" && !Array.isArray(v));
  if (value && typeof value === "object") return [value as Record<string, JsonValue>];
  return [];
}
