import * as vscode from "vscode";
import type { Project } from "./project";
import type { TaskDocument } from "./protocol";
import { worstStatus, type DisplayStatus, type TaskState } from "./status";

export type Node =
  | { kind: "component"; name: string; description: string | null; tasks: TaskDocument[] }
  | { kind: "task"; task: TaskDocument }
  | { kind: "error"; message: string };

const ICONS: Record<DisplayStatus, [string, string?]> = {
  queued: ["clock"],
  running: ["loading~spin"],
  success: ["pass", "testing.iconPassed"],
  gate_failed: ["warning", "list.warningForeground"],
  failed: ["error", "testing.iconFailed"],
  error: ["error", "testing.iconErrored"],
  blocked: ["circle-slash", "disabledForeground"],
  skipped: ["debug-step-over", "disabledForeground"],
  cancelled: ["circle-slash", "disabledForeground"],
};

const LABELS: Record<DisplayStatus, string> = {
  queued: "queued",
  running: "running",
  success: "passed",
  gate_failed: "gate failed",
  failed: "failed",
  error: "error",
  blocked: "blocked",
  skipped: "skipped",
  cancelled: "cancelled",
};

function icon(status: DisplayStatus | undefined, fallback: string): vscode.ThemeIcon {
  if (!status) {
    return new vscode.ThemeIcon(fallback);
  }
  const [id, color] = ICONS[status];
  return new vscode.ThemeIcon(id, color ? new vscode.ThemeColor(color) : undefined);
}

function describe(state: TaskState | undefined): string {
  if (!state) {
    return "";
  }
  const parts = [LABELS[state.status]];
  if (state.reusedFrom) {
    parts.push("reused");
  } else if (state.cached) {
    parts.push("cached");
  }
  if (state.durationSec !== undefined && !state.reusedFrom && state.status !== "running") {
    parts.push(`${state.durationSec.toFixed(1)}s`);
  }
  return parts.join(" · ");
}

function tooltip(task: TaskDocument, state: TaskState | undefined): vscode.MarkdownString {
  const md = new vscode.MarkdownString(undefined, true);
  md.appendMarkdown(`**${task.id}**`);
  if (task.description) {
    md.appendMarkdown(`  \n${task.description}`);
  }
  if (state) {
    md.appendMarkdown(`\n\n$(${ICONS[state.status][0]}) ${LABELS[state.status]} in run \`${state.runId}\``);
    if (state.exitCode !== undefined && state.exitCode !== null) {
      md.appendMarkdown(`, exit code ${state.exitCode}`);
    }
    if (state.message) {
      md.appendText(`\n${state.message}`);
    }
    for (const gate of state.gateFailures) {
      md.appendText(`\nGate failed: ${gate}`);
    }
  }
  if (task.commands.length) {
    md.appendCodeblock(task.commands.join("\n"), "shellscript");
  }
  if (task.needs.length) {
    md.appendMarkdown(`\nNeeds: ${task.needs.map((n) => `\`${n}\``).join(", ")}`);
  }
  if (task.parse.length) {
    md.appendMarkdown(`  \nParses: ${task.parse.map((p) => p.with).join(", ")}`);
  }
  if (task.tags.length) {
    md.appendMarkdown(`  \nTags: ${task.tags.join(", ")}`);
  }
  return md;
}

export class TaskTree implements vscode.TreeDataProvider<Node>, vscode.Disposable {
  private readonly changed = new vscode.EventEmitter<Node | undefined>();
  readonly onDidChangeTreeData = this.changed.event;
  private readonly subscription: vscode.Disposable;

  constructor(private readonly project: Project) {
    this.subscription = project.onDidChange(() => this.changed.fire(undefined));
  }

  getChildren(node?: Node): Node[] {
    if (node?.kind === "component") {
      return node.tasks.map((task) => ({ kind: "task", task }));
    }
    if (node) {
      return [];
    }
    const graph = this.project.graph;
    const nodes: Node[] = [];
    if (this.project.graphError) {
      nodes.push({ kind: "error", message: this.project.graphError });
    }
    if (!graph) {
      return nodes;
    }
    const byComponent = new Map<string, TaskDocument[]>();
    const loose: TaskDocument[] = [];
    for (const task of graph.tasks) {
      if (task.component) {
        byComponent.set(task.component, [...(byComponent.get(task.component) ?? []), task]);
      } else {
        loose.push(task);
      }
    }
    for (const component of graph.components) {
      const tasks = byComponent.get(component.name);
      if (tasks?.length) {
        nodes.push({ kind: "component", name: component.name, description: component.description, tasks });
      }
    }
    nodes.push(...loose.map((task): Node => ({ kind: "task", task })));
    return nodes;
  }

  getTreeItem(node: Node): vscode.TreeItem {
    if (node.kind === "error") {
      const item = new vscode.TreeItem("Configuration error");
      item.description = node.message;
      item.tooltip = node.message;
      item.iconPath = new vscode.ThemeIcon("error", new vscode.ThemeColor("errorForeground"));
      item.command = { command: "qualix.openConfig", title: "Open Configuration" };
      return item;
    }
    if (node.kind === "component") {
      const item = new vscode.TreeItem(node.name, vscode.TreeItemCollapsibleState.Expanded);
      const status = worstStatus(node.tasks.map((t) => this.project.states.get(t.id)?.status));
      item.id = `component:${node.name}`;
      item.description = node.description ?? "";
      item.iconPath = icon(status, "package");
      item.contextValue = "qualix.component";
      return item;
    }
    const { task } = node;
    const state = this.project.states.get(task.id);
    const item = new vscode.TreeItem(task.component ? task.name : task.id);
    item.id = `task:${task.id}`;
    item.description = describe(state) || (task.enabled ? "" : "disabled");
    item.tooltip = tooltip(task, state);
    item.iconPath = icon(state?.status, task.has_command ? "circle-large-outline" : "file-code");
    item.contextValue = state?.log ? "qualix.task.log" : "qualix.task";
    return item;
  }

  dispose(): void {
    this.subscription.dispose();
    this.changed.dispose();
  }
}

/** The ``qualix`` selector of a tree node: a task id or a component name. */
export function selectorOf(node: Node | undefined): string | undefined {
  if (node?.kind === "task") {
    return node.task.id;
  }
  if (node?.kind === "component") {
    return node.name;
  }
  return undefined;
}
