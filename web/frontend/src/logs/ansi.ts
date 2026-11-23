import Anser from "anser";

export interface AnsiSpan {
  text: string;
  className: string;
}

/** One line with ANSI escapes → styled spans (classes defined in styles.css). */
export function ansiSpans(line: string): AnsiSpan[] {
  if (!line.includes("\u001b")) return [{ text: line, className: "" }];
  const parts = Anser.ansiToJson(line, { use_classes: true, remove_empty: true });
  return parts.map((p) => {
    const classes: string[] = [];
    if (p.fg) classes.push(`${p.fg}-fg`);
    if (p.bg) classes.push(`${p.bg}-bg`);
    for (const d of p.decorations ?? []) classes.push(`ansi-${d}`);
    return { text: p.content, className: classes.join(" ") };
  });
}

export function stripAnsi(text: string): string {
  return Anser.ansiToText(text);
}

/** Lines of a log; a trailing newline does not produce an empty last line. */
export function splitLines(text: string): string[] {
  if (!text) return [];
  const lines = text.split(/\r?\n/);
  if (lines[lines.length - 1] === "") lines.pop();
  // carriage returns (progress bars): keep what is after the last one
  return lines.map((l) => (l.includes("\r") ? l.slice(l.lastIndexOf("\r") + 1) : l));
}

export interface LogBuffer {
  text: string;
  /** bytes received (offsets of the API are byte offsets in the log file) */
  bytes: number;
}

const encoder = new TextEncoder();
export const byteLength = (s: string) => encoder.encode(s).length;

/** Appends a streamed chunk at `offset`, ignoring what was already received (after a reconnect). */
export function appendChunk(buffer: LogBuffer, chunk: { text: string; offset: number }): LogBuffer {
  const size = byteLength(chunk.text);
  const end = chunk.offset + size;
  if (end <= buffer.bytes) return buffer;
  if (chunk.offset >= buffer.bytes) return { text: buffer.text + chunk.text, bytes: end };
  // partial overlap: drop the bytes already received
  const tail = new TextDecoder().decode(encoder.encode(chunk.text).slice(buffer.bytes - chunk.offset));
  return { text: buffer.text + tail, bytes: end };
}
