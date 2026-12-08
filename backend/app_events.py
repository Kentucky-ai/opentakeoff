"""Anonymous product events for Kentucky AI's funnel (the platform's ``POST /api/ka/v1/app/events``).

Only in the desktop app, and only while the person leaves *Settings → Account & AI → What OpenTakeoff sends* on: the same choice and
the same random install ID as the daily update check (``desktop.json``: ``send_install_id``, ``install_id``; see
``desktop_usage_api.py``). With it off, or in a browser / server install (no ``OTP_DESKTOP_SETTINGS``), nothing is queued or sent.

What is sent: the install ID (header ``X-OT-Install``), the event name and the UTC day, and, when signed in, the app's usual Kentucky AI
token, so the platform can count the account and company it already knows from that token. Never project names, file names, plan
content, prices or any text. The events (``EVENTS``) are a fixed list (``paywall_shown`` and ``first_paid_result`` also carry which paid feature, indexer | model | assistant, from a fixed list too); ``first_launch`` and ``first_takeoff`` go once per install, the
others at most once a day each.

Batched and offline-tolerant: ``track`` writes the event to a small queue file next to ``desktop.json`` and a background thread sends
the queue a few seconds later; whatever could not be sent (offline, the platform down, rate limited) stays queued and goes with the
next event or the next start. Events older than 7 days are dropped (the platform would not take them), and the queue keeps at most
``MAX_QUEUE``. Turning the choice off deletes the queue. Never raises into the caller.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger(__name__)

EVENTS = ("first_launch", "signed_in", "project_created", "plan_set_indexed", "first_takeoff", "estimate_exported", "assistant_used",
          "paywall_shown", "first_paid_result")
ONCE = ("first_launch", "first_takeoff")   # once per install, ever
FEATURES = ("indexer", "model", "assistant")   # the paid features paywall_shown / first_paid_result name (a fixed list: no free text)
WITH_FEATURE = ("paywall_shown", "first_paid_result")
QUEUE_NAME = "app-events.json"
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
    return {"pending": pending, "once": [e for e in data.get("once") or [] if isinstance(e, str) and (e in ONCE or e.startswith("first_paid_result:"))],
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


def _endpoint() -> str:
    import kentucky_link
    return f"{kentucky_link.base_url().rstrip('/')}/v1/app/events"


def _token() -> str:
    try:
        import kentucky_link
        return kentucky_link.api_key() or ""
    except Exception:  # noqa: BLE001 - signed out or offline: the install alone
        return ""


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
            headers = {"X-OT-Install": iid, "Content-Type": "application/json", "Accept": "application/json"}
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
        with _lock:
            left = len(_load(path)["pending"]) if path.exists() else 0
        return {"sent": sent, "pending": left, **({"error": error} if error else {})}
    finally:
        _flush_lock.release()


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
