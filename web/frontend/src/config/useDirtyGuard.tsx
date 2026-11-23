import { useEffect, type ReactNode } from "react";
import { useBlocker } from "react-router-dom";
import { Button, Group, Modal, Text } from "@mantine/core";

/** Asks before leaving the page (in-app navigation or closing the tab) with unsaved changes. */
export function useDirtyGuard(dirty: boolean, what = "the configuration"): ReactNode {
  const blocker = useBlocker(({ currentLocation, nextLocation }) => dirty && currentLocation.pathname !== nextLocation.pathname);

  useEffect(() => {
    if (!dirty) return;
    const handler = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty]);

  if (blocker.state !== "blocked") return null;
  return (
    <Modal opened onClose={() => blocker.reset()} title="Unsaved changes" centered>
      <Text size="sm">You have unsaved changes to {what}. Leave and discard them?</Text>
      <Group justify="flex-end" mt="md" gap="xs">
        <Button variant="default" onClick={() => blocker.reset()} data-autofocus>
          Stay
        </Button>
        <Button color="red" onClick={() => blocker.proceed()}>
          Discard and leave
        </Button>
      </Group>
    </Modal>
  );
}
