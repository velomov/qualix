/** View model + layout + interaction state → React Flow nodes and edges (pure). */
import { MarkerType } from "@xyflow/react";
import type { RoutedEdge } from "./edges";
import type { LayoutResult } from "./layout";
import type { ViewModel } from "./model";
import type { FlowNode, Mark } from "./nodes";
import { statusInfo, type Tone } from "../status/status";

export interface Interaction {
  selected: string | null;
  /** visible node ids matched by the search (null = no search) */
  matches: Set<string> | null;
  /** visible node ids on the hovered node's upstream/downstream paths (null = no hover) */
  path: Set<string> | null;
}

export function toFlowNodes(view: ViewModel, layout: LayoutResult | null, ix: Interaction): FlowNode[] {
  const nodes: FlowNode[] = [];
  const focus = ix.path ?? ix.matches;
  const markOf = (id: string): Mark => (ix.path?.has(id) ? "path" : ix.matches?.has(id) ? "match" : null);
  for (const v of view.nodes) {
    const box = layout?.boxes.get(v.id);
    const position = { x: box?.x ?? 0, y: box?.y ?? 0 };
    const hidden = !box;
    if (v.kind === "group") {
      const anyFocused = !focus || v.taskIds.some((t) => focus.has(t));
      nodes.push({
        id: v.id,
        type: "group",
        position,
        hidden,
        data: { view: v, dim: !anyFocused },
        style: { width: box?.width ?? 0, height: box?.height ?? 0 },
        width: box?.width,
        height: box?.height,
        selectable: false,
        draggable: false,
        focusable: false,
        zIndex: 0,
      });
    } else if (v.kind === "task") {
      nodes.push({
        id: v.id,
        type: "task",
        position,
        hidden,
        parentId: v.parent ?? undefined,
        extent: v.parent ? "parent" : undefined,
        data: { view: v, selected: ix.selected === v.id, dim: !!focus && !focus.has(v.id), mark: markOf(v.id) },
        width: box?.width,
        height: box?.height,
        draggable: false,
        focusable: false,
        selected: ix.selected === v.id,
        zIndex: 2,
      });
    } else {
      nodes.push({
        id: v.id,
        type: "collapsed",
        position,
        hidden,
        data: { view: v, dim: !!focus && !focus.has(v.id), mark: markOf(v.id) },
        width: box?.width,
        height: box?.height,
        draggable: false,
        focusable: false,
        zIndex: 2,
      });
    }
  }
  return nodes;
}

const EDGE_COLORS: Record<Tone | "default" | "path", string> = {
  default: "var(--qx-edge)",
  path: "var(--mantine-color-blue-6)",
  red: "var(--mantine-color-red-6)",
  green: "var(--mantine-color-green-6)",
  orange: "var(--mantine-color-orange-6)",
  yellow: "var(--mantine-color-yellow-6)",
  grey: "var(--qx-edge)",
};

export function toFlowEdges(view: ViewModel, ix: Interaction, layout: LayoutResult | null = null): RoutedEdge[] {
  const focus = ix.path ?? ix.matches;
  return view.edges.map((e) => {
    const onPath = !!ix.path && ix.path.has(e.source) && ix.path.has(e.target);
    const dim = !!focus && !(focus.has(e.source) && focus.has(e.target));
    const color = e.failed ? EDGE_COLORS.red : onPath ? EDGE_COLORS.path : e.animated ? EDGE_COLORS.yellow : EDGE_COLORS.default;
    return {
      id: e.id,
      source: e.source,
      target: e.target,
      type: "routed",
      animated: e.animated,
      focusable: false,
      selectable: false,
      zIndex: 1,
      ariaLabel: `${e.source} → ${e.target} (${e.kind}${e.failed ? ", blocked by failure" : ""})`,
      style: {
        stroke: color,
        strokeWidth: onPath || e.failed ? 2.2 : 1.4,
        strokeDasharray: e.kind === "after" ? "6 4" : undefined,
        opacity: dim ? 0.15 : 1,
      },
      markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
      data: { kind: e.kind, failed: e.failed, points: layout?.routes.get(e.id) },
    };
  });
}

export function minimapColor(node: FlowNode): string {
  if (node.type === "group") return "transparent";
  const tone = statusInfo(node.data.view.status).tone;
  return EDGE_COLORS[tone === "grey" ? "default" : tone];
}
