import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  Background,
  BackgroundVariant,
  Controls,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type NodeMouseHandler,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  ActionIcon,
  Badge,
  Button,
  Group,
  Indicator,
  Loader,
  MultiSelect,
  Popover,
  Stack,
  Switch,
  Text,
  TextInput,
  Tooltip,
  useComputedColorScheme,
} from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import {
  IconArrowsMaximize,
  IconFilter,
  IconFocus2,
  IconLayoutNavbarCollapse,
  IconLayoutNavbarExpand,
  IconSearch,
  IconX,
} from "@tabler/icons-react";
import {
  adjacency,
  allTags,
  buildView,
  defaultCollapsed,
  downstreamClosure,
  EMPTY_FILTER,
  filterTasks,
  intersect,
  isFilterActive,
  searchTasks,
  structureKey,
  upstreamClosure,
  type GraphInput,
  type States,
  type TaskFilter,
} from "./model";
import { layoutView, type LayoutResult } from "./layout";
import { minimapColor, toFlowEdges, toFlowNodes } from "./flow";
import { GraphContext, nodeTypes, type FlowNode, type GraphCallbacks } from "./nodes";
import { edgeTypes, type RoutedEdge } from "./edges";
import { DISPLAY_STATUSES, statusInfo } from "../status/status";
import classes from "./graph.module.css";

export interface TaskGraphProps {
  input: GraphInput;
  states: States;
  selected: string | null;
  onSelect: (taskId: string | null) => void;
  /** parser name → Tabler icon name */
  parserIcon?: (parser: string) => string | undefined;
  /** extra toolbar content (run buttons, profile selector) */
  toolbar?: ReactNode;
  height?: number | string;
  /** label of the graph region for assistive technologies */
  label?: string;
}

const NO_ICON = () => undefined;

function setsKey(input: GraphInput): string {
  return input.components.map((c) => c.name).join("|");
}

function GraphInner({ input, states, selected, onSelect, parserIcon = NO_ICON, toolbar, height = "100%", label = "Task graph" }: TaskGraphProps) {
  const flow = useReactFlow();
  const colorScheme = useComputedColorScheme("light");
  const [query, setQuery] = useState("");
  const [debouncedQuery] = useDebouncedValue(query, 150);
  const [filter, setFilter] = useState<TaskFilter>(EMPTY_FILTER);
  const [focusMode, setFocusMode] = useState(false);
  const [hovered, setHovered] = useState<string | null>(null);
  const componentsKey = setsKey(input);
  const [collapsedState, setCollapsedState] = useState(() => ({ key: componentsKey, set: defaultCollapsed(input) }));
  // reset the collapsed set when another graph (other components) is shown
  const collapsed =
    collapsedState.key === componentsKey ? collapsedState.set : defaultCollapsed(input);
  const setCollapsed = useCallback(
    (update: (s: Set<string>) => Set<string>) =>
      setCollapsedState((prev) => ({ key: componentsKey, set: update(prev.key === componentsKey ? prev.set : defaultCollapsed(input)) })),
    [componentsKey, input],
  );

  const adj = useMemo(() => adjacency(input), [input]);
  const tags = useMemo(() => allTags(input), [input]);

  const visible = useMemo(() => {
    const filtered = filterTasks(input, states, filter);
    let focus: Set<string> | null = null;
    if (focusMode && selected && input.tasks.some((t) => t.id === selected)) {
      focus = new Set([selected, ...upstreamClosure(adj, selected), ...downstreamClosure(adj, selected)]);
    }
    return intersect(filtered, focus);
    // states only matter for the status filter
  }, [input, filter, focusMode, selected, adj, states]);

  // the selected task's component is expanded so that the task can be seen
  const effectiveCollapsed = useMemo(() => {
    const comp = selected ? input.tasks.find((t) => t.id === selected)?.component : null;
    if (!comp || !collapsed.has(comp)) return collapsed;
    const copy = new Set(collapsed);
    copy.delete(comp);
    return copy;
  }, [collapsed, selected, input]);

  const view = useMemo(
    () => buildView(input, states, { collapsed: effectiveCollapsed, visible }),
    [input, states, effectiveCollapsed, visible],
  );
  const key = useMemo(() => structureKey(view), [view]);

  const [layout, setLayout] = useState<{ key: string; result: LayoutResult } | null>(null);
  const [layoutError, setLayoutError] = useState<string | null>(null);
  const viewRef = useRef(view);
  viewRef.current = view;
  useEffect(() => {
    let alive = true;
    layoutView(viewRef.current)
      .then((result) => {
        if (alive) {
          setLayout({ key, result });
          setLayoutError(null);
        }
      })
      .catch((e: unknown) => alive && setLayoutError(String(e)));
    return () => {
      alive = false;
    };
  }, [key]);

  const ready = layout?.key === key;
  const fittedKey = useRef<string | null>(null);
  useEffect(() => {
    if (ready && fittedKey.current !== key) {
      fittedKey.current = key;
      requestAnimationFrame(() => void flow.fitView({ padding: 0.08, duration: 200, maxZoom: 1.2 }));
    }
  }, [ready, key, flow]);

  // bring the selected task into view when it is outside the visible area
  const wrapperRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ready || !selected) return;
    const box = layout.result.boxes.get(selected);
    if (!box) return;
    const parent = view.nodes.find((n) => n.id === selected && n.kind === "task");
    const parentBox = parent?.kind === "task" && parent.parent ? layout.result.boxes.get(parent.parent) : undefined;
    const x = box.x + (parentBox?.x ?? 0) + box.width / 2;
    const y = box.y + (parentBox?.y ?? 0) + box.height / 2;
    const id = requestAnimationFrame(() => {
      const el = wrapperRef.current;
      const vp = flow.getViewport();
      if (!el) return;
      const sx = x * vp.zoom + vp.x;
      const sy = y * vp.zoom + vp.y;
      if (sx < 40 || sy < 40 || sx > el.clientWidth - 40 || sy > el.clientHeight - 40) {
        void flow.setCenter(x, y, { zoom: Math.max(vp.zoom, 0.8), duration: 250 });
      }
    });
    return () => cancelAnimationFrame(id);
    // only when the selection changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected, ready]);

  const matchesTasks = useMemo(() => searchTasks(input, debouncedQuery), [input, debouncedQuery]);
  const toVisible = useCallback(
    (ids: Iterable<string>) => {
      const out = new Set<string>();
      for (const id of ids) {
        const n = view.nodeOf.get(id);
        if (n) out.add(n);
        out.add(id);
      }
      return out;
    },
    [view],
  );
  const matches = useMemo(() => (matchesTasks ? toVisible(matchesTasks) : null), [matchesTasks, toVisible]);
  const path = useMemo(() => {
    if (!hovered) return null;
    const ids = [hovered, ...upstreamClosure(adj, hovered), ...downstreamClosure(adj, hovered)];
    return toVisible(ids);
  }, [hovered, adj, toVisible]);

  const nodes = useMemo(
    () => toFlowNodes(view, ready ? layout.result : null, { selected, matches, path }),
    [view, ready, layout, selected, matches, path],
  );
  const edges = useMemo(
    () => toFlowEdges(view, { selected, matches, path }, ready ? layout.result : null),
    [view, selected, matches, path, ready, layout],
  );

  const callbacks = useMemo<GraphCallbacks>(
    () => ({
      select: (id) => onSelect(id),
      toggle: (component) =>
        setCollapsed((s) => {
          const copy = new Set(s);
          if (copy.has(component)) copy.delete(component);
          else copy.add(component);
          return copy;
        }),
      parserIcon,
    }),
    [onSelect, parserIcon, setCollapsed],
  );

  const onNodeClick = useCallback<NodeMouseHandler<FlowNode>>(
    (_, node) => {
      if (node.type === "task") onSelect(node.id);
      else if (node.type === "collapsed") callbacks.toggle(node.data.view.component);
    },
    [onSelect, callbacks],
  );
  const onNodeEnter = useCallback<NodeMouseHandler<FlowNode>>((_, node) => {
    if (node.type === "task") setHovered(node.id);
  }, []);
  const onNodeLeave = useCallback<NodeMouseHandler<FlowNode>>(() => setHovered(null), []);

  const filterCount = filter.tags.length + filter.components.length + filter.statuses.length;
  const matchCount = matchesTasks?.size ?? null;
  const big = view.nodes.length > 120;

  return (
    <GraphContext.Provider value={callbacks}>
      <Stack gap={6} h={height}>
        <Group gap="xs" wrap="wrap" justify="space-between">
          <Group gap="xs" wrap="nowrap">
            <TextInput
              size="xs"
              w={220}
              placeholder="Search tasks, tags, parsers"
              aria-label="Search tasks"
              leftSection={<IconSearch size={14} />}
              value={query}
              onChange={(e) => setQuery(e.currentTarget.value)}
              rightSection={
                query ? (
                  <ActionIcon size="xs" variant="subtle" color="gray" aria-label="Clear search" onClick={() => setQuery("")}>
                    <IconX size={12} />
                  </ActionIcon>
                ) : null
              }
            />
            {matchCount !== null && (
              <Text size="xs" c="dimmed" aria-live="polite">
                {matchCount} match{matchCount === 1 ? "" : "es"}
              </Text>
            )}
            <Popover position="bottom-start" shadow="md" width={300} trapFocus>
              <Popover.Target>
                <Indicator label={filterCount} size={16} disabled={!filterCount}>
                  <Button size="xs" variant="default" leftSection={<IconFilter size={14} />}>
                    Filter
                  </Button>
                </Indicator>
              </Popover.Target>
              <Popover.Dropdown>
                <Stack gap="xs">
                  <MultiSelect
                    size="xs"
                    label="Status"
                    data={DISPLAY_STATUSES.map((s) => ({ value: s, label: statusInfo(s).label }))}
                    value={filter.statuses}
                    onChange={(v) => setFilter((f) => ({ ...f, statuses: v as TaskFilter["statuses"] }))}
                    clearable
                    comboboxProps={{ withinPortal: false }}
                  />
                  <MultiSelect
                    size="xs"
                    label="Component"
                    data={input.components.map((c) => c.name)}
                    value={filter.components}
                    onChange={(v) => setFilter((f) => ({ ...f, components: v }))}
                    searchable
                    clearable
                    comboboxProps={{ withinPortal: false }}
                  />
                  <MultiSelect
                    size="xs"
                    label="Tag"
                    data={tags}
                    value={filter.tags}
                    onChange={(v) => setFilter((f) => ({ ...f, tags: v }))}
                    searchable
                    clearable
                    nothingFoundMessage="No tags"
                    comboboxProps={{ withinPortal: false }}
                  />
                  {isFilterActive(filter) && (
                    <Button size="xs" variant="subtle" onClick={() => setFilter(EMPTY_FILTER)}>
                      Clear filters
                    </Button>
                  )}
                </Stack>
              </Popover.Dropdown>
            </Popover>
            <Tooltip label="Collapse all components">
              <ActionIcon
                variant="default"
                aria-label="Collapse all components"
                onClick={() => setCollapsed(() => new Set(input.components.map((c) => c.name)))}
              >
                <IconLayoutNavbarCollapse size={16} />
              </ActionIcon>
            </Tooltip>
            <Tooltip label="Expand all components">
              <ActionIcon variant="default" aria-label="Expand all components" onClick={() => setCollapsed(() => new Set())}>
                <IconLayoutNavbarExpand size={16} />
              </ActionIcon>
            </Tooltip>
            <Tooltip label="Fit view">
              <ActionIcon variant="default" aria-label="Fit view" onClick={() => void flow.fitView({ padding: 0.08, duration: 200 })}>
                <IconArrowsMaximize size={16} />
              </ActionIcon>
            </Tooltip>
            <Tooltip label={selected ? "Show only the selected task's upstream and downstream" : "Select a task first"}>
              <div>
                <Switch
                  size="xs"
                  label={
                    <Group gap={4} wrap="nowrap">
                      <IconFocus2 size={14} aria-hidden />
                      Focus
                    </Group>
                  }
                  checked={focusMode}
                  disabled={!selected}
                  onChange={(e) => setFocusMode(e.currentTarget.checked)}
                />
              </div>
            </Tooltip>
            {visible && (
              <Badge variant="light" color="blue" size="sm">
                {visible.size} of {input.tasks.length} tasks shown
              </Badge>
            )}
          </Group>
          <Group gap="xs" wrap="nowrap">
            {toolbar}
          </Group>
        </Group>
        <div ref={wrapperRef} className={classes.wrapper} role="region" aria-label={label} style={{ flex: 1 }}>
          {(!ready || layoutError) && (
            <div className={classes.loading}>
              {layoutError ? (
                <Text c="red" size="sm">
                  Layout failed: {layoutError}
                </Text>
              ) : (
                <Loader size="sm" aria-label="Laying out the graph" />
              )}
            </div>
          )}
          {ready && view.nodes.length === 0 && (
            <div className={classes.loading}>
              <Text c="dimmed" size="sm">
                No task matches.
              </Text>
            </div>
          )}
          <ReactFlow<FlowNode, RoutedEdge>
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            edgeTypes={edgeTypes}
            colorMode={colorScheme}
            onNodeClick={onNodeClick}
            onNodeMouseEnter={onNodeEnter}
            onNodeMouseLeave={onNodeLeave}
            nodesDraggable={false}
            nodesConnectable={false}
            elementsSelectable={false}
            nodesFocusable={false}
            edgesFocusable={false}
            onlyRenderVisibleElements={big}
            minZoom={0.1}
            maxZoom={2}
            proOptions={{ hideAttribution: true }}
            onPaneClick={() => setHovered(null)}
          >
            <Background variant={BackgroundVariant.Dots} gap={18} size={1} />
            <Controls showInteractive={false} position="bottom-left" />
            <MiniMap<FlowNode> pannable zoomable nodeColor={minimapColor} ariaLabel="Graph overview" position="bottom-right" />
          </ReactFlow>
        </div>
      </Stack>
    </GraphContext.Provider>
  );
}

export function TaskGraph(props: TaskGraphProps) {
  return (
    <ReactFlowProvider>
      <GraphInner {...props} />
    </ReactFlowProvider>
  );
}
