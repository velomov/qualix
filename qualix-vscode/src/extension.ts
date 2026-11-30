import { existsSync } from "node:fs";
import * as path from "node:path";
import * as vscode from "vscode";
import { ConfigChecker } from "./checks";
import { QualixCli } from "./cli";
import { FindingsProvider } from "./findingsProvider";
import { CONFIG_GLOB, profileArgs, Project } from "./project";
import { Runner, type RunMode } from "./runner";
import { SCHEMA_SCHEME, SchemaProvider } from "./schema";
import { failedTasks } from "./status";
import { selectorOf, TaskTree, type Node } from "./tree";

/** What ``activate`` returns (used by the integration tests). */
export interface QualixExtension {
  project: Project;
  tree: TaskTree;
  runner: Runner;
}

export async function activate(context: vscode.ExtensionContext): Promise<QualixExtension> {
  const output = vscode.window.createOutputChannel("Qualix");
  const cli = new QualixCli(output);
  const project = new Project(context, cli);
  const runner = new Runner(project, cli, output);
  const checker = new ConfigChecker(project, cli);
  const findings = new FindingsProvider(project);
  const schema = new SchemaProvider(project, cli);
  const tree = new TaskTree(project);
  const view = vscode.window.createTreeView("qualix.tasks", { treeDataProvider: tree, showCollapseAll: true });

  context.subscriptions.push(
    output,
    project,
    runner,
    checker,
    findings,
    schema,
    tree,
    view,
    vscode.workspace.registerTextDocumentContentProvider(SCHEMA_SCHEME, schema),
  );

  const updateViewMessage = () => {
    view.message = project.graph
      ? `${project.graph.project}${project.graph.profiles.length ? ` (${project.graph.profiles.join(", ")})` : ""}`
      : undefined;
  };
  project.onDidChangeGraph(() => {
    updateViewMessage();
    void findings.load();
  });

  const refresh = async () => {
    await project.reload();
    schema.refresh();
    await Promise.all([checker.run(), findings.load()]);
  };

  /** The task or component of a tree node, else one picked from the graph. */
  const selector = async (node?: Node): Promise<string | undefined> => {
    const known = selectorOf(node);
    if (known || !project.graph) {
      return known;
    }
    const components = project.graph.components.map((c) => ({
      label: `${c.name}:*`,
      description: c.description ?? "component",
    }));
    const tasks = project.graph.tasks.map((t) => ({ label: t.id, description: t.description ?? "" }));
    return (await vscode.window.showQuickPick([...tasks, ...components], { placeHolder: "Task or component" }))?.label;
  };

  const run = (mode: RunMode, parse = false) => async (node?: Node) => {
    const target = await selector(node);
    if (target) {
      await runner.start({ selectors: [node?.kind === "component" ? `${target}:*` : target], mode, parse });
    }
  };

  const command = (id: string, handler: (...args: never[]) => unknown) =>
    context.subscriptions.push(vscode.commands.registerCommand(id, handler));

  command("qualix.refresh", refresh);
  command("qualix.runAll", () => runner.start({ selectors: [], mode: "deps" }));
  command("qualix.run", run("deps"));
  command("qualix.runOnly", run("only"));
  command("qualix.runDownstream", run("downstream"));
  command("qualix.parse", run("deps", true));
  command("qualix.cancel", () => runner.cancel());
  command("qualix.dryRun", async (node?: Node) => {
    const target = await selector(node);
    const selectors = target ? [node?.kind === "component" ? `${target}:*` : target] : [];
    await runner.dryRun({ selectors, mode: "deps" });
  });
  command("qualix.retryFailed", async () => {
    const known = new Set(project.graph?.tasks.map((t) => t.id));
    const failed = failedTasks(project.states).filter((id) => known.has(id));
    if (!failed.length) {
      void vscode.window.showInformationMessage("No failed Qualix task to retry.");
      return;
    }
    await runner.start({ selectors: failed, mode: "deps" });
  });
  command("qualix.showLog", async (node?: Node) => {
    const id = node?.kind === "task" ? node.task.id : await selector();
    const log = id ? project.states.get(id)?.log : undefined;
    if (!log || !existsSync(log)) {
      void vscode.window.showInformationMessage(id ? `No log for ${id} yet.` : "No log.");
      return;
    }
    await vscode.window.showTextDocument(vscode.Uri.file(log), { preview: true });
  });
  command("qualix.showTask", async (node?: Node) => {
    const id = node?.kind === "task" ? node.task.id : await selector();
    if (!id || !project.configPath || !project.configDir) {
      return;
    }
    const result = await cli.exec(
      ["show", "--provenance", "-c", project.configPath, ...profileArgs(), "--", id],
      project.configDir,
    );
    const content = result.code === 0 ? result.stdout : `# qualix show failed\n${result.stderr || result.stdout}`;
    const document = await vscode.workspace.openTextDocument({ language: "yaml", content });
    await vscode.window.showTextDocument(document, { preview: true });
  });
  command("qualix.check", async () => {
    await checker.run();
    await vscode.commands.executeCommand("workbench.actions.view.problems");
  });
  command("qualix.openConfig", async () => {
    if (project.configPath) {
      await vscode.window.showTextDocument(vscode.Uri.file(project.configPath));
    }
  });
  command("qualix.selectConfig", async () => {
    const candidates = await project.candidates();
    if (!candidates.length) {
      void vscode.window.showInformationMessage("No qualix.{toml,yaml,yml,json} in this workspace.");
      return;
    }
    const picked = await vscode.window.showQuickPick(
      candidates.map((file) => ({ label: vscode.workspace.asRelativePath(file), file })),
      { placeHolder: "Qualix configuration" },
    );
    if (picked) {
      if (vscode.workspace.getConfiguration("qualix").get<string>("configFile")) {
        void vscode.window.showWarningMessage("The 'qualix.configFile' setting takes precedence over this choice.");
      }
      await project.select(picked.file);
      await refresh();
    }
  });
  command("qualix.selectProfiles", async () => {
    const settings = vscode.workspace.getConfiguration("qualix");
    const value = await vscode.window.showInputBox({
      prompt: "Profiles applied to every command, separated by commas (empty: none)",
      value: (settings.get<string[]>("profiles") ?? []).join(", "),
    });
    if (value !== undefined) {
      const profiles = value.split(",").map((p) => p.trim()).filter(Boolean);
      await settings.update("profiles", profiles, vscode.ConfigurationTarget.Workspace);
    }
  });
  command("qualix.init", async () => {
    const folder = vscode.workspace.workspaceFolders?.[0];
    if (!folder) {
      void vscode.window.showErrorMessage("Open a folder first.");
      return;
    }
    const file = path.join(folder.uri.fsPath, "qualix.yaml");
    if (!existsSync(file)) {
      const result = await cli.exec(["init", file], folder.uri.fsPath);
      if (result.code !== 0) {
        void vscode.window.showErrorMessage(`qualix init failed: ${(result.stderr || result.stdout).trim()}`);
        return;
      }
    }
    await vscode.window.showTextDocument(vscode.Uri.file(file));
    await refresh();
  });

  context.subscriptions.push(
    vscode.workspace.onDidSaveTextDocument(async (document) => {
      const file = document.uri.fsPath;
      const isConfig = project.isConfigFile(file) || (!project.configPath && /^qualix\.(toml|ya?ml|json)$/.test(path.basename(file)));
      if (!isConfig) {
        return;
      }
      if (!project.configPath) {
        await refresh();
        return;
      }
      if (vscode.workspace.getConfiguration("qualix").get<boolean>("check.onSave", true)) {
        void checker.run();
      }
      await project.loadGraph();
    }),
    vscode.workspace.onDidChangeConfiguration(async (event) => {
      if (
        event.affectsConfiguration("qualix.command") ||
        event.affectsConfiguration("qualix.configFile") ||
        event.affectsConfiguration("qualix.profiles")
      ) {
        await refresh();
      } else if (event.affectsConfiguration("qualix.findings")) {
        await findings.load();
      }
    }),
    runner.onDidFinish(() => findings.schedule()),
  );

  const configs = vscode.workspace.createFileSystemWatcher(CONFIG_GLOB, false, true, false);
  configs.onDidCreate(() => !project.configPath && void refresh());
  configs.onDidDelete((uri) => uri.fsPath === project.configPath && void refresh());
  context.subscriptions.push(configs);

  await vscode.commands.executeCommand("setContext", "qualix.running", false);
  void schema.registerYaml();
  await refresh();
  return { project, tree, runner };
}

export function deactivate(): void {
  // disposables (including a running qualix process) are released by VS Code
}
