"""Pure-Python JSON Schema validator and JSON extraction helpers."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple


_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*\n(.*?)```", re.DOTALL)


def _type_matches(value: Any, expected: str) -> bool:
    if expected == "null":
        return value is None
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "string":
        return isinstance(value, str)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def validate_schema(data: Any, schema: Optional[Dict[str, Any]], path: str = "$") -> List[str]:
    """Validate data against a JSON Schema subset. Returns a list of error strings."""
    if not schema or not isinstance(schema, dict):
        return []

    errors: List[str] = []

    if "anyOf" in schema and isinstance(schema["anyOf"], list):
        if not any(len(validate_schema(data, sub, path)) == 0 for sub in schema["anyOf"]):
            errors.append(f"{path}: does not match anyOf schemas")
            return errors

    if "oneOf" in schema and isinstance(schema["oneOf"], list):
        matches = sum(1 for sub in schema["oneOf"] if len(validate_schema(data, sub, path)) == 0)
        if matches != 1:
            errors.append(f"{path}: expected exactly 1 oneOf match, got {matches}")
            return errors

    if "const" in schema and data != schema["const"]:
        errors.append(f"{path}: expected constant {schema['const']!r}, got {data!r}")

    if "enum" in schema and isinstance(schema["enum"], list):
        if data not in schema["enum"]:
            errors.append(f"{path}: value {data!r} not in enum {schema['enum']!r}")

    if "type" in schema:
        expected = schema["type"]
        types = expected if isinstance(expected, list) else [expected]
        if not any(_type_matches(data, t) for t in types):
            errors.append(f"{path}: expected type {expected!r}, got {type(data).__name__}")
            return errors

    if isinstance(data, str):
        if "minLength" in schema and len(data) < schema["minLength"]:
            errors.append(f"{path}: string length {len(data)} < minLength {schema['minLength']}")
        if "maxLength" in schema and len(data) > schema["maxLength"]:
            errors.append(f"{path}: string length {len(data)} > maxLength {schema['maxLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], data):
            errors.append(f"{path}: string does not match pattern {schema['pattern']!r}")

    if isinstance(data, (int, float)) and not isinstance(data, bool):
        if "minimum" in schema and data < schema["minimum"]:
            errors.append(f"{path}: {data} < minimum {schema['minimum']}")
        if "maximum" in schema and data > schema["maximum"]:
            errors.append(f"{path}: {data} > maximum {schema['maximum']}")

    if isinstance(data, list):
        if "minItems" in schema and len(data) < schema["minItems"]:
            errors.append(f"{path}: array length {len(data)} < minItems {schema['minItems']}")
        if "maxItems" in schema and len(data) > schema["maxItems"]:
            errors.append(f"{path}: array length {len(data)} > maxItems {schema['maxItems']}")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(data):
                errors.extend(validate_schema(item, item_schema, f"{path}[{idx}]"))

    if isinstance(data, dict):
        req = schema.get("required")
        if isinstance(req, list):
            for key in req:
                if key not in data:
                    errors.append(f"{path}.{key}: missing required property")
        props = schema.get("properties")
        if isinstance(props, dict):
            for key, sub_schema in props.items():
                if key in data:
                    errors.extend(validate_schema(data[key], sub_schema, f"{path}.{key}"))
        add_props = schema.get("additionalProperties")
        if add_props is False and isinstance(props, dict):
            for key in data:
                if key not in props:
                    errors.append(f"{path}.{key}: additional property not allowed")
        elif isinstance(add_props, dict):
            known = set(props.keys()) if isinstance(props, dict) else set()
            for key, val in data.items():
                if key not in known:
                    errors.extend(validate_schema(val, add_props, f"{path}.{key}"))

    return errors


def extract_json_from_text(text: str) -> Tuple[Any, bool]:
    """Extract the last valid JSON value from fenced blocks or raw text.

    Returns (parsed_value, found_bool).
    """
    if not text or not isinstance(text, str):
        return None, False

    stripped = text.strip()
    if not stripped:
        return None, False

    # 1. Try fenced code blocks from last to first
    fences = _FENCE_RE.findall(stripped)
    for block in reversed(fences):
        candidate = block.strip()
        if not candidate:
            continue
        try:
            return json.loads(candidate), True
        except ValueError:
            continue

    # 2. Try whole text if it looks like JSON
    if stripped[0] in ("{", "[", '"') or stripped in ("true", "false", "null"):
        try:
            return json.loads(stripped), True
        except ValueError:
            pass

    # 3. Scan backwards for the last valid JSON object or array
    decoder = json.JSONDecoder()
    for idx in range(len(stripped) - 1, -1, -1):
        ch = stripped[idx]
        if ch not in ("{", "["):
            continue
        try:
            val, end = decoder.raw_decode(stripped[idx:])
            if stripped[idx + end :].strip() == "" or end > 2:
                return val, True
        except ValueError:
            continue

    return None, False
