import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { byFile, findingsFromHistory, latestEvents } from "../src/findings";

const finding = (file: string, line: number, severity: string, message: string) => ({
  tool: "cppcheck",
  rule_id: "unusedVariable",
  severity,
  message,
  file,
  line,
  column: 5,
});

const history = {
  schema_version: "2.0",
  project: "demo",
  reports: [
    {
      run_id: "20261130-100000-aaaaaa",
      task: "net:static-analysis",
      report_type: "static_analysis",
      tool: "cppcheck",
      data: { findings: [finding("src/old.c", 1, "error", "old")] },
    },
    {
      run_id: "20261130-110000-bbbbbb",
      task: "net:static-analysis",
      report_type: "static_analysis",
      tool: "cppcheck",
      data: {
        findings: [
          finding("src/net.c", 10, "note", "Unused variable: v0"),
          finding("src/net.c", 12, "warning", "Possible null pointer"),
          { ...finding("", 3, "error", "no file") },
        ],
      },
    },
    {
      run_id: "20261130-100000-aaaaaa",
      task: "core:build",
      report_type: "build_diagnostics",
      tool: "gcc",
      data: {
        diagnostics: [
          { tool: "gcc", severity: "warning", rule_id: "-Wunused", message: "unused x", file: "core/a.c", line: 4, column: 2, build_target: "core" },
        ],
      },
    },
    {
      run_id: "20261130-110000-bbbbbb",
      task: "storage:test",
      report_type: "unit_test",
      tool: "junit",
      data: {
        suites: [
          {
            testcases: [
              { name: "case_1", classname: "storage", status: "failed", file: "tests/test_storage.py", line: 8 },
              { name: "case_2", classname: "storage", status: "failed" },
              { name: "case_3", classname: "storage", status: "passed", file: "tests/test_storage.py", line: 20 },
            ],
          },
        ],
      },
    },
  ],
};

describe("latestEvents", () => {
  it("keeps the latest run of each task", () => {
    const events = latestEvents(history.reports);
    assert.deepEqual(
      events.map((e) => `${e.task}@${e.run_id?.slice(9, 11)}`),
      ["net:static-analysis@11", "core:build@10", "storage:test@11"],
    );
  });
});

describe("findingsFromHistory", () => {
  it("collects findings, diagnostics and failed tests with a file", () => {
    const findings = findingsFromHistory(history);
    assert.deepEqual(
      findings.map((f) => [f.file, f.line, f.severity, f.task]),
      [
        ["src/net.c", 10, "note", "net:static-analysis"],
        ["src/net.c", 12, "warning", "net:static-analysis"],
        ["core/a.c", 4, "warning", "core:build"],
        ["tests/test_storage.py", 8, "error", "storage:test"],
      ],
    );
    assert.equal(findings[2].message, "unused x [core]");
    assert.equal(findings[2].rule, "-Wunused");
    assert.equal(findings[3].message, "Test failed: storage.case_1");
  });

  it("filters by severity", () => {
    assert.deepEqual(
      findingsFromHistory(history, "warning").map((f) => f.line),
      [12, 4, 8],
    );
    assert.equal(findingsFromHistory(history, "error").length, 1);
  });

  it("accepts anything", () => {
    assert.deepEqual(findingsFromHistory(null), []);
    assert.deepEqual(findingsFromHistory({ reports: "x" }), []);
    assert.deepEqual(findingsFromHistory({ reports: [{ report_type: "static_analysis", data: { findings: 3 } }] }), []);
  });

  it("groups by file", () => {
    const files = byFile(findingsFromHistory(history));
    assert.deepEqual([...files.keys()], ["src/net.c", "core/a.c", "tests/test_storage.py"]);
    assert.equal(files.get("src/net.c")?.length, 2);
  });
});
