import { useMemo } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { notifications } from "@mantine/notifications";
import { sseUrl } from "../api/client";
import { handleGlobalRun, handleGlobalTask, keys } from "../api/queries";
import { useEventStream, type StreamStatus } from "../api/sse";
import type { ConfigEventData, RunSummary, TaskEventData } from "../api/types";
import { isOwnEtag } from "../api/ownChanges";

export const CONFIG_CHANGED_EVENT = "qualix:config-changed";

function isRunSummary(v: unknown): v is RunSummary {
  return !!v && typeof v === "object" && typeof (v as RunSummary).run_id === "string" && typeof (v as RunSummary).status === "string";
}

function isTaskEvent(v: unknown): v is TaskEventData {
  return !!v && typeof v === "object" && typeof (v as TaskEventData).task === "string" && typeof (v as TaskEventData).status === "string";
}

/** Global SSE stream: runs, task states and configuration changes update the query cache. */
export function useGlobalEvents(): StreamStatus {
  const client = useQueryClient();
  const handlers = useMemo(
    () => ({
      run: (data: unknown) => {
        if (isRunSummary(data)) handleGlobalRun(client, data);
      },
      task: (data: unknown) => {
        if (isTaskEvent(data)) handleGlobalTask(client, data);
      },
      config: (data: unknown) => {
        const d = data as Partial<ConfigEventData> | null;
        void client.invalidateQueries({ queryKey: keys.graphAll });
        void client.invalidateQueries({ queryKey: keys.check });
        void client.invalidateQueries({ queryKey: keys.project });
        void client.invalidateQueries({ queryKey: ["task"] });
        window.dispatchEvent(new CustomEvent<Partial<ConfigEventData>>(CONFIG_CHANGED_EVENT, { detail: d ?? {} }));
        if (isOwnEtag(d?.etag)) return;
        notifications.show({
          id: "config-changed",
          title: "Configuration changed",
          message: d?.file ? `${d.file} was modified` : "The configuration was modified",
          color: "blue",
        });
      },
    }),
    [client],
  );
  return useEventStream({
    url: () => sseUrl.global(),
    handlers,
    onOpen: () => {
      // we may have missed events while disconnected
      void client.invalidateQueries({ queryKey: keys.session });
      void client.invalidateQueries({ queryKey: keys.runs });
    },
  });
}
