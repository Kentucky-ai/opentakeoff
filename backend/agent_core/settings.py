"""The company's agent settings: how much one AI-model call may cost before the agent asks the person.

``auto_approve_usd_per_call`` defaults to $0 (always quote and ask). Only a person who may add paid features
(``company.can_add_paid`` on the Kentucky AI account, the owner) may change it; every member's agent reads it.
"""
from __future__ import annotations
import durable

import json
import os
import tempfile
from pathlib import Path

MAX_USD = 25.0          # a per-call ceiling the setting cannot exceed


def _path() -> Path:
    import config
    return Path(config.WORKSPACE_DIR) / "agent_settings.json"


def read() -> dict:
    try:
        data = json.loads(_path().read_text())
    except (OSError, ValueError):
        data = {}
    return {"auto_approve_usd_per_call": _clean(data.get("auto_approve_usd_per_call", 0))}


def _clean(v) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    return round(min(max(v, 0.0), MAX_USD), 4) if v == v else 0.0


def auto_approve_usd() -> float:
    return read()["auto_approve_usd_per_call"]


def write(auto_approve_usd_per_call) -> dict:
    data = {"auto_approve_usd_per_call": _clean(auto_approve_usd_per_call)}
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix="agent-settings-")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        durable.replace(tmp, p)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return data
