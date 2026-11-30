import type { ChildProcess } from "node:child_process";
import * as vscode from "vscode";
import type { QualixCli } from "./cli";
import { LineSplitter, parseLine } from "./jsonl";
import { profileArgs, type Project } from "./project";
import type { Message, RunFinished } from "./protocol";
import { displayStatus, type DisplayStatus } from "./status";

export type RunMode = "deps" | "only" | "downstream";

export interface RunRequest {
  selectors: string[];
  mode: RunMode;
  /** ``qualix parse``: read existing reports, run no command. */
  parse?: boolean;
}

const SYMBOLS: Partial<Record<DisplayStatus, string>> = {
  success: "✓",
  gate_failed: "⚠",
  failed: "✗",
  error: "✗",
  blocked: "⊘",
  skipped: "–",
  cancelled: "■",
};

function seconds(value: number | undefined): string {
  return value === undefined ? "" : ` (${value.toFixed(1)}s)`;
}

/** One run at a time: ``qualix run/parse --format jsonl``, followed live. */
export class Runner implements vscode.Disposable {
  private child: ChildProcess | undefined;
  private runId: string | undefined;
  private planned = 0;
  private done = 0;
  private failed = 0;
  private readonly statusBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 20);
  private readonly finished = new vscode.EventEmitter<RunFinished | undefined>();
  readonly onDidFinish = this.finished.event;

  constructor(
    private readonly project: Project,
    private readonly cli: QualixCli,
    private readonly output: vscode.OutputChannel,
  ) {
    this.statusBar.command = "qualix.tasks.focus";
    this.statusBar.name = "Qualix";
  }

  get running(): boolean {
    return this.child !== undefined;
  }

  args(request: RunRequest, dryRun = false): string[] {
    const config = this.project.configPath as string;
    const options = vscode.workspace.getConfiguration("qualix");
    const args = [request.parse ? "parse" : "run", "-c", config, ...profileArgs()];
    args.push(...(dryRun ? ["--dry-run"] : ["--format", "jsonl"]));
    if (!request.parse) {
      const jobs = options.get<number>("jobs") ?? 0;
      if (jobs > 0) {
        args.push("-j", String(jobs));
      }
      if (request.mode === "only") {
        args.push("--no-deps");
      } else {
        if (request.mode === "downstream") {
          args.push("--downstream");
        }
        if (options.get<boolean>("reuse") ?? true) {
          args.push("--reuse");
        }
      }
    }
    if (request.selectors.length) {
      args.push("--", ...request.selectors);
    }
    return args;
  }

  async start(request: RunRequest): Promise<void> {
    if (this.running) {
      void vscode.window.showWarningMessage("A Qualix run is already in progress.");
      return;
    }
    const cwd = this.project.configDir;
    if (!this.project.configPath || !cwd) {
      void vscode.window.showErrorMessage("No Qualix configuration in this workspace.");
      return;
    }
    await this.saveConfigFiles();
    this.runId = undefined;
    this.planned = this.done = this.failed = 0;
    this.output.appendLine("");
    let child: ChildProcess;
    try {
      child = this.cli.spawn(this.args(request), cwd);
    } catch (error) {
      void vscode.window.showErrorMessage(this.cli.startError(error).message);
      return;
    }
    this.child = child;
    await vscode.commands.executeCommand("setContext", "qualix.running", true);
    this.showProgress();

    const lines = new LineSplitter();
    let result: RunFinished | undefined;
    const handle = (line: string) => {
      const message = parseLine(line, this.runId ?? "") as unknown as Message;
      if (message.type === "run_finished") {
        result = message;
      }
      this.handle(message);
    };
    child.stdout?.setEncoding("utf8").on("data", (chunk: string) => lines.push(chunk).forEach(handle));
    child.stderr?.setEncoding("utf8").on("data", (chunk: string) => this.output.append(chunk));
    child.on("error", (error) => {
      this.output.appendLine(this.cli.startError(error).message);
      void vscode.window.showErrorMessage(this.cli.startError(error).message);
    });
    child.on("close", (code) => {
      lines.flush().forEach(handle);
      this.child = undefined;
      void vscode.commands.executeCommand("setContext", "qualix.running", false);
      if (!result && code !== null) {
        this.output.appendLine(`qualix exited with code ${code}`);
        if (code === 2) {
          void vscode.window
            .showErrorMessage("Qualix could not start the run (configuration, lock or usage error).", "Show Output")
            .then((choice) => choice && this.output.show(true));
        }
      }
      this.showResult(result, code);
      void this.project.loadManifests().then(() => this.project.clearLive());
      this.finished.fire(result);
    });
  }

  cancel(): void {
    if (this.child) {
      this.output.appendLine("Cancelling…");
      this.child.kill("SIGTERM");
    }
  }

  async dryRun(request: RunRequest): Promise<void> {
    const cwd = this.project.configDir;
    if (!this.project.configPath || !cwd) {
      return;
    }
    const result = await this.cli.exec(this.args({ ...request, parse: false }, true), cwd);
    this.output.appendLine(result.stdout.trimEnd());
    this.output.show(true);
  }

  private handle(message: Message): void {
    switch (message.type) {
      case "run_started": {
        this.runId = message.run_id;
        this.planned = message.tasks.length;
        const verb = message.execute ? "Run" : "Parse";
        this.output.appendLine(`${verb} ${message.run_id}: ${message.tasks.length} task(s), ${message.jobs} at a time`);
        for (const task of message.tasks) {
          this.project.setLive(task.id, { status: "queued", runId: message.run_id, gateFailures: [] });
        }
        break;
      }
      case "task_started":
        this.output.appendLine(`▶ ${message.task}`);
        this.project.setLive(message.task, {
          status: "running",
          runId: message.run_id,
          log: message.log,
          gateFailures: [],
        });
        break;
      case "task_finished": {
        const status = displayStatus(message.status, message.ok);
        this.done += 1;
        if (!message.ok) {
          this.failed += 1;
        }
        const note = message.reused_from
          ? ` reused from ${message.reused_from}`
          : message.cached
            ? " cached"
            : "";
        const text = message.message ? `: ${message.message}` : "";
        this.output.appendLine(
          `${SYMBOLS[status] ?? "·"} ${message.task} ${status}${seconds(message.duration_sec)}${note}${text}`,
        );
        for (const gate of message.gate_failures ?? []) {
          this.output.appendLine(`    gate failed: ${gate}`);
        }
        this.project.setLive(message.task, {
          status,
          runId: message.run_id,
          log: message.log,
          message: message.message,
          durationSec: message.duration_sec,
          exitCode: message.exit_code,
          gateFailures: message.gate_failures ?? [],
          cached: message.cached,
          reusedFrom: message.reused_from,
          allowFailure: message.allow_failure,
        });
        this.showProgress();
        break;
      }
      case "sink_started":
        this.output.appendLine(`  sink ${message.sink}…`);
        break;
      case "sink_progress":
        this.output.appendLine(`  sink ${message.sink}: ${message.message}`);
        break;
      case "sink_finished":
        if (message.error) {
          this.output.appendLine(`  sink ${message.sink} failed: ${message.error}`);
        }
        break;
      case "message":
        this.output.appendLine(`${message.level}: ${message.task ? `${message.task}: ` : ""}${message.text}`);
        break;
      case "run_finished": {
        const counts = Object.entries(message.counts ?? {})
          .map(([status, count]) => `${count} ${status}`)
          .join(", ");
        this.output.appendLine(`Run ${message.status}${counts ? `: ${counts}` : ""}${message.message ? ` (${message.message})` : ""}`);
        break;
      }
    }
  }

  private showProgress(): void {
    const total = this.planned ? `${this.done}/${this.planned}` : "starting";
    const failed = this.failed ? `, ${this.failed} failed` : "";
    this.statusBar.text = `$(sync~spin) Qualix ${total}${failed}`;
    this.statusBar.tooltip = "Qualix run in progress (click to show the tasks)";
    this.statusBar.backgroundColor = undefined;
    this.statusBar.show();
  }

  private showResult(result: RunFinished | undefined, code: number | null): void {
    const status = result?.status ?? (code === 0 ? "success" : "error");
    if (status === "success") {
      this.statusBar.text = "$(pass) Qualix";
      this.statusBar.backgroundColor = undefined;
    } else if (status === "cancelled") {
      this.statusBar.text = "$(circle-slash) Qualix cancelled";
      this.statusBar.backgroundColor = undefined;
    } else {
      this.statusBar.text = `$(error) Qualix ${this.failed ? `${this.failed} failed` : status}`;
      this.statusBar.backgroundColor = new vscode.ThemeColor("statusBarItem.errorBackground");
      if (result) {
        void vscode.window
          .showWarningMessage(
            `Qualix run ${status}: ${this.failed} task(s) not passed.`,
            "Retry Failed",
            "Show Output",
          )
          .then((choice) => {
            if (choice === "Retry Failed") {
              void vscode.commands.executeCommand("qualix.retryFailed");
            } else if (choice === "Show Output") {
              this.output.show(true);
            }
          });
      }
    }
    this.statusBar.tooltip = `Last Qualix run: ${status}${this.runId ? ` (${this.runId})` : ""}`;
    this.statusBar.show();
  }

  private async saveConfigFiles(): Promise<void> {
    for (const document of vscode.workspace.textDocuments) {
      if (document.isDirty && this.project.isConfigFile(document.uri.fsPath)) {
        await document.save();
      }
    }
  }

  dispose(): void {
    this.cancel();
    this.statusBar.dispose();
    this.finished.dispose();
  }
}
