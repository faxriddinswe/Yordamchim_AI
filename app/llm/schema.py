"""Pydantic sxemasini provayderlar qabul qiladigan "strict" JSON Schema'ga aylantirish.

Natija har doim Pydantic bilan qayta tekshiriladi, shuning uchun bu yerda cheklovlarni
(min/max/pattern) olib tashlash xavfsiz: ular provayder tomonida qo'llab-quvvatlanmasligi mumkin.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

_DROP_KEYS = frozenset(
    {
        "default",
        "title",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "minLength",
        "maxLength",
        "pattern",
        "format",
        "minItems",
        "maxItems",
        "uniqueItems",
        "multipleOf",
    }
)


def _walk(node: Any) -> Any:
    if isinstance(node, list):
        return [_walk(x) for x in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in _DROP_KEYS:
            continue
        if key in ("properties", "$defs"):
            out[key] = {k: _walk(v) for k, v in value.items()}
        else:
            out[key] = _walk(value)
    props = out.get("properties")
    if out.get("type") == "object" and isinstance(props, dict):
        out["additionalProperties"] = False
        out["required"] = list(props)
    return out


def provider_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    result: dict[str, Any] = _walk(model.model_json_schema())
    return result
