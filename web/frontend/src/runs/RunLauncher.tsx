import { useCallback, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { Alert, Badge, Button, Group, Modal, ScrollArea, Stack, Table, Text } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { IconAlertTriangle, IconPlayerPlay } from "@tabler/icons-react";
import { api, errorMessage, isApiError } from "../api/client";
import { handleGlobalRun } from "../api/queries";
import type { RunRequest } from "../api/types";
import { describeRequest } from "./request";
import { Loading, ErrorState } from "../components/states";

export interface LaunchSpec {
  request: RunRequest;
  title: string;
  /** shown above the plan (e.g. upstream tasks not green for `mode: only`) */
  warning?: ReactNode;
}

function PlanModal({ spec, onClose }: { spec: LaunchSpec; onClose: () => void }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const plan = useQuery({
    queryKey: ["plan", JSON.stringify(spec.request)],
    queryFn: () => api.planRun(spec.request),
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });
  const start = useMutation({
    mutationFn: () => api.startRun(spec.request),
    onSuccess: (run) => {
      handleGlobalRun(client, run);
      notifications.show({
        color: "blue",
        title: "Run queued",
        message: (
          <Group gap="xs">
            <Text size="sm">{run.run_id}</Text>
            <Button size="compact-xs" variant="light" onClick={() => navigate(`/runs/${encodeURIComponent(run.run_id)}`)}>
              Open
            </Button>
          </Group>
        ),
      });
      onClose();
    },
  });
  const tasks = plan.data?.tasks ?? [];
  const reused = tasks.filter((t) => t.reuse).length;
  return (
    <Modal opened onClose={onClose} title={<Text fw={600}>{spec.title}</Text>} size="lg" centered>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {describeRequest(spec.request)}
        </Text>
        {spec.warning && (
          <Alert color="orange" icon={<IconAlertTriangle size={16} />} p="xs">
            {spec.warning}
          </Alert>
        )}
        {plan.isPending && <Loading label="Computing the plan…" h={120} />}
        {plan.isError && <ErrorState error={plan.error} title="Cannot compute the plan" retry={() => void plan.refetch()} />}
        {plan.data && (
          <>
            <Group gap="xs">
              <Badge variant="light">{tasks.length} tasks</Badge>
              {reused > 0 && (
                <Badge variant="light" color="blue">
                  ↺ {reused} may be reused
                </Badge>
              )}
            </Group>
            {tasks.length === 0 ? (
              <Text size="sm">Nothing to run.</Text>
            ) : (
              <ScrollArea.Autosize mah={360}>
                <Table striped withTableBorder stickyHeader aria-label="Planned tasks in execution order">
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th w={40}>#</Table.Th>
                      <Table.Th>Task</Table.Th>
                      <Table.Th>Why</Table.Th>
                      <Table.Th>Reuse</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {tasks.map((t, i) => (
                      <Table.Tr key={t.id}>
                        <Table.Td>{i + 1}</Table.Td>
                        <Table.Td>
                          <Text size="sm" ff="monospace">
                            {t.id}
                          </Text>
                        </Table.Td>
                        <Table.Td>
                          {t.explicit ? (
                            <Badge size="xs" variant="light">
                              selected
                            </Badge>
                          ) : (
                            <Badge size="xs" variant="outline" color="gray">
                              dependency
                            </Badge>
                          )}
                        </Table.Td>
                        <Table.Td>
                          {t.reuse ? (
                            <Badge size="xs" color="blue" variant="light">
                              ↺ may be reused
                            </Badge>
                          ) : (
                            <Text size="xs" c="dimmed">
                              runs
                            </Text>
                          )}
                        </Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </ScrollArea.Autosize>
            )}
          </>
        )}
        {start.isError && (
          <Alert color="red" icon={<IconAlertTriangle size={16} />} role="alert">
            {isApiError(start.error, 429) ? "The run queue is full; try again when a run has finished." : errorMessage(start.error)}
          </Alert>
        )}
        <Group justify="flex-end" gap="xs">
          <Button variant="default" onClick={onClose}>
            Cancel
          </Button>
          <Button
            leftSection={<IconPlayerPlay size={14} />}
            loading={start.isPending}
            disabled={plan.isPending || (plan.data && tasks.length === 0)}
            onClick={() => start.mutate()}
            data-autofocus
          >
            Start run
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

/** Opens a confirmation showing the plan (`POST /runs/plan`) before starting a run. */
export function useRunLauncher(): { launch: (spec: LaunchSpec) => void; element: ReactNode } {
  const [spec, setSpec] = useState<LaunchSpec | null>(null);
  const launch = useCallback((s: LaunchSpec) => setSpec(s), []);
  const element = spec ? <PlanModal spec={spec} onClose={() => setSpec(null)} /> : null;
  return { launch, element };
}
