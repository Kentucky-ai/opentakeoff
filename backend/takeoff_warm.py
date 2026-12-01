"""What the cover sheet states (title_block.from_plans), read once a set is indexed so every turn's project block and
read_project_info answer without opening the PDFs.

The door takeoff used to be worked out here too, with the electrical takeoff (minutes of symbol matching after every
index, competing with the person's own takeoff: live 2026-10-27, Office Building A161A). The door takeoff runs when someone asks;
the electrical takeoff is gone (2026-10-29): electrical devices are counted with the symbol sweep like every trade.
"""
from __future__ import annotations

import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import store

log = logging.getLogger("spline")
# one at a time: a warm-up is CPU the person's own requests also need
_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="otp-takeoff-warm")
_GUARD = threading.Lock()
_QUEUED: set[str] = set()
MAX_QUEUED = 8


def enabled() -> bool:
    """The process-wide switch (tests and scripts set OTP_TAKEOFF_WARM=0)."""
    return os.getenv("OTP_TAKEOFF_WARM", "1").strip().lower() not in ("0", "false", "no", "off")


def _job(project_id: str) -> None:
    try:
        for name, fn in (("project_info", _project_info),):
            if store.get_project(project_id) is None:
                return    # deleted meanwhile
            try:
                out = fn(project_id)
                log.info("takeoff warm-up %s for %s: %s", name, project_id, out)
            except Exception:   # noqa: BLE001 - the person's own ask runs it, as before
                log.warning("takeoff warm-up %s failed for %s", name, project_id, exc_info=True)
    finally:
        with _GUARD:
            _QUEUED.discard(project_id)


def _project_info(project_id: str) -> dict:
    """What the cover states (title_block.from_plans), kept first: a second, not minutes, and every turn's project block
    and read_project_info read it after."""
    import title_block
    got = title_block.from_plans(store.PROJECTS_DIR / project_id)
    return {"state": "kept", "directory": len(got.get("directory") or [])}


def on_index_ready(project_id: str) -> bool:
    """plan_index.build calls this after a pass that (re)built the sheet graph. Never raises, never waits."""
    try:
        if not enabled() or not store.is_safe_id(project_id):
            return False
        with _GUARD:
            if project_id in _QUEUED or len(_QUEUED) >= MAX_QUEUED:
                return False
            _QUEUED.add(project_id)
        _POOL.submit(_job, project_id)
        return True
    except Exception:   # noqa: BLE001 - the index pass never fails because of this
        with _GUARD:
            _QUEUED.discard(project_id)
        log.warning("takeoff warm-up not queued for %s", project_id, exc_info=True)
        return False
