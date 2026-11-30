import { isMap, isScalar, isSeq, parseDocument, type Node } from "yaml";

export interface Span {
  start: number;
  end: number;
}

type Segment = string | { gate: string };

/** A key path, and how many of its keys must exist for a match to be about this location. */
export interface Candidate {
  path: Segment[];
  min: number;
}

/**
 * Candidate key paths of a ``qualix check`` location. A component's task may come from the
 * templates it uses (``templates``), where the field to fix usually is.
 */
export function candidatePaths(location: string | null, field?: string, templates: string[] = []): Candidate[] {
  const fieldPath = field ? field.split(".").filter(Boolean) : [];
  if (!location) {
    return fieldPath.length ? [{ path: fieldPath, min: 1 }] : [];
  }
  const gate = /^gate (.+)$/.exec(location);
  if (gate) {
    return [{ path: ["gates", { gate: gate[1] }, ...fieldPath], min: 1 }];
  }
  const task = /^([^:\s]+):([^:\s]+)$/.exec(location);
  if (task) {
    const [, component, name] = task;
    return [
      { path: ["components", component, "tasks", name, ...fieldPath], min: 2 },
      ...templates.map((template) => ({
        path: ["templates", template, "tasks", name, ...fieldPath],
        min: 4,
      })),
    ];
  }
  return [
    { path: ["tasks", location, ...fieldPath], min: 2 },
    { path: [...location.split(".").filter(Boolean), ...fieldPath], min: 1 },
  ];
}

/** Where a ``qualix check`` issue is in a configuration file (undefined: not found). */
export function locate(
  text: string,
  fileName: string,
  location: string | null,
  field?: string,
): Span | undefined {
  const toml = /\.toml$/i.test(fileName);
  const find = toml ? findToml : findYaml;
  const component = location && /^([^:\s]+):[^:\s]+$/.exec(location)?.[1];
  const templates = component ? (toml ? tomlTemplates : yamlTemplates)(text, component) : [];
  let best: { depth: number; span: Span } | undefined;
  for (const { path, min } of candidatePaths(location, field, templates)) {
    const found = find(text, path);
    if (found && found.depth >= min && (!best || found.depth > best.depth)) {
      best = found;
    }
  }
  return best?.span;
}

// -- YAML and JSON (JSON is YAML) ---------------------------------------------------------------

function keyText(node: unknown): string | undefined {
  return isScalar(node) && node.value !== null ? String(node.value) : undefined;
}

function spanOf(node: Node | null | undefined): Span | undefined {
  const range = node?.range;
  return range ? { start: range[0], end: range[1] } : undefined;
}

function gateMatches(node: unknown, label: string): boolean {
  if (!isMap(node)) {
    return false;
  }
  const get = (key: string) => {
    const value = node.get(key);
    return value === undefined || value === null ? undefined : String(value);
  };
  return get("name") === label || `${get("report_type")}.${get("metric")}` === label;
}

export function findYaml(text: string, path: Segment[]): { depth: number; span: Span } | undefined {
  let document;
  try {
    document = parseDocument(text, { keepSourceTokens: false });
  } catch {
    return undefined;
  }
  let node: unknown = document.contents;
  let found: { depth: number; span: Span } | undefined;
  for (let depth = 0; depth < path.length; depth++) {
    const segment = path[depth];
    if (isMap(node)) {
      if (typeof segment !== "string") {
        break;
      }
      const pair = node.items.find((item) => keyText(item.key) === segment);
      const span = pair ? spanOf(pair.key as Node) : undefined;
      if (!pair || !span) {
        break;
      }
      found = { depth: depth + 1, span };
      node = pair.value;
    } else if (isSeq(node)) {
      const item =
        typeof segment === "string"
          ? /^\d+$/.test(segment)
            ? node.items[Number(segment)]
            : undefined
          : node.items.find((entry) => gateMatches(entry, segment.gate));
      const span = spanOf(item as Node);
      if (!span) {
        break;
      }
      found = { depth: depth + 1, span: firstLine(text, span) };
      node = item;
    } else {
      break;
    }
  }
  return found;
}

function asNames(value: unknown): string[] {
  if (typeof value === "string") {
    return [value];
  }
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

/** The templates a component uses (``use``), read from the file. */
export function yamlTemplates(text: string, component: string): string[] {
  try {
    const node = parseDocument(text).getIn(["components", component, "use"], true);
    return asNames(isScalar(node) ? node.value : isSeq(node) ? node.toJSON() : undefined);
  } catch {
    return [];
  }
}

function firstLine(text: string, span: Span): Span {
  const newline = text.indexOf("\n", span.start);
  return { start: span.start, end: newline === -1 || newline > span.end ? span.end : newline };
}

// -- TOML (by text: table headers and keys) ------------------------------------------------------

function escape(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function keyPattern(key: string): string {
  const name = escape(key);
  return `(?:${name}|"${name}"|'${name}')`;
}

function lineSpans(text: string): { start: number; end: number; line: string }[] {
  const spans = [];
  let start = 0;
  for (const line of text.split("\n")) {
    spans.push({ start, end: start + line.length, line });
    start += line.length + 1;
  }
  return spans;
}

function trimmed(line: { start: number; end: number; line: string }): Span {
  const indent = line.line.length - line.line.trimStart().length;
  return { start: line.start + indent, end: line.start + line.line.trimEnd().length };
}

/** The templates a component uses: ``use = "a"`` / ``use = ["a", "b"]`` in its table or inline. */
export function tomlTemplates(text: string, component: string): string[] {
  const found = findToml(text, ["components", component, "use"]);
  if (!found) {
    return [];
  }
  const line = text.slice(found.span.start, found.span.end);
  const value = /\buse\s*=\s*(\[[^\]]*\]|"[^"]*"|'[^']*')/.exec(line)?.[1] ?? "";
  return [...value.matchAll(/"([^"]*)"|'([^']*)'/g)].map((m) => m[1] ?? m[2]);
}

export function findToml(text: string, path: Segment[]): { depth: number; span: Span } | undefined {
  const keys: string[] = [];
  for (const segment of path) {
    if (typeof segment !== "string") {
      break; // [[gates]] entries are not matched by label in TOML
    }
    keys.push(segment);
  }
  if (path.length && typeof path[0] !== "string") {
    return undefined;
  }
  const lines = lineSpans(text);
  for (let depth = keys.length; depth >= 1; depth--) {
    const header = new RegExp(
      `^\\s*\\[\\[?\\s*${keys.slice(0, depth).map(keyPattern).join("\\s*\\.\\s*")}\\s*\\]\\]?\\s*(#.*)?$`,
    );
    const index = lines.findIndex((entry) => header.test(entry.line));
    if (index === -1) {
      continue;
    }
    const rest = keys.slice(depth);
    if (rest.length) {
      const assignment = new RegExp(`^\\s*${rest.map(keyPattern).join("\\s*\\.\\s*")}\\s*=`);
      const first = new RegExp(`^\\s*${keyPattern(rest[0])}\\s*(=|\\.)`);
      for (let i = index + 1; i < lines.length && !/^\s*\[/.test(lines[i].line); i++) {
        if (assignment.test(lines[i].line)) {
          return { depth: keys.length, span: trimmed(lines[i]) };
        }
        if (first.test(lines[i].line)) {
          return { depth: depth + 1, span: trimmed(lines[i]) };
        }
      }
    }
    return { depth, span: trimmed(lines[index]) };
  }
  // A top-level key (before the first table), possibly an inline table (``core = {...}``)
  if (!keys.length) {
    return undefined;
  }
  const assignment = new RegExp(`^\\s*${keyPattern(keys[0])}\\s*(=|\\.)`);
  for (const entry of lines) {
    if (/^\s*\[/.test(entry.line)) {
      break;
    }
    if (assignment.test(entry.line)) {
      return { depth: 1, span: trimmed(entry) };
    }
  }
  return undefined;
}
