// Findings of the latest run of each task, read from a JSON history (store sink):
// {"schema_version": "2.0", "project": ..., "reports": [events]} (docs/EVENTS.md).

export type Severity = "error" | "warning" | "note";

export interface Finding {
  /** As stored: repository-relative when possible, else absolute. */
  file: string;
  /** 1-based, when known. */
  line?: number;
  column?: number;
  severity: Severity;
  message: string;
  tool: string;
  rule?: string;
  task: string;
  reportType: string;
}

interface HistoryEvent {
  timestamp?: string;
  run_id?: string;
  task?: string;
  component?: string;
  module?: string;
  report_type?: string;
  tool?: string;
  data?: Record<string, unknown>;
}

const RANK: Record<Severity, number> = { error: 0, warning: 1, note: 2 };

function asSeverity(value: unknown): Severity {
  return value === "error" || value === "warning" ? value : "note";
}

function positive(value: unknown): number | undefined {
  const number = typeof value === "number" ? value : Number(value);
  return Number.isInteger(number) && number > 0 ? number : undefined;
}

function list(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? value.filter((v) => v && typeof v === "object") : [];
}

function taskOf(event: HistoryEvent): string {
  return event.task ?? `${event.component ?? "unknown"}:${event.module ?? "unknown"}`;
}

/** The events of the latest run of each task (events without run_id: the latest one). */
export function latestEvents(events: HistoryEvent[]): HistoryEvent[] {
  const latestRun = new Map<string, string>();
  for (const event of events) {
    const key = taskOf(event);
    const stamp = event.run_id ?? event.timestamp ?? "";
    const known = latestRun.get(key);
    if (known === undefined || stamp > known) {
      latestRun.set(key, stamp);
    }
  }
  return events.filter((event) => {
    const stamp = event.run_id ?? event.timestamp ?? "";
    return latestRun.get(taskOf(event)) === stamp;
  });
}

function fromEvent(event: HistoryEvent): Finding[] {
  const data = event.data ?? {};
  const task = taskOf(event);
  const reportType = event.report_type ?? "";
  const findings: Finding[] = [];
  if (reportType === "static_analysis" || reportType === "build_diagnostics") {
    const items = list(reportType === "static_analysis" ? data.findings : data.diagnostics);
    for (const item of items) {
      if (typeof item.file !== "string" || !item.file) {
        continue;
      }
      const target = typeof item.build_target === "string" ? ` [${item.build_target}]` : "";
      findings.push({
        file: item.file,
        line: positive(item.line),
        column: positive(item.column),
        severity: asSeverity(item.severity),
        message: `${String(item.message ?? "")}${target}`,
        tool: String(item.tool ?? event.tool ?? reportType),
        rule: typeof item.rule_id === "string" ? item.rule_id : undefined,
        task,
        reportType,
      });
    }
  } else if (reportType === "unit_test") {
    for (const suite of list(data.suites)) {
      for (const testcase of list(suite.testcases)) {
        const status = testcase.status;
        if ((status !== "failed" && status !== "error") || typeof testcase.file !== "string") {
          continue;
        }
        const name = [testcase.classname, testcase.name].filter(Boolean).join(".");
        findings.push({
          file: testcase.file,
          line: positive(testcase.line),
          severity: "error",
          message: `Test ${status === "error" ? "error" : "failed"}: ${name}`,
          tool: String(event.tool ?? "junit"),
          task,
          reportType,
        });
      }
    }
  }
  return findings;
}

/** Findings of the latest run of each task, at least as severe as ``minimum``. */
export function findingsFromHistory(history: unknown, minimum: Severity = "note"): Finding[] {
  const reports =
    history && typeof history === "object" && Array.isArray((history as { reports?: unknown }).reports)
      ? ((history as { reports: HistoryEvent[] }).reports)
      : [];
  return latestEvents(reports)
    .flatMap(fromEvent)
    .filter((finding) => RANK[finding.severity] <= RANK[minimum]);
}

/** Groups findings by file. */
export function byFile(findings: Finding[]): Map<string, Finding[]> {
  const files = new Map<string, Finding[]>();
  for (const finding of findings) {
    const entries = files.get(finding.file) ?? [];
    entries.push(finding);
    files.set(finding.file, entries);
  }
  return files;
}
