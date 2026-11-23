import { describe, expect, it } from "vitest";
import type { GraphDocument, PlannedTask, TaskState } from "../api/types";
import demo from "./__fixtures__/demo-graph.json";
import {
  adjacency,
  buildView,
  collapsedId,
  COLLAPSE_THRESHOLD,
  defaultCollapsed,
  downstreamClosure,
  filterTasks,
  fromGraphDocument,
  fromPlan,
  groupId,
  notGreenUpstream,
  searchTasks,
  structureKey,
  upstreamClosure,
  type GraphInput,
  type States,
} from "./model";

const doc = demo as unknown as GraphDocument;

function state(task: string, status: TaskState["status"], ok = status === "success"): TaskState {
  return {
    task,
    status,
    ok,
    run_id: "r1",
    started: null,
    finished: null,
    duration_sec: 1,
    exit_code: 0,
    message: "",
    records: 0,
    events: 0,
    gate_failures: ok || status !== "success" ? [] : ["gate"],
    cached: false,
    reused_from: null,
    log: null,
  };
}

describe("fromGraphDocument", () => {
  it("keeps every task, component and edge", () => {
    const input = fromGraphDocument(doc);
    expect(input.tasks).toHaveLength(doc.tasks.length);
    expect(input.components.map((c) => c.name)).toContain("firmware");
    expect(input.edges).toContainEqual({ from: "firmware:build", to: "firmware:image", kind: "needs" });
    expect(input.tasks.find((t) => t.id === "core:test")?.parsers).toEqual(["junit"]);
  });
});

describe("buildView", () => {
  const input = fromGraphDocument(doc);
  const states: States = {
    "firmware:build": state("firmware:build", "failed"),
    "firmware:image": state("firmware:image", "blocked"),
    "core:build": state("core:build", "success"),
    "core:test": state("core:test", "running"),
    "storage:test": state("storage:test", "success", false),
  };

  it("creates a group per component with its tasks, and loose tasks at the top level", () => {
    const view = buildView(input, states, { collapsed: new Set() });
    const groups = view.nodes.filter((n) => n.kind === "group");
    expect(groups).toHaveLength(doc.components.length);
    const firmware = view.nodes.find((n) => n.id === groupId("firmware"));
    expect(firmware?.kind === "group" && firmware.status).toBe("failed");
    const loose = view.nodes.find((n) => n.id === "release-notes");
    expect(loose?.kind === "task" && loose.parent).toBeNull();
    const coreBuild = view.nodes.find((n) => n.id === "core:build");
    expect(coreBuild?.kind === "task" && coreBuild.parent).toBe(groupId("core"));
    expect(coreBuild?.kind === "task" && coreBuild.status).toBe("success");
    const storage = view.nodes.find((n) => n.id === "storage:test");
    expect(storage?.kind === "task" && storage.status).toBe("gate_failed");
  });

  it("marks edges: dashed kind kept, animated when the target runs, red when blocked by a failure", () => {
    const view = buildView(input, states, { collapsed: new Set() });
    const blocked = view.edges.find((e) => e.source === "firmware:build" && e.target === "firmware:image");
    expect(blocked?.failed).toBe(true);
    expect(blocked?.kind).toBe("needs");
    const running = view.edges.find((e) => e.target === "core:test" && e.source === "core:build");
    expect(running?.animated).toBe(true);
    const after = view.edges.find((e) => e.kind === "after");
    expect(after).toBeDefined();
  });

  it("collapses a component into one node with the worst status and rewires its edges", () => {
    const view = buildView(input, states, { collapsed: new Set(["firmware", "core"]) });
    expect(view.nodes.some((n) => n.id === "firmware:build")).toBe(false);
    const fw = view.nodes.find((n) => n.id === collapsedId("firmware"));
    expect(fw?.kind).toBe("collapsed");
    expect(fw?.status).toBe("failed");
    if (fw?.kind === "collapsed") {
      expect(fw.summary).toBe("0/2 ✓");
      expect(fw.counts).toEqual({ failed: 1, blocked: 1 });
    }
    const core = view.nodes.find((n) => n.id === collapsedId("core"));
    expect(core?.status).toBe("running");
    // core:build → firmware:build becomes @comp/core → @comp/firmware, deduplicated, no self edges
    const between = view.edges.filter((e) => e.source === collapsedId("core") && e.target === collapsedId("firmware"));
    expect(between).toHaveLength(1);
    expect(view.edges.some((e) => e.source === e.target)).toBe(false);
    expect(view.nodeOf.get("firmware:image")).toBe(collapsedId("firmware"));
  });

  it("restricts to visible tasks", () => {
    const view = buildView(input, states, { collapsed: new Set(), visible: new Set(["core:build", "core:test"]) });
    expect(view.nodes.filter((n) => n.kind === "task").map((n) => n.id).sort()).toEqual(["core:build", "core:test"]);
    expect(view.nodes.filter((n) => n.kind === "group")).toHaveLength(1);
    expect(view.edges).toHaveLength(1);
  });

  it("has a structure key independent of statuses", () => {
    const a = structureKey(buildView(input, {}, { collapsed: new Set() }));
    const b = structureKey(buildView(input, states, { collapsed: new Set() }));
    const c = structureKey(buildView(input, states, { collapsed: new Set(["core"]) }));
    expect(a).toBe(b);
    expect(a).not.toBe(c);
  });
});

describe("closures", () => {
  const input = fromGraphDocument(doc);
  const adj = adjacency(input);
  it("computes the needs closure upstream and everything downstream", () => {
    expect([...upstreamClosure(adj, "firmware:image")].sort()).toEqual(["core:build", "crypto:build", "firmware:build", "net:build"]);
    const down = downstreamClosure(adj, "core:build");
    expect(down.has("firmware:image")).toBe(true);
    expect(down.has("core:test")).toBe(true);
    expect(down.has("core:build")).toBe(false);
  });
  it("lists upstream tasks that are not green", () => {
    const states: States = { "firmware:build": state("firmware:build", "failed"), "core:build": state("core:build", "success") };
    expect(notGreenUpstream(adj, ["firmware:image"], states)).toEqual(["crypto:build", "firmware:build", "net:build"]);
  });
});

describe("filters and search", () => {
  const input = fromGraphDocument(doc);
  it("filters by tag, component and status", () => {
    expect(filterTasks(input, {}, { tags: [], components: [], statuses: [] })).toBeNull();
    const byTag = filterTasks(input, {}, { tags: ["test"], components: [], statuses: [] });
    expect(byTag?.has("core:test")).toBe(true);
    expect(byTag?.has("core:build")).toBe(false);
    const byComp = filterTasks(input, {}, { tags: [], components: ["firmware"], statuses: [] });
    expect([...(byComp ?? [])].sort()).toEqual(["firmware:build", "firmware:image"]);
    const byStatus = filterTasks(input, { "core:build": state("core:build", "failed") }, { tags: [], components: [], statuses: ["failed"] });
    expect([...(byStatus ?? [])]).toEqual(["core:build"]);
  });
  it("searches ids, tags and parsers", () => {
    expect(searchTasks(input, "  ")).toBeNull();
    expect(searchTasks(input, "FIRMWARE:")?.size).toBe(2);
    expect(searchTasks(input, "cppcheck")?.has("net:static-analysis")).toBe(true);
  });
});

describe("fromPlan", () => {
  it("builds the graph of a run from its plan", () => {
    const plan: PlannedTask[] = [
      { id: "core:build", component: "core", name: "build", needs: [], after: [], explicit: false, reuse: true },
      { id: "core:test", component: "core", name: "test", needs: ["core:build"], after: [], explicit: true, reuse: false },
      { id: "x:y", component: "x", name: "y", needs: ["not:planned"], after: ["core:test"], explicit: true, reuse: false },
    ];
    const input = fromPlan(plan, doc);
    expect(input.tasks).toHaveLength(3);
    expect(input.tasks[0]?.reuse).toBe(true);
    expect(input.tasks[1]?.parsers).toEqual(["junit"]);
    expect(input.edges).toEqual([
      { from: "core:build", to: "core:test", kind: "needs" },
      { from: "core:test", to: "x:y", kind: "after" },
    ]);
    expect(input.components.map((c) => c.name)).toEqual(["core", "x"]);
  });
});

describe("large graphs", () => {
  function synthetic(components: number, perComponent: number): GraphInput {
    const input: GraphInput = { tasks: [], components: [], edges: [] };
    for (let c = 0; c < components; c++) {
      const comp = `c${c}`;
      input.components.push({ name: comp, description: null });
      for (let t = 0; t < perComponent; t++) {
        const id = `${comp}:t${t}`;
        const needs = t > 0 ? [`${comp}:t${t - 1}`] : c > 0 ? [`c${c - 1}:t0`] : [];
        input.tasks.push({ id, name: `t${t}`, component: comp, needs, after: [], tags: [], parsers: [], enabled: true, description: null });
        needs.forEach((n) => input.edges.push({ from: n, to: id, kind: "needs" }));
      }
    }
    return input;
  }

  it("collapses by default above the threshold and stays fast with 250 tasks / 100 components", () => {
    const input = synthetic(100, 3);
    expect(input.components.length).toBeGreaterThan(COLLAPSE_THRESHOLD);
    const collapsed = defaultCollapsed(input);
    expect(collapsed.size).toBe(100);
    const t0 = performance.now();
    const view = buildView(input, {}, { collapsed });
    const adj = adjacency(input);
    downstreamClosure(adj, "c0:t0");
    expect(performance.now() - t0).toBeLessThan(200);
    expect(view.nodes).toHaveLength(100);
    expect(defaultCollapsed(synthetic(3, 2)).size).toBe(0);
  });
});
