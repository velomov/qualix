"""Qualix engine (configuration format v3).

    project, app = open_project(path, profiles)
    ids = select(project, ["lib:*"], tags=["test"])
    runner = Runner(project, app, open_sinks(project, app, run_id))
    outcomes = runner.run(ids, RunOptions(jobs=4))
"""

from pathlib import Path
from typing import Callable, Sequence, Tuple

from qualix.api import QualixApp
from qualix.engine.config import (
    ConfigError,
    Project,
    Task,
    expand,
    find_config,
    is_legacy,
    load_raw,
    load_spec,
    read_file,
)
from qualix.engine.plugins import load_plugins
from qualix.engine.run import (
    Reporter,
    RunOptions,
    Runner,
    check,
    new_run_id,
    open_sinks,
    plan,
    select,
)


def open_project(path: Path, profiles: Sequence[str] = (),
                 warn: Callable[[str], None] = lambda message: None
                 ) -> Tuple[Project, QualixApp]:
    """Load the configuration, its plugins, and expand every task.

    A previous-format file (repository/subprojects) is converted in memory, with a warning."""
    if is_legacy(read_file(path)):
        spec = _legacy_spec(path, profiles)
        warn(f"{path} uses the previous format and was converted in memory. Convert it once "
             f"with: qualix migrate {path} -o {path.with_suffix('.yaml').name}")
    else:
        spec = load_spec(path, profiles)
    app = load_plugins(spec.plugins, path.resolve().parent, spec.autoload_plugins)
    return expand(spec, path, profiles, app.templates), app


def _legacy_spec(path: Path, profiles: Sequence[str]):
    from qualix.engine.config import _load_env_files, deep_merge, validate_spec
    from qualix.engine.migrate import migrate, read_legacy

    data, settings = read_legacy(path)
    converted, _notes = migrate(data, settings, path.resolve().parent)
    for profile in profiles:
        if profile not in converted.get("profiles", {}):
            raise ConfigError(f"Unknown profile '{profile}' (none defined)")
        converted = deep_merge(converted, converted["profiles"][profile])
    spec = validate_spec(converted, path)
    _load_env_files(spec, path.resolve().parent)
    return spec


__all__ = [
    "ConfigError",
    "Project",
    "Reporter",
    "RunOptions",
    "Runner",
    "Task",
    "check",
    "find_config",
    "is_legacy",
    "load_raw",
    "new_run_id",
    "open_project",
    "open_sinks",
    "plan",
    "select",
]
