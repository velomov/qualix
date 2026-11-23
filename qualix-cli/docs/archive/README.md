# Archived documentation

These guides describe Qualix before version 0.2: the `repository`/`subprojects`/`actions` JSON
format, `extension_config_file`, the `custom:*` and `*:run` actions, the Qt configuration editor
and the `query`/`test-db`/`list-plugins` commands. None of these exist any more.

Files in that format still run (they are converted in memory, with a warning); convert them once
with `qualix migrate qualix.json -o qualix.yaml`.

Current documentation: [README](../../README.md), [Quick start](../QUICKSTART.md),
[Configuration](../CONFIGURATION.md), [Writing plugins](../PLUGIN_API.md),
[Events](../EVENTS.md), [Architecture](../ARCHITECTURE.md).
