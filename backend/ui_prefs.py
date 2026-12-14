"""Small per-person interface choices kept on disk, beside the workspace.

The desktop app's page lives at http://127.0.0.1:<port>; browser storage belongs to that exact address, so a choice
kept only in localStorage ("Hide the tour and sample project") was lost whenever the port changed and the sample came
back. These choices are now also kept here, per person, and the page reads them back on start (lib/uiPrefs.js).
Only the keys listed in ALLOWED are kept: never tokens or anything secret."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

ALLOWED = {"otp:hide-tour", "spline_tour_seen"}
MAX_VALUE = 200
_lock = threading.Lock()


def _path() -> Path:
    import config
    return Path(config.WORKSPACE_DIR) / "ui_prefs.json"


def _read_all() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get(person: str) -> dict:
    mine = _read_all().get(person or "") or {}
    return {k: v for k, v in mine.items() if k in ALLOWED and isinstance(v, str)}


def set_many(person: str, values: dict) -> dict:
    """Set (a string) or clear (None) each allowed key; anything else is ignored."""
    with _lock:
        data = _read_all()
        mine = dict(data.get(person or "") or {})
        for k, v in (values or {}).items():
            if k not in ALLOWED:
                continue
            if v is None:
                mine.pop(k, None)
            elif isinstance(v, str) and len(v) <= MAX_VALUE:
                mine[k] = v
        data[person or ""] = mine
        p = _path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, p)
    return get(person)


def sample_hidden(person: str) -> bool:
    return get(person).get("otp:hide-tour") == "1"
