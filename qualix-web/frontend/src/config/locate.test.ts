import { describe, expect, it } from "vitest";
import { asEntries, fileContaining, findOffset, getIn, locationPath, parseConfig, parseTarget, taskPath } from "./locate";

const yaml = `project: demo
templates:
  c-lib:
    tasks:
      test:
        parse: {with: junit, files: "\${out}/junit.xml"}
components:
  core: {use: c-lib}
  app:
    tasks:
      test:
        run: pytest
        parse:
          - {with: junit, files: a.xml}
tasks:
  release-notes:
    run: echo
`;

describe("locate", () => {
  it("parses YAML, JSON and TOML", () => {
    expect(getIn(parseConfig(yaml, "yaml"), ["components", "core", "use"])).toBe("c-lib");
    expect(getIn(parseConfig('{"a": {"b": 1}}', "json"), ["a", "b"])).toBe(1);
    expect(getIn(parseConfig('[components.net]\npath = "libs/net"\n', "toml"), ["components", "net", "path"])).toBe("libs/net");
  });

  it("maps task ids and check locations to paths", () => {
    expect(taskPath("net:test")).toEqual(["components", "net", "tasks", "test"]);
    expect(taskPath("release-notes")).toEqual(["tasks", "release-notes"]);
    expect(locationPath("net:test", "parse")).toEqual(["components", "net", "tasks", "test", "parse"]);
    expect(locationPath("gates.0.metric")).toEqual(["gates", 0, "metric"]);
    expect(locationPath("release-notes", null, new Set(["release-notes"]))).toEqual(["tasks", "release-notes"]);
    expect(locationPath(null)).toBeNull();
  });

  it("finds the text offset of the deepest existing node", () => {
    const off = findOffset(yaml, "yaml", ["components", "app", "tasks", "test", "parse"]);
    expect(off).not.toBeNull();
    expect(yaml.slice(off ?? 0).startsWith("parse:")).toBe(true);
    const partial = findOffset(yaml, "yaml", ["components", "core", "tasks", "build"]);
    expect(yaml.slice(partial ?? 0).startsWith("core")).toBe(true);
    expect(findOffset(yaml, "yaml", ["nothing"])).toBeNull();
    expect(findOffset('[components.net]\npath = "x"', "toml", ["components", "net", "path"])).toBe(0);
  });

  it("knows where a task's parse is defined", () => {
    expect(parseTarget({ id: "core:test", name: "test", component: "core", sources: { parse: "template:c-lib" } })).toEqual({
      path: ["templates", "c-lib", "tasks", "test", "parse"],
      template: "c-lib",
      component: "core",
      overridePath: ["components", "core", "tasks", "test", "parse"],
      source: "template:c-lib",
    });
    expect(parseTarget({ id: "app:test", name: "test", component: "app", sources: { parse: "component:app" } }).path).toEqual([
      "components",
      "app",
      "tasks",
      "test",
      "parse",
    ]);
    expect(parseTarget({ id: "release-notes", name: "release-notes", component: null, sources: {} }).path).toEqual(["tasks", "release-notes", "parse"]);
  });

  it("finds the file containing a node and normalizes parse entries", () => {
    const a = { components: { x: {} } };
    const b = { components: { y: { tasks: { t: { parse: { with: "junit" } } } } } };
    expect(fileContaining([a, b], ["components", "y", "tasks", "t", "parse"])).toBe(1);
    expect(fileContaining([a, b], ["components", "x", "tasks", "t", "parse"])).toBe(0);
    expect(asEntries({ with: "junit" })).toEqual([{ with: "junit" }]);
    expect(asEntries([{ with: "a" }, "junk"])).toEqual([{ with: "a" }]);
    expect(asEntries(undefined)).toEqual([]);
  });
});
