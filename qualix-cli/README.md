# qualix

The `qualix` command: run the quality tasks of a software project (builds, tests, coverage,
static analysis… any command), parse the reports the tools leave behind, and publish the results
(history file or database, BI views, dashboards, quality gates).

```bash
pip install qualix          # the command and the standard plugins (junit, gcov, cppcheck,
                            # lizard, gcc, graphviz)
pip install "qualix[web]"   # + the web interface; also: confluence, postgresql, mariadb, all
qualix init && qualix check && qualix run
```

This distribution contains only the command line (module `qualix_cli`). It is built on
[`qualix-core`](https://github.com/OrdisoEnterprise/qualix/tree/main/qualix-core), the library
that plugins and other front ends use.

Documentation: <https://github.com/OrdisoEnterprise/qualix> (README, `docs/CONFIGURATION.md`,
`docs/QUICKSTART.md`).
