import { describe, expect, it } from "vitest";
import ELK from "elkjs/lib/elk.bundled.js";
import type { GraphDocument } from "../api/types";
import demo from "./__fixtures__/demo-graph.json";
import { buildView, fromGraphDocument, groupId } from "./model";
import { layoutView, toElkGraph, TASK_SIZE } from "./layout";
import { toFlowEdges, toFlowNodes } from "./flow";

const input = fromGraphDocument(demo as unknown as GraphDocument);

describe("ELK layout", () => {
  it("builds compound nodes per component", () => {
    const view = buildView(input, {}, { collapsed: new Set(["app"]) });
    const g = toElkGraph(view);
    const core = g.children?.find((c) => c.id === groupId("core"));
    expect(core?.children?.map((c) => c.id).sort()).toEqual(["core:build", "core:static-analysis", "core:test"]);
    expect(g.children?.some((c) => c.id === "@comp/app")).toBe(true);
    expect(g.layoutOptions?.["elk.direction"]).toBe("RIGHT");
    expect(g.edges?.length).toBe(view.edges.length);
  });

  it("lays out every node left to right and feeds React Flow", async () => {
    const view = buildView(input, {}, { collapsed: new Set() });
    const layout = await layoutView(view, new ELK());
    for (const n of view.nodes) expect(layout.boxes.has(n.id)).toBe(true);
    const build = layout.boxes.get("core:build");
    const test = layout.boxes.get("core:test");
    expect(build?.width).toBe(TASK_SIZE.width);
    expect((test?.x ?? 0) > (build?.x ?? 0)).toBe(true);

    const nodes = toFlowNodes(view, layout, { selected: "core:test", matches: null, path: null });
    // parents come before their children
    const index = new Map(nodes.map((n, i) => [n.id, i]));
    for (const n of nodes) if (n.parentId) expect(index.get(n.parentId) ?? 99).toBeLessThan(index.get(n.id) ?? 0);
    expect(nodes.find((n) => n.id === "core:test")?.selected).toBe(true);
    const edges = toFlowEdges(view, { selected: null, matches: null, path: null });
    const after = edges.find((e) => e.id === "core:test->core:static-analysis");
    expect(after?.style?.strokeDasharray).toBeDefined();
  });

  it("dims what is not on the hovered path", async () => {
    const view = buildView(input, {}, { collapsed: new Set() });
    const layout = await layoutView(view, new ELK());
    const path = new Set(["core:build", "core:test"]);
    const nodes = toFlowNodes(view, layout, { selected: null, matches: null, path });
    const t = nodes.find((n) => n.id === "core:test");
    const other = nodes.find((n) => n.id === "net:build");
    expect(t?.type === "task" && t.data.mark).toBe("path");
    expect(other?.type === "task" && other.data.dim).toBe(true);
  });
});
