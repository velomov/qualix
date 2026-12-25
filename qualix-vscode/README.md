# Qualix for Visual Studio Code

This extension runs the tasks of a [Qualix](../README.md) project from the editor and shows their
status immediately. It shows the errors of the configuration on the applicable line. It shows the
findings of static analysis, the compiler diagnostics, and the failed tests in the code.

The extension only uses the `qualix` command and reads its JSON output (the CLI protocol, version
1), in the same way as [qualix-web](../qualix-web/README.md). It does not import the engine. Thus,
you can use it with all build systems and with all the plugins of your `qualix` installation. For
each action, there is a command that you can also type:

| In VS Code | Command |
|---|---|
| Tasks view | `qualix graph --format json`, and the run manifests in `<archive_dir>/runs/` |
| Run (with the tasks in `needs`, but not the dependencies without changes) | `qualix run TASK --reuse` |
| Run Only This | `qualix run TASK --no-deps` |
| Run With Downstream Tasks | `qualix run TASK --downstream --reuse` |
| Parse Reports Only | `qualix parse TASK` |
| Show Plan | `qualix run TASK --dry-run` |
| Retry Failed Tasks | `qualix run FAILED... --reuse` |
| Cancel Run | SIGTERM to the run (this stops the commands and releases the locks) |
| Show Resolved Task | `qualix show TASK --provenance` |
| Problems panel (configuration) | `qualix check --format json`, each time you save |
| Completion and validation | `qualix schema` |
| Problems panel (code) | The JSON history of a `store` sink |

## Functions

- **Tasks view** (the Qualix icon in the activity bar): It shows the components, their tasks, and
  the status of the last run. This includes runs from a terminal or from qualix-web. Put the pointer
  on a task to see its commands, its `needs`, its last message, and its failed gates. Right-click
  the task to see the run actions.
- **Live runs**: The status of a task changes when it starts and when it completes. The status bar
  shows the progress. The output channel **Qualix** shows the result of each task. **Show Log**
  opens the log file of a task. VS Code loads the file again while the task writes it.
- **Configuration check**: When you save a configuration file or an included file, the extension
  runs `qualix check`. It shows each error on the applicable key, also if the task comes from a
  template (`templates.<name>.tasks.<task>`). It supports YAML, JSON, and TOML.
- **Completion and validation**: The extension uses the JSON Schema of the installed `qualix` for
  `qualix.yaml` and `qualix.json`. Thus, it includes the options of the plugins. For YAML, install
  the [Red Hat YAML](https://marketplace.visualstudio.com/items?itemName=redhat.vscode-yaml)
  extension. If the file has a line `# yaml-language-server: $schema=...`, this line has priority.
- **Findings in the code**: After each run, the extension shows the results of the last run of each
  task in the editor and in the Problems panel. It shows the findings (`static_analysis`) and the
  compiler diagnostics (`build_diagnostics`). It also shows the failed tests that have a `file` and
  `line` (`unit_test`).

## Requirements

- `qualix` 0.3 or later ([installed from the
  repository](https://github.com/velomov/qualix#install)). It must be on the `PATH` or in the
  setting `qualix.command`.
- A configuration file in the workspace: `qualix.toml`, `qualix.yaml`, `qualix.yml`, or
  `qualix.json`. To make one, use **Qualix: Create Configuration**.
- For findings in the code, a `store` sink that writes a JSON file. The default file is
  `<archive_dir>/history.json`:

  ```yaml
  sinks:
    history: {use: store, target: .qualix/history.json}
  ```

If your store is a database, add a second `store` sink with a JSON file. Then set
`qualix.findings.historyFile` to this file.

The paths in the findings are relative to the git work tree of each task, or to the `source_root` of
its parser. The extension looks for the file in these directories:

1. the git work tree or the `source_root`
2. the directory of the task
3. the directory of the configuration
4. the folders of the workspace.

## Settings

| Setting | Default | Description |
|---|---|---|
| `qualix.command` | `["qualix"]` | The command and its first arguments, such as `["/opt/venv/bin/qualix"]` or `["python3", "-m", "qualix_cli"]`. |
| `qualix.configFile` | | The configuration file. If it is empty, the extension uses the file at the highest level of the workspace. As an alternative, use **Select Configuration File**. |
| `qualix.profiles` | `[]` | The profiles for all the commands (`-p`). |
| `qualix.jobs` | `0` | The value of `-j`. With 0, Qualix uses the `jobs` of the configuration. |
| `qualix.reuse` | `true` | Adds `--reuse` when you run a task with its dependencies. |
| `qualix.check.onSave` | `true` | Runs `qualix check` when you save a configuration file. |
| `qualix.findings.enabled` | `true` | Shows the findings in the code. |
| `qualix.findings.historyFile` | | The JSON history to read, relative to the configuration file. If it is empty, `<archive_dir>/history.json`. |
| `qualix.findings.minimumSeverity` | `note` | `error`, `warning`, or `note`. |

## Development

```bash
cd qualix-vscode
npm ci
npm run build        # dist/extension.js (npm run watch while developing)
npm run typecheck && npm run lint && npm test
npm run package      # qualix-vscode-<version>.vsix
code --install-extension qualix-vscode-*.vsix
```

To do a test of the extension:

1. Open this folder in VS Code.
2. Push F5 (**Run Extension**).
3. In the new window, open `qualix-web/demo`.

The structure of `src/` lets you test the logic without VS Code. These modules do not import
`vscode`, and they have unit tests in `test/` (`node --test`):

| Module | Function |
|---|---|
| `protocol.ts` | The types of the CLI protocol. |
| `jsonl.ts` | The JSON lines. |
| `status.ts` | The task states from the run manifests. |
| `locate.ts` | Changes a location in the configuration into a range in the file. |
| `findings.ts` | The findings from a history. |

The other modules are for VS Code:

| Module | Function |
|---|---|
| `cli.ts` | Starts `qualix`. |
| `project.ts` | Keeps the configuration, the graph, and the states. |
| `runner.ts` | Follows a run. |
| `tree.ts`, `checks.ts`, `findingsProvider.ts`, `schema.ts` | Show the data. |
| `extension.ts` | Connects the commands. |
