"""The attributed operation model and its pure field helpers.

The engine that applies a batch under a project row lock (Postgres, Team workspaces) is collab.team.engine, in the
private repository only."""
from __future__ import annotations

import copy
import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field



class Op(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    id: str = Field(min_length=1, max_length=256)
    op: Literal["create", "update", "delete", "move", "accept", "reject", "propose"]
    fields: dict[str, Any] = Field(default_factory=dict)
    unset: list[str] = Field(default_factory=list)
    order_key: str | None = Field(default=None, max_length=256)
    client_op_id: str | None = Field(default=None, min_length=1, max_length=256)
    group_id: str | None = Field(default=None, max_length=256)


def _financial(field: str, value: Any = None) -> bool:
    from modules.estimator_guide.pipeline import _financial_field

    return _financial_field(field) or field.endswith("_count") or field.rsplit(".", 1)[-1] in (
        "pct", "verts_norm", "points", "units_per_px", "container_rounding_mode", "recipe_pricing", "pattern_waste"
    ) or (isinstance(value, dict) and any(_financial(key, item) for key, item in value.items())) or (
        isinstance(value, list) and any(_financial(field, item) for item in value))


def _field(change: Op, field: str) -> str:
    if change.kind == "model_setting":
        return change.id if field == "value" else field.removeprefix("value.")
    return field


def _get(data: dict, field: str):
    value = data
    for key in field.split("."):
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return value


def _set(data: dict, field: str, value: Any) -> None:
    keys = field.split(".")
    for key in keys[:-1]:
        if not isinstance(data.get(key), dict):
            data[key] = {}
        data = data[key]
    data[keys[-1]] = copy.deepcopy(value)


def _unset(data: dict, field: str) -> None:
    keys = field.split(".")
    for key in keys[:-1]:
        if not isinstance(data.get(key), dict):
            return
        data = data[key]
    data.pop(keys[-1], None)


def _exists(data: dict, field: str) -> bool:
    keys = field.split(".")
    for key in keys[:-1]:
        if not isinstance(data.get(key), dict):
            return False
        data = data[key]
    return keys[-1] in data


def _equal(left, right) -> bool:
    if left == right:
        return True
    if isinstance(left, bool) or isinstance(right, bool):
        return False
    try:
        return math.isfinite(float(left)) and float(left) == float(right)
    except (TypeError, ValueError, OverflowError):
        return False


def _event(row: dict) -> dict:
    return {**row, "ts": row["ts"].isoformat()}
