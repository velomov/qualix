import { spawn, type ChildProcess } from "node:child_process";
import * as vscode from "vscode";

export interface CliResult {
  code: number | null;
  stdout: string;
  stderr: string;
}

export class CliError extends Error {
  constructor(
    message: string,
    readonly result?: CliResult,
  ) {
    super(message);
  }
}

/** Starts the ``qualix`` command; the extension never imports the engine (same as qualix-web). */
export class QualixCli {
  constructor(private readonly output: vscode.OutputChannel) {}

  command(): string[] {
    const configured = vscode.workspace.getConfiguration("qualix").get<string[]>("command");
    return configured && configured.length ? configured : ["qualix"];
  }

  describe(args: string[]): string {
    return [...this.command(), ...args]
      .map((part) => (/^[\w@%+=:,./-]+$/.test(part) ? part : `'${part.replace(/'/g, "'\\''")}'`))
      .join(" ");
  }

  spawn(args: string[], cwd: string): ChildProcess {
    const [program, ...leading] = this.command();
    this.output.appendLine(`$ ${this.describe(args)}`);
    return spawn(program, [...leading, ...args], {
      cwd,
      env: { ...process.env, PYTHONUNBUFFERED: "1", NO_COLOR: "1" },
      stdio: ["ignore", "pipe", "pipe"],
    });
  }

  /** Runs a command to completion (non-zero exit codes are returned, not thrown). */
  exec(args: string[], cwd: string, timeoutMs = 120_000): Promise<CliResult> {
    return new Promise((resolve, reject) => {
      let child: ChildProcess;
      try {
        child = this.spawn(args, cwd);
      } catch (error) {
        reject(this.startError(error));
        return;
      }
      let stdout = "";
      let stderr = "";
      const timer = setTimeout(() => child.kill("SIGTERM"), timeoutMs);
      child.stdout?.setEncoding("utf8").on("data", (chunk: string) => (stdout += chunk));
      child.stderr?.setEncoding("utf8").on("data", (chunk: string) => (stderr += chunk));
      child.on("error", (error) => {
        clearTimeout(timer);
        reject(this.startError(error));
      });
      child.on("close", (code) => {
        clearTimeout(timer);
        if (stderr.trim()) {
          this.output.appendLine(stderr.trimEnd());
        }
        resolve({ code, stdout, stderr });
      });
    });
  }

  /** A ``--format json`` document. Exit code 2 still prints one (configuration errors). */
  async json<T>(args: string[], cwd: string): Promise<T> {
    const result = await this.exec(args, cwd);
    try {
      return JSON.parse(result.stdout) as T;
    } catch {
      const detail = (result.stderr || result.stdout).trim().split("\n").slice(-5).join("\n");
      throw new CliError(
        `'${this.describe(args)}' failed (exit code ${result.code})${detail ? `: ${detail}` : ""}`,
        result,
      );
    }
  }

  startError(error: unknown): CliError {
    const code = (error as NodeJS.ErrnoException)?.code;
    if (code === "ENOENT") {
      return new CliError(
        `Cannot start '${this.command()[0]}'. Install Qualix (https://github.com/velomov/qualix#install) or set 'qualix.command'.`,
      );
    }
    return new CliError(String((error as Error)?.message ?? error));
  }
}
