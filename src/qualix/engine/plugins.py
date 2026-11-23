"""Plugin discovery and loading, plus the adapter for pre-API extensions.

Sources, in order (later registrations of the same name win):

1. the built-in plugin ``qualix.std`` (standard report types and sinks);
2. installed packages declaring an entry point in the ``qualix.plugins`` group
   (unless ``autoload_plugins = false``);
3. the ``plugins`` list of the configuration: module names or local ``.py`` files.
"""

from __future__ import annotations

import glob
import importlib
import importlib.util
import sys
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from qualix.api import API_VERSION, AnyOptions, Context, Parser, PluginError, QualixApp

ENTRY_POINT_GROUP = "qualix.plugins"


def _setup_function(target: Any) -> Callable[[QualixApp], Any]:
    if callable(target):  # an entry point naming the function itself
        return target
    for name in ("setup", "register_extension"):
        function = getattr(target, name, None)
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
    before = set(app.legacy_actions)
    info = setup(app) or {}
    if not isinstance(info, dict):
        info = {}
    required = info.get("api_version", API_VERSION)
    if isinstance(required, int) and required > API_VERSION:
        raise PluginError(
            f"Plugin '{name}' needs plugin API {required}; this qualix provides {API_VERSION}"
        )
    app.plugins[name] = {"version": info.get("version", "?"), "api_version": required}
    _adapt_legacy(app, [key for key in app.legacy_actions if key not in before])


def load_plugins(references: Iterable[str] = (), config_dir: Optional[Path] = None,
                 autoload: bool = True) -> QualixApp:
    app = QualixApp()
    import qualix.std

    _call_setup(app, "qualix.std", qualix.std.setup)
    errors: List[str] = []
    explicit = list(references)
    if autoload:
        for point in entry_points(group=ENTRY_POINT_GROUP):
            if point.name in app.plugins or point.value in explicit:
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


# -- pre-API extensions ---------------------------------------------------------------------------

LEGACY_REPORT_TYPES = {"junit": "unit_test", "gcov": "coverage"}


def _is_parse_action(key: str, handler: type) -> bool:
    if getattr(handler, "execute_on_run", False):
        return False
    try:
        from qualix.plugins.analysis import AnalysisParseAction
    except ImportError:  # pragma: no cover
        AnalysisParseAction = ()  # type: ignore
    return key.endswith(":parse") or (
        isinstance(AnalysisParseAction, type) and issubclass(handler, AnalysisParseAction)
    )


def _adapt_legacy(app: QualixApp, keys: List[str]) -> None:
    parsers = [key for key in keys if _is_parse_action(key, app.legacy_actions[key])]
    for key in parsers:
        app.add_parser(legacy_parser(key, app.legacy_actions[key]), key)
    by_extension: Dict[str, List[str]] = {}
    for key in parsers:
        by_extension.setdefault(key.split(":", 1)[0], []).append(key)
    for extension, extension_keys in by_extension.items():
        if len(extension_keys) == 1 and extension not in app.parsers:
            app.add_parser(app.parsers[extension_keys[0]], extension)


def legacy_parser(key: str, handler: type) -> type:
    """Wrap an ``Extension`` parse action (``parse_results(output_dir)``) as a ``Parser``.

    The core resolves the files, then the legacy class parses exactly those: analysis actions
    receive them through ``report_files``; other actions are called once per file.
    """
    from qualix.plugins.analysis import AnalysisParseAction
    from qualix.plugins.build import BuildDiagnosticsParseAction

    extension = key.split(":", 1)[0]
    is_analysis = issubclass(handler, AnalysisParseAction)
    default_pattern = getattr(handler, "default_report_pattern", "") or ""

    class LegacyParser(Parser):
        name = key
        report_type = getattr(handler, "report_type", None) or LEGACY_REPORT_TYPES.get(extension, "")
        description = (handler.__doc__ or "").strip().splitlines()[0] if handler.__doc__ else ""
        Options = AnyOptions
        default_files = [default_pattern] if default_pattern else []
        files_required = not issubclass(handler, BuildDiagnosticsParseAction)

        def parse(self, files, options, ctx: Context):
            config = {"working_directory": str(ctx.cwd), **options.model_dump()}
            if is_analysis:
                instance = handler(ctx.task, {**config, "output_directory": str(ctx.cwd),
                                              "report_pattern": "*"})
                instance.report_files = lambda _output_dir: [str(path) for path in files]
                return instance.parse_results(str(ctx.cwd))
            records = []
            for path in files:
                instance = handler(ctx.task, {**config, "output_directory": str(path.parent),
                                              "report_pattern": glob.escape(path.name)})
                records.extend(instance.parse_results(str(path.parent)))
            failed = [r for r in records if "error" in r and len(r) <= 3]
            if failed:
                raise ValueError(f"{key}: {failed[0]['error']} ({failed[0].get('file')})")
            return records

    LegacyParser.__name__ = f"Legacy[{key}]"
    return LegacyParser
