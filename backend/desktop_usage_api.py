"""The desktop app's "Help improve OpenTakeoff" choice: send an anonymous install ID with the daily update check.

The choice and the ID live in the desktop shell's settings file (``desktop.json``, whose path the shell passes in
``OTP_DESKTOP_SETTINGS``); the shell reads it at every update check. This module is only the page's way to read and
change it. A server that is not run by the desktop shell (a browser install, a hosted tenant) has no such file: the
setting is "not available" and nothing is sent anywhere.

    GET  /api/desktop/usage   -> {available, send_install_id, notice_seen}   (never the ID itself)
    GET  /api/analytics/config -> product-analytics settings for the page (analytics_config.py, the Kentucky AI build only); the
                                  open-source app answers {consent: false, capture: null}: it has no analytics
    POST /api/desktop/usage   {send_install_id?: bool, notice_seen?: bool}   turning it off deletes the ID
    POST /api/app/activity    {event, props?}   one step the person took (app_events.ACTIVITY: a fixed list of names and properties),
                              queued and sent to Kentucky AI while the choice is on; ignored when it is off or outside the desktop app
"""
from __future__ import annotations
import durable

import json
import os
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from deps import require_auth

router = APIRouter()


def _settings_path() -> Path | None:
    value = os.getenv("OTP_DESKTOP_SETTINGS", "").strip()
    return Path(value) if value else None


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(path: Path, data: dict) -> None:
    """Atomic, and keeps every key this module does not own (the shell's workspace, beta channel, last check)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".desktop-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        durable.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def view() -> dict:
    path = _settings_path()
    if path is None:
        return {"available": False, "send_install_id": False, "notice_seen": False}
    data = _load(path)
    return {"available": True, "send_install_id": data.get("send_install_id", True) is not False,
            "notice_seen": bool(data.get("usage_notice_seen"))}


@router.get("/api/analytics/config")
def analytics_config(_: None = Depends(require_auth)) -> dict:
    """Product-analytics settings for the page and whether it may send (analytics_config.py); none in the open-source app."""
    try:
        import analytics_config  # public-build: optional (the Kentucky AI build only)
    except ImportError:
        return {"consent": False, "capture": None}
    return analytics_config.view()


class ActivityBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event: str
    props: dict | None = None


@router.post("/api/app/activity")
def app_activity(body: ActivityBody, _: None = Depends(require_auth)) -> dict:
    """The page reports one step the person took (lib/track.js). Kept only when it is on the fixed list (app_events.ACTIVITY) and
    sending is on; the answer is the same either way, so the page never learns or waits on anything."""
    import app_events
    return {"queued": app_events.activity(body.event, body.props)}


class UsageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    send_install_id: bool | None = None
    notice_seen: bool | None = None


@router.get("/api/desktop/usage")
def get_usage(_: None = Depends(require_auth)) -> dict:
    return view()


@router.post("/api/desktop/usage")
def set_usage(body: UsageBody, _: None = Depends(require_auth)) -> dict:
    path = _settings_path()
    if path is None:
        return view()
    data = _load(path)
    if body.send_install_id is True:
        data.pop("send_install_id", None)          # on is the default: not written out
        data.setdefault("install_id", str(uuid.uuid4()))
    elif body.send_install_id is False:
        data["send_install_id"] = False
        data.pop("install_id", None)               # opting out deletes the ID
        import app_events
        app_events.forget()                        # and the queue of product events not yet sent
    if body.notice_seen is not None:
        if body.notice_seen:
            data["usage_notice_seen"] = True
        else:
            data.pop("usage_notice_seen", None)
    _save(path, data)
    return view()
