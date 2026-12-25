# Qualix

Qualix runs the quality tasks of a software project.
For example, a task can build the software, do the tests, or run static analysis.

Qualix does not measure the software. Your tools do that, and they write reports.
Qualix reads the reports and changes them into events. Then it sends the events to the
destinations that you select, such as a history file, a database, or a dashboard.

You can use Qualix with all build systems, languages, and directory layouts.

## Where to start

- To install Qualix and run your first task, read the [quick start](QUICKSTART.md).
- To find examples and solutions to problems, read the [user guide](USER_GUIDE.md).
- To find the description of a key or a command, read the [configuration](CONFIGURATION.md).
- To write a plugin for a different tool, read [Writing plugins](PLUGIN_API.md).

```{toctree}
:caption: Use Qualix
:hidden:

QUICKSTART
USER_GUIDE
CONFIGURATION
plugins/index
web/index
vscode
```

```{toctree}
:caption: Reference
:hidden:

EVENTS
ANALYSIS_DATA_MODEL
BUILD_DATA_MODEL
```

```{toctree}
:caption: Develop
:hidden:

ARCHITECTURE
PLUGIN_API
STYLE_GUIDE
```
