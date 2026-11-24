"""Documents describing a project: what ``--format json`` prints and front ends consume.

Pure functions of a loaded project (and its plugins): no output, no exit codes. The CLI
serializes them with :func:`qualix.engine.protocol.document`; a web front end can use them
directly.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from qualix.api import AnyOptions, QualixApp
from qualix.engine.config import ConfigError, Project, Task, find_config, included_files, load_spec
from qualix.engine.plugins import load_plugins
from qualix.engine.protocol import PlannedTask
from qualix.engine.run import check, open_sinks

# -- errors ---------------------------------------------------------------------------------------


def structured(messages: Sequence[str]) -> List[Dict[str, Any]]:
    """Split validation messages into ``{location, field?, message}``: ``location`` is a task id,
    a sink, a gate or a dotted configuration path when recognizable, else None."""
    result: List[Dict[str, Any]] = []
    for text in messages:
        lines = text.splitlines()
        details = [line[4:] for line in lines[1:] if line.startswith("  - ")]
        if details:
            where = lines[0].split(": invalid configuration")[0]
            option = re.match(r"^(\S+): (parse '[^']+'|sinks\.\S+)$", where)
            task = re.match(r"^task '([^']+)'$", where)
            for detail in details:
                location, _, message = detail.partition(": ")
                if task:
                    result.append(
                        {
                            "location": task.group(1),
                            "field": location,
                            "message": f"{location}: {message}",
                        }
                    )
                elif option:  # a plugin option of a task: point at the task, name the field
                    result.append(
                        {
                            "location": option.group(1),
                            "field": location,
                            "message": f"{option.group(2)}: {location}: {message}",
                        }
                    )
                elif where.startswith("sinks."):
                    result.append(
                        {"location": where, "field": location, "message": f"{location}: {message}"}
                    )
                else:
                    result.append({"location": location, "message": message, "source": where})
            continue
        match = re.match(r"^(gate [^:]+|sinks\.[\w.-]+|[\w.-]+(?::[\w.-]+)?): (.*)$", text, re.S)
        if match:
            result.append({"location": match.group(1), "message": match.group(2)})
        else:
            result.append({"location": None, "message": text})
    return result


def error_document(exc: Exception) -> Dict[str, Any]:
    """The configuration cannot be loaded."""
    return {"kind": "error", "valid": False, "errors": structured([str(exc)]), "warnings": []}


# -- tasks and graph ------------------------------------------------------------------------------


def task_document(task: Task) -> Dict[str, Any]:
    data = task.spec.model_dump(mode="json", by_alias=True, exclude_defaults=True)
    data.pop("vars", None)
    return {
        "id": task.id,
        "name": task.name,
        "component": task.component,
        "description": task.spec.description,
        "enabled": task.enabled,
        "tags": list(task.tags),
        "commands": list(task.shell_commands),
        "has_command": task.command is not None,
        "cwd": str(task.cwd),
        "out": str(task.out),
        "timeout_sec": task.timeout,
        "needs": list(task.needs),
        "after": list(task.after),
        "parse": [{"with": p.with_, "files": p.patterns} for p in task.spec.parse_specs],
        "allow_failure": task.spec.allow_failure,
        "cache": task.spec.cache,
        "sinks": task.spec.sinks,
        "metadata": dict(task.metadata),
        "sources": dict(task.sources),
        "spec": data,
    }


def resolved_task(task: Task, provenance: bool = False) -> Dict[str, Any]:
    """What ``qualix show`` prints: the task as it will run."""
    data = task.spec.model_dump(mode="json", by_alias=True, exclude_defaults=True)
    data.pop("vars", None)
    shown = {
        "cwd": str(task.cwd),
        "out": str(task.out),
        "timeout_sec": task.timeout,
        "needs": task.needs,
        "after": task.after,
        **{key: value for key, value in data.items() if key not in ("needs", "after", "cwd")},
    }
    if provenance:
        shown["sources"] = dict(task.sources)
    return shown


def edges(project: Project, ids: Sequence[str]) -> List[Dict[str, str]]:
    chosen = set(ids)
    return [
        {"from": dep, "to": task_id, "kind": kind}
        for task_id in ids
        for kind, deps in (
            ("needs", project.tasks[task_id].needs),
            ("after", project.tasks[task_id].after),
        )
        for dep in deps
        if dep in chosen
    ]


def graph_document(project: Project, ids: Sequence[str]) -> Dict[str, Any]:
    components = [
        {
            "name": name,
            "description": spec.description,
            "path": spec.path,
            "tags": list(spec.tags),
            "enabled": spec.enabled,
            "use": [spec.use] if isinstance(spec.use, str) else list(spec.use),
        }
        for name, spec in project.spec.components.items()
    ]
    return {
        "kind": "graph",
        "project": project.name,
        "config": str(project.config_path),
        "config_files": [str(p) for p in included_files(project.config_path)],
        "archive_dir": str(project.archive_dir),
        "jobs": project.jobs,
        "profiles": list(project.profiles),
        "components": components,
        "sinks": [{"name": n, "use": s.use or n, "when": s.when} for n, s in project.sinks.items()],
        "tasks": [task_document(project.tasks[t]) for t in ids],
        "edges": edges(project, ids),
    }


def graph_text(project: Project, ids: Sequence[str], fmt: str) -> str:
    """The graph as Graphviz DOT (``dot``) or Mermaid (``mermaid``)."""
    if fmt not in ("dot", "mermaid"):
        raise ValueError(f"Unknown graph format '{fmt}' (json, dot, mermaid)")

    def node(task_id: str) -> str:
        return "n_" + "".join(c if c.isalnum() else "_" for c in task_id)

    by_component: Dict[Optional[str], List[str]] = {}
    for task_id in ids:
        by_component.setdefault(project.tasks[task_id].component, []).append(task_id)
    lines = []
    if fmt == "dot":
        lines.append("digraph qualix {\n  rankdir=LR;\n  node [shape=box, style=rounded];")
        for component, members in by_component.items():
            indent = "  "
            if component:
                lines.append(f'  subgraph "cluster_{component}" {{\n    label="{component}";')
                indent = "    "
            for task_id in members:
                lines.append(f'{indent}{node(task_id)} [label="{project.tasks[task_id].name}"];')
            if component:
                lines.append("  }")
        for edge in edges(project, ids):
            style = "" if edge["kind"] == "needs" else " [style=dashed]"
            lines.append(f"  {node(edge['from'])} -> {node(edge['to'])}{style};")
        lines.append("}")
    else:
        lines.append("flowchart LR")
        for component, members in by_component.items():
            if component:
                lines.append(f'  subgraph {node(component)}["{component}"]')
            for task_id in members:
                lines.append(f'    {node(task_id)}["{project.tasks[task_id].name}"]')
            if component:
                lines.append("  end")
        for edge in edges(project, ids):
            arrow = "-->" if edge["kind"] == "needs" else "-.->"
            lines.append(f"  {node(edge['from'])} {arrow} {node(edge['to'])}")
    return "\n".join(lines)


def planned_tasks(
    project: Project, ids: Sequence[str], explicit: Set[str], reuse: Optional[str]
) -> List[Dict[str, Any]]:
    """The plan of a run, in execution order (``run_started.tasks``, ``run --dry-run``)."""
    chosen = set(ids)
    return [
        PlannedTask(
            id=t,
            component=project.tasks[t].component,
            name=project.tasks[t].name,
            needs=[d for d in project.tasks[t].needs if d in chosen],
            after=[d for d in project.tasks[t].after if d in chosen],
            explicit=t in explicit,
            reuse=bool(reuse) and t not in explicit,
        ).model_dump()
        for t in ids
    ]


# -- validation -----------------------------------------------------------------------------------


def check_connections(project: Project, app: QualixApp) -> Tuple[List[str], List[str]]:
    """(errors, notes): open every sink and read the history of each report store."""
    try:
        sinks = open_sinks(project, app, "check")
    except Exception as exc:
        return [f"sinks: {exc}"], []
    errors: List[str] = []
    notes: List[str] = []
    for name, sink in sinks.items():
        store = getattr(sink, "store", None)
        if store is None:
            continue
        try:
            notes.append(f"sink {name}: {len(store.load(project.name))} event(s) stored")
        except Exception as exc:
            if "not found" in str(exc):
                notes.append(f"sink {name}: empty (created on first run)")
            else:
                errors.append(f"sink {name}: {exc}")
    return errors, notes


def check_document(project: Project, app: QualixApp, connect: bool = False) -> Dict[str, Any]:
    errors, warnings = check(project, app)
    notes: List[str] = []
    if connect and not errors:
        more, notes = check_connections(project, app)
        errors.extend(more)
    components = {task.component for task in project.tasks.values() if task.component}
    return {
        "kind": "check",
        "valid": not errors,
        "errors": structured(errors),
        "warnings": structured(warnings),
        "notes": notes,
        "project": project.name,
        "config": str(project.config_path),
        "config_files": [str(p) for p in included_files(project.config_path)],
        "summary": {
            "components": len(components),
            "tasks": len(project.tasks),
            "sinks": len(project.sinks),
        },
    }


# -- plugins --------------------------------------------------------------------------------------


def plugins_for(config: Optional[str]) -> QualixApp:
    """The plugins of the configuration found from ``config`` (or the installed ones when there
    is no configuration)."""
    references: List[str] = []
    base: Optional[Path] = None
    autoload = True
    try:
        path = find_config(config)
        spec = load_spec(path)
        references, base, autoload = spec.plugins, path.resolve().parent, spec.autoload_plugins
    except ConfigError:
        pass
    return load_plugins(references, base, autoload)


def plugin_document(cls: Any, kind: str) -> Dict[str, Any]:
    options = cls.Options
    schema = (
        {"type": "object", "additionalProperties": True}
        if options is AnyOptions
        else options.model_json_schema()
    )
    document: Dict[str, Any] = {
        "name": cls.name,
        "kind": kind,
        "title": cls.title or cls.name,
        "description": cls.description,
        "category": cls.category,
        "icon": cls.icon,
        "docs_url": cls.docs_url,
        "examples": list(cls.examples),
        "options_schema": schema,
    }
    if kind == "parser":
        document.update(
            report_type=cls.report_type,
            default_files=list(cls.default_files),
            files_required=cls.files_required,
        )
    return document


def plugins_document(app: QualixApp) -> Dict[str, Any]:
    return {
        "kind": "plugins",
        "plugins": [{"name": n, **info} for n, info in app.plugins.items()],
        "parsers": [plugin_document(c, "parser") for _n, c in sorted(app.parsers.items())],
        "sinks": [plugin_document(c, "sink") for _n, c in sorted(app.sinks.items())],
        "report_types": [
            {"name": n, "description": r.description} for n, r in sorted(app.report_types.items())
        ],
        "templates": app.templates,
        "load_errors": list(getattr(app, "load_errors", [])),
    }
