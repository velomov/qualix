# qualix

The `qualix` command runs the quality tasks of a software project, such as builds, tests, coverage,
and static analysis. It parses the reports that the tools write, and it publishes the results. The
destinations are a history file or database, BI views, dashboards, and quality gates.

```bash
# from a clone of the repository: the command and all plugins
pip install ./qualix-core ./qualix-plugins/* ./qualix-cli
qualix init && qualix check && qualix run
```

Qualix is not on PyPI. The PyPI package with the name `qualix` is a different project. Do not
install it.

This distribution contains only the command line (module `qualix_cli`). It uses the library
[`qualix-core`](https://github.com/velomov/qualix/tree/main/qualix-core). Plugins and other front
ends also use this library.

For the documentation, go to <https://github.com/velomov/qualix>. Start with the README,
`docs/CONFIGURATION.md`, and `docs/QUICKSTART.md`.
