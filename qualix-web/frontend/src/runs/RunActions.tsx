import { useState, type ReactElement } from "react";
import { useNavigate } from "react-router-dom";
import { Button, Group, Popover, Stack, Text, Tooltip } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { IconPlayerStop, IconRefresh } from "@tabler/icons-react";
import { api, errorMessage } from "../api/client";
import { handleGlobalRun, keys } from "../api/queries";
import type { RunSummary } from "../api/types";
import { isRunActive } from "../status/status";
import { RUN_DENIED } from "../shell/permissions";

export function canRetry(run: RunSummary): boolean {
  if (isRunActive(run.status)) return false;
  if (run.status === "failed" || run.status === "error") return true;
  const c = run.counts ?? {};
  return (c.failed ?? 0) + (c.error ?? 0) + (c.blocked ?? 0) > 0;
}

export function RunActions({ run, canRun, size = "compact-xs" }: { run: RunSummary; canRun: boolean; size?: "compact-xs" | "xs" }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const [confirm, setConfirm] = useState(false);
  const cancel = useMutation({
    mutationFn: () => api.cancelRun(run.run_id),
    onSuccess: () => {
      setConfirm(false);
      notifications.show({ color: "gray", title: "Cancelling", message: run.run_id });
      void client.invalidateQueries({ queryKey: keys.run(run.run_id) });
      void client.invalidateQueries({ queryKey: keys.runs });
    },
    onError: (e) => notifications.show({ color: "red", title: "Cannot cancel the run", message: errorMessage(e) }),
  });
  const retry = useMutation({
    mutationFn: () => api.retryRun(run.run_id),
    onSuccess: (next) => {
      handleGlobalRun(client, next);
      notifications.show({ color: "blue", title: "Retry queued", message: next.run_id });
      navigate(`/runs/${encodeURIComponent(next.run_id)}`);
    },
    onError: (e) => notifications.show({ color: "red", title: "Cannot retry the run", message: errorMessage(e) }),
  });
  const active = isRunActive(run.status);
  const webRun = run.source === "web";
  const deny = (el: ReactElement, reason: string | null) => (reason ? <Tooltip label={reason}>{el}</Tooltip> : el);
  return (
    <Group gap={4} wrap="nowrap">
      {active &&
        deny(
          <span>
            <Popover opened={confirm} onChange={setConfirm} withArrow position="bottom-end" trapFocus>
              <Popover.Target>
                <Button
                  size={size}
                  variant="light"
                  color="red"
                  leftSection={<IconPlayerStop size={12} />}
                  disabled={!canRun || !webRun}
                  onClick={() => setConfirm((o) => !o)}
                  aria-label={`Cancel run ${run.run_id}`}
                >
                  Cancel
                </Button>
              </Popover.Target>
              <Popover.Dropdown>
                <Stack gap="xs">
                  <Text size="sm">Cancel this run? Running commands are killed.</Text>
                  <Group gap="xs" justify="flex-end">
                    <Button size="compact-xs" variant="default" onClick={() => setConfirm(false)}>
                      Keep running
                    </Button>
                    <Button size="compact-xs" color="red" loading={cancel.isPending} onClick={() => cancel.mutate()}>
                      Cancel run
                    </Button>
                  </Group>
                </Stack>
              </Popover.Dropdown>
            </Popover>
          </span>,
          !canRun ? RUN_DENIED : !webRun ? "Runs started from a terminal cannot be cancelled here" : null,
        )}
      {canRetry(run) &&
        deny(
          <Button
            size={size}
            variant="light"
            leftSection={<IconRefresh size={12} />}
            disabled={!canRun}
            loading={retry.isPending}
            onClick={() => retry.mutate()}
            aria-label={`Retry the failed tasks of run ${run.run_id}`}
          >
            Retry failed
          </Button>,
          !canRun ? RUN_DENIED : null,
        )}
    </Group>
  );
}
