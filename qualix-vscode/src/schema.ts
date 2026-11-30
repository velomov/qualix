import * as path from "node:path";
import * as vscode from "vscode";
import type { QualixCli } from "./cli";
import type { Project } from "./project";

export const SCHEMA_SCHEME = "qualix-schema";
export const SCHEMA_URI = `${SCHEMA_SCHEME}://schema/qualix.schema.json`;

interface YamlApi {
  registerContributor(
    schema: string,
    requestSchema: (resource: string) => string | undefined,
    requestSchemaContent: (uri: string) => Promise<string> | string,
    label?: string,
  ): boolean;
}

/**
 * The JSON Schema of the configuration, from the installed ``qualix schema`` (so it always matches
 * the installed version and plugins), for completion, hovers and validation while editing.
 * JSON files get it through ``jsonValidation``; YAML files through the Red Hat YAML extension.
 */
export class SchemaProvider implements vscode.TextDocumentContentProvider, vscode.Disposable {
  private schema: Promise<string> | undefined;
  private readonly changed = new vscode.EventEmitter<vscode.Uri>();
  readonly onDidChange = this.changed.event;

  constructor(
    private readonly project: Project,
    private readonly cli: QualixCli,
  ) {}

  content(): Promise<string> {
    if (!this.schema) {
      const cwd = this.project.configDir ?? vscode.workspace.workspaceFolders?.[0]?.uri.fsPath ?? process.cwd();
      this.schema = this.cli.exec(["schema"], cwd).then((result) => {
        if (result.code === 0 && result.stdout.trim().startsWith("{")) {
          return result.stdout;
        }
        this.schema = undefined; // try again next time
        return "{}";
      }, () => {
        this.schema = undefined;
        return "{}";
      });
    }
    return this.schema;
  }

  refresh(): void {
    this.schema = undefined;
    this.changed.fire(vscode.Uri.parse(SCHEMA_URI));
  }

  provideTextDocumentContent(): Promise<string> {
    return this.content();
  }

  appliesTo(resource: string): boolean {
    let file: string;
    try {
      file = vscode.Uri.parse(resource).fsPath;
    } catch {
      return false;
    }
    return /^qualix\.ya?ml$/i.test(path.basename(file)) || this.project.isConfigFile(file);
  }

  async registerYaml(): Promise<void> {
    const extension = vscode.extensions.getExtension<YamlApi>("redhat.vscode-yaml");
    if (!extension) {
      return;
    }
    try {
      const api = await extension.activate();
      api?.registerContributor?.(
        SCHEMA_SCHEME,
        (resource) => (this.appliesTo(resource) ? SCHEMA_URI : undefined),
        () => this.content(),
        "Qualix configuration",
      );
    } catch {
      // an older YAML extension: no completion, everything else works
    }
  }

  dispose(): void {
    this.changed.dispose();
  }
}
