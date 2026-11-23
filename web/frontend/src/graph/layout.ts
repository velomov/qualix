import type { ELK, ElkExtendedEdge, ElkNode } from "elkjs/lib/elk-api";
import { structureKey, type ViewModel } from "./model";

export const TASK_SIZE = { width: 220, height: 66 } as const;
export const COLLAPSED_SIZE = { width: 240, height: 70 } as const;
export const GROUP_HEADER = 40;

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface Point {
  x: number;
  y: number;
}

export interface LayoutResult {
  /** positions relative to the parent node (as React Flow expects for `parentId`) */
  boxes: Map<string, Box>;
  /** edge routes computed by ELK, in absolute coordinates */
  routes: Map<string, Point[]>;
  width: number;
  height: number;
}

const ROOT_OPTIONS: Record<string, string> = {
  "elk.algorithm": "layered",
  "elk.direction": "RIGHT",
  "elk.hierarchyHandling": "INCLUDE_CHILDREN",
  "elk.layered.spacing.nodeNodeBetweenLayers": "48",
  "elk.spacing.nodeNode": "18",
  "elk.layered.spacing.edgeNodeBetweenLayers": "20",
  "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
  "elk.layered.crossingMinimization.strategy": "LAYER_SWEEP",
  "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
  "elk.spacing.componentComponent": "28",
  "elk.separateConnectedComponents": "true",
};

const GROUP_OPTIONS: Record<string, string> = {
  "elk.padding": `[top=${GROUP_HEADER + 8},left=14,bottom=14,right=14]`,
  "elk.spacing.nodeNode": "14",
  "elk.layered.spacing.nodeNodeBetweenLayers": "40",
};

export function toElkGraph(view: ViewModel): ElkNode {
  const groups = new Map<string, ElkNode>();
  const root: ElkNode = { id: "root", layoutOptions: ROOT_OPTIONS, children: [], edges: [] };
  for (const n of view.nodes) {
    if (n.kind === "group") {
      const g: ElkNode = {
        id: n.id,
        layoutOptions: GROUP_OPTIONS,
        children: [],
        // room for the header when the group is narrow
        width: 200,
        height: GROUP_HEADER + 20,
      };
      groups.set(n.id, g);
      root.children?.push(g);
    }
  }
  for (const n of view.nodes) {
    if (n.kind === "task") {
      const node: ElkNode = { id: n.id, ...TASK_SIZE };
      const parent = n.parent ? groups.get(n.parent) : undefined;
      (parent ? parent.children : root.children)?.push(node);
    } else if (n.kind === "collapsed") {
      root.children?.push({ id: n.id, ...COLLAPSED_SIZE });
    }
  }
  // empty groups would confuse ELK; give them a minimum size
  for (const g of groups.values()) {
    if (!g.children?.length) {
      delete g.children;
      g.width = 220;
      g.height = GROUP_HEADER + 24;
    } else {
      delete g.width;
      delete g.height;
    }
  }
  root.edges = view.edges.map<ElkExtendedEdge>((e) => ({ id: e.id, sources: [e.source], targets: [e.target] }));
  return root;
}

export function readLayout(result: ElkNode): LayoutResult {
  const boxes = new Map<string, Box>();
  const absolute = new Map<string, Point>([[result.id, { x: 0, y: 0 }]]);
  const visit = (node: ElkNode, origin: Point) => {
    for (const child of node.children ?? []) {
      boxes.set(child.id, { x: child.x ?? 0, y: child.y ?? 0, width: child.width ?? 0, height: child.height ?? 0 });
      const abs = { x: origin.x + (child.x ?? 0), y: origin.y + (child.y ?? 0) };
      absolute.set(child.id, abs);
      visit(child, abs);
    }
  };
  visit(result, { x: 0, y: 0 });
  const routes = new Map<string, Point[]>();
  const collect = (node: ElkNode) => {
    for (const edge of (node.edges ?? []) as (ElkExtendedEdge & { container?: string })[]) {
      const section = edge.sections?.[0];
      if (!section) continue;
      // ELK gives edge coordinates relative to the edge's container
      const o = absolute.get(edge.container ?? node.id) ?? { x: 0, y: 0 };
      const pts = [section.startPoint, ...(section.bendPoints ?? []), section.endPoint].map((p) => ({ x: p.x + o.x, y: p.y + o.y }));
      routes.set(edge.id, pts);
    }
    (node.children ?? []).forEach(collect);
  };
  collect(result);
  return { boxes, routes, width: result.width ?? 0, height: result.height ?? 0 };
}

let elkPromise: Promise<ELK> | null = null;

/** ELK in a web worker when available (keeps the UI responsive with hundreds of tasks). */
export function getElk(): Promise<ELK> {
  if (!elkPromise) {
    elkPromise = (async () => {
      if (typeof Worker !== "undefined" && typeof window !== "undefined" && import.meta.env.MODE !== "test") {
        try {
          const [{ default: ElkApi }, { default: workerUrl }] = await Promise.all([
            import("elkjs/lib/elk-api"),
            import("elkjs/lib/elk-worker.min.js?url"),
          ]);
          return new ElkApi({ workerFactory: () => new Worker(workerUrl) });
        } catch {
          // fall through to the bundled (main thread) version
        }
      }
      const { default: ElkBundled } = await import("elkjs/lib/elk.bundled.js");
      return new ElkBundled();
    })();
  }
  return elkPromise;
}

const cache = new Map<string, Promise<LayoutResult>>();
const CACHE_SIZE = 24;

/** Layout memoized on the graph structure (statuses do not change positions). */
export function layoutView(view: ViewModel, elk?: ELK): Promise<LayoutResult> {
  const key = structureKey(view);
  const hit = cache.get(key);
  if (hit) {
    cache.delete(key);
    cache.set(key, hit);
    return hit;
  }
  const promise = (async () => {
    const engine = elk ?? (await getElk());
    const result = await engine.layout(toElkGraph(view));
    return readLayout(result);
  })();
  promise.catch(() => cache.delete(key));
  cache.set(key, promise);
  while (cache.size > CACHE_SIZE) {
    const oldest = cache.keys().next().value;
    if (oldest === undefined) break;
    cache.delete(oldest);
  }
  return promise;
}
