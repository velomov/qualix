"""The engine end to end: commands, parsing, events, sinks, gates, cache, hooks."""

import json
import sys
from pathlib import Path

import pytest

from qualix.engine import Reporter
from tests.conftest import DATA

PY = sys.executable
PLUGIN = str(DATA / "plugins" / "counting.py")


def calls():
    return sys.modules["qualix_local_counting"].CALLS


def history(path="history.json"):
    return {"history": {"use": "store", "target": path}}


def test_pipeline_parses_and_stores_events(workspace):
    path = workspace.config(
        {
            "plugins": [PLUGIN],
            "sinks": {**history(), "records": {"path": "records.jsonl"}},
            "components": {
                "a": {
                    "path": "a",
                    "tasks": {
                        "test": {
                            "argv": [PY, "-c", "open('result.txt','w').write('ok bad ok')"],
                            "parse": {"with": "count"},
                            "metadata": {"module": "a-tests"},
                        }
                    },
                }
            },
        }
    )
    (workspace.root / "a").mkdir()
    _project, outcomes, runner = workspace.run(path)
    outcome = outcomes["a:test"]
    assert (outcome.status, outcome.records, outcome.events) == ("success", 3, 1)
    [event] = workspace.events()
    assert event["component"] == "a" and event["module"] == "a-tests"
    assert event["tool"] == "count" and event["task"] == "a:test"
    assert event["run_id"] == runner.run_id and event["schema_version"] == "1.1"
    assert event["data"]["tests"] == {
        "total": 3,
        "passed": 2,
        "failed": 1,
        "skipped": 0,
        "error": 0,
    }
    snapshot = workspace.root / ".qualix" / event["raw_reports"][0]["path"]
    assert snapshot.read_text() == "ok bad ok"
    line = json.loads((workspace.root / "records.jsonl").read_text())
    assert len(line["records"]) == 3


def test_failures_block_needs_but_not_after(workspace):
    path = workspace.config(
        {
            "plugins": [PLUGIN],
            "sinks": history(),
            "components": {
                "a": {
                    "tasks": {
                        "build": {"run": "exit 3"},
                        "test": {"run": "true", "needs": ["build"], "parse": {"with": "count"}},
                        "lint": {"run": "true"},
                    }
                }
            },
        }
    )
    _p, outcomes, _r = workspace.run(path)
    assert outcomes["a:build"].status == "failed" and outcomes["a:build"].exit_code == 3
    assert outcomes["a:test"].status == "blocked"
    assert outcomes["a:lint"].status == "success"
    [event] = workspace.events()
    assert event["report_type"] == "blocked"
    assert event["data"] == {"blocked_report_type": "unit_test", "blocked_by": ["a:build"]}


def test_exit_codes_missing_reports_and_allow_failure(workspace):
    path = workspace.config(
        {
            "plugins": [PLUGIN],
            "components": {
                "a": {
                    "sequential": False,
                    "tasks": {
                        "tests_fail": {
                            "run": "echo ok > result.txt; exit 1",
                            "ok_exit_codes": "any",
                            "parse": {"with": "count"},
                        },
                        "no_report": {
                            "run": "exit 1",
                            "ok_exit_codes": "any",
                            "parse": {"with": "count", "files": "missing.txt"},
                        },
                        "optional": {"run": "exit 2", "allow_failure": True},
                        "optional_report": {
                            "run": "true",
                            "parse": {"with": "count", "files": "none.txt", "required": False},
                        },
                    },
                }
            },
        }
    )
    _p, outcomes, _r = workspace.run(path, jobs=4)
    assert outcomes["a:tests_fail"].status == "success"
    assert "accepted" in outcomes["a:tests_fail"].message
    assert outcomes["a:no_report"].status == "error"
    assert "missing.txt" in outcomes["a:no_report"].message
    assert outcomes["a:optional"].status == "failed" and outcomes["a:optional"].ok
    assert outcomes["a:optional_report"].status == "success"


def test_timeout_and_command_sequences(workspace):
    path = workspace.config(
        {
            "components": {
                "a": {
                    "sequential": False,
                    "tasks": {
                        "slow": {"argv": [PY, "-c", "import time; time.sleep(30)"], "timeout": 0.5},
                        "steps": {
                            "run": ["echo one > steps.txt", "exit 4", "echo three >> steps.txt"]
                        },
                    },
                }
            }
        }
    )
    _p, outcomes, _r = workspace.run(path, jobs=2)
    assert outcomes["a:slow"].status == "error" and "Timed out" in outcomes["a:slow"].message
    assert outcomes["a:slow"].duration_sec < 10
    assert outcomes["a:steps"].exit_code == 4
    assert (workspace.root / "steps.txt").read_text().split() == ["one"]
    assert "$ exit 4" in Path(outcomes["a:steps"].log).read_text()


def test_copy_log_keeps_the_latest_log_next_to_the_reports(workspace):
    def config(word):
        return workspace.config(
            {
                "defaults": {"copy_log": True},
                "components": {
                    "a": {
                        "sequential": False,
                        "tasks": {
                            "build": {"run": f"echo {word}"},
                            "broken": {"run": f"echo {word}; exit 3"},
                            "quiet": {"run": "echo not copied", "copy_log": False},
                        },
                    }
                },
            }
        )

    project, outcomes, _r = workspace.run(config("first"), jobs=2)
    copied = project.tasks["a:build"].out / "build.log"
    assert "first" in copied.read_text()
    assert copied.read_text() == Path(outcomes["a:build"].log).read_text()
    # Failed tasks keep their log too, and the outcome is unchanged
    assert outcomes["a:broken"].status == "failed"
    assert "first" in (project.tasks["a:broken"].out / "broken.log").read_text()
    assert not (project.tasks["a:quiet"].out / "quiet.log").exists()
    # The next run replaces the copy; the run's own logs stay in <archive_dir>/logs
    project, outcomes, _r = workspace.run(config("second"), jobs=2)
    assert "second" in copied.read_text() and "first" not in copied.read_text()
    assert "logs" in Path(outcomes["a:build"].log).parts


def test_parse_only_does_not_execute(workspace):
    (workspace.root / "result.txt").write_text("ok")
    path = workspace.config(
        {
            "plugins": [PLUGIN],
            "tasks": {
                "test": {"run": "exit 1", "parse": {"with": "count"}},
                "build": {"run": "exit 1"},
            },
        }
    )
    _p, outcomes, _r = workspace.run(path, execute=False)
    assert outcomes["test"].status == "success" and outcomes["test"].records == 1
    assert outcomes["build"].status == "skipped"


def test_plugin_report_type_with_metrics(workspace):
    (workspace.root / "src").mkdir()
    (workspace.root / "src" / "a.py").write_text("a = 1\nb = 2\n")
    path = workspace.config(
        {
            "plugins": [PLUGIN],
            "sinks": history(),
            "tasks": {"loc": {"parse": {"with": "lines", "files": "src/*.py"}}},
        }
    )
    workspace.run(path)
    [event] = workspace.events()
    assert event["report_type"] == "loc" and event["data"] == {"files": 1, "lines": 2}
    assert event["metrics"] == [{"name": "lines", "value": 2, "subject": None}]


def test_sink_hooks_order_and_manual_sinks(workspace):
    path = workspace.config(
        {
            "plugins": [PLUGIN],
            "sinks": {
                "auto": {"use": "recorder", "label": "auto"},
                "later": {"use": "recorder", "label": "later", "when": "manual"},
            },
            "tasks": {"test": {"run": "echo ok > result.txt", "parse": {"with": "count"}}},
        }
    )

    class Collect(Reporter):
        def __init__(self):
            self.messages = []

        def sink_started(self, name):
            self.messages.append(("started", name))

        def sink_message(self, name, message):
            self.messages.append(("message", name, message))

        def sink_finished(self, name, seconds, error):
            self.messages.append(("finished", name, error))

    reporter = Collect()
    workspace.run(path, reporter=reporter)
    recorded = calls()
    assert recorded[:3] == [
        ("started", "test"),
        ("started", "test"),
        ("write", "test", "unit_test", 1),
    ]
    assert ("finished", "test", "success") in recorded
    assert ("close", "auto", 1, False) in recorded
    assert not any(call[:2] == ("close", "later") for call in recorded)  # manual: not at run end
    assert reporter.messages == [
        ("started", "auto"),
        ("message", "auto", "closing with 1 outcome(s)"),
        ("finished", "auto", None),
    ]


def test_gates_fail_the_task_but_do_not_block(workspace):
    path = workspace.config(
        {
            "plugins": [PLUGIN],
            "sinks": history(),
            "gates": [
                {"report_type": "unit_test", "metric": "tests.failed", "max": 0},
                {
                    "name": "soft",
                    "report_type": "unit_test",
                    "metric": "tests.total",
                    "min": 10,
                    "level": "warning",
                },
            ],
            "components": {
                "a": {
                    "tasks": {
                        "test": {"run": "echo ok bad > result.txt", "parse": {"with": "count"}},
                        "after-test": {"run": "true", "needs": ["test"]},
                    }
                }
            },
        }
    )
    _p, outcomes, _r = workspace.run(path)
    test = outcomes["a:test"]
    assert test.status == "success" and not test.ok
    assert test.gate_failures == ["gate unit_test.tests.failed: 1 > max 0"]
    assert outcomes["a:after-test"].status == "success"  # gates report, they do not block


def test_regression_gate_uses_the_history(workspace):
    path = workspace.config(
        {
            "plugins": [PLUGIN],
            "sinks": history(),
            "gates": [{"report_type": "unit_test", "metric": "tests.passed", "max_decrease": 0}],
            "tasks": {"test": {"run": "true", "parse": {"with": "count"}}},
        }
    )
    (workspace.root / "result.txt").write_text("ok ok ok")
    _p, first, _r = workspace.run(path)
    assert first["test"].gate_failures == []  # nothing to compare with
    (workspace.root / "result.txt").write_text("ok bad bad")
    _p, second, _r = workspace.run(path)
    assert second["test"].gate_failures == [
        "gate unit_test.tests.passed: 3 -> 1 (-2, max decrease 0)"
    ]


def test_cache_skips_unchanged_commands_but_still_publishes(workspace):
    (workspace.root / "src").mkdir()
    source = workspace.root / "src" / "a.c"
    source.write_text("int a;")
    path = workspace.config(
        {
            "plugins": [PLUGIN],
            "sinks": history(),
            "tasks": {
                "test": {
                    "run": "echo ok >> runs.txt && echo ok > result.txt",
                    "cache": True,
                    "inputs": ["src/*.c"],
                    "parse": {"with": "count"},
                }
            },
        }
    )
    runs = workspace.root / "runs.txt"
    workspace.run(path)
    _p, second, _r = workspace.run(path)
    assert second["test"].cached and "command skipped" in second["test"].message
    assert runs.read_text().count("ok") == 1
    assert len(workspace.events()) == 2  # a data point for every run
    source.write_text("int a; int b;")
    _p, third, _r = workspace.run(path)
    assert not third["test"].cached and runs.read_text().count("ok") == 2
    _p, forced, _r = workspace.run(path, use_cache=False)
    assert not forced["test"].cached and runs.read_text().count("ok") == 3


def test_cache_reruns_when_reports_are_gone(workspace):
    path = workspace.config(
        {
            "plugins": [PLUGIN],
            "tasks": {
                "test": {
                    "run": "echo ok > result.txt",
                    "cache": True,
                    "inputs": ["*.c"],
                    "parse": {"with": "count"},
                }
            },
        }
    )
    workspace.run(path)
    (workspace.root / "result.txt").unlink()
    _p, outcomes, _r = workspace.run(path)
    assert not outcomes["test"].cached and outcomes["test"].status == "success"


def test_failed_tasks_are_not_cached(workspace):
    path = workspace.config(
        {"tasks": {"t": {"run": "echo x >> runs.txt; exit 1", "cache": True, "inputs": ["*.c"]}}}
    )
    workspace.run(path)
    _p, outcomes, _r = workspace.run(path)
    assert not outcomes["t"].cached
    assert (workspace.root / "runs.txt").read_text().count("x") == 2


def test_hooks_receive_the_outcome(workspace):
    path = workspace.config(
        {
            "hooks": {
                "on_task_end": 'echo "$QUALIX_TASK=$QUALIX_STATUS" >> ends.txt',
                "on_task_failed": 'echo "$QUALIX_TASK" >> failed.txt',
                "on_run_end": 'echo "$QUALIX_STATUS:$QUALIX_FAILED" > run.txt && '
                'test -f "$QUALIX_SUMMARY"',
            },
            "tasks": {"good": {"run": "true"}, "bad": {"run": "exit 1"}},
        }
    )
    workspace.run(path)
    ends = (workspace.root / "ends.txt").read_text().split()
    assert sorted(ends) == ["bad=failed", "good=success"]
    assert (workspace.root / "failed.txt").read_text().split() == ["bad"]
    assert (workspace.root / "run.txt").read_text().strip() == "failed:bad"


def test_failing_hook_only_warns(workspace):
    path = workspace.config({"hooks": {"on_task_end": "exit 7"}, "tasks": {"t": {"run": "true"}}})

    class Collect(Reporter):
        messages = []

        def message(self, text):
            self.messages.append(text)

    _p, outcomes, _r = workspace.run(path, reporter=Collect())
    assert outcomes["t"].status == "success"
    assert any("hook on_task_end failed" in m for m in Collect.messages)


def test_previous_format_runs_converted_in_memory(workspace):
    (workspace.root / "out").mkdir()
    (workspace.root / "out" / "junit.xml").write_text(
        '<testsuite name="s"><testcase name="a"/></testsuite>'
    )
    legacy = {
        "repository": "old",
        "subprojects": {
            "lib": {
                "name": "lib",
                "actions": [
                    {
                        "name": "lib-tests",
                        "extension": "junit:parse",
                        "config": {
                            "command": "true",
                            "working_directory": str(workspace.root),
                            "output_directory": str(workspace.root / "out"),
                            "report_pattern": "*.xml",
                            "append_report_file": str(workspace.root / "history.json"),
                        },
                    }
                ],
            }
        },
    }
    path = workspace.root / "qualix.json"
    path.write_text(json.dumps(legacy))
    warnings = []
    from qualix.engine import open_project

    project, _app = open_project(path, warn=warnings.append)
    assert "previous format" in warnings[0] and "lib:tests" in project.tasks
    _p, outcomes, _r = workspace.run(path)
    assert outcomes["lib:tests"].status == "success"
    [event] = workspace.events()
    assert event["project"] == "old" and event["module"] == "lib-tests"


@pytest.mark.parametrize("jobs", [1, 4])
def test_unexpected_parser_errors_do_not_stop_other_tasks(workspace, jobs):
    write_plugin = workspace.root / "broken.py"
    write_plugin.write_text(
        "from qualix.api import Parser\n"
        "class Broken(Parser):\n"
        "    name = 'broken'\n"
        "    def parse(self, files, options, ctx):\n"
        "        raise RuntimeError('boom')\n"
        "def setup(app):\n"
        "    app.add_parser(Broken)\n"
    )
    (workspace.root / "x.txt").write_text("x")
    path = workspace.config(
        {
            "plugins": ["broken.py"],
            "tasks": {
                "bad": {"parse": {"with": "broken", "files": "x.txt"}},
                "good": {"run": "true"},
            },
        }
    )
    _p, outcomes, _r = workspace.run(path, jobs=jobs)
    assert outcomes["bad"].status == "error" and "boom" in outcomes["bad"].message
    assert outcomes["good"].status == "success"
