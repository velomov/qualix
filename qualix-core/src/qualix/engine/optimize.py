"""Factor repetition out of a configuration (``qualix migrate``/``qualix convert --optimize``).

Steps, applied to the file's own templates and components:

1. templates are inlined into the components using them (starting point: flat tasks);
2. reports written below the config directory move to the task's ``${out}`` (one private
   directory per task, so two configurations never overwrite each other's reports);
3. tags present on every task of a component move to the component (``tags``);
4. tasks with the same name across components become templates: identical ones directly,
   near-identical ones with the differing parts turned into template variables
   (e.g. ``${unit_tests_timeout}``) overridden per component.

The result is verified: every task must expand exactly as before steps 3-4 (its order inside the
component aside). Otherwise the configuration is returned unchanged.
"""

from __future__ import annotations

import copy
import difflib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from qualix.engine.config import (
    ConfigError,
    _merge_tasks,
    _resolve_templates,
    expand,
    validate_spec,
)

_TOKEN = re.compile(r"(\s+|/|=|,)")
MIN_SHARED = 0.5  # a variant joins a template only if at least half of each string is shared


class _AnyEnv(Mapping[str, str]):
    """Environment for verification: unset variables expand to a stable placeholder."""

    def __getitem__(self, key: str) -> str:
        return os.environ.get(key, f"<env:{key}>")

    def __contains__(self, key: object) -> bool:
        return True

    def __iter__(self):
        return iter(os.environ)

    def __len__(self) -> int:
        return len(os.environ)


def optimize_config(data: Dict[str, Any], path: Path) -> Tuple[Dict[str, Any], List[str]]:
    notes: List[str] = []
    if data.get("include"):
        return data, ["not optimized: the file uses 'include' (optimize each file separately)"]
    if any(
        key in (profile or {})
        for profile in (data.get("profiles") or {}).values()
        for key in ("components", "templates")
    ):
        return data, ["not optimized: profiles change components or templates"]
    spec = validate_spec(data, path)
    result = copy.deepcopy(data)
    _inline_templates(result, spec)
    moved = _use_out_directories(result)
    if moved:
        notes.append(
            f"{moved} task(s) now write their reports to ${{out}} (one directory per "
            "task under archive_dir/out) instead of a shared folder"
        )
    baseline = copy.deepcopy(result)
    hoisted = _hoist_tags(result)
    templates, variables = _extract_templates(result)
    if templates:
        result["templates"] = {**(result.get("templates") or {}), **templates}
    problem = _difference(baseline, result, path)
    if problem:
        baseline_templates = _extract_templates(copy.deepcopy(baseline), parametrize=False)[0]
        notes.append(f"variables not introduced ({problem}); identical tasks only")
        result = baseline
        if baseline_templates:
            result["templates"] = {**(result.get("templates") or {}), **baseline_templates}
            _extract_templates(result, parametrize=False)
        if _difference(baseline, result, path):
            return data, [f"not optimized: {problem}"]
        hoisted = 0
    if hoisted:
        notes.append(f"{hoisted} tag(s) shared by all tasks of a component moved to the component")
    if templates:
        notes.append(
            f"{len(templates)} template(s) shared by several components"
            + (f", {variables} variable(s) for their differences" if variables else "")
        )
    return _ordered(result), notes


# -- steps ----------------------------------------------------------------------------------------


def _inline_templates(data: Dict[str, Any], spec) -> None:
    templates = spec.templates
    used = set()
    for component in (data.get("components") or {}).values():
        uses = component.get("use") or []
        if not uses:
            continue
        chain = _resolve_templates(uses, templates)
        used.update(_template_names(uses, templates))
        variables: Dict[str, Any] = {}
        for template in chain:
            variables.update(template.vars)
        component["vars"] = {**variables, **(component.get("vars") or {})}
        layers = [template.tasks for template in chain] + [component.get("tasks") or {}]
        component["tasks"] = _merge_tasks(layers)
        del component["use"]
        if not component["vars"]:
            del component["vars"]
    remaining = {k: v for k, v in (data.get("templates") or {}).items() if k not in used}
    if remaining:
        data["templates"] = remaining
    else:
        data.pop("templates", None)


def _template_names(uses, templates) -> List[str]:
    names = [uses] if isinstance(uses, str) else list(uses)
    found = list(names)
    for name in names:
        found.extend(_template_names(templates[name].use, templates))
    return found


def _use_out_directories(data: Dict[str, Any]) -> int:
    moved = 0
    for component in (data.get("components") or {}).values():
        for task in (component.get("tasks") or {}).values():
            if (
                not isinstance(task, dict)
                or task.get("out")
                or not isinstance(task.get("parse"), dict)
            ):
                continue
            files = task["parse"].get("files")
            run = task.get("run")
            if not isinstance(files, str) or not files.startswith("${config_dir}/") or not run:
                continue
            directory = files.rsplit("/", 1)[0]
            text = json.dumps(run)
            if directory + "/" not in text:
                continue
            task["run"] = json.loads(text.replace(directory + "/", "${out}/"))
            task["parse"]["files"] = "${out}/" + files.rsplit("/", 1)[1]
            moved += 1
    return moved


def _hoist_tags(data: Dict[str, Any]) -> int:
    hoisted = 0
    for component in (data.get("components") or {}).values():
        tasks = [t for t in (component.get("tasks") or {}).values() if isinstance(t, dict)]
        if not tasks:
            continue
        common = set(tasks[0].get("tags") or [])
        for task in tasks[1:]:
            common &= set(task.get("tags") or [])
        if not common:
            continue
        ordered = [tag for tag in tasks[0].get("tags") or [] if tag in common]
        component["tags"] = list(dict.fromkeys([*(component.get("tags") or []), *ordered]))
        for task in tasks:
            task["tags"] = [tag for tag in task.get("tags") or [] if tag not in common]
            if not task["tags"]:
                del task["tags"]
        hoisted += len(common)
    return hoisted


def _extract_templates(
    data: Dict[str, Any], parametrize: bool = True
) -> Tuple[Dict[str, Any], int]:
    components = data.get("components") or {}
    by_name: Dict[str, Dict[str, List[str]]] = {}
    bodies: Dict[Tuple[str, str], Any] = {}
    for component, entry in components.items():
        for task_name, task in (entry.get("tasks") or {}).items():
            if not isinstance(task, dict):
                continue
            key = json.dumps(task, sort_keys=True)
            by_name.setdefault(task_name, {}).setdefault(key, []).append(component)
            bodies[(task_name, key)] = task
    existing = set(data.get("templates") or {})
    taken_vars = set(data.get("vars") or {})
    for entry in components.values():
        taken_vars.update(entry.get("vars") or {})
    templates: Dict[str, Any] = {}
    # component -> (task, template) pairs, in task order
    assignments: Dict[str, List[Tuple[str, str]]] = {}
    overrides: Dict[str, Dict[str, Any]] = {}  # component -> vars
    variable_count = 0
    for task_name, groups in by_name.items():
        remaining = sorted(groups.items(), key=lambda item: -len(item[1]))
        while remaining:
            base_key, members = remaining.pop(0)
            base = bodies[(task_name, base_key)]
            cluster = [(base_key, members)]
            if parametrize:
                for other in list(remaining):
                    if _mergeable(base, bodies[(task_name, other[0])]):
                        cluster.append(other)
                        remaining.remove(other)
            if sum(len(m) for _, m in cluster) < 2:
                continue
            template_name = _unique(task_name, existing | set(templates))
            body, per_component, names = _parametrize(
                task_name, base, [(bodies[(task_name, k)], m) for k, m in cluster], taken_vars
            )
            taken_vars.update(names)
            variable_count += len(names)
            template: Dict[str, Any] = {"tasks": {task_name: body}}
            if names:
                template["vars"] = dict(names)
            templates[template_name] = template
            for component, values in per_component.items():
                if values:
                    overrides.setdefault(component, {}).update(values)
            for _key, group in cluster:
                for component in group:
                    assignments.setdefault(component, []).append((task_name, template_name))
    for component, entry in components.items():
        chosen = assignments.get(component)
        if not chosen:
            continue
        order = list((entry.get("tasks") or {}).keys())
        chosen.sort(key=lambda pair: order.index(pair[0]))
        for task_name, _template in chosen:
            del entry["tasks"][task_name]
        if not entry["tasks"]:
            del entry["tasks"]
        entry["use"] = [template for _task, template in chosen]
        if component in overrides:
            entry["vars"] = {**(entry.get("vars") or {}), **overrides[component]}
    if templates:
        data["templates"] = {**(data.get("templates") or {}), **templates}
    return templates, variable_count


def _unique(name: str, taken) -> str:
    candidate, index = name, 2
    while candidate in taken:
        candidate, index = f"{name}-{index}", index + 1
    return candidate


# -- parametrization ------------------------------------------------------------------------------


def _leaves(value: Any, path: Tuple = ()) -> Dict[Tuple, Any]:
    if isinstance(value, dict):
        found: Dict[Tuple, Any] = {(*path, "{}"): sorted(value)}
        for key, item in value.items():
            found.update(_leaves(item, (*path, key)))
        return found
    if isinstance(value, list) and not all(isinstance(item, str) for item in value):
        return {path: json.dumps(value, sort_keys=True)}
    if isinstance(value, list):
        return {path: ("list", tuple(value))}
    return {path: value}


def _tokens(text: str) -> List[str]:
    return [token for token in _TOKEN.split(text) if token]


def _mergeable(base: Any, other: Any) -> bool:
    a, b = _leaves(base), _leaves(other)
    if a.keys() != b.keys():
        return False
    for path, value in a.items():
        if value == b[path]:
            continue
        if not (isinstance(value, str) and isinstance(b[path], str)):
            return False
        tokens_a, tokens_b = _tokens(value), _tokens(b[path])
        matcher = difflib.SequenceMatcher(a=tokens_a, b=tokens_b, autojunk=False)
        shared = sum(block.size for block in matcher.get_matching_blocks())
        if shared < MIN_SHARED * max(len(tokens_a), len(tokens_b), 1):
            return False
    return True


def _parametrize(
    task_name: str, base: Any, variants: List[Tuple[Any, List[str]]], taken: set
) -> Tuple[Any, Dict[str, Dict[str, str]], Dict[str, str]]:
    """The template body, the variable values per component, and the defaults. Segments that
    always vary together (same value in every variant) share one variable."""
    body = copy.deepcopy(base)
    per_component: Dict[str, Dict[str, str]] = {c: {} for _, members in variants for c in members}
    defaults: Dict[str, str] = {}
    shared: Dict[Tuple[str, Tuple[str, ...]], str] = {}  # (default, values) -> variable
    for path, value in _leaves(base).items():
        if not isinstance(value, str):
            continue
        others = [(_leaves(v)[path], members) for v, members in variants]
        if all(other == value for other, _ in others):
            continue
        template, segments = _segments(value, [other for other, _ in others])
        names = []
        for index, (default, values) in enumerate(segments):
            key = (default, tuple(values))
            if key not in shared:
                shared[key] = _variable_name(
                    task_name, template, index, default, values, taken | set(defaults)
                )
                defaults[shared[key]] = default
            names.append(shared[key])
        _set(body, path, template.format(*[f"${{{name}}}" for name in names]))
        for index, (_other, members) in enumerate(others):
            for name, (_default, values) in zip(names, segments):
                if values[index] != defaults[name]:
                    for member in members:
                        per_component[member][name] = values[index]
    return body, per_component, defaults


def _segments(base: str, variants: List[str]) -> Tuple[str, List[Tuple[str, List[str]]]]:
    """``base`` as a format string with one ``{}`` per differing segment, and per segment the
    base value and every variant's value."""
    base_tokens = _tokens(base)
    changed: List[List[int]] = []
    matchers = []
    variant_tokens = [_tokens(variant) for variant in variants]
    for tokens in variant_tokens:
        matcher = difflib.SequenceMatcher(a=base_tokens, b=tokens, autojunk=False)
        matchers.append(matcher)
        for tag, i1, i2, _j1, _j2 in matcher.get_opcodes():
            if tag != "equal":
                changed.append([i1, i2])
    changed.sort()
    merged: List[List[int]] = []
    for start, end in changed:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    position_maps = []
    for matcher in matchers:
        mapping = {}
        for tag, i1, i2, j1, _j2 in matcher.get_opcodes():
            if tag == "equal":
                for offset in range(i2 - i1):
                    mapping[i1 + offset] = j1 + offset
        position_maps.append(mapping)
    pieces: List[str] = []
    segments: List[Tuple[str, List[str]]] = []
    cursor = 0
    for start, end in merged:
        pieces.append("".join(base_tokens[cursor:start]).replace("{", "{{").replace("}", "}}"))
        pieces.append("{}")
        values = []
        for tokens, mapping in zip(variant_tokens, position_maps):
            left = mapping[start - 1] + 1 if start > 0 else 0
            right = mapping[end] if end < len(base_tokens) else len(tokens)
            values.append("".join(tokens[left:right]))
        segments.append(("".join(base_tokens[start:end]), values))
        cursor = end
    pieces.append("".join(base_tokens[cursor:]).replace("{", "{{").replace("}", "}}"))
    # An insertion right after a separator, whose values all end with that separator, is moved
    # before it ("build/{}x" with "qualix/" becomes "build{}/x" with "/qualix"), so the same
    # difference gets the same shape everywhere and can share a variable.
    for index, (default, values) in enumerate(segments):
        before = pieces[2 * index]
        if (
            default == ""
            and before
            and before[-1] in "/=,"
            and any(values)
            and all(v.endswith(before[-1]) for v in values if v)
        ):
            separator = before[-1]
            pieces[2 * index] = before[:-1]
            pieces[2 * index + 2] = separator + pieces[2 * index + 2]
            segments[index] = ("", [separator + v[:-1] if v else "" for v in values])
    return "".join(pieces), segments


def _variable_name(
    task_name: str, template: str, index: int, default: str, values: List[str], taken: set
) -> str:
    """``<task>_<hint>``: the flag the value belongs to ('-I x' -> i), 'args' for extra flags,
    else the word just before it ('build/{}' -> build)."""
    before = template.split("{}")[index].replace("{{", "").replace("}}", "")
    words = [w for w in re.split(r"[\s/=,]+", before) if w]
    texts = [t.strip() for t in [default, *values] if t.strip()]
    if words and words[-1].startswith("-") and not before.endswith(("/", ",")):
        hint = words[-1].lstrip("-")
    elif texts and all(t.startswith("-") for t in texts):
        hint = "args"
    elif words and re.fullmatch(r"[A-Za-z_][\w-]*", words[-1]):
        hint = words[-1]
    else:
        hint = "value"
    name = re.sub(r"[^a-z0-9]+", "_", f"{task_name}_{hint}".lower()).strip("_") or "value"
    candidate, number = name, 2
    while candidate in taken:
        candidate, number = f"{name}_{number}", number + 1
    return candidate


def _set(body: Any, path: Tuple, value: Any) -> None:
    target = body
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value


# -- verification ---------------------------------------------------------------------------------


def _fingerprint(data: Dict[str, Any], path: Path) -> Dict[str, Any]:
    spec = validate_spec(data, path)
    project = expand(spec, path, environ=_AnyEnv())
    result = {}
    for task_id, task in project.tasks.items():
        dumped = task.spec.model_dump(mode="json", by_alias=True)
        dumped.pop("vars", None)
        dumped.pop("after", None)
        dumped["tags"] = sorted(dumped.get("tags") or [])
        result[task_id] = {
            "spec": dumped,
            "cwd": str(task.cwd),
            "out": str(task.out),
            "needs": sorted(task.needs),
        }
    return result


def _difference(before: Dict[str, Any], after: Dict[str, Any], path: Path) -> Optional[str]:
    try:
        old, new = _fingerprint(before, path), _fingerprint(after, path)
    except ConfigError as exc:
        return str(exc).splitlines()[0]
    if old.keys() != new.keys():
        return "the set of tasks changed"
    for task_id in old:
        if old[task_id] != new[task_id]:
            return f"task {task_id} would change"
    return None


def _ordered(data: Dict[str, Any]) -> Dict[str, Any]:
    """Conventional key order: header, vars, defaults, templates, sinks, gates, components..."""
    first = [
        "$schema",
        "project",
        "description",
        "version",
        "plugins",
        "autoload_plugins",
        "include",
        "env_file",
        "archive_dir",
        "jobs",
        "vars",
        "defaults",
        "templates",
        "sinks",
        "gates",
        "hooks",
        "tasks",
        "components",
        "profiles",
    ]
    ordered = {key: data[key] for key in first if key in data}
    ordered.update({key: value for key, value in data.items() if key not in ordered})
    return ordered


__all__ = ["optimize_config"]
