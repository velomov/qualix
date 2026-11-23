import { useCallback, useEffect, useMemo, useReducer, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  Accordion,
  Alert,
  Anchor,
  Badge,
  Group,
  Paper,
  Progress,
  ScrollArea,
  Stack,
  Table,
  Tabs,
  Text,
  Title,
  Tooltip,
  UnstyledButton,
} from "@mantine/core";
import { useQueryClient } from "@tanstack/react-query";
import { IconAlertTriangle, IconArrowLeft, IconInfoCircle, IconMessage, IconSend, IconTerminal2, IconListDetails } from "@tabler/icons-react";
import { sseUrl } from "../api/client";
import { keys, useGraph, useRun } from "../api/queries";
import { useEventStream } from "../api/sse";
import type { ProtocolMessage, RunDetail } from "../api/types";
import { initialRunState, runProgress, runReducer } from "../runs/reducer";
import { fromPlan } from "../graph/model";
import { TaskGraph } from "../graph/TaskGraph";
import { StatusBadge, StatusIcon } from "../status/StatusBadge";
import { displayStatus, formatDuration, formatTime, isRunActive, statusInfo, type DisplayStatus } from "../status/status";
import { RunStatusBadge, RunCounts } from "../runs/RunStatusBadge";
import { RunActions } from "../runs/RunActions";
import { describeRequest } from "../runs/request";
import { LogViewer } from "../logs/LogViewer";
import { usePermissions } from "../shell/permissions";
import { useParserIcons } from "../components/useParserIcons";
import { Empty, ErrorState, Loading } from "../components/states";
import { useTicker, runDuration } from "./RunsPage";

const PROGRESS_ORDER: DisplayStatus[] = ["success", "gate_failed", "failed", "error", "blocked", "skipped", "cancelled", "running"];

function isProtocolMessage(v: unknown): v is ProtocolMessage {
  return !!v && typeof v === "object" && typeof (v as { type?: unknown }).type === "string";
}

const MESSAGE_TYPES = [
  "run_queued",
  "run_started",
  "task_started",
  "task_finished",
  "sink_started",
  "sink_progress",
  "sink_finished",
  "message",
  "run_finished",
];

function RunView({ detail, runId }: { detail: RunDetail; runId: string }) {
  const client = useQueryClient();
  const perms = usePermissions();
  const parserIcon = useParserIcons();
  const graph = useGraph([]);
  const [state, dispatch] = useReducer(runReducer, detail, initialRunState);
  const [params, setParams] = useSearchParams();
  const selected = params.get("task");
  const [tab, setTab] = useState<string | null>("tasks");
  const [closedGroups, setClosedGroups] = useState<string[]>([]);

  useEffect(() => dispatch({ type: "snapshot", detail }), [detail]);

  // only runs started here have an event stream; terminal runs are polled (see useRun below)
  const [streamWanted] = useState(() => detail.run.source === "web" && isRunActive(detail.run.status));
  const handlers = useMemo(() => {
    const h: Record<string, (data: unknown, id: number | null) => void> = {};
    for (const type of MESSAGE_TYPES) {
      h[type] = (data, id) => {
        if (isProtocolMessage(data)) dispatch({ type: "message", seq: id, message: data });
      };
    }
    return h;
  }, []);
  const streamStatus = useEventStream({
    url: streamWanted ? (last) => sseUrl.run(runId, last ?? undefined) : null,
    handlers,
    shouldClose: (event) => event === "run_finished",
  });
  useEffect(() => {
    if (streamStatus === "closed") {
      void client.invalidateQueries({ queryKey: keys.run(runId) });
      void client.invalidateQueries({ queryKey: keys.session });
    }
  }, [streamStatus, client, runId]);

  const select = useCallback(
    (id: string | null) => {
      setParams(
        (p) => {
          const n = new URLSearchParams(p);
          if (id) n.set("task", id);
          else n.delete("task");
          return n;
        },
        { replace: true },
      );
      if (id) setTab("log");
    },
    [setParams],
  );

  const input = useMemo(() => fromPlan(state.plan.length ? state.plan : Object.keys(state.tasks).map((id) => ({
    id,
    name: id.includes(":") ? id.slice(id.indexOf(":") + 1) : id,
    component: id.includes(":") ? id.slice(0, id.indexOf(":")) : null,
    needs: [],
    after: [],
    explicit: true,
    reuse: false,
  })), graph.data), [state.plan, state.tasks, graph.data]);
  const progress = runProgress(state);
  const active = isRunActive(state.run.status);
  const now = useTicker(active);
  const run = state.run;

  const grouped = useMemo(() => {
    const groups = new Map<DisplayStatus, string[]>();
    for (const t of input.tasks) {
      const s = state.tasks[t.id] ? displayStatus(state.tasks[t.id]) : "queued";
      const list = groups.get(s) ?? [];
      list.push(t.id);
      groups.set(s, list);
    }
    return [...groups.entries()].sort((a, b) => statusInfo(b[0]).rank - statusInfo(a[0]).rank);
  }, [input, state.tasks]);

  const sinks = Object.entries(state.sinks);
  const selectedState = selected ? state.tasks[selected] : undefined;

  return (
    <Stack gap="sm" style={{ flex: 1, minHeight: 0 }}>
      <Group justify="space-between" wrap="nowrap">
        <Group gap="sm" wrap="nowrap">
          <Anchor component={Link} to="/runs" aria-label="Back to the runs" c="dimmed">
            <IconArrowLeft size={18} />
          </Anchor>
          <Title order={2} size="h4" ff="monospace">
            {run.run_id}
          </Title>
          <RunStatusBadge run={run} size="md" />
          <Badge variant="outline" color="gray" style={{ textTransform: "none" }}>
            {run.source}
            {run.user ? ` · ${run.user}` : ""}
          </Badge>
          {streamWanted && streamStatus !== "closed" && (
            <Badge variant="dot" color={streamStatus === "open" ? "green" : "orange"}>
              {streamStatus === "open" ? "live" : streamStatus}
            </Badge>
          )}
        </Group>
        <RunActions run={run} canRun={perms.run} size="xs" />
      </Group>
      <Paper withBorder p="xs">
        <Group gap="lg" wrap="wrap">
          <Text size="sm">{describeRequest(run.request, run.selection)}</Text>
          <Text size="sm" c="dimmed">
            Started {formatTime(run.started ?? run.created)}
          </Text>
          <Text size="sm" c="dimmed">
            Duration {formatDuration(runDuration(run, now))}
          </Text>
          <RunCounts counts={run.counts} />
          {state.execute === false && <Badge color="gray">parse only</Badge>}
        </Group>
        <Group gap="xs" mt={6} wrap="nowrap">
          <Progress.Root size={14} style={{ flex: 1 }} aria-label={`${progress.done} of ${progress.total} tasks finished`}>
            {PROGRESS_ORDER.map((s) => {
              const n = progress.byStatus[s] ?? 0;
              if (!n || !progress.total) return null;
              const info = statusInfo(s);
              return (
                <Tooltip key={s} label={`${n} ${info.label}`}>
                  <Progress.Section value={(n / progress.total) * 100} color={info.color} animated={s === "running"} striped={s === "running" || info.outline}>
                    <Progress.Label>{n}</Progress.Label>
                  </Progress.Section>
                </Tooltip>
              );
            })}
          </Progress.Root>
          <Text size="xs" c="dimmed" style={{ whiteSpace: "nowrap" }}>
            {progress.done}/{progress.total} done
          </Text>
        </Group>
        {state.finalMessage && (
          <Text size="sm" mt={4}>
            {state.finalMessage}
          </Text>
        )}
      </Paper>
      <div style={{ height: 380, display: "flex", flexDirection: "column" }}>
        {input.tasks.length ? (
          <TaskGraph input={input} states={state.tasks} selected={selected} onSelect={select} parserIcon={parserIcon} label="Tasks of this run" />
        ) : (
          <Empty title={active ? "Waiting for the plan…" : "No task in this run"} />
        )}
      </div>
      <Tabs value={tab} onChange={setTab} keepMounted={false} style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
        <Tabs.List>
          <Tabs.Tab value="tasks" leftSection={<IconListDetails size={14} />}>
            Tasks
          </Tabs.Tab>
          <Tabs.Tab value="log" leftSection={<IconTerminal2 size={14} />}>
            Log{selected ? `: ${selected}` : ""}
          </Tabs.Tab>
          <Tabs.Tab value="sinks" leftSection={<IconSend size={14} />}>
            Sinks ({sinks.length})
          </Tabs.Tab>
          <Tabs.Tab value="messages" leftSection={<IconMessage size={14} />}>
            Messages ({state.messages.length})
          </Tabs.Tab>
        </Tabs.List>
        <ScrollArea style={{ flex: 1 }} pt="xs" type="auto">
          <Tabs.Panel value="tasks">
            <Accordion
              multiple
              value={grouped.map(([s]) => s).filter((s) => !closedGroups.includes(s))}
              onChange={(open) => setClosedGroups(grouped.map(([s]) => s as string).filter((s) => !open.includes(s)))}
              variant="separated"
              chevronPosition="left"
            >
              {grouped.map(([s, ids]) => (
                <Accordion.Item key={s} value={s}>
                  <Accordion.Control>
                    <Group gap={6}>
                      <StatusIcon status={s} />
                      <Text size="sm" fw={600}>
                        {statusInfo(s).label}
                      </Text>
                      <Badge size="xs" variant="light" color={statusInfo(s).color}>
                        {ids.length}
                      </Badge>
                    </Group>
                  </Accordion.Control>
                  <Accordion.Panel>
                    <Table verticalSpacing={2} aria-label={`${statusInfo(s).label} tasks`}>
                      <Table.Tbody>
                        {ids.map((id) => {
                          const t = state.tasks[id];
                          return (
                            <Table.Tr key={id} bg={id === selected ? "var(--mantine-color-default-hover)" : undefined}>
                              <Table.Td>
                                <UnstyledButton onClick={() => select(id)} aria-label={`Show the log of ${id}`}>
                                  <Text size="sm" ff="monospace" td="underline">
                                    {id}
                                  </Text>
                                </UnstyledButton>
                              </Table.Td>
                              <Table.Td w={90}>
                                <Text size="xs">{formatDuration(t?.duration_sec)}</Text>
                              </Table.Td>
                              <Table.Td>
                                <Group gap={4} wrap="nowrap">
                                  {(t?.cached || t?.reused_from) && (
                                    <Badge size="xs" color="blue" variant="light">
                                      ↺ {t.reused_from ? `reused from ${t.reused_from}` : "cached"}
                                    </Badge>
                                  )}
                                  {(t?.gate_failures.length ?? 0) > 0 && (
                                    <Badge size="xs" color="red" variant="outline">
                                      ⚑ {t?.gate_failures.length} gate
                                    </Badge>
                                  )}
                                  <Text size="xs" c="dimmed" truncate maw={480}>
                                    {t?.message}
                                  </Text>
                                </Group>
                              </Table.Td>
                            </Table.Tr>
                          );
                        })}
                      </Table.Tbody>
                    </Table>
                  </Accordion.Panel>
                </Accordion.Item>
              ))}
            </Accordion>
          </Tabs.Panel>
          <Tabs.Panel value="log">
            {!selected ? (
              <Empty title="Select a task">Click a task in the graph or in the task list to see its log.</Empty>
            ) : (
              <Stack gap="xs">
                <Group gap="xs">
                  <Text fw={600} ff="monospace">
                    {selected}
                  </Text>
                  <StatusBadge status={selectedState ? displayStatus(selectedState) : "queued"} />
                  {selectedState?.message && (
                    <Text size="sm" c="dimmed">
                      {selectedState.message}
                    </Text>
                  )}
                </Group>
                {selectedState && selectedState.status !== "queued" ? (
                  <LogViewer runId={runId} taskId={selected} live={selectedState.status === "running"} height={360} />
                ) : (
                  <Empty title="Not started yet" />
                )}
              </Stack>
            )}
          </Tabs.Panel>
          <Tabs.Panel value="sinks">
            {sinks.length === 0 ? (
              <Empty title="No sink activity">{active ? "Sinks run at the end of the run." : "No sink ran."}</Empty>
            ) : (
              <Table aria-label="Sinks">
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Sink</Table.Th>
                    <Table.Th>Status</Table.Th>
                    <Table.Th>Duration</Table.Th>
                    <Table.Th>Progress</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {sinks.map(([name, s]) => (
                    <Table.Tr key={name}>
                      <Table.Td>
                        <Text size="sm" fw={600}>
                          {name}
                        </Text>
                      </Table.Td>
                      <Table.Td>
                        <StatusBadge status={s.status === "running" ? "running" : s.status === "error" ? "error" : "success"} />
                      </Table.Td>
                      <Table.Td>
                        <Text size="sm">{formatDuration(s.duration_sec)}</Text>
                      </Table.Td>
                      <Table.Td>
                        {s.error && (
                          <Text size="sm" c="red">
                            {s.error}
                          </Text>
                        )}
                        <Stack gap={0}>
                          {s.messages.slice(-5).map((m, i) => (
                            <Text key={i} size="xs" c="dimmed">
                              {m}
                            </Text>
                          ))}
                        </Stack>
                      </Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            )}
          </Tabs.Panel>
          <Tabs.Panel value="messages">
            {state.messages.length === 0 ? (
              <Empty title="No messages" />
            ) : (
              <Stack gap={4}>
                {state.messages.map((m, i) => (
                  <Alert
                    key={i}
                    p={6}
                    color={m.level === "error" ? "red" : m.level === "warning" ? "orange" : "gray"}
                    icon={m.level === "info" ? <IconInfoCircle size={16} /> : <IconAlertTriangle size={16} />}
                    title={
                      <Group gap={6}>
                        <Text size="xs" fw={700} tt="uppercase">
                          {m.level}
                        </Text>
                        <Text size="xs" c="dimmed">
                          {formatTime(m.time)}
                        </Text>
                        {m.task && (
                          <Anchor size="xs" component="button" onClick={() => select(m.task)}>
                            {m.task}
                          </Anchor>
                        )}
                      </Group>
                    }
                  >
                    <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>
                      {m.text}
                    </Text>
                  </Alert>
                ))}
              </Stack>
            )}
          </Tabs.Panel>
        </ScrollArea>
      </Tabs>
    </Stack>
  );
}

export function RunDetailPage() {
  const { runId = "" } = useParams();
  const run = useRun(runId);
  const active = run.data ? isRunActive(run.data.run.status) : false;
  const cli = run.data?.run.source === "cli";
  // terminal runs have no stream: poll while they are active
  useEffect(() => {
    if (!(active && cli)) return;
    const id = setInterval(() => void run.refetch(), 2000);
    return () => clearInterval(id);
  }, [active, cli, run]);
  if (run.isPending) return <Loading label="Loading the run…" />;
  if (run.isError) return <ErrorState error={run.error} title={`Cannot load run ${runId}`} retry={() => void run.refetch()} />;
  return <RunView key={runId} detail={run.data} runId={runId} />;
}
