"""Qualix engine (configuration format v3).

    project, app = open_project(path, profiles)
    ids = select(project, ["lib:*"], tags=["test"])
    runner = Runner(project, app, open_sinks(project, app, run_id))
    outcomes = runner.run(ids, RunOptions(jobs=4))
"""

from pathlib import Path
from typing import Sequence, Tuple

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
)
from qualix.engine.plugins import load_plugins
from qualix.engine.run import Reporter, RunOptions, Runner, check, open_sinks, select


def open_project(path: Path, profiles: Sequence[str] = ()) -> Tuple[Project, QualixApp]:
    """Load the configuration, its plugins, and expand every task."""
    spec = load_spec(path, profiles)
    app = load_plugins(spec.plugins, path.resolve().parent, spec.autoload_plugins)
    return expand(spec, path, profiles, app.templates), app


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
    "open_project",
    "open_sinks",
    "select",
]
