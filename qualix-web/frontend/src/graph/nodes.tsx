import { createContext, memo, useContext, type KeyboardEvent } from "react";
import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import { ActionIcon, Tooltip } from "@mantine/core";
import { IconChevronDown, IconChevronRight } from "@tabler/icons-react";
import { StatusIcon } from "../status/StatusBadge";
import { formatDuration, statusInfo } from "../status/status";
import { PluginIcon } from "../components/PluginIcon";
import type { CollapsedViewNode, GroupViewNode, TaskViewNode } from "./model";
import classes from "./graph.module.css";

export interface GraphCallbacks {
  select: (taskId: string) => void;
  toggle: (component: string) => void;
  parserIcon: (parser: string) => string | undefined;
}

export const GraphContext = createContext<GraphCallbacks>({
  select: () => undefined,
  toggle: () => undefined,
  parserIcon: () => undefined,
});

export type Mark = "match" | "path" | null;

export type TaskNodeData = { view: TaskViewNode; selected: boolean; dim: boolean; mark: Mark };
export type GroupNodeData = { view: GroupViewNode; dim: boolean };
export type CollapsedNodeData = { view: CollapsedViewNode; dim: boolean; mark: Mark };

export type TaskFlowNode = Node<TaskNodeData, "task">;
export type GroupFlowNode = Node<GroupNodeData, "group">;
export type CollapsedFlowNode = Node<CollapsedNodeData, "collapsed">;
export type FlowNode = TaskFlowNode | GroupFlowNode | CollapsedFlowNode;

function onActivate(handler: () => void) {
  return (event: KeyboardEvent) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.stopPropagation();
      handler();
    }
  };
}

function cardClass(tone: string, extra: (string | false | undefined)[]) {
  return [classes.card, classes[`tone-${tone}`], ...extra].filter(Boolean).join(" ");
}

export const TaskNode = memo(function TaskNode({ data }: NodeProps<TaskFlowNode>) {
  const { view, selected, dim, mark } = data;
  const { select, parserIcon } = useContext(GraphContext);
  const info = statusInfo(view.status);
  const state = view.state;
  const reused = !!state && (state.cached || !!state.reused_from);
  const gates = state?.gate_failures?.length ?? 0;
  const label = view.task.component ? view.task.name : view.task.id;
  const className = cardClass(info.tone, [
    info.outline && classes.outline,
    view.status === "running" && classes.running,
    selected && classes.selected,
    mark === "match" && classes.match,
    mark === "path" && classes.path,
    dim && classes.dim,
    !view.task.enabled && classes.disabled,
  ]);
  const aria = `Task ${view.task.id}: ${info.label}${reused ? ", reused" : ""}${gates ? `, ${gates} gate failures` : ""}`;
  return (
    <>
      <Handle type="target" position={Position.Left} className={classes.handle} isConnectable={false} />
      <div
        className={className}
        role="button"
        tabIndex={0}
        aria-label={aria}
        aria-pressed={selected}
        onKeyDown={onActivate(() => select(view.task.id))}
        data-testid={`task-node-${view.task.id}`}
      >
        <div className={classes.title}>
          <StatusIcon status={view.status} />
          <span className={classes.name} title={view.task.id}>
            {label}
          </span>
          <span className={classes.markers}>
            {reused && (
              <span
                className={`${classes.marker} ${classes.markerReuse}`}
                title={state?.reused_from ? `Reused from ${state.reused_from}` : "Cached"}
                aria-hidden
              >
                ↺
              </span>
            )}
            {!state && view.task.reuse && (
              <span className={`${classes.marker} ${classes.markerReuse}`} title="May be reused" aria-hidden>
                ↺?
              </span>
            )}
            {gates > 0 && (
              <span className={`${classes.marker} ${classes.markerGate}`} title={`${gates} gate failure(s)`} aria-hidden>
                ⚑
              </span>
            )}
          </span>
        </div>
        <div className={classes.meta}>
          <span>{view.task.enabled ? info.label : "Disabled"}</span>
          {typeof state?.duration_sec === "number" && view.status !== "running" && (
            <span>· {formatDuration(state.duration_sec)}</span>
          )}
          <span className={classes.markers}>
            {view.task.parsers.slice(0, 4).map((p, i) => (
              <span key={`${p}-${i}`} title={`Parser: ${p}`}>
                <PluginIcon name={parserIcon(p)} size={14} />
              </span>
            ))}
          </span>
        </div>
      </div>
      <Handle type="source" position={Position.Right} className={classes.handle} isConnectable={false} />
    </>
  );
});

export const GroupNode = memo(function GroupNode({ data }: NodeProps<GroupFlowNode>) {
  const { view, dim } = data;
  const { toggle } = useContext(GraphContext);
  return (
    <div className={[classes.group, dim && classes.dim].filter(Boolean).join(" ")} aria-label={`Component ${view.component}`}>
      <div className={classes.groupHeader}>
        <Tooltip label="Collapse component" openDelay={400}>
          <ActionIcon
            size="sm"
            variant="subtle"
            color="gray"
            aria-label={`Collapse ${view.component}`}
            onClick={(e) => {
              e.stopPropagation();
              toggle(view.component);
            }}
            className="nodrag"
          >
            <IconChevronDown size={16} />
          </ActionIcon>
        </Tooltip>
        <StatusIcon status={view.status} />
        <span className={classes.groupName} title={view.description ?? view.component}>
          {view.component}
        </span>
        <span title={`${view.summary.split(" ")[0]} tasks succeeded`}>{view.summary}</span>
      </div>
    </div>
  );
});

export const CollapsedNode = memo(function CollapsedNode({ data }: NodeProps<CollapsedFlowNode>) {
  const { view, dim, mark } = data;
  const { toggle } = useContext(GraphContext);
  const info = statusInfo(view.status);
  const className = cardClass(info.tone, [
    classes.collapsedCard,
    info.outline && classes.outline,
    view.status === "running" && classes.running,
    mark === "match" && classes.match,
    mark === "path" && classes.path,
    dim && classes.dim,
  ]);
  return (
    <>
      <Handle type="target" position={Position.Left} className={classes.handle} isConnectable={false} />
      <div
        className={className}
        role="button"
        tabIndex={0}
        aria-label={`Component ${view.component} (collapsed, ${view.taskIds.length} tasks): ${info.label}. Press Enter to expand.`}
        onKeyDown={onActivate(() => toggle(view.component))}
        data-testid={`component-node-${view.component}`}
      >
        <div className={classes.title}>
          <IconChevronRight size={14} aria-hidden />
          <StatusIcon status={view.status} />
          <span className={classes.name} title={view.description ?? view.component}>
            {view.component}
          </span>
          <span>{view.summary}</span>
        </div>
        <div className={classes.meta}>
          <span>{info.label}</span>
          <span>· {view.taskIds.length} tasks</span>
        </div>
      </div>
      <Handle type="source" position={Position.Right} className={classes.handle} isConnectable={false} />
    </>
  );
});

export const nodeTypes = { task: TaskNode, group: GroupNode, collapsed: CollapsedNode };
