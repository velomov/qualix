"""Plugin discovery and loading.

Sources, in order (later registrations of the same name win):

1. the built-in plugin ``qualix.std`` (standard report types and sinks);
2. installed packages declaring an entry point in the ``qualix.plugins`` group
   (unless ``autoload_plugins = false``);
3. the ``plugins`` list of the configuration: module names or local ``.py`` files.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, Callable, Iterable, List, Optional

from qualix.api import API_VERSION, PluginError, QualixApp

ENTRY_POINT_GROUP = "qualix.plugins"


def _entry_points(group: str) -> List[Any]:
    if sys.version_info >= (3, 10):
        return list(entry_points(group=group))
    return list(entry_points().get(group, []))  # Python 3.9: {group: [entry points]}


def _setup_function(target: Any) -> Callable[[QualixApp], Any]:
    if callable(target):  # an entry point naming the function itself
        return target
    function = getattr(target, "setup", None)
    if callable(function):
        return function
    raise PluginError(f"{getattr(target, '__name__', target)} has no setup(app) function")


def _import(reference: str, config_dir: Path):
    if reference.endswith(".py") or "/" in reference or "\\" in reference:
        path = Path(reference)
        path = path if path.is_absolute() else config_dir / path
        if not path.is_file():
            raise PluginError(f"Plugin file not found: {path}")
        name = f"qualix_local_{path.stem}"
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        sys.modules[name] = module
        spec.loader.exec_module(module)  # type: ignore[union-attr]
        return module
    try:
        return importlib.import_module(reference)
    except ImportError as exc:
        raise PluginError(
            f"Plugin '{reference}' cannot be imported ({exc}). Is it installed in this environment?"
        ) from exc


def _call_setup(app: QualixApp, name: str, setup: Callable[[QualixApp], Any]) -> None:
    info = setup(app) or {}
    if not isinstance(info, dict):
        info = {}
    required = info.get("api_version", API_VERSION)
    if isinstance(required, int) and required > API_VERSION:
        raise PluginError(
            f"Plugin '{name}' needs plugin API {required}; this qualix provides {API_VERSION}"
        )
    app.plugins[name] = {"version": info.get("version", "?"), "api_version": required}


def load_plugins(
    references: Iterable[str] = (), config_dir: Optional[Path] = None, autoload: bool = True
) -> QualixApp:
    app = QualixApp()
    import qualix.std

    _call_setup(app, "qualix.std", qualix.std.setup)
    errors: List[str] = []
    explicit = list(references)
    if autoload:
        for point in _entry_points(ENTRY_POINT_GROUP):
            module_name = point.value.split(":", 1)[0]
            if point.name in app.plugins or module_name in explicit:
                continue
            try:
                _call_setup(app, point.name, _setup_function(point.load()))
            except Exception as exc:  # a broken optional plugin must not stop the others
                errors.append(f"{point.name}: {exc}")
    for reference in explicit:
        module = _import(reference, config_dir or Path.cwd())
        _call_setup(app, reference, _setup_function(module))
    app.load_errors = errors  # type: ignore[attr-defined]
    return app
