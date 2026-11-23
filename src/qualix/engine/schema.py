"""JSON Schema of the configuration, including the options of every loaded parser and sink.

Editors use it for completion and validation (VS Code: ``"yaml.schemas"`` / ``"evenBetterToml
.schema.associations"``, or ``"$schema"`` in JSON files).
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List

from qualix.api import AnyOptions, QualixApp
from qualix.engine.config import ProjectSpec, TaskSpec


def _options_schema(model, defs: Dict[str, Any]) -> Dict[str, Any]:
    if model is AnyOptions:
        return {"type": "object", "additionalProperties": True}
    schema = model.model_json_schema(ref_template="#/$defs/{model}")
    defs.update(schema.pop("$defs", {}))
    return schema


def _variant(base: Dict[str, Any], key: str, name: str, options: Dict[str, Any]) -> Dict[str, Any]:
    variant = copy.deepcopy(options)
    properties = {**copy.deepcopy(base.get("properties", {})), **variant.get("properties", {})}
    properties[key] = {"const": name}
    variant["properties"] = properties
    variant["required"] = sorted(set(variant.get("required", [])) | ({key} if key == "with" else set()))
    if variant.get("additionalProperties") is not True:
        variant["additionalProperties"] = False
    variant["title"] = f"{key} = {name}"
    return variant


def build_schema(app: QualixApp) -> Dict[str, Any]:
    schema = ProjectSpec.model_json_schema(by_alias=True)
    defs = schema.setdefault("$defs", {})
    # Tasks are typed loosely in the model (templates merge partial tasks), so their schema is
    # added explicitly; it brings ParseSpec, which the per-parser variants below extend.
    task_schema = TaskSpec.model_json_schema(by_alias=True, ref_template="#/$defs/{model}")
    defs.update(task_schema.pop("$defs", {}))
    defs["TaskSpec"] = task_schema
    task_entry = {"anyOf": [{"$ref": "#/$defs/TaskSpec"}, {"type": "boolean"},
                            {"type": "null"}]}
    for owner in (schema, defs.get("ComponentSpec", {}), defs.get("TemplateSpec", {})):
        if "tasks" in owner.get("properties", {}):
            owner["properties"]["tasks"] = {"type": "object", "additionalProperties": task_entry}
    schema["properties"]["defaults"] = {"$ref": "#/$defs/TaskSpec"}

    parse_base = defs.get("ParseSpec", {})
    parse_variants: List[Dict[str, Any]] = [
        _variant(parse_base, "with", name, _options_schema(parser.Options, defs))
        for name, parser in sorted(app.parsers.items())
    ]
    if parse_variants:
        defs["ParseSpec"] = {"anyOf": parse_variants}

    sink_base = defs.get("SinkSpec", {})
    sink_variants = [
        _variant(sink_base, "use", name, _options_schema(sink.Options, defs))
        for name, sink in sorted(app.sinks.items())
    ]
    if sink_variants:
        defs["SinkSpec"] = {"anyOf": sink_variants + [{"type": "object"}]}
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["title"] = "Qualix configuration"
    return schema


def event_schema() -> Dict[str, Any]:
    from qualix.reports.events import Event

    schema = Event.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    return schema
