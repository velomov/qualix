/** Splits a stream of chunks into complete lines (the last, unfinished one is kept). */
export class LineSplitter {
  private buffer = "";

  push(chunk: string): string[] {
    this.buffer += chunk;
    const parts = this.buffer.split(/\r?\n/);
    this.buffer = parts.pop() ?? "";
    return parts.filter((line) => line.trim() !== "");
  }

  flush(): string[] {
    const rest = this.buffer.trim();
    this.buffer = "";
    return rest ? [rest] : [];
  }
}

/** One protocol line, or a warning message carrying the text when it is not JSON. */
export function parseLine(line: string, runId: string): Record<string, unknown> {
  try {
    const value: unknown = JSON.parse(line);
    if (value && typeof value === "object" && "type" in value) {
      return value as Record<string, unknown>;
    }
  } catch {
    // not JSON: reported below as text
  }
  return {
    type: "message",
    time: new Date().toISOString(),
    run_id: runId,
    level: "warning",
    text: line.slice(0, 2000),
  };
}
