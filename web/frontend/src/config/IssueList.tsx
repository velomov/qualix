import { Alert, Badge, Group, Stack, Text, UnstyledButton } from "@mantine/core";
import { IconAlertTriangle, IconCircleCheck, IconCircleX } from "@tabler/icons-react";
import type { CheckDocument, CheckIssue } from "../api/types";

export function IssueList({ check, onPick }: { check: CheckDocument; onPick?: (issue: CheckIssue) => void }) {
  const valid = check.valid && check.kind !== "error";
  return (
    <Stack gap={6}>
      <Alert
        p="xs"
        color={valid ? "green" : "red"}
        icon={valid ? <IconCircleCheck size={16} /> : <IconCircleX size={16} />}
        title={valid ? "Valid" : check.kind === "error" ? "Cannot be loaded" : `${check.errors.length} error${check.errors.length === 1 ? "" : "s"}`}
      >
        {check.message && <Text size="sm">{check.message}</Text>}
        {check.summary && (
          <Text size="xs" c="dimmed">
            {check.summary.components} components · {check.summary.tasks} tasks · {check.summary.sinks} sinks
          </Text>
        )}
      </Alert>
      {[...check.errors.map((e) => ({ ...e, level: "error" as const })), ...check.warnings.map((w) => ({ ...w, level: "warning" as const }))].map((issue, i) => (
        <UnstyledButton
          key={i}
          onClick={() => onPick?.(issue)}
          disabled={!onPick || !issue.location}
          aria-label={`${issue.level}: ${issue.message}${issue.location ? ` at ${issue.location}` : ""}`}
          style={{
            padding: 6,
            borderRadius: 4,
            border: "1px solid var(--mantine-color-default-border)",
            borderLeft: `4px solid var(--mantine-color-${issue.level === "error" ? "red" : "orange"}-6)`,
          }}
        >
          <Group gap={6} wrap="nowrap" align="flex-start">
            {issue.level === "error" ? (
              <IconCircleX size={16} color="var(--mantine-color-red-6)" aria-hidden />
            ) : (
              <IconAlertTriangle size={16} color="var(--mantine-color-orange-6)" aria-hidden />
            )}
            <Stack gap={2} style={{ minWidth: 0 }}>
              <Text size="sm" style={{ wordBreak: "break-word" }}>
                {issue.message}
              </Text>
              {(issue.location || issue.field) && (
                <Group gap={4}>
                  {issue.location && (
                    <Badge size="xs" variant="light" style={{ textTransform: "none" }}>
                      {issue.location}
                    </Badge>
                  )}
                  {issue.field && (
                    <Badge size="xs" variant="outline" color="gray" style={{ textTransform: "none" }}>
                      {issue.field}
                    </Badge>
                  )}
                </Group>
              )}
            </Stack>
          </Group>
        </UnstyledButton>
      ))}
    </Stack>
  );
}
