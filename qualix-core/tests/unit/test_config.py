"""Configuration format: interpolation, templates, defaults, includes, profiles, dependencies."""

import pytest

from qualix.engine import ConfigError, select
from qualix.engine.config import load_project, parse_duration
from qualix.engine.interp import InterpolationError, interpolate
from tests.conftest import write

HEADER = "project: demo\nautoload_plugins: false\n"


def config(tmp_path, body: str, name: str = "qualix.yaml"):
    return write(tmp_path / name, HEADER + body)


# -- interpolation --------------------------------------------------------------------------------


def test_interpolation_rules():
    scope = {"vars": {"root": "/src", "lib": "${root}/lib"}, "component.name": "a"}
    env = {"HOME_DIR": "/home/x"}
    assert interpolate("${lib}/${component.name}", scope, env) == "/src/lib/a"
    assert interpolate("${env:HOME_DIR} ${env:MISSING:-dflt}", scope, env) == "/home/x dflt"
    assert interpolate("echo ${HOME} $${root}", scope, env) == "echo ${HOME} ${root}"
    assert interpolate({"a": ["${root}"]}, scope, env) == {"a": ["/src"]}
    with pytest.raises(InterpolationError, match="MISSING"):
        interpolate("${env:MISSING}", scope, env)
    with pytest.raises(InterpolationError, match="component.pth"):
        interpolate("${component.pth}", scope, env)


def test_interpolation_cycle_is_an_error():
    with pytest.raises(InterpolationError, match="cycle"):
        interpolate("${a}", {"vars": {"a": "${b}", "b": "${a}"}}, {})


def test_durations():
    assert parse_duration("10m") == 600 and parse_duration(90) == 90
    assert parse_duration("2h") == 7200 and parse_duration("250ms") == 0.25
    assert parse_duration(None) is None
    with pytest.raises(ConfigError):
        parse_duration("ten minutes")


# -- expansion ------------------------------------------------------------------------------------


def test_templates_defaults_and_overrides(tmp_path):
    (tmp_path / "libs" / "a").mkdir(parents=True)
    path = config(
        tmp_path,
        """
vars: {flags: -O2}
defaults: {timeout: 5m}
templates:
  c:
    vars: {flags: -O0}
    tasks:
      build: {run: "make CFLAGS=${flags}"}
      test: {run: make test, needs: [build], parse: {with: count, files: "${out}/r.txt"}}
      lint: {run: make lint}
components:
  a: {path: libs/a, use: c, tags: [core], env: {CC: clang}}
  b:
    path: libs/b
    use: c
    vars: {flags: -O3}
    tasks: {lint: false, test: {timeout: 30}}
""",
    )
    project = load_project(path)
    a_build, b_build = project.tasks["a:build"], project.tasks["b:build"]
    assert a_build.shell_commands == ["make CFLAGS=-O0"]
    assert b_build.shell_commands == ["make CFLAGS=-O3"]
    assert a_build.cwd == tmp_path / "libs" / "a"
    assert a_build.spec.env == {"CC": "clang"} and a_build.tags == ["core"]
    assert a_build.timeout == 300 and project.tasks["b:test"].timeout == 30
    assert "b:lint" not in project.tasks and "a:lint" in project.tasks
    assert project.tasks["a:test"].needs == ["a:build"]
    assert project.tasks["a:test"].spec.parse_specs[0].files == str(
        tmp_path / ".qualix" / "out" / "a" / "test" / "r.txt"
    )
    assert project.tasks["a:lint"].after == ["a:test"]  # declaration order, not blocking


def test_template_inheritance_and_cycles(tmp_path):
    path = config(
        tmp_path,
        """
templates:
  base: {tasks: {build: {run: make}}}
  full: {use: base, tasks: {test: {run: make test, needs: [build]}}}
components:
  a: {use: full}
""",
    )
    assert set(load_project(path).tasks) == {"a:build", "a:test"}
    path = config(
        tmp_path,
        """
templates:
  x: {use: y}
  y: {use: x}
components:
  a: {use: x}
""",
    )
    with pytest.raises(ConfigError, match="Template cycle"):
        load_project(path)


def test_unknown_keys_and_values_are_reported(tmp_path):
    path = config(tmp_path, "components:\n  a:\n    tasks:\n      build: {run: make, timout: 10}\n")
    with pytest.raises(ConfigError, match="timout: unknown key"):
        load_project(path)
    path = config(tmp_path, "sinks:\n  s: {use: store, target: x, when: sometimes}\n")
    with pytest.raises(ConfigError, match="when"):
        load_project(path)
    path = config(tmp_path, "components:\n  a:\n    tasks:\n      build: {}\n")
    with pytest.raises(ConfigError, match="nothing to do"):
        load_project(path)


def test_dependencies_globs_and_cycles(tmp_path):
    path = config(
        tmp_path,
        """
components:
  a: {tasks: {build: {run: "true"}}}
  b: {tasks: {build: {run: "true", needs: ["a:build"]}}}
tasks:
  report: {run: "true", needs: ["*:build"]}
""",
    )
    project = load_project(path)
    assert project.tasks["report"].needs == ["a:build", "b:build"]
    path = config(
        tmp_path,
        """
components:
  a:
    sequential: false
    tasks:
      x: {run: "true", needs: [y]}
      y: {run: "true", needs: [x]}
""",
    )
    with pytest.raises(ConfigError, match="cycle"):
        load_project(path)
    path = config(tmp_path, "tasks:\n  t: {run: 'true', needs: [nope]}\n")
    with pytest.raises(ConfigError, match="unknown task 'nope'"):
        load_project(path)


def test_sequential_order_never_overrides_explicit_needs(tmp_path):
    path = config(
        tmp_path,
        """
components:
  a:
    tasks:
      test: {run: "true", needs: [build]}
      build: {run: "true"}
""",
    )
    project = load_project(path)
    assert project.tasks["a:test"].needs == ["a:build"]
    assert project.tasks["a:build"].after == []


def test_includes_profiles_and_formats(tmp_path):
    write(
        tmp_path / "components" / "b.toml",
        """
[components.b]
path = "libs/b"
tasks.test = { run = "echo ${mode}" }
""",
    )
    path = config(
        tmp_path,
        """
include: [components/*.toml]
vars: {mode: dev}
profiles:
  ci: {jobs: 4, vars: {mode: ci}}
""",
    )
    assert load_project(path).tasks["b:test"].shell_commands == ["echo dev"]
    project = load_project(path, ["ci"])
    assert project.tasks["b:test"].shell_commands == ["echo ci"] and project.jobs == 4
    with pytest.raises(ConfigError, match="Unknown profile"):
        load_project(path, ["nightly"])


def test_env_file_is_loaded_without_overriding(tmp_path, monkeypatch):
    monkeypatch.setenv("ALREADY", "from-environment")
    monkeypatch.delenv("FROM_FILE", raising=False)
    write(tmp_path / ".env", "FROM_FILE=file\nALREADY=file\n")
    path = config(tmp_path, "tasks:\n  t: {run: 'echo ${env:FROM_FILE} ${env:ALREADY}'}\n")
    assert load_project(path).tasks["t"].shell_commands == ["echo file from-environment"]


def test_schema_key_is_accepted(tmp_path):
    path = config(tmp_path, "$schema: qualix.schema.json\ntasks:\n  t: {run: 'true'}\n")
    assert "t" in load_project(path).tasks


def test_gates_and_hooks_are_validated(tmp_path):
    path = config(
        tmp_path,
        """
gates:
  - {report_type: coverage, metric: summary.line_percent, min: 80, level: warning}
hooks: {on_run_end: "echo done", timeout: 10s}
tasks:
  t: {run: "true"}
""",
    )
    project = load_project(path)
    assert project.spec.gates[0].label == "coverage.summary.line_percent"
    path = config(tmp_path, "gates:\n  - {report_type: coverage, metric: x, levle: error}\n")
    with pytest.raises(ConfigError, match="levle"):
        load_project(path)


# -- selection ------------------------------------------------------------------------------------


def test_selection(tmp_path):
    path = config(
        tmp_path,
        """
templates:
  t:
    tasks:
      build: {run: "true", tags: [build]}
      test: {run: "true", needs: [build], tags: [test]}
components:
  a: {use: t}
  b: {use: t}
""",
    )
    project = load_project(path)
    assert select(project, ["a"]) == ["a:build", "a:test"]
    assert select(project, ["test"], with_deps=False) == ["a:test", "b:test"]
    assert select(project, ["b:test"]) == ["b:build", "b:test"]
    assert select(project, ["*:build"]) == ["a:build", "b:build"]
    assert select(project, tags=["test"], with_deps=False) == ["a:test", "b:test"]
    with pytest.raises(ConfigError, match="No task matches"):
        select(project, ["nope"])
