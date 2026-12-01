"""Validate the entire tool call before composite handlers or HTTP dispatch."""
from __future__ import annotations

from functools import lru_cache
import json
from typing import Any

from jsonschema import Draft202012Validator


class ContractViolation(ValueError):
    pass


def strict_schema(schema: dict) -> dict:
    """Close named objects while retaining deliberately open maps like params."""
    out = dict(schema)
    if "properties" in out:
        out["properties"] = {k: strict_schema(v) for k, v in out["properties"].items()}
        if out.get("type") == "object":
            out.setdefault("additionalProperties", False)
    if isinstance(out.get("additionalProperties"), dict):
        out["additionalProperties"] = strict_schema(out["additionalProperties"])
    for key in ("items", "if", "then", "else", "not"):
        if isinstance(out.get(key), dict):
            out[key] = strict_schema(out[key])
    for key in ("anyOf", "oneOf", "allOf"):
        if key in out:
            out[key] = [strict_schema(s) for s in out[key]]
    return out


@lru_cache(maxsize=128)
def _validator(serialized: str) -> Draft202012Validator:
    schema = json.loads(serialized)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _validate(schema: dict, value: Any, label: str) -> None:
    try:
        json.dumps(value, allow_nan=False)
    except (ValueError, TypeError, OverflowError, RecursionError) as e:
        raise ContractViolation(f"{label}: must contain finite JSON values") from e
    validator = _validator(json.dumps(schema, sort_keys=True))
    try:
        error = next(validator.iter_errors(value), None)
    except RecursionError as e:
        raise ContractViolation(f"{label}: nesting is too deep") from e
    if error is None:
        return
    path = label + "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in error.absolute_path)
    if error.validator in ("required", "additionalProperties"):
        detail = error.message
    elif error.validator == "type":
        detail = f"must have type {error.validator_value}"
    elif error.validator == "enum":
        detail = f"must be one of {error.validator_value}"
    else:
        detail = f"does not satisfy {error.validator}={error.validator_value}"
    raise ContractViolation(f"{path}: {detail}"[:600])


def validate_arguments(schema: dict, args: Any) -> dict:
    value = {} if args is None else args
    _validate(strict_schema(schema), value, "arguments")
    return value


RESULT_SCHEMA = {
    "type": "object", "required": ["json"], "additionalProperties": False,
    "properties": {
        "json": {},
        "is_error": {"type": "boolean"},
        "project_id": {"type": "string", "minLength": 1},
        "image": {"type": "object", "required": ["media_type", "data"],
                  "additionalProperties": False, "properties": {
                      "media_type": {"type": "string", "minLength": 1},
                      "data": {"type": "string", "minLength": 1}}},
    },
}


def validate_result(result: Any) -> None:
    """Check the wire envelope; domain payload schemas remain tool-specific."""
    _validate(RESULT_SCHEMA, result, "result")


def normalize_arguments(schema: dict, args: Any) -> tuple[Any, list[str]]:
    """Near-miss argument shapes made to fit the schema before validation, with a note per change; the schema itself is
    never loosened and the result is validated as usual. Open models send these (open-model eval v4: raise_decision with
    a 5-number bbox_norm, an extra 'rationale' key, options as one object): each cost a round with no tool run.
      - a key the schema does not allow is dropped (only where the object is closed)
      - a list of numbers longer than maxItems is cut to maxItems (a box sent with an extra value)
      - one item where a list is expected becomes a one-item list
      - JSON text where a list or object is expected is read as that list or object (eval 2026-10-21, ref-lnfcu
        general: raise_decision's options arrived as the text of a valid array from one host, refused, resent)"""
    notes: list[str] = []

    def walk(sch: dict, val: Any, where: str) -> Any:
        if not isinstance(sch, dict):
            return val
        kind = sch.get("type")
        if kind in ("array", "object") and isinstance(val, str) and val.strip()[:1] in ("[", "{"):
            try:
                parsed = json.loads(val)
            except ValueError:
                parsed = None
            if isinstance(parsed, list if kind == "array" else dict):
                notes.append(f"{where}: JSON text read as its {'list' if kind == 'array' else 'object'}")
                val = parsed
        if kind == "array" and val is not None and not isinstance(val, list):
            item = sch.get("items") or {}
            if isinstance(val, dict) and item.get("type") == "object" or isinstance(val, (str, int, float)) \
                    and item.get("type") in ("string", "number", "integer") and not isinstance(val, bool):
                notes.append(f"{where}: one value made into a list")
                val = [val]
        if kind == "array" and isinstance(val, list):
            cap = sch.get("maxItems")
            if isinstance(cap, int) and len(val) > cap and val and all(
                    isinstance(v, (int, float)) and not isinstance(v, bool) for v in val):
                notes.append(f"{where}: {len(val)} numbers cut to the first {cap}")
                val = val[:cap]
            item = sch.get("items")
            if isinstance(item, dict):
                val = [walk(item, v, f"{where}[{i}]") for i, v in enumerate(val)]
            return val
        if kind == "object" and isinstance(val, dict):
            props = sch.get("properties") or {}
            closed = sch.get("additionalProperties", True if not props else False) is False
            out = {}
            for k, v in val.items():
                if k in props:
                    out[k] = walk(props[k], v, f"{where}.{k}")
                elif closed:
                    notes.append(f"{where}.{k}: not an argument of this tool, dropped")
                else:
                    out[k] = v
            return out
        return val

    return walk(strict_schema(schema), args, "arguments"), notes
