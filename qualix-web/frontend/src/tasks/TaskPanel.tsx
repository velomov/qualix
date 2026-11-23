import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  Alert,
  Anchor,
  Badge,
  Button,
  Code,
  Group,
  Menu,
  ScrollArea,
  Stack,
  Table,
  Tabs,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import {
  IconChevronDown,
  IconFileAnalytics,
  IconHistory,
  IconInfoCircle,
  IconPlayerPlay,
  IconReport,
  IconTerminal2,
} from "@tabler/icons-react";
import type { TaskDocument, TaskState } from "../api/types";
import { useTask } from "../api/queries";
import { StatusBadge } from "../status/StatusBadge";
import { displayStatus, formatDuration, formatTime } from "../status/status";
import { LogViewer } from "../logs/LogViewer";
import { PluginIcon } from "../components/PluginIcon";
import { Empty, ErrorState, Loading } from "../components/states";
import { RUN_DENIED } from "../shell/permissions";

export type TaskAction = "deps" | "only" | "downstream" | "parse_only";

export interface TaskPanelProps {
  taskId: string;
  task: TaskDocument | undefined;
  state: TaskState | undefined;
  onSelect: (id: string) => void;
  canRun: boolean;
  onRun?: (action: TaskAction) => void;
  parserIcon?: (name: string) => string | undefined;
  /** initial tab */
  tab?: string;
}

const runLink = (id: string) => `/runs/${encodeURIComponent(id)}`;

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Table.Tr>
      <Table.Th w={130} style={{ verticalAlign: "top", fontWeight: 500 }}>
        <Text size="sm" c="dimmed">
          {label}
        </Text>
      </Table.Th>
      <Table.Td>{children}</Table.Td>
    </Table.Tr>
  );
}

function TaskChips({ ids, onSelect, empty = "–" }: { ids: string[]; onSelect: (id: string) => void; empty?: string }) {
  if (!ids.length) return <Text size="sm">{empty}</Text>;
  return (
    <Group gap={4}>
      {ids.map((id) => (
        <Badge
          key={id}
          component="button"
          type="button"
          variant="light"
          color="gray"
          onClick={() => onSelect(id)}
          style={{ cursor: "pointer", textTransform: "none" }}
          aria-label={`Select task ${id}`}
        >
          {id}
        </Badge>
      ))}
    </Group>
  );
}

function sourceLabel(source: string): { text: string; color: string } {
  if (source.startsWith("template:")) return { text: source, color: "violet" };
  if (source.startsWith("component:")) return { text: source, color: "blue" };
  if (source.startsWith("profile:")) return { text: source, color: "orange" };
  if (source === "defaults") return { text: "defaults", color: "gray" };
  return { text: source, color: "teal" };
}

function Overview({ task, onSelect, parserIcon }: { task: TaskDocument; onSelect: (id: string) => void; parserIcon?: (n: string) => string | undefined }) {
  const sources = Object.entries(task.sources ?? {});
  return (
    <Stack gap="md">
      {task.description && <Text size="sm">{task.description}</Text>}
      {!task.enabled && (
        <Alert color="gray" p="xs">
          This task is disabled.
        </Alert>
      )}
      <Table withRowBorders={false} verticalSpacing={4} aria-label="Task definition">
        <Table.Tbody>
          <Row label="Commands">
            {task.has_command ? (
              <Stack gap={4}>
                {task.commands.map((c, i) => (
                  <Code key={i} block style={{ whiteSpace: "pre-wrap", wordBreak: "break-all" }}>
                    {c}
                  </Code>
                ))}
              </Stack>
            ) : (
              <Text size="sm" c="dimmed">
                None (parses reports produced elsewhere)
              </Text>
            )}
          </Row>
          <Row label="Working dir">
            <Code>{task.cwd}</Code>
          </Row>
          <Row label="${out}">
            <Code>{task.out}</Code>
          </Row>
          <Row label="Needs">
            <TaskChips ids={task.needs} onSelect={onSelect} />
          </Row>
          <Row label="After">
            <TaskChips ids={task.after} onSelect={onSelect} />
          </Row>
          <Row label="Parsers">
            {task.parse.length === 0 ? (
              <Text size="sm">–</Text>
            ) : (
              <Stack gap={4}>
                {task.parse.map((p, i) => (
                  <Group key={i} gap={6} wrap="nowrap" align="flex-start">
                    <PluginIcon name={parserIcon?.(p.with)} size={16} />
                    <Text size="sm" fw={600}>
                      {p.with}
                    </Text>
                    <Text size="xs" ff="monospace" c="dimmed" style={{ wordBreak: "break-all" }}>
                      {p.files.join(", ")}
                    </Text>
                  </Group>
                ))}
              </Stack>
            )}
          </Row>
          <Row label="Tags">
            {task.tags.length ? (
              <Group gap={4}>
                {task.tags.map((t) => (
                  <Badge key={t} size="sm" variant="outline">
                    {t}
                  </Badge>
                ))}
              </Group>
            ) : (
              <Text size="sm">–</Text>
            )}
          </Row>
          <Row label="Options">
            <Group gap={4}>
              <Badge size="sm" variant="light" color="gray">
                timeout {task.timeout_sec ? formatDuration(task.timeout_sec) : "none"}
              </Badge>
              {task.allow_failure && (
                <Badge size="sm" variant="light" color="orange">
                  allow_failure
                </Badge>
              )}
              {task.cache && (
                <Badge size="sm" variant="light" color="blue">
                  cache
                </Badge>
              )}
              {task.sinks && (
                <Badge size="sm" variant="light">
                  sinks: {task.sinks.join(", ")}
                </Badge>
              )}
            </Group>
          </Row>
        </Table.Tbody>
      </Table>
      <div>
        <Title order={4} size="h6" mb={4}>
          Where each field comes from
        </Title>
        {sources.length === 0 ? (
          <Text size="sm" c="dimmed">
            No provenance information.
          </Text>
        ) : (
          <Table withTableBorder striped aria-label="Provenance of the task fields">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Field</Table.Th>
                <Table.Th>Defined in</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {sources.map(([field, source]) => {
                const s = sourceLabel(source);
                return (
                  <Table.Tr key={field}>
                    <Table.Td>
                      <Code>{field}</Code>
                    </Table.Td>
                    <Table.Td>
                      <Badge size="sm" variant="light" color={s.color} style={{ textTransform: "none" }}>
                        {s.text}
                      </Badge>
                    </Table.Td>
                  </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
        )}
        <Anchor component={Link} to={`/config?tab=forms&node=${encodeURIComponent(`task:${task.id}`)}`} size="sm" mt={6} display="inline-block">
          Edit the report parsing of this task
        </Anchor>
      </div>
    </Stack>
  );
}

function Results({ state }: { state: TaskState | undefined }) {
  if (!state) return <Empty title="Never run">This task has no result in the session yet.</Empty>;
  return (
    <Stack gap="sm">
      <Group gap="xs">
        <StatusBadge status={displayStatus(state)} size="md" />
        {state.allow_failure && (
          <Badge color="orange" variant="outline">
            failure allowed
          </Badge>
        )}
        {(state.cached || state.reused_from) && (
          <Badge color="blue" variant="light" leftSection="↺">
            {state.reused_from ? "reused" : "cached"}
          </Badge>
        )}
      </Group>
      {state.message && (
        <Alert color={state.ok ? "gray" : "red"} p="xs" icon={<IconInfoCircle size={16} />}>
          {state.message}
        </Alert>
      )}
      <Table withRowBorders={false} verticalSpacing={4} aria-label="Task result">
        <Table.Tbody>
          <Row label="Run">
            {state.run_id ? (
              <Anchor component={Link} to={runLink(state.run_id)} size="sm">
                {state.run_id}
              </Anchor>
            ) : (
              "–"
            )}
          </Row>
          {state.reused_from && (
            <Row label="Reused from">
              <Anchor component={Link} to={runLink(state.reused_from)} size="sm">
                {state.reused_from}
              </Anchor>
            </Row>
          )}
          <Row label="Exit code">
            <Text size="sm">{state.exit_code ?? "–"}</Text>
          </Row>
          <Row label="Duration">
            <Text size="sm">{formatDuration(state.duration_sec)}</Text>
          </Row>
          <Row label="Started">
            <Text size="sm">{formatTime(state.started)}</Text>
          </Row>
          <Row label="Finished">
            <Text size="sm">{formatTime(state.finished)}</Text>
          </Row>
          <Row label="Records">
            <Text size="sm">{state.records}</Text>
          </Row>
          <Row label="Events">
            <Text size="sm">{state.events}</Text>
          </Row>
        </Table.Tbody>
      </Table>
      <div>
        <Title order={4} size="h6" mb={4}>
          Gate failures
        </Title>
        {state.gate_failures.length === 0 ? (
          <Text size="sm" c="dimmed">
            None
          </Text>
        ) : (
          <Stack gap={4}>
            {state.gate_failures.map((g, i) => (
              <Alert key={i} color="red" variant="outline" p={6} icon={<span aria-hidden>⚑</span>}>
                <Text size="sm">{g}</Text>
              </Alert>
            ))}
          </Stack>
        )}
      </div>
    </Stack>
  );
}

function History({ taskId }: { taskId: string }) {
  const q = useTask(taskId);
  if (q.isPending) return <Loading />;
  if (q.isError) return <ErrorState error={q.error} retry={() => void q.refetch()} />;
  if (!q.data.history.length) return <Empty title="No history">This task has not run yet.</Empty>;
  return (
    <Table striped highlightOnHover aria-label="Task history">
      <Table.Thead>
        <Table.Tr>
          <Table.Th>Status</Table.Th>
          <Table.Th>Run</Table.Th>
          <Table.Th>Started</Table.Th>
          <Table.Th>Duration</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {q.data.history.map((h, i) => (
          <Table.Tr key={`${h.run_id}-${i}`}>
            <Table.Td>
              <Group gap={4} wrap="nowrap">
                <StatusBadge status={displayStatus(h)} />
                {(h.cached || h.reused_from) && (
                  <Tooltip label={h.reused_from ? `Reused from ${h.reused_from}` : "Cached"}>
                    <Text size="sm" c="blue" aria-label="reused">
                      ↺
                    </Text>
                  </Tooltip>
                )}
              </Group>
            </Table.Td>
            <Table.Td>
              {h.run_id ? (
                <Anchor component={Link} to={runLink(h.run_id)} size="sm">
                  {h.run_id}
                </Anchor>
              ) : (
                "–"
              )}
            </Table.Td>
            <Table.Td>
              <Text size="sm">{formatTime(h.started)}</Text>
            </Table.Td>
            <Table.Td>
              <Text size="sm">{formatDuration(h.duration_sec)}</Text>
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

export function RunMenu({ canRun, onRun, hasParsers }: { canRun: boolean; onRun?: (a: TaskAction) => void; hasParsers: boolean }) {
  if (!onRun) return null;
  const main = (
    <Button size="xs" leftSection={<IconPlayerPlay size={14} />} disabled={!canRun} onClick={() => onRun("deps")}>
      Run
    </Button>
  );
  return (
    <Group gap={0} wrap="nowrap">
      {canRun ? main : <Tooltip label={RUN_DENIED}>{main}</Tooltip>}
      <Menu position="bottom-end" withArrow>
        <Menu.Target>
          <Button size="xs" px={6} disabled={!canRun} aria-label="More run options" style={{ borderLeft: "1px solid rgba(255,255,255,.3)" }}>
            <IconChevronDown size={14} />
          </Button>
        </Menu.Target>
        <Menu.Dropdown>
          <Menu.Item onClick={() => onRun("deps")}>Run (with its needs)</Menu.Item>
          <Menu.Item onClick={() => onRun("only")}>Run only this</Menu.Item>
          <Menu.Item onClick={() => onRun("downstream")}>Run with downstream</Menu.Item>
          <Menu.Item onClick={() => onRun("parse_only")} disabled={!hasParsers}>
            Parse reports only
          </Menu.Item>
        </Menu.Dropdown>
      </Menu>
    </Group>
  );
}

/** The content of the task side panel (Drawer). */
export function TaskPanel({ taskId, task, state, onSelect, canRun, onRun, parserIcon, tab: initialTab = "overview" }: TaskPanelProps) {
  const [tab, setTab] = useState<string | null>(initialTab);
  const status = displayStatus(state);
  return (
    <Stack gap="sm" h="100%">
      <Group justify="space-between" wrap="nowrap" align="flex-start">
        <Stack gap={2} style={{ minWidth: 0 }}>
          <Text fw={700} size="lg" ff="monospace" style={{ wordBreak: "break-all" }}>
            {taskId}
          </Text>
          <Group gap={6}>
            <StatusBadge status={status} />
            {state?.duration_sec !== undefined && state?.duration_sec !== null && (
              <Text size="xs" c="dimmed">
                {formatDuration(state.duration_sec)}
              </Text>
            )}
            {state?.finished && (
              <Text size="xs" c="dimmed">
                · {formatTime(state.finished)}
              </Text>
            )}
          </Group>
        </Stack>
        <RunMenu canRun={canRun} onRun={onRun} hasParsers={(task?.parse.length ?? 0) > 0} />
      </Group>
      {!task && (
        <Alert color="orange" p="xs">
          This task is not in the current configuration.
        </Alert>
      )}
      <Tabs value={tab} onChange={setTab} keepMounted={false} style={{ flex: 1, display: "flex", flexDirection: "column", minHeight: 0 }}>
        <Tabs.List>
          <Tabs.Tab value="overview" leftSection={<IconFileAnalytics size={14} />}>
            Overview
          </Tabs.Tab>
          <Tabs.Tab value="log" leftSection={<IconTerminal2 size={14} />}>
            Log
          </Tabs.Tab>
          <Tabs.Tab value="results" leftSection={<IconReport size={14} />}>
            Results
          </Tabs.Tab>
          <Tabs.Tab value="history" leftSection={<IconHistory size={14} />}>
            History
          </Tabs.Tab>
        </Tabs.List>
        <ScrollArea style={{ flex: 1 }} pt="sm" type="auto">
          <Tabs.Panel value="overview">
            {task ? <Overview task={task} onSelect={onSelect} parserIcon={parserIcon} /> : <Empty title="No definition" />}
          </Tabs.Panel>
          <Tabs.Panel value="log">
            {state?.run_id ? (
              <LogViewer runId={state.run_id} taskId={taskId} live={state.status === "running"} height="calc(100vh - 260px)" />
            ) : (
              <Empty title="No log">The task has not run yet.</Empty>
            )}
          </Tabs.Panel>
          <Tabs.Panel value="results">
            <Results state={state} />
          </Tabs.Panel>
          <Tabs.Panel value="history">
            <History taskId={taskId} />
          </Tabs.Panel>
        </ScrollArea>
      </Tabs>
    </Stack>
  );
}

