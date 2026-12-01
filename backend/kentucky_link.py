"""The link to the company's Kentucky AI account: which extensions it added.

Paid features of this app run on Kentucky AI and are switched on by the company's account there, not by anything in this
code. The app asks ``GET /v1/models`` which extensions the company added (``kind: "extension"``) and which models it
has, with the signed-in Kentucky AI account's access token (ka_account.py). That is the app's only credential: the app
takes no API key (a Marketplace API key is for calling Kentucky AI from other software, not from this app).

Extensions read today: the Plan Indexer (``plan-indexer``), which turns the Schedules panel on, and Teams (``teams``).
No credential, a refused one or an extension not added all read as "off".

Freshness: answers are kept briefly so one page load does not ask many times, and the app asks again whenever its window
regains focus and right after a Marketplace change (``refresh()``, ``POST /api/kentucky/refresh``) — there is no
five-minute wait for an add to show. When Kentucky AI cannot be reached the last good answer keeps serving: for a
signed-in account for as long as the outage lasts (the account remembers it, encrypted), for a key for 15 minutes.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request

DEFAULT_BASE = "https://app.kentucky-ai.com/api/ka"
FRESH_S = int(os.getenv("KENTUCKY_AI_CACHE_S", "60"))   # dedupes a page load's requests; focus and Marketplace force a refresh
FORCE_MIN_S = 2.0      # a burst of focus events asks once
STALE_S = 15 * 60      # an outage keeps a key's last good answer this long
TIMEOUT_S = 6

_lock = threading.Lock()
_cache: dict = {}    # credential identity -> (fetched_at, extension ids, rows)
_teams_seen: dict | None = None   # Teams' seats, from the last answer
_rows_seen: list = []             # every row of the last answer (the Marketplace reads models and usage from it)
_last_force = 0.0
# run on every refresh() (window focus, a Marketplace change): what a paid add-on cached from the platform about itself drops,
# so the next look asks afresh (Cloud Backup's "Back up now" was accepted for a minute after the add-on was removed)
_on_refresh: list = []


def base_url() -> str:
    explicit = os.getenv("KENTUCKY_AI_API_BASE")
    if explicit:
        return explicit.rstrip("/")
    platform = os.getenv("KENTUCKY_AI_URL")     # the same platform the account signs in to (ka_account.platform_url)
    return f"{platform.rstrip('/')}/api/ka" if platform else DEFAULT_BASE


def _account():
    try:
        import ka_account
        return ka_account
    except Exception:  # noqa: BLE001
        return None


def credential() -> tuple[str, str]:
    """(token, source) with source "account" | "" ("account_offline" when signed in but the token could not be
    refreshed: the caller serves the account's remembered answer). The sign-in token is the only credential."""
    acct = _account()
    if acct is not None and acct.signed_in():
        try:
            token = acct.access_token()
        except acct.AccountError as e:
            if e.code == "offline":
                return "", "account_offline"
            token = ""
        if token:
            return token, "account"
    return "", ""


def api_key() -> str:
    return credential()[0]


def key_from_env() -> bool:
    """No key comes from the environment (kept for callers that ask): always False."""
    return False


class LinkError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def fetch_models(key: str) -> list[dict]:
    """Every row of ``GET /v1/models`` for the key's company (raises LinkError)."""
    req = urllib.request.Request(f"{base_url()}/v1/models", headers={"Authorization": f"Bearer {key}", "Accept": "application/json",
                                                                     "User-Agent": "opentakeoff-premium"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            body = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            try:
                body = json.loads(e.read() or b"{}")
            except (ValueError, OSError):
                body = {}
            acct = _account()
            if acct is not None and acct.expired_token(e.code, body):
                raise LinkError("expired", "The Kentucky AI access token expired.") from None
            raise LinkError("key_refused", "Kentucky AI refused this API key.") from None
        raise LinkError("unreachable", f"Kentucky AI answered {e.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise LinkError("unreachable", "Kentucky AI could not be reached.") from None
    rows = body.get("data") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        raise LinkError("unreachable", "Kentucky AI sent an answer this app does not understand.")
    return [r for r in rows if isinstance(r, dict)]


def _teams_of(rows: list[dict]) -> dict | None:
    team = next((r for r in rows if r.get("id") == "teams" and r.get("kind") == "extension"), None)
    return {"seats": int(team.get("seats") or 0), "company_id": str(team.get("company_id") or "")} if team else None


def fetch_extensions(key: str) -> set[str]:
    """The ids of the extensions the key's company added (raises LinkError)."""
    global _teams_seen, _rows_seen
    rows = fetch_models(key)
    _teams_seen = _teams_of(rows)
    _rows_seen = rows
    return {str(r.get("id")) for r in rows if r.get("kind") == "extension"}


def _fingerprint(key: str) -> str:
    import hashlib
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _from_account_memory() -> dict | None:
    global _teams_seen, _rows_seen
    acct = _account()
    memo = acct.last_link() if acct is not None else None
    if not memo:
        return None
    _rows_seen = list(memo.get("rows") or [])
    _teams_seen = _teams_of(_rows_seen)
    return {"connected": True, "extensions": sorted(memo.get("extensions") or []), "error": None, "offline": True}


def extensions(force: bool = False) -> dict:
    """``{"connected", "extensions": [...], "error", "source"}`` for the current credential, cached briefly."""
    global _teams_seen, _rows_seen
    key, source = credential()
    if source == "account_offline":
        return {**(_from_account_memory() or {"connected": True, "extensions": [], "error": "unreachable"}), "source": "account"}
    if not key:
        return {"connected": False, "extensions": [], "error": None, "source": ""}
    ident = "account" if source == "account" else _fingerprint(key)
    now = time.time()
    with _lock:
        hit = _cache.get(ident)
    if hit and not force and now - hit[0] < FRESH_S:
        _rows_seen, _teams_seen = hit[2], _teams_of(hit[2])
        return {"connected": True, "extensions": sorted(hit[1]), "error": None, "source": source}
    try:
        try:
            ids = fetch_extensions(key)
        except LinkError as e:
            # an access token that expired under us (401, or 403 "unauthorized"): refresh once and ask again
            acct = _account()
            fresh = acct.refreshed_token() if e.code == "expired" and acct is not None else ""
            if not fresh:
                raise LinkError("key_refused", str(e)) if e.code == "expired" else e from None
            key = fresh
            ids = fetch_extensions(key)
    except LinkError as e:
        if e.code == "unreachable":
            if hit and (source == "account" or now - hit[0] < STALE_S):
                _rows_seen, _teams_seen = hit[2], _teams_of(hit[2])
                return {"connected": True, "extensions": sorted(hit[1]), "error": None, "source": source, "offline": True}
            if source == "account":
                memo = _from_account_memory()
                if memo:
                    return {**memo, "source": source}
        code = "key_refused" if e.code == "expired" else e.code      # refused again after the refresh
        return {"connected": code != "key_refused", "extensions": [], "error": code, "source": source}
    with _lock:
        _cache.clear()
        _cache[ident] = (now, ids, _rows_seen)
    if source == "account":
        acct = _account()
        if acct is not None:
            acct.remember_link({"extensions": sorted(ids), "rows": _rows_seen})
    return {"connected": True, "extensions": sorted(ids), "error": None, "source": source}


def refresh() -> dict:
    """Ask again now (window focus, right after a Marketplace change); a burst of calls asks once."""
    global _last_force
    now = time.time()
    force = now - _last_force >= FORCE_MIN_S
    if force:
        _last_force = now
    for drop in list(_on_refresh):
        try:
            drop()
        except Exception:  # noqa: BLE001 - a cache that cannot drop keeps its own expiry
            pass
    extensions(force=force)
    return view()


def on_refresh(drop) -> None:
    """Call ``drop()`` whenever the app asks the platform afresh (refresh())."""
    if drop not in _on_refresh:
        _on_refresh.append(drop)


def has(extension_id: str) -> bool:
    return extension_id in extensions()["extensions"]


def rows() -> list[dict]:
    """The rows of the current answer (models and extensions), asked for when none has been read yet."""
    if not _rows_seen:
        try:
            extensions()
        except Exception:  # noqa: BLE001 - no answer reads as no rows
            pass
    return list(_rows_seen)


def add_plan_indexer_url() -> str:
    """Where the Plan Indexer is added: the page the platform's catalogue names for it (its row's ``page_url``), on the platform
    this app signs in to; before a row is seen, the platform's own extension page. Never a fixed host (platform e2e 2026-11-24:
    it pointed at app.kentucky-ai.com while the app used another platform)."""
    import kentucky_ai
    from urllib.parse import urljoin
    base = kentucky_ai.base_url().rstrip("/") + "/"
    for row in _rows_seen:
        if row.get("id") == "plan-indexer" and isinstance(row.get("page_url"), str) and row["page_url"].startswith("/"):
            return urljoin(base, row["page_url"])
    return kentucky_ai.add_url("plan_indexer")


def view() -> dict:
    """What Settings, the Marketplace and the canvas read."""
    e = extensions()
    return {"connected": e["connected"], "error": e["error"], "key_from_env": key_from_env(), "source": e.get("source", ""),
            "offline": bool(e.get("offline")),
            "plan_indexer": "plan-indexer" in e["extensions"], "extensions": e["extensions"], "add_plan_indexer_url": add_plan_indexer_url(),
            "teams": _teams_seen if "teams" in e["extensions"] else None}


def forget() -> None:
    global _teams_seen, _rows_seen, _last_force
    with _lock:
        _cache.clear()
    _teams_seen, _rows_seen, _last_force = None, [], 0.0
