import { useEffect, useRef, useState } from "react";

export type StreamStatus = "idle" | "connecting" | "open" | "reconnecting" | "closed";

export interface StreamHandlers {
  /** event name → handler of the parsed JSON data; `id` is the SSE id (sequence number) if any */
  [event: string]: (data: unknown, id: number | null) => void;
}

export interface StreamOptions {
  /** URL of the stream; `lastId` is the last received id (for a manual reconnect). Null disables. */
  url: ((lastId: number | null) => string) | null;
  handlers: StreamHandlers;
  /** Return true to close the stream for good (e.g. after `run_finished`). */
  shouldClose?: (event: string, data: unknown) => boolean;
  onOpen?: () => void;
}

const MAX_BACKOFF_MS = 15_000;

/**
 * EventSource with reconnect. The browser reconnects by itself (sending Last-Event-ID) while the
 * connection is merely interrupted; when it gives up (readyState CLOSED, e.g. a 502 from a proxy)
 * we open a new one with exponential backoff, passing the last id to the URL builder.
 */
export function useEventStream({ url, handlers, shouldClose, onOpen }: StreamOptions): StreamStatus {
  const [status, setStatus] = useState<StreamStatus>(url ? "connecting" : "idle");
  const handlersRef = useRef(handlers);
  const closeRef = useRef(shouldClose);
  const openRef = useRef(onOpen);
  useEffect(() => {
    handlersRef.current = handlers;
    closeRef.current = shouldClose;
    openRef.current = onOpen;
  });
  const urlRef = useRef(url);
  urlRef.current = url;
  const enabled = url !== null;
  const urlKey = url ? url(null) : null;

  useEffect(() => {
    if (!enabled || typeof EventSource === "undefined") {
      setStatus("idle");
      return;
    }
    let source: EventSource | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let attempt = 0;
    let lastId: number | null = null;
    let disposed = false;

    const connect = () => {
      const build = urlRef.current;
      if (!build || disposed) return;
      setStatus(attempt === 0 ? "connecting" : "reconnecting");
      const es = new EventSource(build(lastId), { withCredentials: false });
      source = es;
      es.onopen = () => {
        attempt = 0;
        setStatus("open");
        openRef.current?.();
      };
      es.onerror = () => {
        if (disposed) return;
        if (es.readyState === EventSource.CLOSED) {
          es.close();
          attempt += 1;
          const delay = Math.min(MAX_BACKOFF_MS, 500 * 2 ** Math.min(attempt, 5));
          setStatus("reconnecting");
          timer = setTimeout(connect, delay);
        } else {
          setStatus("reconnecting");
        }
      };
      const listen = (name: string) => {
        es.addEventListener(name, (ev: MessageEvent<string>) => {
          const id = ev.lastEventId ? Number(ev.lastEventId) : null;
          if (id !== null && Number.isFinite(id)) lastId = id;
          let data: unknown = null;
          try {
            data = ev.data ? JSON.parse(ev.data) : null;
          } catch {
            data = ev.data;
          }
          handlersRef.current[name]?.(data, id !== null && Number.isFinite(id) ? id : null);
          if (closeRef.current?.(name, data)) {
            disposed = true;
            es.close();
            setStatus("closed");
          }
        });
      };
      for (const name of Object.keys(handlersRef.current)) {
        listen(name);
      }
    };
    connect();
    return () => {
      disposed = true;
      if (timer) clearTimeout(timer);
      source?.close();
    };
  }, [enabled, urlKey]);

  return enabled ? status : "idle";
}
