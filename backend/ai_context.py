"""Who is spending AI, on what — the headers every gateway call carries.

The control plane's ledger records ``tenant, user, kind, provider, model, …`` per call
(docs/TRIAL-AND-AI-GATEWAY.md). The tenant says ``user`` and ``kind`` with two
request headers:

- ``X-OTP-User``: the display name of the person the work is for (percent-encoded
  UTF-8, so a name outside ASCII survives an HTTP header). ``system`` for background
  work no person started in this context (a parse thread, a nightly job).
- ``X-OTP-Kind``: one of ``assistant | assistant_question | parse | page_read | scale
  | other``, mapped from the ``kind`` the call already logs under (ai_log).

- ``X-OTP-Turn`` (only inside an Assistant turn): the turn's id, so a free question counts once.
- ``X-OTP-Sheet`` (only when the call works one plan sheet): an opaque id for the
  cost-per-sheet report, ``sheet_ref(project, sheet key)``. Never a project or file name.

All come from context variables, so no model call site has to pass them: the request
middleware sets the user (and, for a canvas call that names its sheet with
``X-OT-Sheet``, the sheet), ``ai_log.timed_call`` sets the kind around each call, the
assistant sets the sheet it is working, and the gateway clients (claude.py, llm.py) read
them when the request leaves.
"""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator
from urllib.parse import quote

USER: ContextVar[str] = ContextVar("otp_ai_user", default="")
KIND: ContextVar[str] = ContextVar("otp_ai_kind", default="")
SHEET: ContextVar[str] = ContextVar("otp_ai_sheet", default="")
# The Assistant turn a call belongs to (``X-OTP-Turn``): the platform counts a free Assistant question once per turn, however
# many model calls its tool loop makes (the starter allowance, owner 2026-12-10).
TURN: ContextVar[str] = ContextVar("otp_ai_turn", default="")

CONTRACT_KINDS = ("assistant", "assistant_question", "parse", "page_read", "scale", "other")

# ai_log kinds -> the contract's kinds. Anything unlisted is "other".
_KIND_MAP = {
    "assistant": "assistant",
    "assistant_question": "assistant_question",
    "extract": "parse", "crossref": "parse", "final_parse": "parse", "triage": "parse",
    "attachment": "parse",
    "library_import": "library_import",
    "schedule_read": "page_read", "page_read": "page_read",
    "scale_read": "scale", "scale": "scale",
}


def contract_kind(kind: str) -> str:
    return _KIND_MAP.get(kind or "", "other")


def header_user(name: str) -> str:
    return quote((name or "").strip()[:120], safe=" .-_'@") or "system"


def ledger_user(name: str) -> str:
    """The key the control plane files this person's spend and allowance under (its
    ``user_of``: the header value, stripped, at most 120 characters)."""
    return header_user(name).strip()[:120] or "unknown"


def sheet_ref(project_id: str, sheet_key: str) -> str:
    """The X-OTP-Sheet id of one sheet of one project: 8 hex of the project, a dash, 12 hex
    of project + sheet key. Stable (the same sheet always gets the same id), short, and
    carries no project or file name (project ids are slugs of the project's name). ``""``
    without both parts."""
    project_id, sheet_key = str(project_id or ""), str(sheet_key or "")
    if not project_id or not sheet_key:
        return ""
    project = hashlib.sha256(b"otp-project\0" + project_id.encode()).hexdigest()[:8]
    sheet = hashlib.sha256(b"otp-sheet\0" + project_id.encode() + b"\0" + sheet_key.encode()).hexdigest()[:12]
    return f"{project}-{sheet}"


def headers() -> dict[str, str]:
    """The headers for the call being made in this context."""
    out = {"X-OTP-User": header_user(USER.get()), "X-OTP-Kind": contract_kind(KIND.get())}
    if SHEET.get():
        out["X-OTP-Sheet"] = SHEET.get()
    if TURN.get():
        out["X-OTP-Turn"] = TURN.get()
    return out


def stamp_request(request) -> None:
    """httpx request event hook (the gateway Anthropic client): add the headers.
    A header a caller set explicitly (``extra_headers``) wins."""
    for k, v in headers().items():
        if k not in request.headers:
            request.headers[k] = v


@contextmanager
def acting(user: str | None = None, kind: str | None = None, sheet: str | None = None) -> Iterator[None]:
    """Set the user, kind and/or sheet (a ``sheet_ref`` id, ``""`` for none) for the calls
    made inside the block."""
    tokens = []
    if user is not None:
        tokens.append((USER, USER.set(user)))
    if kind is not None:
        tokens.append((KIND, KIND.set(kind)))
    if sheet is not None:
        tokens.append((SHEET, SHEET.set(sheet)))
    try:
        yield
    finally:
        for var, tok in reversed(tokens):
            var.reset(tok)
