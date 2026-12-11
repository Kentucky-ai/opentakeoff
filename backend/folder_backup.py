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
import local_mode
from deps import current_user, require_auth

log = logging.getLogger("spline.folder_backup")
router = APIRouter()

NIGHTLY_HOUR = 2
TICK_S = 600
PREFIX = "OpenTakeoff-backup-"
_lock = threading.Lock()
_run_lock = threading.Lock()
_paused_logged_folder: str | None = None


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


def _destination(value: str) -> Path:
    folder = Path(value).expanduser().resolve()
    if not folder.is_dir():
        raise ValueError(f"The folder {folder} isn't there (a drive not plugged in, or moved).")
    for root in (config.STATIC_DIR, config.WORKSPACE_DIR):
        root = Path(root).resolve()
        if root.is_dir() and any(parent.samefile(root) for parent in (folder, *folder.parents)):
            raise ValueError("Choose a backup folder outside the workspace and the public web files.")
    return folder


def _needs_approval(state: dict) -> bool:
    return bool(state.get("folder")) and not local_mode.enabled() and state.get("manager_approved") is not True


def _record_result(state: dict, **updates) -> None:
    with _lock:
        current = load()
        if current.get("folder") == state.get("folder"):
            _save({**current, **updates})


def run(reason: str = "manual") -> dict:
    """Write one backup into the chosen folder and keep the newest ``keep``. Never raises: the outcome is recorded."""
    global _paused_logged_folder
    state = load()
    if not state.get("folder"):
        _paused_logged_folder = None
        return {"ok": False, "error": "Choose a folder first."}
    if _needs_approval(state):
        if _paused_logged_folder != state["folder"]:
            _paused_logged_folder = state["folder"]
            log.warning("folder backup paused until a company manager re-saves the backup folder in Settings")
        return {"ok": False, "error": "A manager must save the backup folder again before backups can run."}
    _paused_logged_folder = None
    if not _run_lock.acquire(blocking=False):
        return {"ok": False, "error": "A backup is already running."}
    try:
        import workspace_export
        folder = _destination(state["folder"])
        dest = folder / f"{PREFIX}{workspace_export.filename().removeprefix('opentakeoff-workspace-')}"
        workspace_export.export_to_file(dest)
        keep = max(1, int(state.get("keep") or 7))
        mine = sorted((p for p in folder.glob(f"{PREFIX}*.zip")), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in mine[keep:]:
            try:
                old.unlink()
            except OSError:
                pass
        _record_result(state, last_ok=datetime.now().isoformat(timespec="seconds"), last_error="", last_file=dest.name, last_reason=reason)
        return {"ok": True, "file": str(dest)}
    except Exception as exc:  # noqa: BLE001 - recorded and shown in Settings; retried next tick
        _record_result(state, last_error=str(exc)[:300], last_error_at=datetime.now().isoformat(timespec="seconds"))
        log.warning("folder backup failed: %s", exc)
        return {"ok": False, "error": str(exc)[:300]}
    finally:
        _run_lock.release()


def tick(now: datetime | None = None) -> str:
    global _paused_logged_folder
    state = load()
    if not state.get("folder"):
        _paused_logged_folder = None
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
    if u.get("role") != "precon_manager":
        raise HTTPException(403, "Only a company manager can manage folder backups.")
    return u


class FolderBody(BaseModel):
    folder: str = Field("", max_length=1000)
    keep: int = Field(7, ge=1, le=90)


@router.get("/api/folder-backup")
def get_status(request: Request, _: None = Depends(require_auth)) -> dict:
    _admin(request)
    s = load()
    approval_message = "A manager must save this folder again to resume backups." if _needs_approval(s) else ""
    return {"folder": s.get("folder", ""), "keep": s.get("keep", 7), "last_ok": s.get("last_ok"),
            "last_error": approval_message or s.get("last_error", ""), "last_file": s.get("last_file", ""),
            "next_due": next_due(s).isoformat(timespec="minutes") if s.get("folder") else None, "running": _run_lock.locked()}


@router.put("/api/folder-backup")
def put_settings(body: FolderBody, request: Request, _: None = Depends(require_auth)) -> dict:
    global _paused_logged_folder
    _admin(request)
    folder = body.folder.strip()
    if folder:
        try:
            folder = str(_destination(folder))
        except (OSError, RuntimeError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from None
    with _lock:
        s = load()
        s.update(folder=folder, keep=body.keep, manager_approved=True, last_error="")
        _save(s)
        _paused_logged_folder = None
    return get_status(request)


@router.post("/api/folder-backup/run")
def run_now(request: Request, _: None = Depends(require_auth)) -> dict:
    _admin(request)
    out = run("manual")
    if not out.get("ok"):
        raise HTTPException(409, out.get("error") or "The backup did not run.")
    return out
