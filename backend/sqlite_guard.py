"""A workspace database that is not a database (a disk fault, a half-synced cloud folder, a stray write) used to fail every
query for ever: the background-job poller logged the same traceback each cycle, the Inbox answered "internal error", and
nothing told the person. The file is set aside once, under a name that says so, the app starts a fresh one, and a notice
says what happened and where the old file is. Nothing is deleted.

``ensure_sound(path, what=..., consequence=...)`` is called before a connection to a workspace database is opened: it costs
one ``PRAGMA quick_check`` the first time a path is used in this process and nothing after."""
from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("spline.sqlite_guard")
_LOCK = threading.Lock()
_CHECKED: set[str] = set()
_KNOWN: dict[str, tuple[Path, str, str]] = {}   # every database this process has opened through ensure_sound
_SIDE_FILES = ("-wal", "-shm", "-journal")


def is_damaged(exc: BaseException) -> bool:
    """sqlite's words for "this file is not usable as a database" (as opposed to busy, read-only or full, which are not damage)."""
    text = str(exc).lower()
    return isinstance(exc, sqlite3.DatabaseError) and any(w in text for w in ("not a database", "malformed", "disk image", "corrupt"))


def _probe(path: Path) -> bool:
    """True when the file opens and its pages check out; False when it is damaged. Other failures (locked, no permission, a
    full disk) are not damage and are left to the caller's own error handling."""
    try:
        conn = sqlite3.connect(path, timeout=5)
    except sqlite3.DatabaseError as exc:
        return not is_damaged(exc)
    try:
        row = conn.execute("PRAGMA quick_check(1)").fetchone()
        return bool(row) and str(row[0]).lower() == "ok"
    except sqlite3.DatabaseError as exc:
        return not is_damaged(exc)
    finally:
        conn.close()


def ensure_sound(path: Path, *, what: str, consequence: str = "") -> bool:
    """Set the database at ``path`` aside when it is damaged. Returns True when it was set aside (the caller's next connect
    creates a fresh one). Never raises: a failure here leaves the caller to meet the original error."""
    key = str(path)
    _KNOWN[key] = (path, what, consequence)
    if key in _CHECKED:
        return False
    with _LOCK:
        if key in _CHECKED:
            return False
        try:
            if not path.exists() or path.stat().st_size == 0 or _probe(path):
                _CHECKED.add(key)
                return False
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
            kept = path.with_name(f"{path.name}.damaged-{stamp}")
            path.replace(kept)
            for suffix in _SIDE_FILES:
                side = path.with_name(path.name + suffix)
                if side.exists():
                    side.replace(kept.with_name(kept.name + suffix))
            _CHECKED.add(key)
        except OSError:
            log.warning("could not check or set aside %s", path, exc_info=True)
            return False
    log.error("%s (%s) was damaged; set aside as %s and started a new one", what, path.name, kept.name)
    try:
        import announcements
        announcements.add(
            item_id=f"database-damaged-{path.name}-{stamp}", title=f"{what} was damaged",
            body=f"OpenTakeoff's {what.lower()} could not be read (the file is damaged), so it was set aside as {kept.name} "
                 f"in {path.parent} and a new one was started. {consequence} Nothing else was changed or deleted.".replace("  ", " "),
            by="OpenTakeoff")
    except Exception:   # noqa: BLE001 - the notice is a courtesy
        log.warning("could not post the damaged-database notice for %s", path, exc_info=True)
    return True


def forget() -> None:
    """Tests: check every path again."""
    with _LOCK:
        _CHECKED.clear()


def handle(exc: BaseException) -> bool:
    """A database error met while the app was running (not at first use). When it is sqlite's "this file is damaged" the
    databases this process knows are checked again and any damaged one is set aside, so the next connection opens a fresh
    file without a restart. Returns True when something was set aside. Call from an ``except`` that would otherwise only log."""
    if not is_damaged(exc):
        return False
    with _LOCK:
        known = list(_KNOWN.values())
        _CHECKED.clear()
    changed = False
    for path, what, consequence in known:
        changed = ensure_sound(path, what=what, consequence=consequence) or changed
    return changed
