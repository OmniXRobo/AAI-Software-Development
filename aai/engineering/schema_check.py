"""Check a JSON document against a JSON Schema. The part of the standard that AAI's own schemas use, without another package.

``tests/test_blueprint.py`` proves that a schema uses nothing else, so no rule of a schema is ignored silently."""

from __future__ import annotations

import re
from typing import Any

KNOWN = {"$schema", "$defs", "$ref", "title", "description", "type", "required", "properties", "additionalProperties", "items", "enum", "const",
         "pattern", "minLength", "maxLength", "minItems", "maxItems", "uniqueItems", "minimum", "maximum"}
_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool}


def _is(value: Any, kind: str) -> bool:
    if kind in ("integer", "number"):
        return isinstance(value, int if kind == "integer" else (int, float)) and not isinstance(value, bool)
    return isinstance(value, _TYPES[kind])


def problems(value: Any, schema: dict[str, Any], root: dict[str, Any] | None = None, at: str = "", limit: int = 50) -> list[str]:
    root = root or schema
    if "$ref" in schema:
        target: Any = root
        for part in schema["$ref"].removeprefix("#/").split("/"):
            target = target[part]
        return problems(value, target, root, at, limit)
    where = at or "document"
    if "const" in schema and value != schema["const"]:
        return [f"{where}: must be {schema['const']!r}."]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{where}: must be one of {', '.join(map(str, schema['enum']))}."]
    if "type" in schema and not _is(value, schema["type"]):
        return [f"{where}: must be {'an' if schema['type'][0] in 'aio' else 'a'} {schema['type']}."]
    out: list[str] = []
    if isinstance(value, str):
        if "pattern" in schema and not re.search(schema["pattern"], value):
            out.append(f"{where}: {value[:60]!r} is not permitted here.")
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 10 ** 9):
            out.append(f"{where}: must have {schema.get('minLength', 0)} to {schema.get('maxLength', 'any number of')} characters.")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if not schema.get("minimum", value) <= value <= schema.get("maximum", value):
            out.append(f"{where}: must be from {schema.get('minimum', '')} to {schema.get('maximum', '')}.")
    elif isinstance(value, list):
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 10 ** 9):
            out.append(f"{where}: must have {schema.get('minItems', 0)} to {schema.get('maxItems', 'any number of')} entries.")
        if schema.get("uniqueItems") and any(item in value[:i] for i, item in enumerate(value)):
            out.append(f"{where}: an entry is there twice.")
        for i, item in enumerate(value, 1):
            if "items" in schema and len(out) < limit:
                out += problems(item, schema["items"], root, f"{where}[{i}]", limit)
    elif isinstance(value, dict):
        out += [f"{where}: {k} is missing." for k in schema.get("required", []) if k not in value]
        known, more = schema.get("properties", {}), schema.get("additionalProperties", True)
        for k, item in value.items():
            here = f"{at}.{k}" if at else str(k)
            if len(out) >= limit:
                break
            if k in known:
                out += problems(item, known[k], root, here, limit)
            elif more is False:
                out.append(f"{here}: this part is not known.")
            elif isinstance(more, dict):
                out += problems(item, more, root, here, limit)
    return out[:limit]
