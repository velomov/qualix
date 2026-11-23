"""Engine (configuration format v3): loading, expansion, scheduling, pipeline, migration, CLI."""

import json
import sys
import textwrap
from pathlib import Path

import pytest
from typer.testing import CliRunner

from qualix import cli
from qualix.api import Options, Parser, QualixApp, Sink
from qualix.engine import ConfigError, RunOptions, Runner, check, open_project, open_sinks, select
from qualix.engine.config import load_project, parse_duration, shell_prefix
from qualix.engine.interp import InterpolationError, interpolate
from qualix.engine.migrate import migrate
from qualix.engine.plugins import load_plugins
from qualix.engine.schema import build_schema

PY = sys.executable

PLUGIN = '''
from qualix.api import Options, Parser

class CountOptions(Options):
    word: str = "ok"

class CountParser(Parser):
    name = "count"
    report_type = "unit_test"
    Options = CountOptions
    default_files = ["result.txt"]

    def parse(self, files, options, ctx):
        records = []
        for path in files:
            for line in path.read_text().split():
                records.append({"suite": ctx.task, "test": line,
                                "status": "passed" if line == options.word else "failed"})
        return records

def setup(app):
    app.add_parser(CountParser)
    return {"version": "1.0", "api_version": 1}
'''


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


@pytest.fixture
def project_dir(tmp_path):
    write(tmp_path / "tools" / "count.py", PLUGIN)
    (tmp_path / "libs" / "a").mkdir(parents=True)
    (tmp_path / "libs" / "b").mkdir(parents=True)
    return tmp_path


def config(project_dir: Path, body: str, name: str = "qualix.toml") -> Path:
    header = 'project = "demo"\nplugins = ["tools/count.py"]\nautoload_plugins = false\n'
    return write(project_dir / name, header + textwrap.dedent(body))


def run_all(path: Path, selectors=(), jobs=1, profiles=(), execute=True):
    project, app = open_project(path, profiles)
    runner = Runner(project, app, open_sinks(project, app, "test-run"))
    outcomes = runner.run(select(project, selectors), RunOptions(jobs=jobs, execute=execute))
    runner.close_sinks()
    return project, {o.id: o for o in outcomes}


def events(path: Path):
    return json.loads(path.read_text())["reports"]


# -- interpolation --------------------------------------------------------------------------------

def test_interpolation_rules():
    scope = {"vars": {"root": "/src", "lib": "${root}/lib"}, "component.name": "a"}
    env = {"HOME_DIR": "/home/x"}
    assert interpolate("${lib}/${component.name}", scope, env) == "/src/lib/a"
    assert interpolate("${env:HOME_DIR} ${env:MISSING:-dflt}", scope, env) == "/home/x dflt"
    # Shell variables are left for the shell; $${...} is a literal
    assert interpolate("echo ${HOME} $${root}", scope, env) == "echo ${HOME} ${root}"
    with pytest.raises(InterpolationError, match="MISSING"):
        interpolate("${env:MISSING}", scope, env)
    with pytest.raises(InterpolationError, match="component.pth"):
        interpolate("${component.pth}", scope, env)


def test_durations_and_shells():
    assert parse_duration("10m") == 600 and parse_duration(90) == 90 and parse_duration("2h") == 7200
    assert shell_prefix("bash") == ["bash", "-c"]
    assert shell_prefix("pwsh") == ["pwsh", "-Command"]
    assert shell_prefix(["bash", "-euo", "pipefail", "-c"])[-1] == "-c"


# -- configuration --------------------------------------------------------------------------------

def test_templates_defaults_and_overrides(project_dir):
    path = config(project_dir, """
        [vars]
        flags = "-O2"
        [defaults]
        timeout = "5m"
        [templates.c]
        vars = { flags = "-O0" }
        tasks.build = { run = "make CFLAGS=${flags}" }
        tasks.test = { run = "make test", needs = ["build"], parse = { with = "count", files = "${out}/r.txt" } }
        tasks.lint = { run = "make lint" }
        [components.a]
        path = "libs/a"
        use = "c"
        tags = ["core"]
        env = { CC = "clang" }
        [components.b]
        path = "libs/b"
        use = "c"
        vars = { flags = "-O3" }
        tasks.lint = false
        tasks.test = { timeout = 30 }
    """)
    project = load_project(path)
    a_build, b_build = project.tasks["a:build"], project.tasks["b:build"]
    assert a_build.shell_commands == ["make CFLAGS=-O0"]
    assert b_build.shell_commands == ["make CFLAGS=-O3"]
    assert a_build.cwd == project_dir / "libs" / "a"
    assert a_build.spec.env == {"CC": "clang"} and a_build.tags == ["core"]
    assert a_build.timeout == 300 and project.tasks["b:test"].timeout == 30
    assert "b:lint" not in project.tasks and "a:lint" in project.tasks
    assert project.tasks["a:test"].needs == ["a:build"]
    assert project.tasks["a:test"].spec.parse_specs[0].files == str(
        project_dir / ".qualix" / "out" / "a" / "test" / "r.txt")
    # Declaration order within a component (sequential) without blocking on failure
    assert project.tasks["a:lint"].after == ["a:test"]


def test_unknown_keys_are_reported(project_dir):
    path = config(project_dir, """
        [components.a]
        path = "libs/a"
        tasks.build = { run = "make", timout = 10 }
    """)
    with pytest.raises(ConfigError, match="timout: unknown key"):
        load_project(path)


def test_dependency_resolution_and_cycles(project_dir):
    path = config(project_dir, """
        [components.a]
        tasks.build = { run = "true" }
        [components.b]
        tasks.build = { run = "true", needs = ["a:build"] }
        [tasks.report]
        run = "true"
        needs = ["*:build"]
    """)
    project = load_project(path)
    assert project.tasks["report"].needs == ["a:build", "b:build"]
    path = config(project_dir, """
        [components.a]
        sequential = false
        tasks.x = { run = "true", needs = ["y"] }
        tasks.y = { run = "true", needs = ["x"] }
    """)
    with pytest.raises(ConfigError, match="cycle"):
        load_project(path)


def test_includes_profiles_and_yaml(project_dir):
    write(project_dir / "components" / "b.yaml", """
        components:
          b:
            path: libs/b
            tasks:
              test: {run: "echo ${mode}"}
    """)
    path = config(project_dir, """
        include = ["components/*.yaml"]
        [vars]
        mode = "dev"
        [profiles.ci]
        jobs = 4
        vars = { mode = "ci" }
    """)
    assert load_project(path).tasks["b:test"].shell_commands == ["echo dev"]
    project = load_project(path, ["ci"])
    assert project.tasks["b:test"].shell_commands == ["echo ci"] and project.jobs == 4
    with pytest.raises(ConfigError, match="Unknown profile"):
        load_project(path, ["nightly"])


def test_selection(project_dir):
    path = config(project_dir, """
        [templates.t]
        tasks.build = { run = "true", tags = ["build"] }
        tasks.test = { run = "true", needs = ["build"], tags = ["test"] }
        [components.a]
        use = "t"
        [components.b]
        use = "t"
    """)
    project = load_project(path)
    assert select(project, ["a"]) == ["a:build", "a:test"]
    assert select(project, ["test"], with_deps=False) == ["a:test", "b:test"]
    assert select(project, ["b:test"]) == ["b:build", "b:test"]
    assert select(project, ["*:build"]) == ["a:build", "b:build"]
    assert select(project, tags=["test"], with_deps=False) == ["a:test", "b:test"]
    with pytest.raises(ConfigError, match="No task matches"):
        select(project, ["nope"])


# -- running --------------------------------------------------------------------------------------

def test_pipeline_parses_and_stores_events(project_dir):
    path = config(project_dir, f"""
        [sinks.history]
        use = "store"
        target = "reports/events.json"
        [sinks.records]
        path = "reports/records.jsonl"
        [components.a]
        path = "libs/a"
        tasks.test = {{ argv = ["{PY}", "-c", "open('result.txt','w').write('ok bad ok')"], parse = {{ with = "count" }}, metadata = {{ module = "a-tests" }} }}
    """)
    _project, outcomes = run_all(path)
    assert outcomes["a:test"].status == "success"
    assert outcomes["a:test"].records == 3 and outcomes["a:test"].events == 1
    [event] = events(project_dir / "reports" / "events.json")
    assert event["project"] == "demo" and event["component"] == "a"
    assert event["module"] == "a-tests" and event["tool"] == "count"
    assert event["data"]["tests"] == {"total": 3, "passed": 2, "failed": 1, "skipped": 0,
                                      "error": 0}
    snapshot = project_dir / ".qualix" / event["raw_reports"][0]["path"]
    assert snapshot.read_text() == "ok bad ok"
    line = json.loads((project_dir / "reports" / "records.jsonl").read_text())
    assert len(line["records"]) == 3


def test_failures_block_needs_but_not_after(project_dir):
    path = config(project_dir, """
        [sinks.history]
        use = "store"
        target = "events.json"
        [components.a]
        tasks.build = { run = "exit 3" }
        tasks.test = { run = "true", needs = ["build"], parse = { with = "count" } }
        tasks.lint = { run = "true" }
    """)
    _project, outcomes = run_all(path)
    assert outcomes["a:build"].status == "failed" and outcomes["a:build"].exit_code == 3
    assert outcomes["a:test"].status == "blocked"
    assert outcomes["a:lint"].status == "success"  # ordered after, not blocked
    [event] = events(project_dir / "events.json")
    assert event["report_type"] == "blocked"
    assert event["data"] == {"blocked_report_type": "unit_test", "blocked_by": ["a:build"]}


def test_exit_codes_reports_and_allow_failure(project_dir):
    path = config(project_dir, """
        [components.a]
        sequential = false
        tasks.tests_fail = { run = "echo ok > result.txt; exit 1", ok_exit_codes = "any", parse = { with = "count" } }
        tasks.no_report = { run = "exit 1", ok_exit_codes = "any", parse = { with = "count", files = "missing.txt" } }
        tasks.optional = { run = "exit 2", allow_failure = true }
        tasks.optional_report = { run = "true", parse = { with = "count", files = "none.txt", required = false } }
    """)
    _project, outcomes = run_all(path, jobs=4)
    assert outcomes["a:tests_fail"].status == "success"
    assert "accepted" in outcomes["a:tests_fail"].message
    assert outcomes["a:no_report"].status == "error"
    assert "missing.txt" in outcomes["a:no_report"].message
    assert outcomes["a:optional"].status == "failed" and outcomes["a:optional"].ok
    assert outcomes["a:optional_report"].status == "success"


def test_timeout_and_command_sequences(project_dir):
    path = config(project_dir, f"""
        [components.a]
        sequential = false
        tasks.slow = {{ argv = ["{PY}", "-c", "import time; time.sleep(30)"], timeout = 0.5 }}
        tasks.steps = {{ run = ["echo one > steps.txt", "exit 4", "echo three >> steps.txt"] }}
    """)
    _project, outcomes = run_all(path, jobs=2)
    assert outcomes["a:slow"].status == "error" and "Timed out" in outcomes["a:slow"].message
    assert outcomes["a:slow"].duration_sec < 10
    assert outcomes["a:steps"].exit_code == 4
    assert (project_dir / "steps.txt").read_text().split() == ["one"]
    log = Path(outcomes["a:steps"].log).read_text()
    assert "$ exit 4" in log


def test_parse_only_does_not_execute(project_dir):
    (project_dir / "result.txt").write_text("ok")
    path = config(project_dir, """
        [tasks.test]
        run = "exit 1"
        parse = { with = "count" }
    """)
    _project, outcomes = run_all(path, execute=False)
    assert outcomes["test"].status == "success" and outcomes["test"].records == 1


def test_check_reports_plugin_option_errors(project_dir):
    path = config(project_dir, """
        [sinks.history]
        use = "store"
        [tasks.test]
        run = "true"
        parse = { with = "count", wrod = "x" }
        [tasks.other]
        run = "true"
        parse = { with = "nope" }
    """)
    project, app = open_project(path)
    errors, _warnings = check(project, app)
    text = "\n".join(errors)
    assert "wrod: unknown key" in text
    assert "Unknown parser 'nope'" in text
    assert "sinks.history" in text and "target" in text


def test_custom_sink_and_legacy_extension(project_dir):
    from qualix.plugins.base import Extension

    class LegacyParse(Extension):
        """Legacy action reading output_directory/report_pattern."""

        @property
        def plugin_type(self):
            return "old:parse"

        def validate_config(self):
            return True

        def execute(self, working_dir, output_dir):
            return {}

        def parse_results(self, output_dir):
            directory = Path(self.config["output_directory"])
            return [{"value": line} for p in directory.glob(self.config["report_pattern"])
                    for line in p.read_text().split()]

    collected = []

    class MemorySink(Sink):
        name = "memory"

        def write(self, event, records):
            collected.append((event["report_type"], len(records)))

    app = QualixApp()
    app.register_action("old", "parse", LegacyParse)
    from qualix.engine.plugins import _adapt_legacy

    _adapt_legacy(app, ["old:parse"])
    assert "old" in app.parsers and "old:parse" in app.parsers
    app.add_sink(MemorySink)
    (project_dir / "old.txt").write_text("1 2")
    path = config(project_dir, """
        [sinks.memory]
        [tasks.t]
        parse = { with = "old", files = "old.txt" }
    """)
    project, loaded = open_project(path)
    app.parsers.update(loaded.parsers)
    app.report_types.update(loaded.report_types)
    runner = Runner(project, app, open_sinks(project, app, "r"))
    [outcome] = runner.run(select(project), RunOptions())
    assert outcome.status == "success" and collected == [("raw", 2)]


# -- plugins, schema, migration, CLI --------------------------------------------------------------

def test_schema_includes_plugin_options(project_dir):
    app = load_plugins(["tools/count.py"], project_dir, autoload=False)
    schema = build_schema(app)
    variants = schema["$defs"]["ParseSpec"]["anyOf"]
    count = next(v for v in variants if v["properties"]["with"] == {"const": "count"})
    assert "word" in count["properties"] and count["additionalProperties"] is False
    assert any(v["properties"]["use"] == {"const": "store"}
               for v in schema["$defs"]["SinkSpec"]["anyOf"] if "properties" in v)


def test_migrate_previous_format(tmp_path):
    legacy = {
        "repository": "repo",
        "extensions": ["qualix_custom", "qualix_junit"],
        "subprojects": {
            name: {"name": name, "actions": [
                {"name": f"{name}-build", "extension": "custom:shell",
                 "config": {"command": "make", "working_directory": f"/src/libs/{name}"}},
                {"name": f"{name}-tests", "extension": "junit:parse", "depends": [f"{name}-build"],
                 "config": {"command": "make test", "working_directory": f"/src/libs/{name}",
                            "output_directory": f"/src/libs/{name}/out", "report_pattern": "*.xml",
                            "append_report_file": str(tmp_path / "events.json")}},
            ]} for name in ("liba", "libb")
        },
    }
    result, _notes = migrate(legacy, {}, tmp_path)
    assert result["vars"] == {"root": "/src/libs"}
    assert result["sinks"]["history"] == {"use": "store", "target": "events.json"}
    assert result["components"]["liba"] == {"path": "${root}/liba", "use": ["build", "tests"]}
    test = result["templates"]["tests"]["tasks"]["tests"]
    assert test["parse"] == {"with": "junit", "files": "out/*.xml"}
    assert test["needs"] == ["build"]
    assert test["metadata"] == {"module": "${component.name}-tests"}
    path = tmp_path / "qualix.json"
    path.write_text(json.dumps({**result, "autoload_plugins": False, "plugins": []}))
    project = load_project(path)
    assert project.tasks["libb:tests"].cwd == Path("/src/libs/libb")
    assert project.tasks["libb:tests"].metadata["module"] == "libb-tests"


def test_cli_run_check_show_and_init(project_dir, monkeypatch):
    path = config(project_dir, """
        [components.a]
        path = "libs/a"
        tasks.test = { run = "echo ok > result.txt", parse = { with = "count" } }
        tasks.fail = { run = "exit 1" }
    """)
    runner = CliRunner()
    result = runner.invoke(cli.app, ["check", "-c", str(path)])
    assert result.exit_code == 0, result.output
    result = runner.invoke(cli.app, ["show", "a:test", "-c", str(path), "--json"])
    assert json.loads(result.output)["a:test"]["cwd"] == str(project_dir / "libs" / "a")
    result = runner.invoke(cli.app, ["run", "a:test", "-c", str(path)])
    assert result.exit_code == 0, result.output
    result = runner.invoke(cli.app, ["run", "-c", str(path)])
    assert result.exit_code == 1 and "qualix run a:fail" in result.output
    result = runner.invoke(cli.app, ["run", "--dry-run", "-c", str(path)])
    assert result.exit_code == 0 and "echo ok > result.txt" in result.output
    monkeypatch.chdir(project_dir / "libs" / "b")
    result = runner.invoke(cli.app, ["init", "qualix.toml"])
    assert result.exit_code == 0
    result = runner.invoke(cli.app, ["check"])  # found in the current directory
    assert result.exit_code == 0, result.output


def test_convert_between_formats(tmp_path):
    source = write(tmp_path / "qualix.yaml", """
        $schema: qualix.schema.json
        project: demo
        autoload_plugins: false
        templates:
          t:
            tasks:
              build: {run: "make"}
              lint: {run: "make lint"}
        components:
          a:
            use: t
            tasks:
              lint: null
    """)
    runner = CliRunner()
    for name in ("out.toml", "out.json", "back.yaml"):
        previous = source
        result = runner.invoke(cli.app, ["convert", str(previous), "-o", str(tmp_path / name)])
        assert result.exit_code == 0, result.output
        source = tmp_path / name
        project = load_project(source)
        assert list(project.tasks) == ["a:build"]  # null (YAML/JSON) == false (TOML)
    assert '"$schema": "qualix.schema.json"' in (tmp_path / "out.json").read_text()
    result = runner.invoke(cli.app, ["convert", str(source), "-o", str(tmp_path / "out.toml")])
    assert result.exit_code == 1 and "--force" in result.output
    # 'migrate' on a current-format file converts it too
    result = runner.invoke(cli.app, ["migrate", str(source), "-o", str(tmp_path / "m.json")])
    assert result.exit_code == 0, result.output
