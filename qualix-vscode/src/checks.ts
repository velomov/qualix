import { promises as fs } from "node:fs";
import * as path from "node:path";
import * as vscode from "vscode";
import type { QualixCli } from "./cli";
import { locate } from "./locate";
import { profileArgs, type Project } from "./project";
import type { CheckDocument, CheckIssue } from "./protocol";

async function textOf(file: string): Promise<string | undefined> {
  const open = vscode.workspace.textDocuments.find((d) => d.uri.fsPath === file);
  if (open) {
    return open.getText();
  }
  try {
    return await fs.readFile(file, "utf8");
  } catch {
    return undefined;
  }
}

function positionAt(text: string, offset: number): vscode.Position {
  const before = text.slice(0, offset).split("\n");
  return new vscode.Position(before.length - 1, before[before.length - 1].length);
}

/** ``qualix check`` errors and warnings in the Problems panel, on the line they are about. */
export class ConfigChecker implements vscode.Disposable {
  private readonly diagnostics = vscode.languages.createDiagnosticCollection("qualix-config");
  private pending: Promise<void> | undefined;
  private again = false;

  constructor(
    private readonly project: Project,
    private readonly cli: QualixCli,
  ) {}

  /** Runs the check (a request during a check runs once more after it). */
  run(): Promise<void> {
    if (this.pending) {
      this.again = true;
      return this.pending;
    }
    this.pending = this.check().finally(() => {
      this.pending = undefined;
      if (this.again) {
        this.again = false;
        void this.run();
      }
    });
    return this.pending;
  }

  private async check(): Promise<void> {
    const config = this.project.configPath;
    const cwd = this.project.configDir;
    if (!config || !cwd) {
      this.diagnostics.clear();
      return;
    }
    let document: CheckDocument;
    try {
      document = await this.cli.json<CheckDocument>(
        ["check", "-c", config, "--format", "json", ...profileArgs()],
        cwd,
      );
    } catch (error) {
      this.diagnostics.clear();
      this.diagnostics.set(vscode.Uri.file(config), [
        new vscode.Diagnostic(new vscode.Range(0, 0, 0, 0), (error as Error).message, vscode.DiagnosticSeverity.Error),
      ]);
      return;
    }
    const files = new Map<string, vscode.Diagnostic[]>();
    for (const file of document.config_files ?? this.project.configFiles) {
      files.set(path.resolve(file), []);
    }
    const add = async (issue: CheckIssue, severity: vscode.DiagnosticSeverity) => {
      const main =
        issue.source && path.isAbsolute(issue.source) ? path.resolve(issue.source) : path.resolve(config);
      // Without a source file, the issue may be in an included file: look in each of them
      const candidates = issue.source ? [main] : [main, ...[...files.keys()].filter((f) => f !== main)];
      let target = main;
      let range = new vscode.Range(0, 0, 0, 0);
      let span;
      for (const file of candidates) {
        const text = (await textOf(file)) ?? "";
        span = locate(text, file, issue.location, issue.field);
        if (span) {
          target = file;
          range = new vscode.Range(positionAt(text, span.start), positionAt(text, span.end));
          break;
        }
      }
      const where = !span && issue.location ? `${issue.location}: ` : "";
      const diagnostic = new vscode.Diagnostic(range, `${where}${issue.message}`, severity);
      diagnostic.source = "qualix check";
      if (issue.field) {
        diagnostic.code = issue.field;
      }
      files.set(target, [...(files.get(target) ?? []), diagnostic]);
    };
    for (const issue of document.errors ?? []) {
      await add(issue, vscode.DiagnosticSeverity.Error);
    }
    for (const issue of document.warnings ?? []) {
      await add(issue, vscode.DiagnosticSeverity.Warning);
    }
    this.diagnostics.clear();
    for (const [file, list] of files) {
      this.diagnostics.set(vscode.Uri.file(file), list);
    }
    if (document.kind === "check" && document.valid) {
      this.project.graphError = undefined;
    }
  }

  dispose(): void {
    this.diagnostics.dispose();
  }
}
