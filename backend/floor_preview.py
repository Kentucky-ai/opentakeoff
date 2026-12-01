"""The floor model's rooms, shown on the canvas the moment they come back. A floor takeoff then spends minutes on a dense
sheet checking finishes, splitting merged rooms and proposing (live 2026-10-26, Kentucky AI team, Office Building A161A: the
model answered in 38 s, the canvas showed 0 shapes for 2+ minutes and the person could not tell anything was happening).
In memory only: a preview is what the model saw, never a quantity; the takeoff's own proposals replace it."""
from __future__ import annotations

import threading
import time

TTL_S = 15 * 60
MAX_ROOMS = 400

_LOCK = threading.Lock()
_PREVIEWS: dict = {}      # project_id -> {"sheet_id", "rooms": [[[x, y], ...]], "at"}


def put(project_id: str, sheet_id: str, rings) -> None:
    rooms = [[[round(float(x), 5), round(float(y), 5)] for x, y in ring]
             for ring in rings or [] if isinstance(ring, (list, tuple)) and len(ring) >= 3][:MAX_ROOMS]
    if not rooms:
        return
    with _LOCK:
        _PREVIEWS[project_id] = {"sheet_id": sheet_id, "rooms": rooms, "at": time.time()}


def has(project_id: str, sheet_id: str) -> bool:
    with _LOCK:
        p = _PREVIEWS.get(project_id)
    return bool(p and p["sheet_id"] == sheet_id and time.time() - p["at"] < TTL_S)


def get(project_id: str) -> dict | None:
    with _LOCK:
        p = _PREVIEWS.get(project_id)
        if p and time.time() - p["at"] >= TTL_S:
            _PREVIEWS.pop(project_id, None)
            p = None
    return {"sheet_id": p["sheet_id"], "rooms": p["rooms"], "age_s": round(time.time() - p["at"], 1)} if p else None


def clear(project_id: str) -> None:
    with _LOCK:
        _PREVIEWS.pop(project_id, None)
