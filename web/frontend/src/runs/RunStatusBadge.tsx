import { Group, Text, Tooltip } from "@mantine/core";
import type { RunSummary, TaskStatus } from "../api/types";
import { StatusBadge, StatusIcon } from "../status/StatusBadge";
import { runStatusInfo, type DisplayStatus } from "../status/status";

export function RunStatusBadge({ run, size = "sm" }: { run: Pick<RunSummary, "status">; size?: "sm" | "md" | "lg" }) {
  return <StatusBadge status={runStatusInfo(run.status).status} size={size} />;
}

const ORDER: TaskStatus[] = ["success", "failed", "error", "blocked", "running", "queued", "skipped", "cancelled"];

/** Compact per-status counts: icon + number, with a text alternative. */
export function RunCounts({ counts }: { counts: RunSummary["counts"] }) {
  const entries = ORDER.filter((s) => (counts?.[s] ?? 0) > 0);
  if (!entries.length) return <Text size="xs" c="dimmed">–</Text>;
  return (
    <Group gap={8} wrap="nowrap">
      {entries.map((s) => (
        <Tooltip key={s} label={`${counts[s]} ${s}`}>
          <Group gap={2} wrap="nowrap" aria-label={`${counts[s]} ${s}`}>
            <StatusIcon status={s as DisplayStatus} size={14} />
            <Text size="xs">{counts[s]}</Text>
          </Group>
        </Tooltip>
      ))}
    </Group>
  );
}
