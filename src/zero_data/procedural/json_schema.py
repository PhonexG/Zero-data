"""A bounded, explicit JSON Schema subset for local tool/output contracts.

No remote references, regex evaluation, code or implicit network resolution. Unsupported
keywords are errors rather than silently weakened validation.
"""

from __future__ import annotations

import math
from typing import Any

KINDS = {"null", "boolean", "integer", "number", "string", "array", "object"}
KEYS = {
    "type",
    "properties",
    "required",
    "additionalProperties",
    "items",
    "enum",
    "const",
    "minimum",
    "maximum",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
    "minProperties",
    "maxProperties",
    "anyOf",
    "oneOf",
    "allOf",
    "description",
    "title",
}


def matches_type(value: Any, kind: str) -> bool:
    return {
        "null": value is None,
        "boolean": type(value) is bool,
        "integer": type(value) is int and -(2**63) <= value < 2**63,
        "number": type(value) in (int, float) and _finite(value),
        "string": isinstance(value, str),
        "array": isinstance(value, list),
        "object": isinstance(value, dict),
    }.get(kind, False)


def _finite(value: Any) -> bool:
    try:
        return math.isfinite(value)
    except (TypeError, OverflowError):
        return False


def json_equal(left: Any, right: Any) -> bool:
    """JSON equality: numeric 1 == 1.0, but booleans never equal numbers."""
    if type(left) in (int, float) and type(right) in (int, float):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            json_equal(v, right[k]) for k, v in left.items()
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            json_equal(a, b) for a, b in zip(left, right, strict=True)
        )
    return left == right


def validate_schema(schema: Any, where: str, errors: list[str], depth: int = 0) -> None:
    if depth > 24:
        errors.append(f"{where}: schema nesting exceeds 24")
        return
    if type(schema) is bool:
        return
    if not isinstance(schema, dict):
        errors.append(f"{where}: expected a JSON Schema object or boolean")
        return
    for key in schema:
        if key not in KEYS:
            errors.append(f"{where}.{key}: unsupported local-schema keyword")
    kind = schema.get("type")
    if kind is not None and not (
        isinstance(kind, str)
        and kind in KINDS
        or isinstance(kind, list)
        and kind
        and all(isinstance(k, str) and k in KINDS for k in kind)
    ):
        errors.append(f"{where}.type: invalid JSON Schema type")
    for key in ("description", "title"):
        if key in schema and (not isinstance(schema[key], str) or len(schema[key]) > 8000):
            errors.append(f"{where}.{key}: expected text up to 8000 characters")
    for key in ("minimum", "maximum"):
        if key in schema and (
            type(schema[key]) not in (int, float) or not _finite(schema[key])
        ):
            errors.append(f"{where}.{key}: expected a finite number")
    if (
        all(type(schema.get(k)) in (int, float) for k in ("minimum", "maximum"))
        and schema["minimum"] > schema["maximum"]
    ):
        errors.append(f"{where}: minimum exceeds maximum")
    for low, high in (
        ("minLength", "maxLength"),
        ("minItems", "maxItems"),
        ("minProperties", "maxProperties"),
    ):
        for key in (low, high):
            if key in schema and (
                type(schema[key]) is not int or not 0 <= schema[key] <= 1_000_000
            ):
                errors.append(f"{where}.{key}: expected an integer in [0, 1000000]")
        if (
            type(schema.get(low)) is int
            and type(schema.get(high)) is int
            and schema[low] > schema[high]
        ):
            errors.append(f"{where}: {low} exceeds {high}")
    if "enum" in schema and (not isinstance(schema["enum"], list) or not schema["enum"]):
        errors.append(f"{where}.enum: expected a nonempty list")
    properties = schema.get("properties", {})
    if not isinstance(properties, dict) or len(properties) > 128:
        errors.append(f"{where}.properties: expected at most 128 properties")
    else:
        for name, child in properties.items():
            if not isinstance(name, str) or not name or len(name) > 128:
                errors.append(f"{where}.properties: invalid property name")
            validate_schema(child, f"{where}.properties.{name}", errors, depth + 1)
    required = schema.get("required", [])
    if not isinstance(required, list) or any(not isinstance(k, str) for k in required):
        errors.append(f"{where}.required: expected property names")
    elif len(set(required)) != len(required):
        errors.append(f"{where}.required: duplicate names")
    elif (
        schema.get("additionalProperties") is False
        and isinstance(properties, dict)
        and set(required) - set(properties)
    ):
        errors.append(f"{where}.required: closed objects must declare required properties")
    if "additionalProperties" in schema:
        validate_schema(
            schema["additionalProperties"], f"{where}.additionalProperties", errors, depth + 1
        )
    if "items" in schema:
        validate_schema(schema["items"], f"{where}.items", errors, depth + 1)
    for key in ("anyOf", "oneOf", "allOf"):
        if key in schema:
            children = schema[key]
            if not isinstance(children, list) or not 1 <= len(children) <= 32:
                errors.append(f"{where}.{key}: expected 1–32 schemas")
            else:
                for index, child in enumerate(children):
                    validate_schema(child, f"{where}.{key}[{index}]", errors, depth + 1)


def value_errors(
    value: Any, schema: dict | bool, where: str = "value", depth: int = 0
) -> list[str]:
    if depth > 32:
        return [f"{where}: value nesting exceeds 32"]
    if type(schema) is bool:
        return [] if schema else [f"{where}: disallowed by contract"]
    errors = []
    kind = schema.get("type")
    if kind is not None and not any(
        matches_type(value, k) for k in (kind if isinstance(kind, list) else [kind])
    ):
        return [f"{where}: does not match contract type"]
    if "enum" in schema and not any(json_equal(value, v) for v in schema["enum"]):
        errors.append(f"{where}: not in contract enum")
    if "const" in schema and not json_equal(value, schema["const"]):
        errors.append(f"{where}: does not match contract constant")
    if type(value) in (int, float):
        if not _finite(value) or not -(2**63) <= value < 2**63:
            errors.append(f"{where}: non-finite or out-of-range number")
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{where}: below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{where}: above maximum")
    if isinstance(value, (str, list, dict)):
        low, high = (
            ("minLength", "maxLength")
            if isinstance(value, str)
            else ("minItems", "maxItems")
            if isinstance(value, list)
            else ("minProperties", "maxProperties")
        )
        if len(value) < schema.get(low, 0) or len(value) > schema.get(high, 1_000_000):
            errors.append(f"{where}: outside contract size bounds")
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            errors.extend(value_errors(item, schema["items"], f"{where}[{index}]", depth + 1))
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{where}.{key}: required by contract")
        properties = schema.get("properties", {})
        for key, item in value.items():
            child = properties.get(key, schema.get("additionalProperties", True))
            errors.extend(value_errors(item, child, f"{where}.{key}", depth + 1))
    for key in ("anyOf", "oneOf", "allOf"):
        if key in schema:
            valid = sum(
                not value_errors(value, child, where, depth + 1) for child in schema[key]
            )
            if (
                key == "anyOf"
                and not valid
                or key == "oneOf"
                and valid != 1
                or key == "allOf"
                and valid != len(schema[key])
            ):
                errors.append(f"{where}: violates {key} contract")
    return errors[:128]
