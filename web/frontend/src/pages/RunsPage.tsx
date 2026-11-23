import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Anchor, Badge, Group, ScrollArea, SegmentedControl, Stack, Table, Text, Title, Tooltip, VisuallyHidden } from "@mantine/core";
import { IconTerminal2, IconWorld } from "@tabler/icons-react";
import { useRuns } from "../api/queries";
import type { RunSummary } from "../api/types";
import { formatDuration, formatTime, isRunActive, secondsBetween } from "../status/status";
import { RunCounts, RunStatusBadge } from "../runs/RunStatusBadge";
import { RunActions } from "../runs/RunActions";
import { describeRequest } from "../runs/request";
import { usePermissions } from "../shell/permissions";
import { Empty, ErrorState, Loading } from "../components/states";

/** Re-renders every second while `active` (live durations). */
export function useTicker(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [active]);
  return now;
}

export function runDuration(run: RunSummary, now: number): number | null {
  return secondsBetween(run.started, run.finished, now);
}

type Filter = "all" | "active" | "failed";

export function RunsPage() {
  const runs = useRuns();
  const perms = usePermissions();
  const [filter, setFilter] = useState<Filter>("all");
  const anyActive = runs.data?.some((r) => isRunActive(r.status)) ?? false;
  const now = useTicker(anyActive);

  const list = (runs.data ?? []).filter((r) =>
    filter === "all" ? true : filter === "active" ? isRunActive(r.status) : r.status === "failed" || r.status === "error",
  );

  return (
    <Stack gap="sm" style={{ flex: 1, minHeight: 0 }}>
      <Group justify="space-between">
        <Title order={2} size="h4">
          Runs
        </Title>
        <SegmentedControl
          size="xs"
          value={filter}
          onChange={(v) => setFilter(v as Filter)}
          data={[
            { value: "all", label: "All" },
            { value: "active", label: "Active" },
            { value: "failed", label: "Failed" },
          ]}
          aria-label="Filter runs"
        />
      </Group>
      {runs.isPending && <Loading label="Loading runs…" />}
      {runs.isError && <ErrorState error={runs.error} title="Cannot load the runs" retry={() => void runs.refetch()} />}
      {runs.data && list.length === 0 && (
        <Empty title={filter === "all" ? "No runs yet" : "No matching run"}>
          {filter === "all" ? "Start one from the graph, or run qualix in a terminal." : null}
        </Empty>
      )}
      {list.length > 0 && (
        <ScrollArea style={{ flex: 1 }}>
          <Table striped highlightOnHover stickyHeader aria-label="Runs, newest first">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Status</Table.Th>
                <Table.Th>Run</Table.Th>
                <Table.Th>Source</Table.Th>
                <Table.Th>Selection</Table.Th>
                <Table.Th>Started</Table.Th>
                <Table.Th>Duration</Table.Th>
                <Table.Th>Tasks</Table.Th>
                <Table.Th>
                  <VisuallyHidden>Actions</VisuallyHidden>
                </Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {list.map((r) => (
                <Table.Tr key={r.run_id}>
                  <Table.Td>
                    <RunStatusBadge run={r} />
                  </Table.Td>
                  <Table.Td>
                    <Anchor component={Link} to={`/runs/${encodeURIComponent(r.run_id)}`} size="sm" ff="monospace">
                      {r.run_id}
                    </Anchor>
                  </Table.Td>
                  <Table.Td>
                    <Group gap={4} wrap="nowrap">
                      {r.source === "web" ? <IconWorld size={14} aria-hidden /> : <IconTerminal2 size={14} aria-hidden />}
                      <Text size="sm">{r.source}</Text>
                      {r.user && (
                        <Badge size="xs" variant="outline" color="gray" style={{ textTransform: "none" }}>
                          {r.user}
                        </Badge>
                      )}
                    </Group>
                  </Table.Td>
                  <Table.Td maw={320}>
                    <Tooltip label={r.selection.slice(0, 30).join(", ") + (r.selection.length > 30 ? "…" : "")} multiline maw={400} disabled={!r.selection.length}>
                      <Text size="sm" truncate>
                        {describeRequest(r.request, r.selection)}
                        {r.selection.length > 0 && (
                          <Text span size="xs" c="dimmed">
                            {" "}
                            ({r.selection.length} tasks)
                          </Text>
                        )}
                      </Text>
                    </Tooltip>
                  </Table.Td>
                  <Table.Td>
                    <Text size="sm">{formatTime(r.started ?? r.created)}</Text>
                  </Table.Td>
                  <Table.Td>
                    <Text size="sm">{formatDuration(runDuration(r, now))}</Text>
                  </Table.Td>
                  <Table.Td>
                    <RunCounts counts={r.counts} />
                  </Table.Td>
                  <Table.Td>
                    <RunActions run={r} canRun={perms.run} />
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </ScrollArea>
      )}
    </Stack>
  );
}
