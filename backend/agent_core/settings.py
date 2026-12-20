"""The company's agent settings: how much one AI-model call may cost before the agent asks the person.

The default is $5 per call or sheet, or $25 with a known card on file (owner, 2026-12-02: "we don't need the agent to check with them before they want to spend a dollar"); a company that
set its own amount keeps it, up to MAX_USD ($25, the ceiling); the company's monthly spend limit on Kentucky AI caps the total. Set it to 0 to have the agent quote and ask every time. Only a person who may add paid features
(``company.can_add_paid`` on the Kentucky AI account, the owner) may change it; every member's agent reads it.
"""
from __future__ import annotations
import durable

import json
import os
import tempfile
from pathlib import Path

MAX_USD = 25.0          # a per-call ceiling the setting cannot exceed
DEFAULT_USD = 5.0       # default without a known card on file


def _path() -> Path:
    import config
    return Path(config.WORKSPACE_DIR) / "agent_settings.json"


def read() -> dict:
    """Report the effective amount that the model launcher and agent enforce."""
    return {"auto_approve_usd_per_call": auto_approve_usd()}


def _clean(v) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    return round(min(max(v, 0.0), MAX_USD), 4) if v == v else 0.0


def auto_approve_usd() -> float:
    """A company override, including zero, takes precedence over the card default."""
    try:
        data = json.loads(_path().read_text())
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError):
        return 0.0  # An unreadable override must not silently increase spending authority.
    if not isinstance(data, dict):
        return 0.0
    if "auto_approve_usd_per_call" in data:
        return _clean(data["auto_approve_usd_per_call"])
    try:
        import ka_account
        if (ka_account.billing_known() or {}).get("card_on_file") is True:
            return MAX_USD
    except Exception:  # noqa: BLE001 - not known: the default
        pass
    return DEFAULT_USD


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
