"""Tool arguments from any model made to fit the tool's schema, or a precise reason they cannot.

Weaker tool-callers send near misses: JSON with single quotes or trailing commas, arguments as a JSON string, "3"
for 3, "true" for true, a value where a list is expected, an enum in the wrong case, extra keys. Each is repaired with
a note; the schema itself is never loosened and the repaired value is validated in full.
"""
from __future__ import annotations

import json
import re
from typing import Any

from agent_runtime.validation import ContractViolation, normalize_arguments, strict_schema, validate_arguments


def lenient_json(text: str) -> Any:
    """Parse a model's argument text: plain JSON, fenced JSON, single quotes, trailing commas, Python literals."""
    s = (text or "").strip()
    if not s:
        return {}
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s)
    for attempt in (s, re.sub(r",\s*([}\]])", r"\1", s)):
        try:
            return json.loads(attempt)
        except ValueError:
            pass
    t = re.sub(r",\s*([}\]])", r"\1", s)
    t = re.sub(r"\bTrue\b", "true", re.sub(r"\bFalse\b", "false", re.sub(r"\bNone\b", "null", t)))
    t = re.sub(r"'([^'\\]*)'", lambda m: json.dumps(m.group(1)), t)
    t = re.sub(r"([{,]\s*)([A-Za-z_][A-Za-z0-9_]*)\s*:", r'\1"\2":', t)
    try:
        return json.loads(t)
    except ValueError:
        m = re.search(r"\{.*\}", t, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except ValueError:
                pass
    raise ValueError("the arguments are not valid JSON")


def _coerce(schema: dict, value: Any, where: str, notes: list) -> Any:
    if not isinstance(schema, dict):
        return value
    kind = schema.get("type")
    if isinstance(kind, list):
        return value
    if kind == "object" and isinstance(value, dict):
        props = schema.get("properties") or {}
        out = {}
        for k, v in value.items():
            if v is None and k not in (schema.get("required") or []):
                notes.append(f"{where}.{k}: null dropped")
                continue
            key = k if k in props else next((p for p in props if p.lower() == str(k).lower()), k)
            out[key] = _coerce(props.get(key, {}), v, f"{where}.{key}", notes)
        return out
    if kind == "array":
        if isinstance(value, str) and schema.get("items", {}).get("type") == "string" and "," in value \
                and not value.strip().startswith("["):
            notes.append(f"{where}: comma list read as a list")
            return [x.strip() for x in value.split(",") if x.strip()]
        if isinstance(value, list):
            return [_coerce(schema.get("items") or {}, v, f"{where}[{i}]", notes) for i, v in enumerate(value)]
        return value
    if kind in ("integer", "number") and isinstance(value, str):
        try:
            n = float(value.replace(",", "").replace("$", "").strip())
            notes.append(f"{where}: text read as a number")
            return int(n) if kind == "integer" and n.is_integer() else n
        except ValueError:
            return value
    if kind == "boolean" and isinstance(value, str) and value.strip().lower() in ("true", "false", "yes", "no"):
        notes.append(f"{where}: text read as a boolean")
        return value.strip().lower() in ("true", "yes")
    if kind == "string" and isinstance(value, (int, float)) and not isinstance(value, bool):
        notes.append(f"{where}: number read as text")
        return str(value)
    if kind == "string" and isinstance(value, str) and schema.get("enum") and value not in schema["enum"]:
        hit = next((e for e in schema["enum"] if str(e).lower() == value.strip().lower()), None)
        if hit is not None:
            notes.append(f"{where}: enum case fixed")
            return hit
    return value


def repair_arguments(schema: dict, args: Any) -> tuple[dict, list[str], str]:
    """(arguments, notes, problem). ``problem`` is '' when the arguments are valid after repair."""
    notes: list[str] = []
    if args is None:
        args = {}
    if isinstance(args, str):
        try:
            args = lenient_json(args)
            notes.append("arguments text parsed leniently")
        except ValueError as error:
            return {}, notes, str(error)
    if not isinstance(args, dict):
        return {}, notes, "the arguments must be a JSON object"
    args = _coerce(schema, args, "arguments", notes)
    try:
        fixed, more = normalize_arguments(strict_schema(schema), args)
        notes += more
    except Exception:   # noqa: BLE001 - normalization is best effort; validation below decides
        fixed = args
    try:
        validate_arguments(schema, fixed)
    except ContractViolation as error:
        return fixed, notes, str(error)
    return fixed, notes, ""
