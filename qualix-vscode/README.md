# Qualix for Visual Studio Code

Runs the tasks of a [Qualix](../README.md) project from the editor, follows them live, and shows
their results where they matter: configuration errors on the line to fix, static-analysis
findings, compiler diagnostics and failed tests in the code.

Like [qualix-web](../qualix-web/README.md), the extension only drives the `qualix` command and
reads its JSON output (the CLI protocol, version 1). It imports nothing from the engine, so it
works with any build system and any plugin your `qualix` has. Every action is a command you can
also type:

| In VS Code | Command |
|---|---|
| Tasks view | `qualix graph --format json`, run manifests in `<archive_dir>/runs/` |
| Run (needs added, unchanged dependencies reused) | `qualix run TASK --reuse` |
| Run Only This | `qualix run TASK --no-deps` |
| Run With Downstream Tasks | `qualix run TASK --downstream --reuse` |
| Parse Reports Only | `qualix parse TASK` |
| Show Plan | `qualix run TASK --dry-run` |
| Retry Failed Tasks | `qualix run FAILED... --reuse` |
| Cancel Run | SIGTERM to the run (commands are killed, locks released) |
| Show Resolved Task | `qualix show TASK --provenance` |
| Problems panel (configuration) | `qualix check --format json`, on every save |
| Completion and validation | `qualix schema` |
| Problems panel (code) | the JSON history of a `store` sink |

## Features

- **Tasks view** (Qualix icon in the activity bar): components and their tasks with the status of
  their latest run, including runs started in a terminal or by qualix-web. Hover a task for its
  commands, needs, last message and failed gates; right-click for the run actions.
- **Live runs**: statuses change as tasks start and finish, the progress is in the status bar,
  and the **Qualix** output channel prints each task's result. **Show Log** opens a task's log
  file, which VS Code reloads while the task writes it.
- **Configuration check**: when a configuration file (or one it includes) is saved,
  `qualix check` runs and its errors appear on the key they are about, also when the task comes
  from a template (`templates.<name>.tasks.<task>`). YAML, JSON and TOML are supported.
- **Completion and validation** of `qualix.yaml` and `qualix.json` from the JSON Schema of the
  installed `qualix`, so plugins' options are included. YAML needs the
  [Red Hat YAML](https://marketplace.visualstudio.com/items?itemName=redhat.vscode-yaml)
  extension. A `# yaml-language-server: $schema=...` line in the file takes precedence.
- **Findings in the code**: after each run, the findings (`static_analysis`), compiler
  diagnostics (`build_diagnostics`) and failed tests with a `file`/`line` (`unit_test`) of the
  latest run of each task are shown in the editor and the Problems panel.

## Requirements

- `qualix` 0.3 or later ([installed from the repository](https://github.com/velomov/qualix#install)), on the `PATH` or set in
  `qualix.command`.
- A configuration file in the workspace: `qualix.toml`, `qualix.yaml`, `qualix.yml` or
  `qualix.json` (or create one with **Qualix: Create Configuration**).
- For findings in the code: a `store` sink writing a JSON file, by default
  `<archive_dir>/history.json`:

  ```yaml
  sinks:
    history: {use: store, target: .qualix/history.json}
  ```

  With a database store, set `qualix.findings.historyFile` to a JSON store as well, or add a
  second `store` sink. Paths in findings are relative to the git work tree of each task (or its
  parser's `source_root`); the extension looks for the file there, in the task's directory, the
  configuration's directory and the workspace folders.

## Settings

| Setting | Default | |
|---|---|---|
| `qualix.command` | `["qualix"]` | The command and its leading arguments, e.g. `["/opt/venv/bin/qualix"]` or `["python3", "-m", "qualix_cli"]`. |
| `qualix.configFile` | | Configuration file. Empty: the shallowest one in the workspace (or the one chosen with **Select Configuration File**). |
| `qualix.profiles` | `[]` | Profiles applied to every command (`-p`). |
| `qualix.jobs` | `0` | `-j`; 0 uses the configuration's `jobs`. |
| `qualix.reuse` | `true` | Add `--reuse` when running a task with its dependencies. |
| `qualix.check.onSave` | `true` | Run `qualix check` when a configuration file is saved. |
| `qualix.findings.enabled` | `true` | Show findings in the code. |
| `qualix.findings.historyFile` | | JSON history to read; relative to the configuration file. Empty: `<archive_dir>/history.json`. |
| `qualix.findings.minimumSeverity` | `note` | `error`, `warning` or `note`. |

## Development

```bash
cd qualix-vscode
npm ci
npm run build        # dist/extension.js (npm run watch while developing)
npm run typecheck && npm run lint && npm test
npm run package      # qualix-vscode-<version>.vsix
code --install-extension qualix-vscode-*.vsix
```

To try it, open this folder in VS Code and press F5 (**Run Extension**), then open
`qualix-web/demo` in the new window.

`src/` is split so that the logic is tested without VS Code: `protocol.ts` (CLI protocol types),
`jsonl.ts`, `status.ts` (task states from run manifests), `locate.ts` (configuration locations to
file ranges) and `findings.ts` (findings from a history) import nothing from `vscode` and have
unit tests in `test/` (`node --test`). The other modules are the VS Code side: `cli.ts` starts
`qualix`, `project.ts` holds the configuration, graph and states, `runner.ts` follows a run,
`tree.ts`, `checks.ts`, `findingsProvider.ts` and `schema.ts` show them, and `extension.ts` wires
the commands.
