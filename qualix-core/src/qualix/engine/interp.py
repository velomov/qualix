"""Variable interpolation for configuration strings.

Syntax (VS Code style)::

    ${name}                 a variable from ``vars`` (project < template < component < task)
    ${vars.name}            same, explicit
    ${component.name}  ${component.path}  ${task.name}  ${task.id}  ${project}
    ${config_dir}  ${archive_dir}  ${out}  ${python} (the interpreter running qualix)
    ${env:NAME}             environment variable (error when unset)
    ${env:NAME:-default}    environment variable with a default
    $${...}                 a literal ``${...}``

Anything else (``${HOME}``, ``${CC}``...) is left untouched, so shell variables keep working in
commands. Unknown names inside a known namespace (``${component.pth}``) are errors.
"""

from __future__ import annotations

import os
import re
from typing import Any, Mapping, Optional

_PATTERN = re.compile(r"\$(\$?)\{([^{}]+)\}")
_NAMESPACES = ("vars.", "component.", "task.", "env:")


class InterpolationError(ValueError):
    pass


def interpolate(
    value: Any,
    scope: Mapping[str, Any],
    environ: Optional[Mapping[str, str]] = None,
    where: str = "",
) -> Any:
    """Expand ``${...}`` in every string of ``value`` (recursively for lists and dicts)."""
    environ = os.environ if environ is None else environ
    if isinstance(value, str):
        return _expand(value, scope, environ, where)
    if isinstance(value, list):
        return [interpolate(item, scope, environ, where) for item in value]
    if isinstance(value, dict):
        return {
            key: interpolate(item, scope, environ, f"{where}.{key}" if where else key)
            for key, item in value.items()
        }
    return value


def _lookup(name: str, scope: Mapping[str, Any], environ: Mapping[str, str], where: str):
    if name.startswith("env:"):
        body = name[4:]
        var, sep, default = body.partition(":-")
        if var in environ:
            return environ[var]
        if sep:
            return default
        raise InterpolationError(
            f"{where}: environment variable '{var}' is not set "
            f"(use ${{env:{var}:-default}} for a default)"
        )
    key = name[5:] if name.startswith("vars.") else name
    variables = scope.get("vars") or {}
    if "." not in key and key in variables:
        return variables[key]
    if key in scope and key != "vars":
        return scope[key]
    if name.startswith(_NAMESPACES):
        raise InterpolationError(f"{where}: unknown variable '${{{name}}}'")
    return None  # not ours: leave it for the shell


def _expand(text: str, scope: Mapping[str, Any], environ: Mapping[str, str], where: str) -> str:
    for _ in range(10):  # variables may reference variables
        changed = False

        def replace(match: re.Match[str]) -> str:
            nonlocal changed
            escaped, name = match.group(1), match.group(2).strip()
            if escaped:
                return match.group(0)
            found = _lookup(name, scope, environ, where)
            if found is None:
                return match.group(0)
            changed = True
            return str(found)

        text = _PATTERN.sub(replace, text)
        if not changed:
            break
    else:
        raise InterpolationError(f"{where}: variables reference each other in a cycle")
    return _PATTERN.sub(lambda m: m.group(0)[1:] if m.group(1) else m.group(0), text)
