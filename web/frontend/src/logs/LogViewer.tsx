import { memo, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ActionIcon, Badge, Box, Button, Group, Text, TextInput, Tooltip } from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import {
  IconArrowDown,
  IconChevronDown,
  IconChevronUp,
  IconDownload,
  IconPlayerPause,
  IconSearch,
} from "@tabler/icons-react";
import { api, isApiError, sseUrl } from "../api/client";
import { useEventStream } from "../api/sse";
import type { LogStreamChunk } from "../api/types";
import { ansiSpans, appendChunk, splitLines, stripAnsi, type LogBuffer } from "./ansi";
import { Empty, ErrorState, Loading } from "../components/states";

const PAGE = 65536;
const AUTO_LOAD_BYTES = 2 * 1024 * 1024;
const MAX_LINES = 5000;

export interface LogViewerProps {
  runId: string;
  taskId: string;
  /** the task is running: stream the log */
  live: boolean;
  height?: number | string;
}

function highlight(text: string, query: string, current: boolean): ReactNode {
  if (!query) return text;
  const lower = text.toLowerCase();
  const q = query.toLowerCase();
  const out: ReactNode[] = [];
  let i = 0;
  let k = 0;
  for (;;) {
    const j = lower.indexOf(q, i);
    if (j === -1) break;
    if (j > i) out.push(text.slice(i, j));
    out.push(
      <mark key={k++} className={`qx-log-match${current ? " qx-current" : ""}`}>
        {text.slice(j, j + q.length)}
      </mark>,
    );
    i = j + q.length;
  }
  out.push(text.slice(i));
  return out;
}

const Line = memo(function Line({ line, query, current, number }: { line: string; query: string; current: boolean; number: number }) {
  const spans = ansiSpans(line);
  return (
    <div data-line={number} style={{ display: "flex" }}>
      <span aria-hidden style={{ userSelect: "none", width: 48, flexShrink: 0, textAlign: "right", paddingRight: 10, opacity: 0.45 }}>
        {number}
      </span>
      <span style={{ whiteSpace: "pre-wrap", wordBreak: "break-all", flex: 1 }}>
        {spans.map((s, i) => (
          <span key={i} className={s.className || undefined}>
            {highlight(s.text, query, current)}
          </span>
        ))}
      </span>
    </div>
  );
});

export function LogViewer({ runId, taskId, live, height = 420 }: LogViewerProps) {
  const [buffer, setBuffer] = useState<LogBuffer>({ text: "", bytes: 0 });
  const [state, setState] = useState<{ loading: boolean; error: unknown; missing: boolean; complete: boolean; size: number }>({
    loading: true,
    error: null,
    missing: false,
    complete: false,
    size: 0,
  });
  const [follow, setFollow] = useState(true);
  const [query, setQuery] = useState("");
  const [debounced] = useDebouncedValue(query, 200);
  const [current, setCurrent] = useState(0);
  const scrollRef = useRef<HTMLDivElement>(null);
  const [streamEnded, setStreamEnded] = useState(false);

  // reset when the task changes
  useEffect(() => {
    setBuffer({ text: "", bytes: 0 });
    setState({ loading: true, error: null, missing: false, complete: false, size: 0 });
    setStreamEnded(false);
    setFollow(true);
  }, [runId, taskId]);

  const loadFrom = useCallback(
    async (offset: number, budget: number, signal?: { cancelled: boolean }) => {
      let next = offset;
      let loaded = 0;
      try {
        for (;;) {
          const chunk = await api.log(runId, taskId, next, PAGE);
          if (signal?.cancelled) return;
          setBuffer((b) => appendChunk(b, { text: chunk.text, offset: chunk.offset }));
          loaded += chunk.next_offset - chunk.offset;
          next = chunk.next_offset;
          const done = chunk.complete || chunk.next_offset >= chunk.size;
          setState({ loading: false, error: null, missing: false, complete: chunk.complete, size: chunk.size });
          if (done || loaded >= budget || chunk.next_offset === chunk.offset) break;
        }
      } catch (e) {
        if (signal?.cancelled) return;
        setState((s) => ({ ...s, loading: false, error: isApiError(e, 404) ? null : e, missing: isApiError(e, 404) }));
      }
    },
    [runId, taskId],
  );

  // finished task: page through the log
  useEffect(() => {
    if (live) return;
    const signal = { cancelled: false };
    void loadFrom(0, AUTO_LOAD_BYTES, signal);
    return () => {
      signal.cancelled = true;
    };
  }, [live, loadFrom]);

  // running task: stream
  useEventStream({
    url: live && !streamEnded ? () => sseUrl.log(runId, taskId) : null,
    handlers: {
      log: (data) => {
        const chunk = data as LogStreamChunk;
        if (typeof chunk?.text !== "string") return;
        setBuffer((b) => appendChunk(b, chunk));
        setState((s) => ({ ...s, loading: false }));
      },
      end: () => {
        setStreamEnded(true);
        setState((s) => ({ ...s, loading: false, complete: true }));
      },
    },
    shouldClose: (event) => event === "end",
    onOpen: () => setState((s) => ({ ...s, loading: false })),
  });

  const allLines = useMemo(() => splitLines(buffer.text), [buffer.text]);
  const firstShown = Math.max(0, allLines.length - MAX_LINES);
  const lines = firstShown ? allLines.slice(firstShown) : allLines;

  const matches = useMemo(() => {
    if (!debounced) return [];
    const q = debounced.toLowerCase();
    const out: number[] = [];
    lines.forEach((l, i) => {
      if (stripAnsi(l).toLowerCase().includes(q)) out.push(i);
    });
    return out;
  }, [lines, debounced]);

  useEffect(() => setCurrent(0), [debounced]);

  const scrollToLine = useCallback((index: number) => {
    const el = scrollRef.current?.querySelector(`[data-line="${index + 1 + firstShown}"]`);
    el?.scrollIntoView({ block: "center" });
  }, [firstShown]);

  useEffect(() => {
    if (matches.length) {
      setFollow(false);
      scrollToLine(matches[Math.min(current, matches.length - 1)] ?? 0);
    }
  }, [matches, current, scrollToLine]);

  useEffect(() => {
    const el = scrollRef.current;
    if (follow && el) el.scrollTop = el.scrollHeight;
  }, [buffer.text, follow]);

  const onScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
    if (!atBottom && follow) setFollow(false);
    else if (atBottom && !follow && !debounced) setFollow(true);
  };

  const download = async () => {
    let text = buffer.text;
    if (!live && !state.complete && state.size > buffer.bytes) {
      try {
        const rest = await api.log(runId, taskId, buffer.bytes, state.size - buffer.bytes + 1);
        text += rest.text;
      } catch {
        /* download what we have */
      }
    }
    const blob = new Blob([stripAnsi(text)], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${runId}__${taskId.replace(/[^A-Za-z0-9._-]+/g, "__")}.log`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  if (state.missing) {
    return (
      <Empty title="No log for this task">
        The task has no log in this run: it did not run, was reused from an earlier run, or only parsed reports.
      </Empty>
    );
  }
  if (state.error) return <ErrorState error={state.error} title="Cannot load the log" retry={() => void loadFrom(0, AUTO_LOAD_BYTES)} />;

  const more = !live && !state.complete && state.size > buffer.bytes;
  const currentLine = matches.length ? matches[Math.min(current, matches.length - 1)] : -1;

  return (
    <Box>
      <Group gap="xs" mb={6} wrap="nowrap">
        <TextInput
          size="xs"
          placeholder="Search the log"
          aria-label="Search the log"
          leftSection={<IconSearch size={14} />}
          value={query}
          onChange={(e) => setQuery(e.currentTarget.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && matches.length) setCurrent((c) => (e.shiftKey ? (c - 1 + matches.length) % matches.length : (c + 1) % matches.length));
          }}
          style={{ flex: 1, minWidth: 0 }}
        />
        {debounced && (
          <Text size="xs" c="dimmed" aria-live="polite" style={{ whiteSpace: "nowrap" }}>
            {matches.length ? `${Math.min(current, matches.length - 1) + 1}/${matches.length}` : "no match"}
          </Text>
        )}
        <ActionIcon variant="default" size="md" aria-label="Previous match" disabled={!matches.length} onClick={() => setCurrent((c) => (c - 1 + matches.length) % matches.length)}>
          <IconChevronUp size={14} />
        </ActionIcon>
        <ActionIcon variant="default" size="md" aria-label="Next match" disabled={!matches.length} onClick={() => setCurrent((c) => (c + 1) % matches.length)}>
          <IconChevronDown size={14} />
        </ActionIcon>
        <Tooltip label={follow ? "Pause auto-scroll" : "Follow the end of the log"}>
          <ActionIcon
            variant={follow ? "filled" : "default"}
            size="md"
            aria-label={follow ? "Pause auto-scroll" : "Follow the end of the log"}
            aria-pressed={follow}
            onClick={() => setFollow((f) => !f)}
          >
            {follow ? <IconPlayerPause size={14} /> : <IconArrowDown size={14} />}
          </ActionIcon>
        </Tooltip>
        <Tooltip label="Download the log">
          <ActionIcon variant="default" size="md" aria-label="Download the log" onClick={() => void download()} disabled={!buffer.text}>
            <IconDownload size={14} />
          </ActionIcon>
        </Tooltip>
        {live && !streamEnded && (
          <Badge color="yellow" variant="light">
            live
          </Badge>
        )}
      </Group>
      {state.loading && !buffer.text ? (
        <Loading label="Loading the log…" h={120} />
      ) : (
        <div
          ref={scrollRef}
          onScroll={onScroll}
          role="log"
          aria-label={`Log of ${taskId}`}
          aria-live={live ? "polite" : "off"}
          tabIndex={0}
          style={{
            height,
            overflow: "auto",
            fontFamily: "var(--mantine-font-family-monospace)",
            fontSize: 12,
            lineHeight: 1.45,
            background: "var(--qx-log-bg)",
            color: "var(--qx-log-fg)",
            border: "1px solid var(--mantine-color-default-border)",
            borderRadius: 4,
            padding: "6px 4px",
          }}
        >
          {firstShown > 0 && (
            <Text size="xs" c="dimmed" px="xs" pb={4}>
              Showing the last {MAX_LINES} of {allLines.length} lines — download for the full log.
            </Text>
          )}
          {lines.length === 0 && (
            <Text size="xs" c="dimmed" px="xs">
              {live ? "Waiting for output…" : "(empty log)"}
            </Text>
          )}
          {lines.map((l, i) => (
            <Line key={i + firstShown} line={l} number={i + 1 + firstShown} query={debounced} current={i === currentLine} />
          ))}
          {more && (
            <Group justify="center" py="xs">
              <Button size="compact-xs" variant="light" onClick={() => void loadFrom(buffer.bytes, AUTO_LOAD_BYTES)}>
                Load more ({Math.round((state.size - buffer.bytes) / 1024)} KiB left)
              </Button>
            </Group>
          )}
        </div>
      )}
    </Box>
  );
}
