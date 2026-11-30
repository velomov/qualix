import { execFile } from "node:child_process";
import { existsSync, promises as fs } from "node:fs";
import * as path from "node:path";
import * as vscode from "vscode";
import { byFile, findingsFromHistory, type Finding, type Severity } from "./findings";
import type { Project } from "./project";

const SEVERITIES: Record<Severity, vscode.DiagnosticSeverity> = {
  error: vscode.DiagnosticSeverity.Error,
  warning: vscode.DiagnosticSeverity.Warning,
  note: vscode.DiagnosticSeverity.Information,
};

function gitTopLevel(directory: string): Promise<string | undefined> {
  return new Promise((resolve) => {
    execFile("git", ["rev-parse", "--show-toplevel"], { cwd: directory }, (error, stdout) =>
      resolve(error ? undefined : stdout.trim() || undefined),
    );
  });
}

/**
 * The findings, compiler diagnostics and failed tests of the latest run of each task, read from
 * the JSON history of a ``store`` sink. Stored paths are relative to the git work tree of the
 * task (or its ``source_root``), so each is looked up from the task's directories.
 */
export class FindingsProvider implements vscode.Disposable {
  private readonly diagnostics = vscode.languages.createDiagnosticCollection("qualix");
  private watcher: vscode.FileSystemWatcher | undefined;
  private watchedFile: string | undefined;
  private timer: NodeJS.Timeout | undefined;
  private readonly gitRoots = new Map<string, Promise<string | undefined>>();
  count = 0;

  constructor(private readonly project: Project) {}

  historyFile(): string | undefined {
    const configured = vscode.workspace.getConfiguration("qualix").get<string>("findings.historyFile")?.trim();
    if (configured) {
      return path.isAbsolute(configured) || !this.project.configDir
        ? configured
        : path.join(this.project.configDir, configured);
    }
    return this.project.archiveDir ? path.join(this.project.archiveDir, "history.json") : undefined;
  }

  schedule(): void {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.load(), 500);
  }

  async load(): Promise<void> {
    const options = vscode.workspace.getConfiguration("qualix");
    const file = this.historyFile();
    this.watch(file);
    if (!options.get<boolean>("findings.enabled", true) || !file) {
      this.diagnostics.clear();
      this.count = 0;
      return;
    }
    let history: unknown;
    try {
      history = JSON.parse(await fs.readFile(file, "utf8"));
    } catch {
      this.diagnostics.clear();
      this.count = 0;
      return;
    }
    const minimum = options.get<Severity>("findings.minimumSeverity", "note");
    const findings = findingsFromHistory(history, minimum);
    const entries: [vscode.Uri, vscode.Diagnostic[]][] = [];
    for (const [stored, list] of byFile(findings)) {
      const resolved = await this.resolve(stored, list[0].task);
      if (resolved) {
        entries.push([vscode.Uri.file(resolved), list.map(toDiagnostic)]);
      }
    }
    this.diagnostics.clear();
    this.diagnostics.set(entries);
    this.count = findings.length;
  }

  private gitRoot(directory: string): Promise<string | undefined> {
    let root = this.gitRoots.get(directory);
    if (!root) {
      root = gitTopLevel(directory);
      this.gitRoots.set(directory, root);
    }
    return root;
  }

  private async resolve(stored: string, taskId: string): Promise<string | undefined> {
    if (path.isAbsolute(stored)) {
      return existsSync(stored) ? stored : undefined;
    }
    const directories: string[] = [];
    const task = this.project.graph?.tasks.find((t) => t.id === taskId);
    for (const directory of [task?.cwd, this.project.configDir]) {
      if (directory) {
        const root = await this.gitRoot(directory);
        directories.push(...(root ? [root] : []), directory);
      }
    }
    directories.push(...(vscode.workspace.workspaceFolders ?? []).map((f) => f.uri.fsPath));
    for (const directory of directories) {
      const candidate = path.join(directory, stored);
      if (existsSync(candidate)) {
        return candidate;
      }
    }
    return undefined;
  }

  private watch(file: string | undefined): void {
    if (file === this.watchedFile) {
      return;
    }
    this.watcher?.dispose();
    this.watcher = undefined;
    this.watchedFile = file;
    if (file) {
      this.watcher = vscode.workspace.createFileSystemWatcher(
        new vscode.RelativePattern(vscode.Uri.file(path.dirname(file)), path.basename(file)),
      );
      this.watcher.onDidChange(() => this.schedule());
      this.watcher.onDidCreate(() => this.schedule());
      this.watcher.onDidDelete(() => this.schedule());
    }
  }

  dispose(): void {
    clearTimeout(this.timer);
    this.watcher?.dispose();
    this.diagnostics.dispose();
  }
}

function toDiagnostic(finding: Finding): vscode.Diagnostic {
  const line = Math.max((finding.line ?? 1) - 1, 0);
  const column = Math.max((finding.column ?? 1) - 1, 0);
  const range = new vscode.Range(line, column, line, Number.MAX_SAFE_INTEGER);
  const diagnostic = new vscode.Diagnostic(range, finding.message, SEVERITIES[finding.severity]);
  diagnostic.source = `qualix ${finding.tool} (${finding.task})`;
  if (finding.rule) {
    diagnostic.code = finding.rule;
  }
  return diagnostic;
}
