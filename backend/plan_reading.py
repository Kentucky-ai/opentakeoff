"""The one gate in front of every automatic read of what a plan SAYS.

Owner rule, drawn on meaning: "ANYTHING THAT READS Plans like tags and room numbers and specs and schedules and notes
… symbol sweep is a manual tool". Paid (the Plan Indexer, a Kentucky AI extension, moving to the service): reading text
or meaning from a project's plan sheets and spec books -- tags, room numbers and names, specs, schedules, notes,
legends, titles and sheet numbers, printed scales, SHX labels, tag/schedule-based door, window and wall reading, and
the automatic takeoffs built on them. Free (in the app, ungated): rendering, thumbnails, page sizes, vector linework,
every manual tool (measure, count, snapping, Symbol Sweep from a seed, line trace, calibrating, renaming sheets),
exports, and importing a company's own cost documents in any format.

``require()`` raises ``kentucky_ai.PaidFeatureLocked("plan_indexer")`` (the API answers 402 ``paid_feature_locked``
and the app shows "Add Plan Indexer"). pdfdoc's text reads of plan sources, the reading sidecar, the plan index and
its saved results call it. ``manual_tool()`` lets a manual tool read what it needs; reader child processes carry the
parent's grant (``child_env``). No local plan reader is behind this gate any more.

Owner 2026-11-24: what the open-source OpenTakeoff app reads for free (page text, search, sheet numbers, the printed
scale, the sheet graph with resolve_tag and find_schedule, room-finish schedules, room numbers, drawn door swings) is
free here too. Without the Plan Indexer it is read by ``os_reading.py`` (the open-source code itself), which never
passes this gate and never reaches a reader behind it.
"""
from __future__ import annotations

import contextlib
import contextvars
import os
import threading
import time

FEATURE = "plan_indexer"
# A reader child process this app started after its own check (reading sidecar, legend reader, analysis workers): the
# parent asked the account, so the child does not ask again.
GRANT_ENV = "OTP_PLAN_READING_GRANTED"
_TTL_S = 10.0
_LOCK = threading.Lock()
_CACHE = {"at": 0.0, "value": False, "signed_in": False}


def _account() -> tuple[bool, bool]:
    import kentucky_ai
    try:
        v = kentucky_ai.me()
    except Exception:  # noqa: BLE001 - an unreadable account reads as locked
        return False, False
    return bool(v["features"].get(FEATURE)), bool(v["signed_in"])


# A manual tool the user drives (Symbol Sweep from their seed, tracing the line they picked): owner rule "symbol sweep is
# a manual tool". Inside ``manual_tool()`` the tool may read what it needs from the sheet (Precise masks label text out
# of the linework) without the Plan Indexer. Never used by a reader that produces plan meaning.
_MANUAL = contextvars.ContextVar("plan_reading_manual_tool", default="")


@contextlib.contextmanager
def manual_tool(name: str):
    token = _MANUAL.set(name)
    try:
        yield
    finally:
        _MANUAL.reset(token)


# The sample project (modules/demo_tour.py) ships the Plan Indexer's result for its plan set: reading what is stored for it
# is not a paid read (plan_indexer_client never sends the sample anywhere, served_reading never queries for it), so a
# request about the sample reads it without the account's Plan Indexer (main.py's _sample_project_reading).
_SAMPLE = contextvars.ContextVar("plan_reading_sample_project", default=False)
SAMPLE_PROJECT_ID = "demo-tour"


@contextlib.contextmanager
def sample_project():
    token = _SAMPLE.set(True)
    try:
        yield
    finally:
        _SAMPLE.reset(token)


def is_sample_request(path: str, project_id: str = "") -> bool:
    """A request about the sample project: its own routes (/api/projects/demo-tour/…) or one naming it as project_id."""
    return f"/projects/{SAMPLE_PROJECT_ID}/" in f"{path}/" or project_id == SAMPLE_PROJECT_ID


def allowed() -> bool:
    if os.environ.get(GRANT_ENV) == "1" or _MANUAL.get() or _SAMPLE.get():
        return True
    now = time.monotonic()
    with _LOCK:
        if now - _CACHE["at"] < _TTL_S:
            return _CACHE["value"]
    value, signed_in = _account()
    with _LOCK:
        _CACHE.update({"at": now, "value": value, "signed_in": signed_in})
    return value


def require() -> None:
    if not allowed():
        import kentucky_ai
        raise kentucky_ai.PaidFeatureLocked(FEATURE, signed_in=_CACHE["signed_in"])


def forget() -> None:
    with _LOCK:
        _CACHE["at"] = 0.0


def child_env(env: dict | None = None) -> dict:
    """The environment for a reader child process: checked here first (raises when locked), then granted."""
    require()
    out = dict(os.environ if env is None else env)
    out[GRANT_ENV] = "1"
    return out
