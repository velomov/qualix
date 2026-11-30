import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { candidatePaths, locate } from "../src/locate";

const YAML = `project: demo
bogus: 1
sinks:
  history: {use: store, target: .qualix/history.json}
gates:
  - {report_type: unit_test, metric: tests.failed, max: 0}
  - name: no-errors
    report_type: static_analysis
    metric: findings_summary.error
components:
  core:
    use: c-lib
    tasks:
      build:
        run: make
        tagz: [build]
  net: {use: c-lib}
tasks:
  release-notes:
    run: echo
    needs: ["*:test"]
`;

function text(source: string, span: { start: number; end: number } | undefined): string | undefined {
  return span ? source.slice(span.start, span.end) : undefined;
}

function line(source: string, span: { start: number } | undefined): number | undefined {
  return span ? source.slice(0, span.start).split("\n").length : undefined;
}

describe("candidatePaths", () => {
  it("maps each kind of location", () => {
    assert.deepEqual(candidatePaths("core:build", "tagz"), [
      { path: ["components", "core", "tasks", "build", "tagz"], min: 2 },
    ]);
    assert.deepEqual(candidatePaths("sinks.history", "target")[1], { path: ["sinks", "history", "target"], min: 1 });
    assert.deepEqual(candidatePaths("gate unit_test.tests.failed")[0].path, [
      "gates",
      { gate: "unit_test.tests.failed" },
    ]);
    assert.deepEqual(candidatePaths(null), []);
  });
});

describe("locate in YAML", () => {
  it("finds a field of a component task", () => {
    const span = locate(YAML, "qualix.yaml", "core:build", "tagz");
    assert.equal(text(YAML, span), "tagz");
    assert.equal(line(YAML, span), 16);
  });

  it("falls back to the component when the task comes from a template", () => {
    assert.equal(text(YAML, locate(YAML, "qualix.yaml", "net:test", "parse")), "net");
  });

  it("finds a field of a task coming from a template", () => {
    const source = `templates:
  c-lib:
    tasks:
      build: {run: make, tagz: [build]}
  other:
    tasks:
      test: {run: ctest}
components:
  core: {use: [other, c-lib]}
  own:
    use: c-lib
    tasks:
      build:
        tagz: [x]
`;
    assert.equal(line(source, locate(source, "qualix.yaml", "core:build", "tagz")), 4);
    assert.equal(text(source, locate(source, "qualix.yaml", "core:build", "tagz")), "tagz");
    // Defined in the component itself: that one wins
    assert.equal(line(source, locate(source, "qualix.yaml", "own:build", "tagz")), 14);
    // A field that is nowhere: the template's task
    assert.equal(line(source, locate(source, "qualix.yaml", "core:test", "nope")), 7);
  });

  it("finds a top-level task and a top-level key", () => {
    assert.equal(text(YAML, locate(YAML, "qualix.yaml", "release-notes", "needs")), "needs");
    assert.equal(line(YAML, locate(YAML, "qualix.yaml", "bogus")), 2);
  });

  it("finds sinks and gates (by metric or name)", () => {
    assert.equal(text(YAML, locate(YAML, "qualix.yaml", "sinks.history", "target")), "target");
    assert.equal(line(YAML, locate(YAML, "qualix.yaml", "gate unit_test.tests.failed")), 6);
    assert.equal(line(YAML, locate(YAML, "qualix.yaml", "gate no-errors")), 7);
    assert.equal(line(YAML, locate(YAML, "qualix.yaml", "gate other.metric")), 5);
  });

  it("returns nothing for unknown locations", () => {
    assert.equal(locate(YAML, "qualix.yaml", "nothing:here"), undefined);
    assert.equal(locate(YAML, "qualix.yaml", null), undefined);
  });

  it("reads JSON as YAML", () => {
    const json = JSON.stringify({ project: "x", components: { core: { tasks: { build: { tagz: [] } } } } }, null, 2);
    assert.equal(text(json, locate(json, "qualix.json", "core:build", "tagz")), '"tagz"');
  });

  it("still finds keys in a file being edited (invalid YAML)", () => {
    assert.equal(line("a: [\nb: 1\n", locate("a: [\nb: 1\n", "qualix.yaml", "a")), 1);
    assert.equal(locate("{{{", "qualix.yaml", "a"), undefined);
  });
});

describe("locate in TOML", () => {
  const TOML = `project = "demo"
bogus = 1

[components.core]
use = "c-lib"

[components.core.tasks.build]
run = "make"
tagz = ["build"]

[components.net]
use = "c-lib"

[sinks.history]
use = "store"
`;

  it("finds a key inside a table", () => {
    const span = locate(TOML, "qualix.toml", "core:build", "tagz");
    assert.equal(text(TOML, span), 'tagz = ["build"]');
  });

  it("falls back to the table header", () => {
    assert.equal(text(TOML, locate(TOML, "qualix.toml", "net:test", "parse")), "[components.net]");
    assert.equal(text(TOML, locate(TOML, "qualix.toml", "sinks.history", "target")), "[sinks.history]");
  });

  it("finds top-level keys and inline tables", () => {
    assert.equal(text(TOML, locate(TOML, "qualix.toml", "bogus")), "bogus = 1");
    const inline = `[components]\ncore = {use = "c-lib"}\n`;
    assert.equal(text(inline, locate(inline, "qualix.toml", "core:test", "parse")), 'core = {use = "c-lib"}');
  });

  it("returns nothing for unknown locations", () => {
    assert.equal(locate(TOML, "qualix.toml", "nothing:here"), undefined);
  });

  it("finds a field of a task coming from a template", () => {
    const source = `[templates.c-lib.tasks.build]
run = "make"
tagz = ["build"]

[components]
core = {use = ["other", "c-lib"]}
net = {use = 'c-lib'}
`;
    assert.equal(text(source, locate(source, "qualix.toml", "core:build", "tagz")), 'tagz = ["build"]');
    assert.equal(text(source, locate(source, "qualix.toml", "net:build", "tagz")), 'tagz = ["build"]');
  });
});
