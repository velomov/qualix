import { promises as fs } from "node:fs";
import * as path from "node:path";
import * as vscode from "vscode";
import type { QualixCli } from "./cli";
import type { GraphDocument, RunManifest } from "./protocol";
import { latestStates, type TaskState } from "./status";

export const CONFIG_GLOB = "**/qualix.{toml,yaml,yml,json}";
const EXCLUDE_GLOB = "**/{node_modules,.git,.qualix,.venv,venv}/**";
const SELECTED_KEY = "qualix.selectedConfig";
const MANIFESTS = 50;

function settings(): vscode.WorkspaceConfiguration {
  return vscode.workspace.getConfiguration("qualix");
}

export function profileArgs(): string[] {
  return (settings().get<string[]>("profiles") ?? []).flatMap((p) => ["-p", p]);
}

function processAlive(pid: unknown): boolean {
  if (typeof pid !== "number") {
    return true;
  }
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return (error as NodeJS.ErrnoException).code === "EPERM";
  }
}

/** The active configuration, its task graph and the latest state of every task. */
export class Project implements vscode.Disposable {
  configPath: string | undefined;
  graph: GraphDocument | undefined;
  graphError: string | undefined;
  states = new Map<string, TaskState>();
  /** States reported by the run in progress (they win over manifests until it finishes). */
  private live = new Map<string, TaskState>();
  private manifestStates = new Map<string, TaskState>();
  private watchers: vscode.Disposable[] = [];
  private manifestTimer: NodeJS.Timeout | undefined;
  private readonly changed = new vscode.EventEmitter<void>();
  readonly onDidChange = this.changed.event;
  private readonly graphChanged = new vscode.EventEmitter<void>();
  readonly onDidChangeGraph = this.graphChanged.event;

  constructor(
    private readonly context: vscode.ExtensionContext,
    private readonly cli: QualixCli,
  ) {}

  get configDir(): string | undefined {
    return this.configPath ? path.dirname(this.configPath) : undefined;
  }

  /** Every file of the configuration (includes too), as known from the last graph. */
  get configFiles(): string[] {
    if (this.graph?.config_files?.length) {
      return this.graph.config_files;
    }
    return this.configPath ? [this.configPath] : [];
  }

  isConfigFile(file: string): boolean {
    const resolved = path.resolve(file);
    return this.configFiles.some((f) => path.resolve(f) === resolved);
  }

  async discover(): Promise<string | undefined> {
    const configured = settings().get<string>("configFile")?.trim();
    const folder = vscode.workspace.workspaceFolders?.[0];
    let found: string | undefined;
    if (configured) {
      found = path.isAbsolute(configured)
        ? configured
        : folder
          ? path.join(folder.uri.fsPath, configured)
          : undefined;
    } else {
      const selected = this.context.workspaceState.get<string>(SELECTED_KEY);
      const candidates = await this.candidates();
      found = selected && candidates.includes(selected) ? selected : candidates[0];
    }
    this.configPath = found;
    await vscode.commands.executeCommand("setContext", "qualix.hasConfig", Boolean(found));
    return found;
  }

  /** Configuration files in the workspace, the shallowest first. */
  async candidates(): Promise<string[]> {
    const uris = await vscode.workspace.findFiles(CONFIG_GLOB, EXCLUDE_GLOB, 50);
    return uris
      .map((uri) => uri.fsPath)
      .sort((a, b) => a.split(path.sep).length - b.split(path.sep).length || a.localeCompare(b));
  }

  async select(configPath: string): Promise<void> {
    await this.context.workspaceState.update(SELECTED_KEY, configPath);
  }

  async reload(): Promise<void> {
    await this.discover();
    await this.loadGraph();
    await this.loadManifests();
  }

  async loadGraph(): Promise<void> {
    if (!this.configPath || !this.configDir) {
      this.graph = undefined;
      this.graphError = undefined;
    } else {
      try {
        const document = await this.cli.json<GraphDocument & { kind: string; errors?: { message: string }[] }>(
          ["graph", "-c", this.configPath, "--format", "json", ...profileArgs()],
          this.configDir,
        );
        if (document.kind === "graph") {
          this.graph = document;
          this.graphError = undefined;
        } else {
          this.graphError =
            document.errors?.map((e) => e.message).join("; ") || "Invalid configuration";
        }
      } catch (error) {
        this.graphError = (error as Error).message;
      }
    }
    this.watch();
    this.graphChanged.fire();
    this.changed.fire();
  }

  get archiveDir(): string | undefined {
    return this.graph?.archive_dir;
  }

  async manifests(): Promise<RunManifest[]> {
    const directory = this.archiveDir ? path.join(this.archiveDir, "runs") : undefined;
    if (!directory) {
      return [];
    }
    let names: string[];
    try {
      names = (await fs.readdir(directory)).filter((n) => n.endsWith(".json"));
    } catch {
      return [];
    }
    names.sort().reverse();
    const manifests: RunManifest[] = [];
    for (const name of names.slice(0, MANIFESTS)) {
      try {
        manifests.push(JSON.parse(await fs.readFile(path.join(directory, name), "utf8")));
      } catch {
        // being written, or not a manifest
      }
    }
    return manifests;
  }

  async loadManifests(): Promise<void> {
    const manifests = await this.manifests();
    this.manifestStates = latestStates(manifests, (m) =>
      processAlive((m as unknown as { pid?: number }).pid),
    );
    this.merge();
  }

  setLive(taskId: string, state: TaskState): void {
    this.live.set(taskId, state);
    this.merge();
  }

  clearLive(): void {
    this.live.clear();
    this.merge();
  }

  private merge(): void {
    this.states = new Map([...this.manifestStates, ...this.live]);
    this.changed.fire();
  }

  private scheduleManifests(): void {
    clearTimeout(this.manifestTimer);
    this.manifestTimer = setTimeout(() => void this.loadManifests(), 300);
  }

  private watch(): void {
    this.watchers.forEach((w) => w.dispose());
    this.watchers = [];
    if (this.archiveDir) {
      const runs = vscode.workspace.createFileSystemWatcher(
        new vscode.RelativePattern(vscode.Uri.file(this.archiveDir), "runs/*.json"),
      );
      runs.onDidCreate(() => this.scheduleManifests());
      runs.onDidChange(() => this.scheduleManifests());
      runs.onDidDelete(() => this.scheduleManifests());
      this.watchers.push(runs);
    }
  }

  dispose(): void {
    clearTimeout(this.manifestTimer);
    this.watchers.forEach((w) => w.dispose());
    this.changed.dispose();
    this.graphChanged.dispose();
  }
}
