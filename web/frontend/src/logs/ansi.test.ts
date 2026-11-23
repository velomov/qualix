import { describe, expect, it } from "vitest";
import { ansiSpans, appendChunk, splitLines, stripAnsi } from "./ansi";

describe("ansi", () => {
  it("turns escapes into classes", () => {
    const spans = ansiSpans("\u001b[36m[1/8]\u001b[0m build core");
    expect(spans.map((s) => s.text)).toEqual(["[1/8]", " build core"]);
    expect(spans[0]?.className).toContain("ansi-cyan-fg");
    expect(spans[1]?.className).toBe("");
    expect(ansiSpans("plain")).toEqual([{ text: "plain", className: "" }]);
    expect(stripAnsi("\u001b[1;31mred\u001b[0m")).toBe("red");
  });

  it("splits lines and handles carriage returns", () => {
    expect(splitLines("a\nb\n")).toEqual(["a", "b"]);
    expect(splitLines("10%\r50%\r100%\ndone")).toEqual(["100%", "done"]);
    expect(splitLines("")).toEqual([]);
  });

  it("appends streamed chunks by byte offset without duplicates", () => {
    let b = { text: "", bytes: 0 };
    b = appendChunk(b, { text: "héllo ", offset: 0 });
    expect(b.bytes).toBe(7);
    b = appendChunk(b, { text: "héllo ", offset: 0 });
    expect(b.text).toBe("héllo ");
    b = appendChunk(b, { text: "o world", offset: 5 });
    expect(b.text).toBe("héllo world");
  });
});
