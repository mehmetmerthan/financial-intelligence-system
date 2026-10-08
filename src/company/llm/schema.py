"""Output schemas for structured outputs, and enum normalisation before validation.

The API schema keeps only what structured outputs support: every field required, no nullable or optional unions
(they add complexity the feature limits), `additionalProperties: false` on every object, and no numeric, string-length
or array-size keywords. Those limits stay in the Pydantic models and are enforced after the answer arrives.
"""
from __future__ import annotations

import copy
import typing
from typing import Any, Literal, get_args, get_origin

from pydantic import BaseModel

UNSUPPORTED = frozenset({"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minLength",
                         "maxLength", "pattern", "minItems", "maxItems", "uniqueItems", "title", "default"})


class SchemaError(Exception):
    pass


def api_schema(model: type[BaseModel]) -> dict[str, Any]:
    schema = copy.deepcopy(model.model_json_schema())
    _clean(schema, model.__name__)
    return schema


def _clean(node: Any, where: str) -> None:
    if isinstance(node, list):
        for item in node:
            _clean(item, where)
        return
    if not isinstance(node, dict):
        return
    for key in [k for k in node if k in UNSUPPORTED]:
        del node[key]
    for union in ("anyOf", "oneOf"):
        if any(isinstance(o, dict) and o.get("type") == "null" for o in node.get(union, [])):
            raise SchemaError(f"{where}: nullable field; use an explicit value such as \"\" or \"none\"")
    if node.get("type") == "object" or "properties" in node:
        props = node.get("properties", {})
        missing = sorted(set(props) - set(node.get("required", [])))
        if missing:
            raise SchemaError(f"{where}: fields {missing} are optional; every output field must be required")
        node["additionalProperties"] = False
        for name, sub in props.items():
            _clean(sub, f"{where}.{name}")
    for key, sub in node.items():
        if key != "properties":
            _clean(sub, where)


def normalize_enums(model: type[BaseModel], data: Any) -> Any:
    """Map enum strings case-insensitively onto their declared values (structured outputs don't fix casing)."""
    return _norm(model, data)


def _norm(tp: Any, value: Any) -> Any:
    origin = get_origin(tp)
    if origin is Literal:
        if isinstance(value, str):
            for option in get_args(tp):
                if isinstance(option, str) and option.lower() == value.strip().lower():
                    return option
        return value
    if origin is typing.Annotated:
        return _norm(get_args(tp)[0], value)
    if origin in (list, tuple) and isinstance(value, list):
        args = get_args(tp)
        return [_norm(args[0], v) for v in value] if args else value
    if origin is typing.Union:
        for arg in get_args(tp):
            out = _norm(arg, value)
            if out is not value:
                return out
        return value
    if isinstance(tp, type) and issubclass(tp, BaseModel) and isinstance(value, dict):
        fields = tp.model_fields
        return {k: _norm(fields[k].annotation, v) if k in fields else v for k, v in value.items()}
    return value
