"""Back up to my own folder: the free, self-hosted backup (owner 2026-11-21: "people can host it themselves or they can pay
the fee that allows us to host it and have storage").

The same zip as "Download everything" (workspace_export.export_to_file), written nightly to a folder the person picks —
a Dropbox / OneDrive / iCloud folder, a NAS share, an external drive — keeping the newest ``keep`` copies. Nothing leaves
the computer through Kentucky AI and it costs nobody anything; the hosted copy is Cloud Backup, a Marketplace item.

    GET  /api/folder-backup            {folder, keep, last_ok, last_error, last_file, next_due}
    PUT  /api/folder-backup {folder, keep}
    POST /api/folder-backup/run        back up now
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

import config
from deps import current_user, require_auth

log = logging.getLogger("spline.folder_backup")
router = APIRouter()

NIGHTLY_HOUR = 2
TICK_S = 600
PREFIX = "OpenTakeoff-backup-"
_lock = threading.Lock()
_running = threading.Event()


def _state_path() -> Path:
    return Path(config.WORKSPACE_DIR) / "folder_backup.json"


def load() -> dict:
    try:
        d = json.loads(_state_path().read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d: dict) -> None:
    p = _state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=2))
    tmp.replace(p)


def next_due(state: dict, now: datetime | None = None) -> datetime:
    now = now or datetime.now()
    boundary = now.replace(hour=NIGHTLY_HOUR, minute=0, second=0, microsecond=0)
    if now < boundary:
        boundary -= timedelta(days=1)
    last = state.get("last_ok")
    if last:
        try:
            if datetime.fromisoformat(last) >= boundary:
                return boundary + timedelta(days=1)
        except ValueError:
            pass
    return boundary


def run(reason: str = "manual") -> dict:
    """Write one backup into the chosen folder and keep the newest ``keep``. Never raises: the outcome is recorded."""
    state = load()
    folder = Path(state.get("folder") or "").expanduser()
    if not state.get("folder"):
        return {"ok": False, "error": "Choose a folder first."}
    if _running.is_set():
        return {"ok": False, "error": "A backup is already running."}
    _running.set()
    try:
        import workspace_export
        if not folder.is_dir():
            raise OSError(f"The folder {folder} isn't there (a drive not plugged in, or moved).")
        dest = folder / f"{PREFIX}{workspace_export.filename().removeprefix('opentakeoff-workspace-')}"
        workspace_export.export_to_file(dest)
        keep = max(1, int(state.get("keep") or 7))
        mine = sorted((p for p in folder.glob(f"{PREFIX}*.zip")), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in mine[keep:]:
            try:
                old.unlink()
            except OSError:
                pass
        state.update(last_ok=datetime.now().isoformat(timespec="seconds"), last_error="", last_file=dest.name, last_reason=reason)
        _save(state)
        return {"ok": True, "file": str(dest)}
    except Exception as exc:  # noqa: BLE001 - recorded and shown in Settings; retried next tick
        state.update(last_error=str(exc)[:300], last_error_at=datetime.now().isoformat(timespec="seconds"))
        _save(state)
        log.warning("folder backup failed: %s", exc)
        return {"ok": False, "error": str(exc)[:300]}
    finally:
        _running.clear()


def tick(now: datetime | None = None) -> str:
    state = load()
    if not state.get("folder"):
        return "off"
    if (now or datetime.now()) >= next_due(state, now):
        return "ok" if run("nightly").get("ok") else "failed"
    return "idle"


def start_scheduler() -> None:
    def loop():
        while True:
            try:
                tick()
            except Exception:  # noqa: BLE001
                log.exception("folder backup tick failed")
            time.sleep(TICK_S)
    threading.Thread(target=loop, name="folder-backup-scheduler", daemon=True).start()


def _admin(request: Request) -> dict:
    u = current_user(request)
    if u.get("role") in ("agent", "service"):
        raise HTTPException(403, "A person sets up backups")
    return u


class FolderBody(BaseModel):
    folder: str = Field("", max_length=1000)
    keep: int = Field(7, ge=1, le=90)


@router.get("/api/folder-backup")
def get_status(request: Request, _: None = Depends(require_auth)) -> dict:
    _admin(request)
    s = load()
    return {"folder": s.get("folder", ""), "keep": s.get("keep", 7), "last_ok": s.get("last_ok"),
            "last_error": s.get("last_error", ""), "last_file": s.get("last_file", ""),
            "next_due": next_due(s).isoformat(timespec="minutes") if s.get("folder") else None, "running": _running.is_set()}


@router.put("/api/folder-backup")
def put_settings(body: FolderBody, request: Request, _: None = Depends(require_auth)) -> dict:
    _admin(request)
    folder = body.folder.strip()
    if folder and not Path(folder).expanduser().is_dir():
        raise HTTPException(422, f"There is no folder at {folder}. Pick an existing folder (Dropbox, OneDrive, a drive).")
    with _lock:
        s = load()
        s.update(folder=folder, keep=body.keep)
        _save(s)
    return get_status(request)


@router.post("/api/folder-backup/run")
def run_now(request: Request, _: None = Depends(require_auth)) -> dict:
    _admin(request)
    out = run("manual")
    if not out.get("ok"):
        raise HTTPException(409, out.get("error") or "The backup did not run.")
    return out
