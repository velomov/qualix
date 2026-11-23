import { memo } from "react";
import { BaseEdge, getSmoothStepPath, type Edge, type EdgeProps } from "@xyflow/react";
import type { EdgeKind } from "../api/types";
import type { Point } from "./layout";

export type RoutedEdgeData = { kind: EdgeKind; failed: boolean; points?: Point[] };
export type RoutedEdge = Edge<RoutedEdgeData, "routed">;

/** Polyline through the ELK route with rounded corners. */
export function roundedPath(points: Point[], radius = 8): string {
  if (points.length === 0) return "";
  const first = points[0] as Point;
  let d = `M ${first.x},${first.y}`;
  for (let i = 1; i < points.length - 1; i++) {
    const prev = points[i - 1] as Point;
    const cur = points[i] as Point;
    const next = points[i + 1] as Point;
    const r1 = Math.min(radius, Math.hypot(cur.x - prev.x, cur.y - prev.y) / 2);
    const r2 = Math.min(radius, Math.hypot(next.x - cur.x, next.y - cur.y) / 2);
    const r = Math.min(r1, r2);
    const a = towards(cur, prev, r);
    const b = towards(cur, next, r);
    d += ` L ${a.x},${a.y} Q ${cur.x},${cur.y} ${b.x},${b.y}`;
  }
  const last = points[points.length - 1] as Point;
  d += ` L ${last.x},${last.y}`;
  return d;
}

function towards(from: Point, to: Point, distance: number): Point {
  const len = Math.hypot(to.x - from.x, to.y - from.y) || 1;
  return { x: from.x + ((to.x - from.x) / len) * distance, y: from.y + ((to.y - from.y) / len) * distance };
}

export const RoutedEdgeView = memo(function RoutedEdgeView(props: EdgeProps<RoutedEdge>) {
  const points = props.data?.points;
  const path =
    points && points.length >= 2
      ? roundedPath(points)
      : getSmoothStepPath({
          sourceX: props.sourceX,
          sourceY: props.sourceY,
          targetX: props.targetX,
          targetY: props.targetY,
          sourcePosition: props.sourcePosition,
          targetPosition: props.targetPosition,
        })[0];
  return <BaseEdge id={props.id} path={path} markerEnd={props.markerEnd} style={props.style} interactionWidth={0} />;
});

export const edgeTypes = { routed: RoutedEdgeView };
