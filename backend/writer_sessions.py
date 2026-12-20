"""Which browser tab (session) made each annotations write, so a canvas can tell its own server-side writes from another
session's (live test 2026-12-15: the HVAC card's Add to sheet writes the sheet on the server, in batches, for the person
who pressed it; the canvas's next save drew a 409 and said "Synced the latest changes from another session" with only one
session open, and the same writes were announced as work that arrived from elsewhere).

Every request a tab sends carries its session id (frontend authToken.js, ``X-OTP-Session-Id``); a write stamps the rev it
made with it here. The canvas reads the log beside the document (``X-OTP-Writers`` on GET annotations). In memory only:
after a restart nothing is known, and an unknown writer is read as another session, as before."""
from __future__ import annotations

import threading
import uuid
from collections import deque
from contextvars import ContextVar

SESSION: ContextVar[str] = ContextVar("otp_writer_session", default="")
KEEP = 40
_LOG: dict[str, deque] = {}
_LOCK = threading.Lock()


def session_of(header: str | None) -> str:
    """The header's session id, or "" when it is not a UUID (nothing else is ever logged or echoed)."""
    try:
        return str(uuid.UUID(str(header or "").strip())) if header else ""
    except ValueError:
        return ""


def note(project_id: str, rev: int) -> None:
    """The write that made ``rev`` came from this request's session ("" for none: a script, the server itself)."""
    with _LOCK:
        _LOG.setdefault(project_id, deque(maxlen=KEEP)).append((int(rev), SESSION.get()))


def header(project_id: str) -> str:
    """``rev:session`` pairs, oldest first, comma-separated (a write with no session is ``rev:``)."""
    with _LOCK:
        return ",".join(f"{rev}:{sess}" for rev, sess in _LOG.get(project_id) or ())
