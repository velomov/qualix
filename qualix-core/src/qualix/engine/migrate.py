"""Convert a format v2 configuration (repository/subprojects/actions) to format v3.

Besides the 1:1 translation it removes repetition, the main pain of v2 files:

* each component gets a ``path`` (its most common working directory); task ``cwd`` and report
  ``files`` become relative, absolute paths inside commands become ``${component.path}``;
* the common root of all components becomes ``vars.root``;
* report targets (``append_report_file``, ``report_store_url``, ``results_output_file``) repeated
  on every action become sinks configured once; Confluence publishing becomes a sink;
* components whose tasks are identical after that become one template used by all of them.

Report history stays continuous: events keep their ``module`` (the old action name).
"""

from __future__ import annotations

import json
import os
import shlex
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple


def read_legacy(path: Path) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """A previous-format file and the settings of its ``extension_config_file`` (trusted Python
    executed only when the JSON names it, as the previous format did)."""
    import runpy
    from types import ModuleType

    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Qualix configuration must be a JSON object")
    filename = data.get("extension_config_file")
    if not filename:
        return data, {}
    python_path = (Path(path).resolve().parent / filename).resolve()
    if python_path.suffix != ".py" or not python_path.is_file():
        raise ValueError(f"Extension configuration is not a Python file: {python_path}")
    namespace = runpy.run_path(str(python_path))
    settings = {
        key: value
        for key, value in namespace.items()
        if not key.startswith("_") and not isinstance(value, ModuleType) and not callable(value)
    }
    return data, settings


CORE_KEYS = {
    "command",
    "working_directory",
    "output_directory",
    "report_pattern",
    "timeout",
    "environment",
    "append_report_file",
    "aggregate_report_file",
    "report_store_url",
    "raw_reports_directory",
    "results_output_file",
    "results_json",
    "source_directory",
}
EXECUTOR_EXTENSIONS = {"custom", "qualix_custom"}


def _extension_name(extension: str) -> Tuple[str, str]:
    name, _, action = extension.partition(":")
    name = name[len("qualix_") :] if name.startswith("qualix_") else name
    return name, action


def _relative(path: str, base: str) -> Optional[str]:
    """``path`` relative to ``base`` when inside it."""
    try:
        relative = os.path.relpath(path, base)
    except ValueError:
        return None
    if relative == "." or not relative.startswith(".."):
        return relative
    return None


def _common_root(paths: List[str]) -> Optional[str]:
    absolute = [p for p in paths if os.path.isabs(p)]
    if len(absolute) < 2:
        return None
    root = os.path.commonpath(absolute)
    return root if len(PurePosixPath(root).parts) > 2 else None


def _replace_strings(value: Any, old: str, new: str) -> Any:
    if isinstance(value, str):
        return value.replace(old, new)
    if isinstance(value, list):
        return [_replace_strings(v, old, new) for v in value]
    if isinstance(value, dict):
        return {k: _replace_strings(v, old, new) for k, v in value.items()}
    return value


def migrate(
    data: Dict[str, Any],
    settings: Optional[Dict[str, Any]] = None,
    source_dir: Optional[Path] = None,
) -> Tuple[Dict[str, Any], List[str]]:
    """Return the v3 configuration and notes for the user."""
    settings = dict(settings or {})
    notes: List[str] = []
    result: Dict[str, Any] = {"project": data["repository"]}
    if data.get("description"):
        result["description"] = data["description"]
    result["version"] = "3"

    plugins = []
    for extension in data.get("extensions") or []:
        if _extension_name(extension)[0] not in EXECUTOR_EXTENSIONS:
            plugins.append(extension)
    result["plugins"] = plugins
    if data.get("jobs", 1) > 1:
        result["jobs"] = data["jobs"]
    database = data.get("database") or {}
    if database.get("connection_string", "sqlite:///qualix.db") != "sqlite:///qualix.db":
        notes.append(
            "'database' (per-extension collections) has no equivalent; report history "
            "goes to the 'store' sinks."
        )
    if data.get("plugins"):
        notes.append("The legacy top-level 'plugins' list was not migrated.")

    groups: List[Tuple[Optional[str], Dict[str, Any], List[Dict[str, Any]]]] = []
    for name, subproject in (data.get("subprojects") or {}).items():
        groups.append((name, subproject, subproject.get("actions") or []))
    if data.get("actions"):
        groups.append((None, {}, data["actions"]))

    report_files: Counter = Counter()
    store_urls: Counter = Counter()
    records_files: Counter = Counter()
    raw_dirs: Counter = Counter()
    confluence: Optional[Dict[str, Any]] = None
    if data.get("results_output_file") or data.get("results_json"):
        records_files[data.get("results_output_file") or data.get("results_json")] += 1

    components: Dict[str, Dict[str, Any]] = {}
    project_tasks: Dict[str, Any] = {}
    for component, subproject, actions in groups:
        renamed: Dict[str, str] = {}
        names: List[str] = [str(a.get("name") or "") for a in actions]
        for name in names:
            short = name
            if component and name.startswith(component + "-") and len(name) > len(component) + 1:
                short = name[len(component) + 1 :]
            renamed[name] = short if list(renamed.values()).count(short) == 0 else name
        tasks: Dict[str, Dict[str, Any]] = {}
        cwds: Counter = Counter()
        for action in actions:
            config = dict(action.get("config") or {})
            for legacy in (
                "command",
                "working_directory",
                "output_directory",
                "report_pattern",
                "timeout",
                "environment",
            ):
                if action.get(legacy) is not None and legacy not in config:
                    config[legacy] = action[legacy]
            extension = action.get("extension") or action.get("plugin") or action.get("type") or ""
            ext_name, ext_action = _extension_name(extension)
            if ext_name == "confluence":
                confluence = {
                    k: v
                    for k, v in config.items()
                    if k not in ("command", "working_directory", "timeout")
                }
                continue
            target = config.get("append_report_file") or config.get("aggregate_report_file")
            if target:
                report_files[target] += 1
            if config.get("report_store_url"):
                store_urls[config["report_store_url"]] += 1
            if config.get("results_output_file") or config.get("results_json"):
                records_files[config.get("results_output_file") or config.get("results_json")] += 1
            if config.get("raw_reports_directory"):
                raw_dirs[config["raw_reports_directory"]] += 1

            task: Dict[str, Any] = {}
            if action.get("description"):
                task["description"] = action["description"]
            if config.get("command"):
                task["run"] = config["command"]
            cwd = config.get("working_directory")
            if cwd:
                task["cwd"] = cwd
                cwds[cwd] += 1
            if config.get("timeout") is not None:
                task["timeout"] = config["timeout"]
            if config.get("environment"):
                task["env"] = config["environment"]
            if config.get("source_directory"):
                task["source_dir"] = config["source_directory"]
            if action.get("depends"):
                task["needs"] = [renamed.get(dep, dep) for dep in action["depends"]]
            tags = [t for t in action.get("tags") or [] if t != component]
            if tags:
                task["tags"] = tags
            if action.get("enabled") is False:
                task["enabled"] = False
            metadata = {
                k: v
                for k, v in (action.get("metadata") or {}).items()
                if not (k == "component" and v == component)
            }
            if ext_name == "lizard" and ext_action == "analyze":
                # v2 ran lizard inside qualix; now it is a command like any other tool
                report = str(
                    Path(config.get("output_directory") or ".")
                    / (config.get("report_name") or "lizard-metrics.json")
                )
                args = [shlex.quote(p) for p in config.get("paths") or ["."]]
                args += [f"-x {shlex.quote(x)}" for x in config.get("exclude") or []]
                args += [f"-l {shlex.quote(x)}" for x in config.get("languages") or []]
                task["run"] = (
                    f"${{python}} -m qualix_lizard {' '.join(args)} -o {shlex.quote(report)}"
                )
                parse: Dict[str, Any] = {"with": "lizard", "files": report}
                for key in ("thresholds", "source_root"):
                    if config.get(key) is not None:
                        parse[key] = config[key]
                task["parse"] = parse
                if renamed[action["name"]] != action["name"] and "module" not in metadata:
                    metadata["module"] = action["name"]
            elif ext_name not in EXECUTOR_EXTENSIONS and extension:
                parser = ext_name if ext_action in ("", "parse") else f"{ext_name}:{ext_action}"
                parse = {"with": parser}
                pattern = config.get("report_pattern")
                directory = config.get("output_directory")
                if pattern:
                    parse["files"] = str(Path(directory) / pattern) if directory else pattern
                elif directory:
                    parse["files"] = str(Path(directory) / "*")
                for key, value in config.items():
                    if key not in CORE_KEYS:
                        parse[key] = value
                task["parse"] = parse
                if task.get("run"):
                    # v2 accepted a failing command when reports were parsed (e.g. failing tests)
                    task["ok_exit_codes"] = "any"
                if renamed[action["name"]] != action["name"] and "module" not in metadata:
                    metadata["module"] = action["name"]
            elif not task.get("run"):
                notes.append(
                    f"{component or '-'}:{action['name']}: no command and no parser; dropped"
                )
                continue
            if metadata:
                task["metadata"] = metadata
            tasks[renamed[action["name"]]] = task

        if component is None:
            project_tasks.update(tasks)
            continue
        entry: Dict[str, Any] = {}
        if subproject.get("description"):
            entry["description"] = subproject["description"]
        path = cwds.most_common(1)[0][0] if cwds else None
        if path:
            entry["path"] = path
        if all(component in (a.get("tags") or []) for a in actions) and actions:
            entry["tags"] = [component]
        if subproject.get("metadata"):
            entry["metadata"] = subproject["metadata"]
        entry["tasks"] = tasks
        components[component] = entry

    # Paths: relative cwd/files, ${component.path} inside commands and options
    for name, entry in components.items():
        path = entry.get("path")
        if not path:
            continue
        for task_name, task in entry["tasks"].items():
            cwd = task.get("cwd")
            if cwd:
                relative = _relative(cwd, path)
                if relative == ".":
                    del task["cwd"]
                elif relative is not None:
                    task["cwd"] = relative
            base = os.path.join(path, task.get("cwd", ""))
            task_parse = task.get("parse")
            if (
                task_parse
                and isinstance(task_parse.get("files"), str)
                and os.path.isabs(task_parse["files"])
            ):
                relative = _relative(task_parse["files"], os.path.normpath(base))
                if relative is not None:
                    task_parse["files"] = relative
            entry["tasks"][task_name] = _replace_strings(task, path, "${component.path}")
            if "metadata" in task and isinstance(task["metadata"].get("module"), str):
                module = task["metadata"]["module"]
                if module.startswith(name + "-"):
                    entry["tasks"][task_name]["metadata"]["module"] = (
                        "${component.name}" + module[len(name) :]
                    )

    if source_dir is not None:
        config_dir = str(Path(source_dir).resolve())
        for name, entry in components.items():
            for task in entry.get("tasks", {}).values():
                task_parse = task.get("parse")
                if task_parse and isinstance(task_parse.get("files"), str):
                    relative = _relative(task_parse["files"], config_dir)
                    if relative is not None and os.path.isabs(task_parse["files"]):
                        task_parse["files"] = "${config_dir}/" + relative
            components[name] = _replace_strings(entry, config_dir + "/", "${config_dir}/")
        project_tasks = _replace_strings(project_tasks, config_dir + "/", "${config_dir}/")
    for name, entry in components.items():
        if "tasks" in entry:
            entry["tasks"] = _replace_strings(entry["tasks"], f"/{name}/", "/${component.name}/")

    root = _common_root([e["path"] for e in components.values() if e.get("path")])
    if root:
        result["vars"] = {"root": root}
        for name, entry in components.items():
            components[name] = _replace_strings(entry, root, "${root}")
        project_tasks = _replace_strings(project_tasks, root, "${root}")

    # Sinks
    sinks: Dict[str, Any] = {}
    archive_dir = None
    for index, (target, _count) in enumerate(report_files.most_common()):
        sinks["history" if index == 0 else f"history{index + 1}"] = {
            "use": "store",
            "target": target,
        }
        archive_dir = archive_dir or str(Path(target).parent)
    for index, (url, _count) in enumerate(store_urls.most_common()):
        url = url.replace("${", "${env:") if url.startswith("${") and "env:" not in url else url
        sinks["database" if index == 0 else f"database{index + 1}"] = {
            "use": "store",
            "target": url,
        }
    if raw_dirs:
        archive_dir = raw_dirs.most_common(1)[0][0]
    for index, (path, _count) in enumerate(records_files.most_common()):
        target = str(Path(path).with_suffix(".jsonl"))
        sinks["records" if index == 0 else f"records{index + 1}"] = {
            "use": "records",
            "path": target,
        }
        notes.append(f"Parsed records now go to {target} as JSON Lines.")
    if archive_dir:
        result["archive_dir"] = archive_dir
        notes.append(
            f"archive_dir = {archive_dir}: raw report snapshots stay next to the "
            "existing history; logs and ${out} directories also go there."
        )
    if confluence is not None:
        options: Dict[str, Any] = {
            key[len("confluence_") :]: value
            for key, value in settings.items()
            if key.startswith("confluence_")
            and key not in ("confluence_api_token",)
            and isinstance(value, (str, int, bool, list))
        }
        options.update(confluence)
        options.pop("api_token", None)
        if (
            "report_store_url" in options
            and options["report_store_url"].startswith("${")
            and "env:" not in options["report_store_url"]
        ):
            options["report_store_url"] = options["report_store_url"].replace("${", "${env:")
        sinks["confluence"] = {"use": "confluence", **options}
        notes.append(
            "Confluence is now a sink run at the end of 'qualix run' (or with "
            "'qualix publish confluence'); the API token is read from "
            "$CONFLUENCE_API_TOKEN (.env next to the config is loaded)."
        )
    if len(report_files) > 1 or len(store_urls) > 1:
        notes.append(
            "Several report targets were used; all are now sinks receiving every "
            "event. Restrict a task with 'sinks = [...]' if needed."
        )

    if source_dir is not None:  # the new file sits next to the old one: relative paths
        base = str(Path(source_dir).resolve())
        for sink in sinks.values():
            for key in ("target", "path", "output_directory", "raw_reports_directory"):
                if isinstance(sink.get(key), str) and _relative(sink[key], base) is not None:
                    sink[key] = _relative(sink[key], base)
        if archive_dir and _relative(archive_dir, base) is not None:
            result["archive_dir"] = _relative(archive_dir, base)

    templates = _extract_templates(components)
    if templates:
        result["templates"] = templates
    if sinks:
        result["sinks"] = sinks
    if project_tasks:
        result["tasks"] = project_tasks
    result["components"] = components
    return _drop_empty(result), notes


def _extract_templates(components: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """A task defined identically in several components becomes a template they use."""
    users: Dict[Tuple[str, str], List[str]] = {}
    bodies: Dict[Tuple[str, str], Any] = {}
    for name, entry in components.items():
        for task_name, task in (entry.get("tasks") or {}).items():
            key = (task_name, json.dumps(task, sort_keys=True))
            users.setdefault(key, []).append(name)
            bodies.setdefault(key, task)
    templates: Dict[str, Any] = {}
    names: Dict[Tuple[str, str], str] = {}
    for (task_name, body), members in sorted(users.items(), key=lambda item: -len(item[1])):
        if len(members) < 2:
            continue
        template_name = task_name
        index = 2
        while template_name in templates:
            template_name, index = f"{task_name}-{index}", index + 1
        templates[template_name] = {"tasks": {task_name: bodies[(task_name, body)]}}
        names[(task_name, body)] = template_name
    for entry in components.values():
        used = []
        for task_name, task in list((entry.get("tasks") or {}).items()):
            key = (task_name, json.dumps(task, sort_keys=True))
            if key in names:
                used.append(names[key])
                del entry["tasks"][task_name]
        if used:
            entry["use"] = used
            if not entry["tasks"]:
                del entry["tasks"]
    return templates


def _drop_empty(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _drop_empty(v)
            for k, v in value.items()
            if v is not None and not (k in ("metadata", "env", "tags", "plugins") and not v)
        }
    if isinstance(value, list):
        return [_drop_empty(v) for v in value]
    return value


def _toml_safe(value: Any, key: str = "") -> Any:
    """TOML has no null: a removed task (``null`` in YAML/JSON) becomes ``false``, other nulls
    are dropped (they mean "default")."""
    if isinstance(value, dict):
        result = {}
        for name, item in value.items():
            if item is None:
                if key == "tasks":
                    result[name] = False
                continue
            result[name] = _toml_safe(item, name)
        return result
    if isinstance(value, list):
        if any(item is None for item in value):
            raise ValueError(f"'{key}': TOML lists cannot contain null")
        return [_toml_safe(item, key) for item in value]
    return value


def dump(data: Dict[str, Any], path: Path) -> str:
    """Serialize a configuration in the format given by ``path``'s extension."""
    suffix = path.suffix.lower()
    if suffix == ".toml":
        import tomli_w

        return tomli_w.dumps(_toml_safe(data), multiline_strings=False)
    if suffix in (".yaml", ".yml"):
        import yaml

        return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)
    if suffix == ".json":
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    raise ValueError(f"Unsupported format '{suffix}' (use .toml, .yaml, .yml or .json)")


def convert_file(source: Path, target: Path, optimize: bool = False) -> Tuple[str, List[str]]:
    """(text of ``target``, notes): a current-format file in the format of ``target``'s
    extension, optionally optimized. Raises ConfigError/ValueError; writes nothing."""
    from qualix.engine.config import ConfigError, is_legacy, read_file, validate_spec

    if source.resolve() == target.resolve():
        raise ValueError("Source and output are the same file")
    data = read_file(source)
    if is_legacy(data):
        raise ConfigError(f"{source} uses the previous format: use 'qualix migrate {source}'")
    if "include" not in data:  # included fragments are partial: validated once assembled
        validate_spec(data, source)
    notes: List[str] = []
    if optimize:
        from qualix.engine.optimize import optimize_config

        data, notes = optimize_config(data, source)
    return dump(data, target), notes


def migrate_file(source: Path, target: Path, optimize: bool = True) -> Tuple[str, List[str]]:
    """(text of ``target``, notes): a previous-format file converted to the current format (a
    current-format file is only converted, see :func:`convert_file`). Writes nothing."""
    from qualix.engine.config import is_legacy, read_file

    if not is_legacy(read_file(source)):
        return convert_file(source, target, optimize)
    data, settings = read_legacy(source)
    same_directory = source.resolve().parent == target.resolve().parent
    result, notes = migrate(data, settings, source.resolve().parent if same_directory else None)
    if optimize:
        from qualix.engine.optimize import optimize_config

        result, more = optimize_config(result, target)
        notes.extend(more)
    return dump(result, target), notes
