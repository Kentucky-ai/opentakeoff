"""Anonymous product events for Kentucky AI's funnel (the platform's ``POST /api/ka/v1/app/events``).

Only in the desktop app, and only while the person leaves *Settings → Account & AI → What OpenTakeoff sends* on: the same choice and
the same random install ID as the daily update check (``desktop.json``: ``send_install_id``, ``install_id``; see
``desktop_usage_api.py``). With it off, or in a browser / server install (no ``OTP_DESKTOP_SETTINGS``), nothing is queued or sent.

What is sent: the install ID (header ``X-OT-Install``), the event name and the UTC day, and, when signed in, the app's usual Kentucky AI
token, so the platform can count the account and company it already knows from that token. Never project names, file names, plan
content, prices or any text. The events (``EVENTS``) are a fixed list (``paywall_shown`` and ``first_paid_result`` also carry which paid feature, indexer | model | assistant, from a fixed list too); ``first_launch`` and ``first_takeoff`` go once per install, the
others at most once a day each (``measured``: a takeoff measurement was saved that day, for weekly retention on the operator board).

Batched and offline-tolerant: ``track`` writes the event to a small queue file next to ``desktop.json`` and a background thread sends
the queue a few seconds later; whatever could not be sent (offline, the platform down, rate limited) stays queued and goes with the
next event or the next start. Events older than 7 days are dropped (the platform would not take them), and the queue keeps at most
``MAX_QUEUE``. Turning the choice off deletes the queue. Never raises into the caller.
"""
from __future__ import annotations

import json
import logging
import os
import re
import uuid
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger(__name__)

EVENTS = ("first_launch", "signed_in", "project_created", "plan_set_indexed", "first_takeoff", "measured", "estimate_exported",
          "assistant_used", "paywall_shown", "first_paid_result")
ONCE = ("first_launch", "first_takeoff")   # once per install, ever
FEATURES = ("indexer", "model", "assistant")   # the paid features paywall_shown / first_paid_result name (a fixed list: no free text)
WITH_FEATURE = ("paywall_shown", "first_paid_result")
QUEUE_NAME = "app-events.json"

# ── Activity: what people do in the app, one event per occurrence (funnels need every step and its time). ────────────────────────
# The same rules as the events above: only while "What OpenTakeoff sends" is on, the same install ID, the same queue file and the
# same Kentucky AI account the token names; sent to the platform (POST /v1/app/activity), which alone holds the analytics key and
# forwards them. The open-source app holds no analytics SDK and no key. Only these names, only these properties, and every value is
# a number, a yes/no, one of a fixed set or a short lower-case code (a tool, a format, a reason): never names, file names, plan
# content, prices typed by the person or any text. The one money figure is ``estimate_total``: an estimate's grand total rounded to
# the nearest $1,000, with a random-looking key (a hash of this install and the project, not reversible to either) so a total that
# changes is counted once; never its lines, unit prices, trades or anything else from it. The platform checks the same list again. Events the platform records itself
# (plan_index_started / _finished, card_form_*, card_added, model_run) are not sent from here, so nothing is counted twice.
INT, NUM, BOOL = "int", "num", "bool"
_CODE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,39}$")
_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,63}$")
BUCKETS = ("0", "1", "2-5", "6-10", "11-25", "26+")
PAGE_BUCKETS = ("0", "1", "2-5", "6-10", "11-25", "26-50", "51-100", "101-250", "251+")   # lib/uploadEvents.js
COUNT_BUCKETS = ("0", "1", "2-5", "6-10", "11-25", "26-100", "100+")                     # lib/capture.js countBucket
PLACE = re.compile(r"^[a-z_]{1,24}$")   # where a card form was opened from (lib/cardFlow.js placeOf), or "elsewhere"
MCP_ACTIONS = ("propose_takeoff", "propose_candidates", "revise_proposal", "correct_accepted_shapes", "count_takeoff", "set_scale",
               "add_condition", "trace_line", "derive_base", "derive_transitions", "other")
TRACE_EVENTS = ("mcp_write_result", "canvas_draw_completed")
ACTIVITY = {
    "mcp_write_result": {"action": MCP_ACTIONS, "kind": ("pencil", "write", "estimate"),
                         "outcome": ("returned", "error", "blocked", "conflict", "awaiting_approval",
                                     "proposed", "replayed", "no_new_shapes")},
    "canvas_draw_completed": {"tool": ("area", "rect", "linear", "surface", "deduct", "deduct-rect"),
                              "corners": COUNT_BUCKETS, "guided": COUNT_BUCKETS, "forced": COUNT_BUCKETS,
                              "vector_snaps": COUNT_BUCKETS, "limited": COUNT_BUCKETS,
                              "max_auto_px": ("none", "up_to_1", "1_to_4", "4_to_10", "over_10")},
    "app_opened": {"days_since_last_open": INT},
    "project_source_chosen": {"source": ("blank", "practice_set", "sample"), "has_files": BOOL},
    # one per upload batch, bucketed (the per-file file_count / page_count are kept for an older app's events)
    "plans_uploaded": {"file_count_bucket": BUCKETS, "page_count_bucket": PAGE_BUCKETS, "file_count": INT, "page_count": INT},
    "sheet_opened": {"sheet_index_bucket": BUCKETS},
    "sheet_open_failed": {"reason_code": ("too_large", "damaged", "password", "network", "timeout", "other"), "attempt": INT, "pages": INT},
    "scale_set": {"method": _CODE, "was_detected": BOOL, "bulk": BOOL, "sheets": INT},
    "condition_created": {"kind": _CODE, "via": _CODE},
    "first_measurement_made": {"tool": _CODE, "kind": _CODE, "seconds_since_project_created": INT},
    "takeoff_tool_used": {"tool": _CODE},
    "takeoff_session_summary": {"measurements": COUNT_BUCKETS, "tools": INT, "sheets": COUNT_BUCKETS},
    "estimate_viewed": {},
    "tab_viewed": {"page": ("project", "settings"), "tab": _CODE},
    "first_measurement_completed": {"tool": _CODE, "seconds_since_project_open": INT},
    "takeoff_undo_burst": {"tool": _CODE, "count": INT},
    "takeoff_quick_delete": {"tool": _CODE},
    "takeoff_tool_thrash": {"tool": _CODE, "switches": INT},
    "quantities_exported": {"format": _CODE},
    "estimate_created": {},
    "estimate_total": {"estimate": _CODE, "total_usd_k": INT},
    "estimate_export_format": {"format": _CODE},
    "setup_step_completed": {"step_id": _CODE},
    "model_run_started": {"model": _MODEL, "sheets": INT, "price_usd": NUM, "free_sheet": BOOL},
    "model_run_finished": {"model": _MODEL, "seconds": INT, "items_found": INT},
    "model_run_failed": {"model": _MODEL, "reason_code": _CODE},
    "ai_suggestions_reviewed": {"kept": INT, "dismissed": INT, "pending": INT},
    "plan_index_failed": {"reason_code": _CODE},
    "assistant_question_asked": {"has_selection": BOOL, "project_has_index": BOOL},
    "assistant_answer_rated": {"rating": _CODE},
    "spend_limit_hit": {"feature": _CODE},
    "card_form_opened": {"from": PLACE},
    "card_form_abandoned": {"from": PLACE},
    "card_added": {"from": PLACE},
    "auto_approve_limit_changed": {"usd": NUM},
    "support_opened": {"from": _CODE},
    "feedback_sent": {"kind": _CODE},
    "marketplace_viewed": {},
    "model_added": {"model": _MODEL},
}
MAX_ACTIVITY = 500
ACTIVITY_BATCH = 100


def clean_activity(event, props) -> dict | None:
    """The event's properties keeping only allowed names with allowed values (others are dropped); None for an unknown event."""
    spec = ACTIVITY.get(event) if isinstance(event, str) else None
    if spec is None:
        return None
    out = {}
    for k, v in (props.items() if isinstance(props, dict) else ()):
        ok = spec.get(k)
        if ok is None:
            continue
        if ok == BOOL:
            if isinstance(v, bool):
                out[k] = v
        elif ok == INT:
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 <= v <= 10_000_000:
                out[k] = int(v)
        elif ok == NUM:
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and -1 <= v <= 1_000_000:
                out[k] = round(float(v), 4)
        elif isinstance(ok, tuple):
            if v in ok:
                out[k] = v
        elif isinstance(v, str) and ok.match(v):
            out[k] = v
    return out
MAX_QUEUE = 200
BATCH = 50
KEEP_DAYS = 7
FLUSH_DELAY_S = 5.0
TIMEOUT_S = 10.0

_lock = threading.Lock()
_flush_lock = threading.Lock()
_timer: threading.Timer | None = None


def _settings_path() -> Path | None:
    value = os.getenv("OTP_DESKTOP_SETTINGS", "").strip()
    return Path(value) if value else None


def install_id() -> str | None:
    """The install ID while the person allows sending it; None otherwise (also outside the desktop app)."""
    path = _settings_path()
    if path is None:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("send_install_id", True) is False:
        return None
    iid = str(data.get("install_id") or "").strip()
    return iid or None


def queue_path() -> Path | None:
    path = _settings_path()
    return path.with_name(QUEUE_NAME) if path is not None else None


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    pending = [e for e in data.get("pending") or [] if isinstance(e, dict) and e.get("event") in EVENTS and isinstance(e.get("day"), str)
               and (e["event"] not in WITH_FEATURE or e.get("feature") in FEATURES)]
    activity = [e for e in data.get("activity") or [] if isinstance(e, dict) and e.get("event") in ACTIVITY and isinstance(e.get("at"), str)
                and isinstance(e.get("id"), str) and isinstance(e.get("props"), dict)]
    return {"pending": pending, "activity": activity, "once": [e for e in data.get("once") or [] if isinstance(e, str) and (e in ONCE or e.startswith("first_paid_result:"))],
            "last": {k: v for k, v in (data.get("last") or {}).items() if isinstance(k, str) and k.split(":")[0] in EVENTS and isinstance(v, str)}}


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def _fresh(pending: list[dict]) -> list[dict]:
    cut = (datetime.now(timezone.utc).date() - timedelta(days=KEEP_DAYS)).isoformat()
    return [e for e in pending if e["day"] >= cut][-MAX_QUEUE:]


def _company() -> str:
    """The Kentucky AI company the person is signed in with ("" when not known): "first" is kept per company."""
    try:
        import kentucky_ai
        return str(((kentucky_ai.me().get("account")) or {}).get("company_id") or "")
    except Exception:  # noqa: BLE001
        return ""


_got: set[str] = set()
_shown: set[str] = set()   # paywall_shown goes once per feature per run of the app


def paywall_shown(feature: str) -> bool:
    """A paid-feature lock / upsell card was shown: once per feature per session."""
    if feature in _shown or feature not in FEATURES:
        return False
    _shown.add(feature)
    return track("paywall_shown", feature)


def first_paid_result(feature: str) -> bool:
    """The company got a result from a paid feature: the first time only, kept on this machine per company (the file next to
    desktop.json). Cheap after the first: one small file read."""
    if feature not in FEATURES:
        return False
    key = f"first_paid_result:{feature}:{_company()}"
    if key in _got:
        return False
    new = track("first_paid_result", feature, once_key=key)
    if key.rsplit(":", 1)[-1]:   # a known company: nothing more to read for this feature this run
        _got.add(key)
    return new


def track(event: str, feature: str | None = None, once_key: str | None = None) -> bool:
    """Queue one event (True when it was new) and send the queue shortly. Nothing at all when sending is off.
    ``feature`` (indexer | model | assistant) rides only paywall_shown and first_paid_result; ``once_key`` makes an event once ever."""
    if event not in EVENTS or (event in WITH_FEATURE) != (feature is not None) or (feature is not None and feature not in FEATURES):
        return False
    try:
        if install_id() is None:
            return False
        path = queue_path()
        day = _today()
        with _lock:
            data = _load(path)
            key = f"{event}:{feature}" if feature else event
            if event in ONCE and event in data["once"]:
                return False
            if once_key and once_key in data["once"]:
                return False
            if not once_key and data["last"].get(key) == day:
                return False
            data["pending"] = _fresh(data["pending"] + [{"event": event, "day": day, **({"feature": feature} if feature else {})}])
            data["last"][key] = day
            if event in ONCE:
                data["once"].append(event)
            if once_key:
                data["once"].append(once_key)
            _save(path, data)
    except Exception:  # noqa: BLE001 - counting never gets in the way of the app
        log.debug("app event %s not queued", event, exc_info=True)
        return False
    flush_soon()
    return True


def activity(event: str, props: dict | None = None) -> bool:
    """Queue one occurrence of an ACTIVITY event (True when queued) and send the queue shortly. Nothing at all when sending is off."""
    clean = clean_activity(event, props or {})
    if clean is None:
        return False
    try:
        if install_id() is None:
            return False
        path = queue_path()
        at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        with _lock:
            data = _load(path)
            data["activity"] = _fresh_activity(data["activity"] + [{"id": uuid.uuid4().hex, "event": event, "at": at, "props": clean}])
            _save(path, data)
    except Exception:  # noqa: BLE001 - counting never gets in the way of the app
        log.debug("app activity %s not queued", event, exc_info=True)
        return False
    flush_soon()
    return True


ESTIMATE_TOTAL_EVERY_S = 15 * 60
_estimate_sent: dict[str, tuple[int, float]] = {}   # estimate key -> (total in $1k, when sent), for this run of the app


def estimate_total(project_id, bid_total) -> bool:
    """An estimate's grand total, rounded to the nearest $1,000, for counting how much is estimated in the app (anonymously).

    Called whenever the live estimate is priced (the canvas polls it while measuring), so it is sent only when the rounded total
    changed and at most once every 15 minutes per estimate. Nothing for an empty estimate or while sending is off."""
    try:
        total = float(bid_total or 0)
    except (TypeError, ValueError):
        return False
    if not project_id or not total > 0 or total != total:
        return False
    iid = install_id()
    if iid is None:
        return False
    import hashlib
    key = hashlib.sha256(f"{iid}:{project_id}".encode()).hexdigest()[:16]
    k = int(round(total / 1000.0))
    now = time.monotonic()
    with _lock:
        last = _estimate_sent.get(key)
        if last is not None and (last[0] == k or now - last[1] < ESTIMATE_TOTAL_EVERY_S):
            return False
        _estimate_sent[key] = (k, now)
    return activity("estimate_total", {"estimate": key, "total_usd_k": k})


def _fresh_activity(items: list[dict]) -> list[dict]:
    cut = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    return [e for e in items if e["at"] >= cut][-MAX_ACTIVITY:]


def flush_soon(delay: float = FLUSH_DELAY_S) -> None:
    """One flush a few seconds from now: events of the same moment go in one request."""
    global _timer
    with _lock:
        if _timer is not None and _timer.is_alive():
            return
        _timer = threading.Timer(delay, _flush_quietly)
        _timer.daemon = True
        _timer.start()


def _flush_quietly() -> None:
    try:
        flush()
    except Exception:  # noqa: BLE001 - the queue stays for the next try
        log.debug("app events not sent", exc_info=True)


def _endpoint(what: str = "events") -> str:
    import kentucky_link
    return f"{kentucky_link.base_url().rstrip('/')}/v1/app/{what}"


def _token() -> str:
    try:
        import kentucky_link
        return kentucky_link.api_key() or ""
    except Exception:  # noqa: BLE001 - signed out or offline: the install alone
        return ""


def _version() -> str:
    """This release (config.VERSION, from the desktop shell), so the platform can tag the events it forwards."""
    import config

    return str(config.VERSION)


def _post(url: str, headers: dict, body: dict):
    import httpx
    return httpx.post(url, headers=headers, json=body, timeout=TIMEOUT_S)


def flush() -> dict:
    """Send what is queued, BATCH at a time: {"sent", "pending", "error"?}. Sent (or refused as malformed) events leave the queue;
    anything else keeps them for the next try."""
    iid = install_id()
    path = queue_path()
    if iid is None or path is None:
        return {"sent": 0, "pending": 0, "off": True}
    if not _flush_lock.acquire(blocking=False):
        return {"sent": 0, "pending": None, "busy": True}
    try:
        sent, error = 0, None
        while True:
            with _lock:
                data = _load(path)
                data["pending"] = _fresh(data["pending"])
                batch = data["pending"][:BATCH]
            if not batch:
                break
            headers = {"X-OT-Install": iid, "X-OT-Version": _version(), "Content-Type": "application/json", "Accept": "application/json"}
            token = _token()
            if token:
                headers["Authorization"] = f"Bearer {token}"
            try:
                r = _post(_endpoint(), headers, {"events": batch})
                status = r.status_code
            except Exception as e:  # noqa: BLE001 - offline, DNS, TLS: try again later
                error = type(e).__name__
                break
            if status == 200 or status == 400:   # taken, or a batch the platform will never take: either way it leaves the queue
                if status == 400:
                    log.info("app events refused by the platform (400); dropped")
                with _lock:
                    data = _load(path)
                    done = {(e["event"], e["day"], e.get("feature")) for e in batch}
                    data["pending"] = [e for e in data["pending"] if (e["event"], e["day"], e.get("feature")) not in done]
                    _save(path, data)
                sent += len(batch) if status == 200 else 0
                if install_id() is None:
                    break
                continue
            error = str(status)
            break
        if error is None:
            sent += _flush_activity(path)
        with _lock:
            left = len(_load(path)["pending"]) if path.exists() else 0
        return {"sent": sent, "pending": left, **({"error": error} if error else {})}
    finally:
        _flush_lock.release()


def _flush_activity(path: Path) -> int:
    """Send the queued activity, ACTIVITY_BATCH at a time (the caller holds the flush lock). A 200 or a 400 takes the batch out of the
    queue; anything else (offline, a platform without the route yet, rate limited) keeps it for the next try. Returns how many went."""
    sent = 0
    while True:
        iid = install_id()
        if iid is None:
            return sent
        with _lock:
            data = _load(path)
            data["activity"] = _fresh_activity(data["activity"])
            # Keep new event schemas separate so a platform on its previous
            # allowlist cannot reject existing events in the same HTTP 400.
            pending = data["activity"]
            batch = [e for e in pending if e["event"] not in TRACE_EVENTS][:ACTIVITY_BATCH]
            if not batch:
                batch = pending[:ACTIVITY_BATCH]
        if not batch:
            return sent
        headers = {"X-OT-Install": iid, "X-OT-Version": _version(), "Content-Type": "application/json", "Accept": "application/json"}
        token = _token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            status = _post(_endpoint("activity"), headers, {"events": batch}).status_code
        except Exception:  # noqa: BLE001 - offline: the queue stays
            return sent
        if status not in (200, 400):
            return sent
        if status == 400:
            log.info("app activity refused by the platform (400); dropped")
        done = {e["id"] for e in batch}
        with _lock:
            data = _load(path)
            data["activity"] = [e for e in data["activity"] if e["id"] not in done]
            _save(path, data)
        sent += len(batch) if status == 200 else 0


def forget() -> None:
    """The person turned sending off: the queue goes with the ID."""
    path = queue_path()
    if path is not None:
        with _lock:
            path.unlink(missing_ok=True)


def on_start() -> None:
    """At every start of the desktop app: the first launch (once per install) and whatever an earlier run could not send."""
    if install_id() is None:
        return
    if not track("first_launch"):
        flush_soon(30.0)


def counts_as(event: str, when=None):
    """A route decorator (under ``@app.get``): the route's answer, then ``track(event)``, when the route returned and ``when(kwargs)``
    (if given) is true. The signature is kept, so FastAPI reads the route's parameters as before."""
    import functools

    def deco(fn):
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            out = fn(*args, **kwargs)
            if when is None or when(kwargs):
                track(event)
            return out
        return inner
    return deco
