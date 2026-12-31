"""Portable JSON Schema with a small validator for its exact keyword subset."""

import json

from semantic8f import GOALS

INDEX = {"type": "integer", "minimum": 0}
SPAN = {"type": "array", "items": INDEX, "minItems": 2, "maxItems": 2}
FIELDS = {
    **{
        key: {"type": "string"}
        for key in ("actor", "executor", "action", "condition", "moment", "destination")
    },
    **dict.fromkeys(("index", "review_after"), INDEX),
    **{
        key: {"type": "boolean"}
        for key in ("prohibited", "permitted", "consent_required")
    },
    "goal": {"enum": list(GOALS)},
    "span": SPAN,
    "result_span": SPAN,
    "object_span": dict(SPAN, type=["array", "null"]),
    **{key: {"type": "array", "items": INDEX} for key in ("depends", "exclusions")},
}
SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "array",
    "minItems": 1,
    "items": {"type": "object", "properties": FIELDS, "required": list(FIELDS)},
}
TYPES = {
    str: "string",
    int: "integer",
    bool: "boolean",
    list: "array",
    dict: "object",
    type(None): "null",
}


def check(value, rule):
    kind = TYPES.get(type(value))
    if "enum" in rule:
        if value not in rule["enum"]:
            raise ValueError("Invalid goal")
        return
    types = rule["type"]
    if kind not in (types if isinstance(types, list) else [types]):
        raise ValueError("Invalid action field")
    if kind == "integer" and value < rule["minimum"]:
        raise ValueError("Negative index")
    if kind == "object":
        for key in rule["required"]:
            if key not in value:
                raise ValueError("Missing " + key)
            check(value[key], rule["properties"][key])
    if kind == "array":
        if (
            not rule.get("minItems", 0)
            <= len(value)
            <= rule.get("maxItems", len(value))
        ):
            raise ValueError("Invalid length")
        for item in value:
            check(item, rule["items"])


def validate(actions):
    rows = json.loads(json.dumps(actions, allow_nan=False))
    check(rows, SCHEMA)
    for i, row in enumerate(rows):
        if (
            row["index"] != i
            or any(x >= len(rows) or x == i for x in row["depends"])
            or any(x >= len(rows) for x in row["exclusions"])
        ):
            raise ValueError("Invalid action reference")
        if row["span"][0] > row["span"][1] or row["permitted"] and row["prohibited"]:
            raise ValueError("Invalid action evidence")
