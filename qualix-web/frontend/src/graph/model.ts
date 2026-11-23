/**
 * Pure graph model: graph document (or a run plan) + task states → view nodes and edges,
 * independent of React Flow and of the layout engine (unit tested).
 */
import type { EdgeKind, GraphDocument, GraphEdge, PlannedTask, TaskState } from "../api/types";
import { displayStatus, isGreen, statusInfo, summarize, worstStatus, type DisplayStatus } from "../status/status";

export interface GraphTask {
  id: string;
  name: string;
  component: string | null;
  needs: string[];
  after: string[];
  tags: string[];
  parsers: string[];
  enabled: boolean;
  description: string | null;
  /** From a run plan: selected by the user / may be reused */
  explicit?: boolean;
  reuse?: boolean;
}

export interface GraphComponent {
  name: string;
  description: string | null;
}

export interface GraphInput {
  tasks: GraphTask[];
  components: GraphComponent[];
  edges: GraphEdge[];
}

export type States = Record<string, TaskState | undefined>;

export const GROUP_PREFIX = "@group/";
export const COLLAPSED_PREFIX = "@comp/";
export const groupId = (component: string) => `${GROUP_PREFIX}${component}`;
export const collapsedId = (component: string) => `${COLLAPSED_PREFIX}${component}`;

export function fromGraphDocument(doc: GraphDocument): GraphInput {
  const ids = new Set(doc.tasks.map((t) => t.id));
  return {
    tasks: doc.tasks.map((t) => ({
      id: t.id,
      name: t.name,
      component: t.component,
      needs: t.needs,
      after: t.after,
      tags: t.tags,
      parsers: t.parse.map((p) => p.with),
      enabled: t.enabled,
      description: t.description,
    })),
    components: doc.components.map((c) => ({ name: c.name, description: c.description })),
    edges: doc.edges.filter((e) => ids.has(e.from) && ids.has(e.to)),
  };
}

/** The graph of a run: its plan, enriched with the graph document when the task still exists. */
export function fromPlan(plan: PlannedTask[], doc?: GraphDocument | null): GraphInput {
  const docTasks = new Map((doc?.tasks ?? []).map((t) => [t.id, t]));
  const ids = new Set(plan.map((t) => t.id));
  const edges: GraphEdge[] = [];
  for (const t of plan) {
    for (const n of t.needs) if (ids.has(n)) edges.push({ from: n, to: t.id, kind: "needs" });
    for (const a of t.after) if (ids.has(a)) edges.push({ from: a, to: t.id, kind: "after" });
  }
  const componentNames = new Set<string>();
  plan.forEach((t) => t.component && componentNames.add(t.component));
  const docComponents = new Map((doc?.components ?? []).map((c) => [c.name, c]));
  return {
    tasks: plan.map((t) => {
      const d = docTasks.get(t.id);
      return {
        id: t.id,
        name: t.name,
        component: t.component,
        needs: t.needs,
        after: t.after,
        tags: d?.tags ?? [],
        parsers: d?.parse.map((p) => p.with) ?? [],
        enabled: d?.enabled ?? true,
        description: d?.description ?? null,
        explicit: t.explicit,
        reuse: t.reuse,
      };
    }),
    components: [...componentNames].map((name) => ({ name, description: docComponents.get(name)?.description ?? null })),
    edges,
  };
}

/* ---------------- adjacency, closures ---------------- */

export interface Adjacency {
  /** id → tasks it needs (upstream) */
  needsOf: Map<string, string[]>;
  /** id → tasks that come after it (any edge kind) */
  downstreamOf: Map<string, string[]>;
  /** id → tasks before it (any edge kind) */
  upstreamOf: Map<string, string[]>;
}

export function adjacency(input: GraphInput): Adjacency {
  const needsOf = new Map<string, string[]>();
  const downstreamOf = new Map<string, string[]>();
  const upstreamOf = new Map<string, string[]>();
  const push = (m: Map<string, string[]>, k: string, v: string) => {
    const list = m.get(k);
    if (list) list.push(v);
    else m.set(k, [v]);
  };
  for (const e of input.edges) {
    if (e.kind === "needs") push(needsOf, e.to, e.from);
    push(downstreamOf, e.from, e.to);
    push(upstreamOf, e.to, e.from);
  }
  return { needsOf, downstreamOf, upstreamOf };
}

function walk(start: string, next: Map<string, string[]>): Set<string> {
  const seen = new Set<string>();
  const stack = [...(next.get(start) ?? [])];
  while (stack.length) {
    const id = stack.pop() as string;
    if (seen.has(id)) continue;
    seen.add(id);
    for (const n of next.get(id) ?? []) if (!seen.has(n)) stack.push(n);
  }
  seen.delete(start);
  return seen;
}

/** Upstream: the `needs` closure (what `mode: deps` adds). */
export function upstreamClosure(adj: Adjacency, id: string): Set<string> {
  return walk(id, adj.needsOf);
}

/** Downstream: every task reachable through needs or after edges. */
export function downstreamClosure(adj: Adjacency, id: string): Set<string> {
  return walk(id, adj.downstreamOf);
}

/** Upstream tasks (needs closure) that are not green in the session: warning for `mode: only`. */
export function notGreenUpstream(adj: Adjacency, ids: string[], states: States): string[] {
  const result = new Set<string>();
  for (const id of ids) {
    for (const up of upstreamClosure(adj, id)) if (!isGreen(states[up])) result.add(up);
  }
  ids.forEach((id) => result.delete(id));
  return [...result].sort();
}

/* ---------------- filtering ---------------- */

export interface TaskFilter {
  tags: string[];
  components: string[];
  statuses: DisplayStatus[];
}

export const EMPTY_FILTER: TaskFilter = { tags: [], components: [], statuses: [] };

export function isFilterActive(f: TaskFilter): boolean {
  return f.tags.length > 0 || f.components.length > 0 || f.statuses.length > 0;
}

export function filterTasks(input: GraphInput, states: States, filter: TaskFilter): Set<string> | null {
  if (!isFilterActive(filter)) return null;
  const result = new Set<string>();
  for (const t of input.tasks) {
    if (filter.tags.length && !filter.tags.some((tag) => t.tags.includes(tag))) continue;
    if (filter.components.length && !filter.components.includes(t.component ?? "")) continue;
    if (filter.statuses.length && !filter.statuses.includes(displayStatus(states[t.id]))) continue;
    result.add(t.id);
  }
  return result;
}

export function searchTasks(input: GraphInput, query: string): Set<string> | null {
  const q = query.trim().toLowerCase();
  if (!q) return null;
  const result = new Set<string>();
  for (const t of input.tasks) {
    if (
      t.id.toLowerCase().includes(q) ||
      t.tags.some((tag) => tag.toLowerCase().includes(q)) ||
      t.parsers.some((p) => p.toLowerCase().includes(q))
    )
      result.add(t.id);
  }
  return result;
}

export function intersect(a: Set<string> | null, b: Set<string> | null): Set<string> | null {
  if (!a) return b;
  if (!b) return a;
  return new Set([...a].filter((x) => b.has(x)));
}

/* ---------------- view ---------------- */

export interface TaskViewNode {
  kind: "task";
  id: string;
  parent: string | null;
  task: GraphTask;
  status: DisplayStatus;
  state: TaskState | undefined;
}

export interface GroupViewNode {
  kind: "group";
  id: string;
  component: string;
  description: string | null;
  status: DisplayStatus;
  summary: string;
  taskIds: string[];
}

export interface CollapsedViewNode {
  kind: "collapsed";
  id: string;
  component: string;
  description: string | null;
  status: DisplayStatus;
  summary: string;
  taskIds: string[];
  counts: Partial<Record<DisplayStatus, number>>;
}

export type ViewNode = TaskViewNode | GroupViewNode | CollapsedViewNode;

export interface ViewEdge {
  id: string;
  source: string;
  target: string;
  kind: EdgeKind;
  /** target task (or one of the collapsed targets) is running */
  animated: boolean;
  /** target blocked by a failure upstream */
  failed: boolean;
  /** underlying task edges */
  pairs: [string, string][];
}

export interface ViewModel {
  nodes: ViewNode[];
  edges: ViewEdge[];
  /** task id → visible node id (task itself, or the collapsed component) */
  nodeOf: Map<string, string>;
}

export interface ViewOptions {
  collapsed: ReadonlySet<string>;
  /** Restrict to these task ids (filters, focus mode); null = everything */
  visible?: ReadonlySet<string> | null;
}

export function buildView(input: GraphInput, states: States, options: ViewOptions): ViewModel {
  const visible = options.visible ?? null;
  const tasks = visible ? input.tasks.filter((t) => visible.has(t.id)) : input.tasks;
  const byComponent = new Map<string, GraphTask[]>();
  const loose: GraphTask[] = [];
  for (const t of tasks) {
    if (t.component === null || t.component === "") loose.push(t);
    else {
      const list = byComponent.get(t.component);
      if (list) list.push(t);
      else byComponent.set(t.component, [t]);
    }
  }
  const nodes: ViewNode[] = [];
  const nodeOf = new Map<string, string>();
  const statusOf = (id: string) => displayStatus(states[id]);
  const description = new Map(input.components.map((c) => [c.name, c.description]));
  // component order: as declared, then any extra seen in tasks
  const order = [...input.components.map((c) => c.name), ...byComponent.keys()].filter(
    (name, i, all) => all.indexOf(name) === i && byComponent.has(name),
  );

  for (const name of order) {
    const list = byComponent.get(name) ?? [];
    const statuses = list.map((t) => statusOf(t.id));
    const sum = summarize(statuses).text;
    if (options.collapsed.has(name)) {
      const id = collapsedId(name);
      const counts: Partial<Record<DisplayStatus, number>> = {};
      statuses.forEach((s) => (counts[s] = (counts[s] ?? 0) + 1));
      nodes.push({
        kind: "collapsed",
        id,
        component: name,
        description: description.get(name) ?? null,
        status: worstStatus(statuses),
        summary: sum,
        taskIds: list.map((t) => t.id),
        counts,
      });
      list.forEach((t) => nodeOf.set(t.id, id));
    } else {
      const gid = groupId(name);
      nodes.push({
        kind: "group",
        id: gid,
        component: name,
        description: description.get(name) ?? null,
        status: worstStatus(statuses),
        summary: sum,
        taskIds: list.map((t) => t.id),
      });
      for (const t of list) {
        nodes.push({ kind: "task", id: t.id, parent: gid, task: t, status: statusOf(t.id), state: states[t.id] });
        nodeOf.set(t.id, t.id);
      }
    }
  }
  for (const t of loose) {
    nodes.push({ kind: "task", id: t.id, parent: null, task: t, status: statusOf(t.id), state: states[t.id] });
    nodeOf.set(t.id, t.id);
  }

  const edgeMap = new Map<string, ViewEdge>();
  for (const e of input.edges) {
    const source = nodeOf.get(e.from);
    const target = nodeOf.get(e.to);
    if (!source || !target || source === target) continue;
    const key = `${source}->${target}`;
    const targetStatus = statusOf(e.to);
    const sourceStatus = statusOf(e.from);
    const animated = targetStatus === "running";
    const failed = targetStatus === "blocked" && e.kind === "needs" && (statusInfo(sourceStatus).tone === "red" || sourceStatus === "blocked");
    const existing = edgeMap.get(key);
    if (existing) {
      if (e.kind === "needs") existing.kind = "needs";
      existing.animated ||= animated;
      existing.failed ||= failed;
      existing.pairs.push([e.from, e.to]);
    } else {
      edgeMap.set(key, { id: key, source, target, kind: e.kind, animated, failed, pairs: [[e.from, e.to]] });
    }
  }
  return { nodes, edges: [...edgeMap.values()], nodeOf };
}

/** Components are collapsed by default when there are many of them. */
export const COLLAPSE_THRESHOLD = 15;

export function defaultCollapsed(input: GraphInput): Set<string> {
  return input.components.length > COLLAPSE_THRESHOLD ? new Set(input.components.map((c) => c.name)) : new Set();
}

export function allTags(input: GraphInput): string[] {
  return [...new Set(input.tasks.flatMap((t) => t.tags))].sort();
}

/** Structural key: the layout only depends on it (not on statuses). */
export function structureKey(view: ViewModel): string {
  const n = view.nodes.map((v) => (v.kind === "task" ? `${v.id}<${v.parent ?? ""}` : `${v.kind}:${v.id}`));
  const e = view.edges.map((v) => v.id);
  return `${n.join("|")}#${e.join("|")}`;
}
