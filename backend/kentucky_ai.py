"""Paid features: the one door every paid Kentucky AI feature goes through.

OpenTakeoff runs on the person's own machine and is free. Some features are paid on the person's Kentucky AI account:

- the Plan Indexer: every automatic read of plan content (plan_reading.py), the sheet graph, the project record and
  spec books;
- in-app AI on the company's Kentucky AI models;
- automatic job-mail ingestion;
- Teams.

The account itself is ka_account.py (OAuth 2.1 loopback + PKCE, the sealed token store, ``/api/ka/app/me/`` with
``company.can_add_paid``); ka_account_api.py serves the account and Marketplace routes. kentucky_link.py supplies the
credential (the sign-in token: the app takes no API key) and the company's extensions.

This module maps those to features:

- ``has(feature)``;
- ``require(feature)``, which raises :class:`PaidFeatureLocked`. main.py answers HTTP 402 ``paid_feature_locked`` and
  the app shows "Add …" instead of quietly showing less;
- ``call(feature, ...)``, the paid call itself;
- ``view()``, which the locked states read (``GET /api/ka/account``).

The app holds no AI provider keys.
"""
from __future__ import annotations

import contextlib
import logging
import os
import threading
import time
from typing import Any
from urllib.parse import urlencode

import httpx

log = logging.getLogger("spline.kentucky_ai")

DEFAULT_URL = "https://app.kentucky-ai.com"

# feature -> the extension id Kentucky AI lists for it (``kind: "extension"`` rows of /v1/models) and the locked copy.
# "hosted_models" is not an extension: any credential that reaches Kentucky AI may use the company's Marketplace LLMs.
FEATURES: dict[str, dict] = {
    "plan_indexer": {
        "id": "plan-indexer", "title": "Add Plan Indexer",
        # Founder 2026-12-07: the free read does far less than the old copy claimed, and not well. Say plainly what is
        # missing without it and why the Plan Indexer is the answer; never sell the free read as a substitute.
        "message": "This needs the Plan Indexer. Without it the app has only the text printed into each PDF, which is "
                   "often missing, scrambled or out of order, so search, schedules and AI answers on these sheets will be "
                   "thin or wrong. The Plan Indexer reads every sheet, scanned ones too: sheet titles, every schedule, "
                   "legends, rooms and the spec book, tied to the tags on the plans, so search works and the Assistant "
                   "answers from your set. 5¢ a drawing page, 3¢ a spec page. Measuring and counting by hand stay free.",
    },
    "hosted_models": {
        "id": "models", "title": "Sign in to Kentucky AI",
        "message": "AI in OpenTakeoff runs on your company's Kentucky AI models. To use your own AI subscription, "
                   "connect your agent to OpenTakeoff's MCP server.",
    },
    "mail_ingestion": {
        "id": "mail-ingestion", "title": "Sign in to Kentucky AI",
        "message": "Reading job mail with AI (bid invites, addenda, price sheets) uses your company's Kentucky AI models; "
                   "it costs only the model use. Connecting, reading and sending mail works without it.",
    },
    "teams": {
        "id": "teams", "title": "Add Teams",
        "message": "Sharing a project with teammates in real time runs through Kentucky AI's relay.",
    },
    "cloud_backup": {
        "id": "cloud-backup", "title": "Add Cloud Backup",
        "message": "Cloud Backup is a paid add-on: every night your whole workspace is copied, checked and kept on your "
                   "Kentucky AI account, and you can restore from it here. Without it nothing leaves this computer; "
                   "Download everything and Restore from a file stay free.",
    },
}
# no extension of their own: on whenever the company's Kentucky AI models are. Job-mail ingestion is a free extension
# (its reads are billed as ordinary model use, owner 2026-12-01): on for every company unless it removed it in My models.
FREE_WITH_MODELS = frozenset({"hosted_models"})
SIGN_IN_URL = "/marketplace"


def base_url() -> str:
    """The Kentucky AI platform the account signs in to."""
    try:
        import ka_account
        return ka_account.platform_url().rstrip("/")
    except Exception:  # noqa: BLE001
        return (os.getenv("KENTUCKY_AI_URL") or DEFAULT_URL).rstrip("/")


def api_base() -> str:
    """Where the paid APIs live (kentucky_link.base_url(): ``{platform}/api/ka``)."""
    import kentucky_link
    return kentucky_link.base_url().rstrip("/")


# the extensions with a page of their own on the platform; the others are added from its Extensions list (the page_url
# the platform names for Cloud Backup and job-mail ingestion; /ka/extensions/cloud-backup/ was a 404, platform e2e 2026-11-24)
EXTENSION_PAGES = frozenset({"plan-indexer", "teams", "mail-ingestion", "cloud-backup"})


def add_url(feature: str) -> str:
    if feature in FREE_WITH_MODELS:
        return f"{base_url()}/ka/models/"
    ext = FEATURES.get(feature, {}).get("id", feature)
    return f"{base_url()}/ka/extensions/{ext}/" if ext in EXTENSION_PAGES else f"{base_url()}/ka/#extensions"


def access_token() -> str:
    """The current credential ('' when there is none)."""
    import kentucky_link
    return kentucky_link.api_key()


def signed_in_now() -> bool:
    import kentucky_link
    key, source = kentucky_link.credential()
    return bool(key) or source == "account_offline"


def _profile() -> dict:
    try:
        import ka_account
        return dict((ka_account.token_store().load() or {}).get("profile") or {})
    except Exception:  # noqa: BLE001
        return {}


def can_add_paid() -> bool:
    """May this person add or remove paid features (``company.can_add_paid`` on /app/me/)? Every member may USE what
    the company has; only the add actions follow this. Unknown reads as not allowed."""
    return bool(_profile().get("can_add_paid"))


class PaidFeatureLocked(Exception):
    """A paid feature is not available: signed out, or the company does not have it."""

    # who said so: "platform" (it refused a call) or "account" (this app's own check of the account, require(): it stands
    # only while the account says so, never as a refusal of the work)
    source = "platform"

    def __init__(self, feature: str, message: str = "", *, signed_in: bool | None = None, code: str = "",
                 title: str = "", action: str = "", action_url: str = "", owner_name: str = ""):
        meta = FEATURES.get(feature, {"title": "Add this Kentucky AI feature", "message": ""})
        self.feature = feature
        self.code = code     # the platform's own error code when it refused (spend_limit, payment_required, ...)
        self.signed_in = signed_in_now() if signed_in is None else signed_in
        self.title = (title or meta["title"]) if self.signed_in else "Sign in to Kentucky AI"
        self.message = message or meta["message"]
        self.action = action
        self.action_url = action_url
        self.owner_name = owner_name
        super().__init__(self.message)

    def detail(self, return_to: str = "") -> dict:
        sign_in = SIGN_IN_URL + (f"?{urlencode({'return_to': return_to})}" if return_to else "")
        out = {"code": "paid_feature_locked", "feature": self.feature, "title": self.title, "message": self.message,
               "signed_in": self.signed_in, "add_url": add_url(self.feature), "sign_in_url": sign_in,
               "can_add_paid": can_add_paid()}
        if self.code:
            out["reason"] = self.code   # the platform's own refusal code (payment_required, spend_limit, ...): the app offers "Add a card" for a card
        if self.action:
            out["action"] = self.action
        if self.action_url:
            out["action_url"] = self.action_url
        if self.owner_name:
            out["owner_name"] = self.owner_name
        return out


# Refusals for money, not for a missing feature: the company HAS the feature, but its monthly spending limit (or its
# card) stops this one call. Said in the platform's words ("raise the limit on the Billing page"), never "add the feature".
MONEY_REFUSALS = ("spend_limit", "payment_required")
# the platform's refusal codes that mean money or the card, whatever HTTP status they come with (a 409 / 429 / 400 card or
# limit refusal): a hosted model's client raises the paid-feature lock for them, never a plain error (hvac_model,
# floor_model; lib/modelLock.js CARD_REASONS)
PAID_REFUSAL_CODES = frozenset({"payment_required", "card_required", "no_card", "payment_method_required", "spend_limit"})


def money_refusal(e: BaseException) -> bool:
    return isinstance(e, PaidFeatureLocked) and getattr(e, "code", "") in MONEY_REFUSALS


# A money refusal is held for a short while: a takeoff asks about every page, and asking again at once only meets the
# same refusal (2026-12: page after page answered 402 in rapid succession). Within the hold the call is refused here,
# with the platform's own words, without a request; after it (or once the person signs in again) the next call asks.
REFUSAL_HOLD_S = 60.0
_REFUSED: dict[str, tuple[float, str, str, dict]] = {}   # feature -> (monotonic time, message, code, extra)


def _held_refusal(feature: str) -> PaidFeatureLocked | None:
    import time
    hit = _REFUSED.get(feature)
    if hit is None:
        return None
    if time.monotonic() - hit[0] >= REFUSAL_HOLD_S:
        _REFUSED.pop(feature, None)
        return None
    extra = hit[3] if len(hit) > 3 and isinstance(hit[3], dict) else {}
    return PaidFeatureLocked(feature, hit[1], signed_in=True, code=hit[2], **extra)


def _hold_refusal(feature: str, message: str, code: str, extra: dict | None = None) -> None:
    import time
    if code in MONEY_REFUSALS:
        _REFUSED[feature] = (time.monotonic(), message, code, dict(extra or {}))


def clear_refusals() -> None:
    """Forget held money refusals (a sign-in, or the person says they added funds): the next call asks the platform."""
    _REFUSED.clear()


def refusal_from(feature: str, r) -> PaidFeatureLocked:
    """The PaidFeatureLocked a 402/403 answer stands for, in the platform's words and code (held when it is for money)."""
    msg, code, extra = "", "", {}
    try:
        body = r.json() or {}
        if isinstance(body, dict):
            detail, err = body.get("detail"), body.get("error")
            src = detail if isinstance(detail, dict) else {}
            err_d = err if isinstance(err, dict) else {}
            # Platform PR #81 top-level structured 402/403 fields, falling back to detail dict / error dict / string detail
            raw_msg = (body.get("message") or src.get("message")
                       or (detail if isinstance(detail, str) else "")
                       or err_d.get("message") or "")
            msg = str(raw_msg)[:500]
            raw_code = (body.get("reason") or src.get("reason")
                        or (body.get("code") if body.get("code") != "paid_feature_locked" else "")
                        or (src.get("code") if src.get("code") != "paid_feature_locked" else "")
                        or err_d.get("code") or "")
            code = str(raw_code)
            for k, cap in (("title", 200), ("action", 64), ("action_url", 300), ("owner_name", 120)):
                v = body.get(k) or src.get(k) or err_d.get(k) or ""
                if isinstance(v, str) and v.strip():
                    extra[k] = v.strip()[:cap]
    except (ValueError, AttributeError):
        pass
    _hold_refusal(feature, msg, code, extra)
    return PaidFeatureLocked(feature, msg, signed_in=True, code=code, **extra)


class PaidServiceError(Exception):
    """Kentucky AI could not be reached or answered something unusable (the feature is paid for; retry later)."""


class UnusableAnswer(PaidServiceError, ValueError):
    """Kentucky AI answered 200 with a body that is not the JSON the call expects (a truncated reply, an HTML page from
    a proxy). A ValueError too, so a caller that already guards ``r.json()`` keeps guarding it; one that did not now
    gets the service-unavailable answer (503, retry later) instead of a bare 500."""


def me(force: bool = False) -> dict:
    """``{"signed_in", "account", "features", "teams", "error"}`` from the credential and the company's extensions."""
    import kentucky_link
    link = kentucky_link.extensions(force=force)
    connected = bool(link.get("connected")) and link.get("error") != "key_refused"
    ids = set(link.get("extensions") or [])
    features = {name: connected and not _off(name) and (name in FREE_WITH_MODELS or meta["id"] in ids)
                for name, meta in FEATURES.items()}
    account = None
    if connected:
        p = _profile()
        account = {"email": p.get("email", ""), "name": p.get("name", ""), "company": p.get("company", ""),
                   "company_id": p.get("company_id", ""), "can_add_features": bool(p.get("can_add_paid")),
                   "owner_name": p.get("owner_name", ""), "source": link.get("source", "")}
    teams = kentucky_link.view().get("teams") if features["teams"] else None
    return {"signed_in": connected, "account": account, "features": features, "teams": teams,
            "error": link.get("error")}


def has(feature: str) -> bool:
    if _off(feature):
        return False
    return bool(me()["features"].get(feature))


def require(feature: str) -> None:
    """Raise PaidFeatureLocked unless the person's company has ``feature``."""
    if _off(feature):
        raise PaidFeatureLocked(feature, _off_message(feature))
    v = me()
    if not v["signed_in"] or not v["features"].get(feature):
        e = PaidFeatureLocked(feature, signed_in=bool(v["signed_in"]))
        e.source = "account"
        raise e


def view() -> dict:
    """What the locked states read (GET /api/ka/account)."""
    v = me()
    return {"signed_in": v["signed_in"], "account": v["account"], "features": v["features"], "error": v["error"],
            "can_add_features": bool((v["account"] or {}).get("can_add_features")),
            "teams": v.get("teams"), "sign_in_url": SIGN_IN_URL,
            "add_urls": {name: add_url(name) for name in FEATURES}}


def forget() -> None:
    try:
        import kentucky_link
        kentucky_link.forget()
    except Exception:  # noqa: BLE001
        pass
    try:
        import ka_account
        ka_account.forget_billing()     # a refusal (402/403) may mean the card changed: ask again next time
    except Exception:  # noqa: BLE001
        pass
    import plan_reading
    plan_reading.forget()


# The platform's routes under {platform}/api/ka (contract): nothing else is called. Job-mail ingestion runs in the app,
# behind its extension entitlement (``mail-ingestion``).
PLATFORM_ROUTES = ("/v1/indexer/jobs", "/v1/models", "/v1/tools", "/v1/chat/completions", "/v1/mail-ingestion/messages",
                   "/v1/backups", "/extensions/cloud-backup", "/v1/documents/price-list",
                   "/v1/documents/price-lines",   # the hard documents of a Library drop, read (library_docparse.py)
                   "/app/guide",       # a platform module's own API (app_modules_proxy.py)
                   "/app/library/complete/")   # free AI help setting up the Library (library_build_ai.py)
NOT_ON_PLATFORM: set[str] = set()
# Free services on the platform for every signed-in account, open whether or not the Marketplace is: the price-list reader
# (price_list_reader.py; importing a price list in any format is free, owner)
FREE_SERVICES = {"price_list_reader", "app_modules", "library_setup"}   # library_setup: AI help setting up the Library (owner 2026-12-10: free, no card)
# app_modules: the API of the modules the platform serves (app_modules_proxy.py)


def marketplace_open() -> bool:
    """The Marketplace opened Dec 1 (owner 2026-11-21): open unless OTP_MARKETPLACE_OPEN is set to 0/false/no/off.
    Closed by default, it showed a signed-in company's Plan Indexer and AI models as switched off (2026-12-03)."""
    import os
    return os.getenv("OTP_MARKETPLACE_OPEN", "").strip().lower() not in ("0", "false", "no", "off")


def _off(feature: str) -> bool:
    if feature in FREE_SERVICES:
        return feature in NOT_ON_PLATFORM
    return feature in NOT_ON_PLATFORM or not marketplace_open()


def _off_message(feature: str) -> str:
    if not marketplace_open():
        return "This isn't available yet: it opens with the Kentucky AI Marketplace. Taking off and estimating by hand keep working."
    return "This runs on Kentucky AI once the platform offers it; it is not available yet."


def on_platform(path: str) -> bool:
    p = path.split("?", 1)[0]
    return any(p == r or p.startswith(r + "/") for r in PLATFORM_ROUTES)


def call(feature: str, method: str, path: str, *, json_body: Any = None, content: bytes | None = None,
         headers: dict | None = None, timeout: float = 120.0, files: Any = None, data: Any = None,
         passthrough: tuple[int, ...] = (), gate: bool = True) -> httpx.Response:
    """One call to a paid Kentucky AI API with the current credential. Raises PaidFeatureLocked when signed out or
    refused (401/402/403), PaidServiceError when unreachable or failing (5xx). Only the platform's own routes are
    called (PLATFORM_ROUTES)."""
    if _off(feature):
        raise PaidFeatureLocked(feature, _off_message(feature))
    if not on_platform(path):
        raise PaidServiceError(f"{path.split('?', 1)[0]} is not a Kentucky AI platform route")
    if gate:
        require(feature)
    held = _held_refusal(feature)
    if held is not None:
        raise held
    token = access_token()
    if not token:
        raise PaidFeatureLocked(feature, signed_in=False)
    def send(token):
        h = {"Authorization": f"Bearer {token}", "Accept": "application/json", **(headers or {})}
        try:
            return httpx.request(method, f"{api_base()}{path}", json=json_body, content=content, headers=h, timeout=timeout,
                                 **({"files": files} if files is not None else {}), **({"data": data} if data is not None else {}))
        except httpx.HTTPError as e:
            raise PaidServiceError(f"Kentucky AI could not be reached ({type(e).__name__})") from None
    r = send(token)
    if _expired(r):
        # the access token expired (or rotated) under us: refresh once and send again (401, or 403 "unauthorized";
        # any other 403 is a refusal and is never retried)
        fresh = _refreshed()
        if fresh:
            r = send(fresh)
    if _expired(r):
        forget()
        raise PaidFeatureLocked(feature, signed_in=False)
    if r.status_code in passthrough:
        return r          # the caller reads the platform's own error code (a Cloud Backup 403 can mean not_admin, not "locked")
    if r.status_code in (402, 403):
        forget()
        raise refusal_from(feature, r)
    if r.status_code >= 500 or r.status_code == 429:
        error = PaidServiceError(f"Kentucky AI answered {r.status_code}")
        # a rate limit says when to come back: the caller waits that long rather than asking again at once
        try:
            error.retry_after = max(1.0, float(r.headers.get("Retry-After") or 0)) if r.status_code == 429 else None
        except ValueError:
            error.retry_after = 30.0
        raise error
    if r.status_code < 400 and _uses_allowance(path):
        _billing_changed()
    plain_json = r.json

    def json(**kwargs):
        try:
            return plain_json(**kwargs)
        except ValueError:
            raise UnusableAnswer("Kentucky AI sent an answer OpenTakeoff could not read. Try again in a moment.") from None
    r.json = json
    return r


# Calls that can use the free model sheets of the starter allowance: a model job submitted or polled, a predict. After one, the billing answer the app keeps for a minute (ka_account.billing) is stale: the
# Run models pill said "2 left" after the platform said 1 left, and a reload read the same cached answer (QA 2026-12-15).
def _uses_allowance(path: str) -> bool:
    p = path.split("?", 1)[0]
    return p.startswith("/v1/models/") and ("/jobs" in p or p.endswith("/predict"))


def _billing_changed() -> None:
    try:
        import ka_account
        ka_account.forget_billing()     # the next GET /api/marketplace/billing asks the platform again
    except Exception:  # noqa: BLE001
        pass


def _expired(r) -> bool:
    """401, or 403 {"error": {"code": "unauthorized"}}: the access token expired (ka_account.expired_token)."""
    if r.status_code not in (401, 403):
        return False
    import ka_account
    return ka_account.expired_token(r.status_code, r)


def _refreshed() -> str:
    """A new access token after the platform refused the old one as expired; "" when there is none."""
    try:
        import ka_account
        return ka_account.refreshed_token()
    except Exception:  # noqa: BLE001
        return ""


class PlatformRefused(PaidServiceError):
    """The platform answered an error status to a streamed call: ``code`` and ``message`` are from its ``{error:{code,message}}``."""

    def __init__(self, status: int, error: dict):
        self.status, self.code, self.message = status, str(error.get("code") or ""), str(error.get("message") or "")
        super().__init__(f"Kentucky AI answered {status}{f' ({self.code})' if self.code else ''}")


def _error_of(r) -> dict:
    """The ``{code, message}`` of a platform error response ({error:{code,message}}; an old {detail} too)."""
    try:
        body = r.json() or {}
    except ValueError:
        return {}
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        return err
    return {"message": str(body.get("detail") or "")} if isinstance(body, dict) else {}


@contextlib.contextmanager
def stream(feature: str, path: str, *, timeout: float = 600.0, gate: bool = True):
    """A GET of a paid API's body as a stream (a backup can be gigabytes: never held in memory). Same checks and the same
    errors as :func:`call`; yields the httpx response, already known to be a success."""
    if _off(feature):
        raise PaidFeatureLocked(feature, _off_message(feature))
    if not on_platform(path):
        raise PaidServiceError(f"{path.split('?', 1)[0]} is not a Kentucky AI platform route")
    if gate:
        require(feature)
    held = _held_refusal(feature)
    if held is not None:
        raise held
    token = access_token()
    if not token:
        raise PaidFeatureLocked(feature, signed_in=False)
    try:
        for attempt in (1, 2):
            with httpx.stream("GET", f"{api_base()}{path}", headers={"Authorization": f"Bearer {token}"}, timeout=timeout) as r:
                if r.status_code >= 400:
                    r.read()
                    if _expired(r):
                        fresh = _refreshed() if attempt == 1 else ""
                        if fresh:
                            token = fresh
                            continue          # once more with the new token
                        forget()
                        raise PaidFeatureLocked(feature, signed_in=False)
                    raise PlatformRefused(r.status_code, _error_of(r))
                yield r
                return
    except httpx.HTTPError as e:
        raise PaidServiceError(f"Kentucky AI could not be reached ({type(e).__name__})") from None


# ── usage: billable events of features that run in the app ──────────────────

# Job-mail ingestion runs in the app and is priced per message read (owner): one billable event for each incoming
# message the paid ingestion actually reads (triages). Messages the free label mode skips, or the filter drops, are not
# counted. Events are kept in the workspace (usage/usage.jsonl, one per message) and sent by ``flush_usage`` to the
# platform: POST /api/ka/v1/mail-ingestion/messages, batched (1-500 per call). The platform bills each message id once
# per company, so a resend never bills twice; a message it refuses for money (no card, spending limit) stays unsent
# and goes again on a later flush.
USAGE_ROUTE: str | None = "/v1/mail-ingestion/messages"
USAGE_BATCH = 500
USAGE_RETRY_S = 600         # a message refused for money is offered again after this long
_USAGE_LOCK = __import__("threading").Lock()
_FLUSHING = __import__("threading").Lock()


def _usage_path():
    import config
    from pathlib import Path
    return Path(config.WORKSPACE_DIR) / "usage" / "usage.jsonl"


def usage_events() -> list[dict]:
    import json
    try:
        lines = _usage_path().read_text().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def record_usage(feature: str, event: str, key: str, **meta: Any) -> bool:
    """One billable event, once per ``key`` (a message id): True when it is new, and a flush starts behind it.
    Never raises."""
    import json
    import time
    meta = _valid_usage(key, meta)
    try:
        with _USAGE_LOCK:
            if any(e.get("feature") == feature and e.get("event") == event and e.get("key") == key for e in usage_events()):
                return False
            p = _usage_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a") as fh:
                fh.write(json.dumps({"feature": feature, "event": event, "key": key, "at": time.time(), "sent": False,
                                     **{k: v for k, v in meta.items() if isinstance(v, (str, int, float, bool))}}) + "\n")
    except OSError:
        log.warning("usage event %s/%s not recorded", feature, event, exc_info=True)
        return False
    flush_usage_soon()
    return True


def _valid_usage(key: str, meta: dict) -> dict:
    """An event the platform takes: a Message-ID of 1-998 characters (a longer or empty one is replaced by a stable
    hash of it) and attachments an int from 0 to 10000. One malformed item refuses a whole batch."""
    import hashlib
    out = dict(meta)
    mid = str(out.get("message_id") or "").strip()
    if not mid or len(mid) > 998:
        out["message_id"] = f"<{hashlib.sha256((mid or str(key)).encode()).hexdigest()}@opentakeoff.local>"
    if "attachments" in out:
        try:
            out["attachments"] = max(0, min(10000, int(out["attachments"])))
        except (TypeError, ValueError):
            out.pop("attachments")
    return out


def flush_usage_soon() -> None:
    """flush_usage on a background thread, one at a time: the reading that recorded the event never waits on it."""
    import threading
    if not _FLUSHING.locked():
        threading.Thread(target=_flush_quietly, name="usage-flush", daemon=True).start()


def _flush_quietly() -> None:
    try:
        flush_usage()
    except Exception:   # noqa: BLE001 - the events stay in the ledger for the next flush
        log.info("usage flush failed", exc_info=True)


def _rewrite_usage(events: list[dict]) -> None:
    import json
    import os
    p = _usage_path()
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    tmp.write_text("".join(json.dumps(e) + "\n" for e in events))
    os.replace(tmp, p)


def flush_usage() -> dict:
    """Send the unsent message reads to the platform, USAGE_BATCH at a time: {"pending", "sent", "refused", "error"?}.
    A message the platform refuses for money (payment_required, spend_limit) stays unsent and is offered again after
    USAGE_RETRY_S. A call refused as a whole (signed out, the extension not added or not offered, a malformed batch,
    too many calls) stops the flush with everything kept for the next one."""
    import time
    if not _FLUSHING.acquire(blocking=False):
        return {"pending": len([e for e in usage_events() if not e.get("sent")]), "sent": 0, "refused": 0, "busy": True}
    try:
        sent = refused = 0
        error = None
        while USAGE_ROUTE:
            with _USAGE_LOCK:
                events = usage_events()
            todo = [e for e in events if not e.get("sent") and e.get("feature") == "mail_ingestion"
                    and e.get("event") == "message_read"
                    and not float(e.get("refused_at") or 0) > time.time() - USAGE_RETRY_S][:USAGE_BATCH]
            if not todo:
                break
            body = {"messages": [{"message_id": _valid_usage(e["key"], e)["message_id"],
                                  **({"attachments": _valid_usage(e["key"], e)["attachments"]}
                                     if isinstance(e.get("attachments"), int) else {})} for e in todo]}
            try:
                r = call("mail_ingestion", "POST", USAGE_ROUTE, json_body=body, timeout=60)
            except (PaidFeatureLocked, PaidServiceError) as exc:
                error = str(exc)
                break
            if r.status_code == 400:
                # one malformed item refuses the whole batch and names it (messages[i]): set it aside, send the rest
                import re as _re
                try:
                    said = str(((r.json() or {}).get("error") or {}).get("message") or "")
                except ValueError:
                    said = ""
                m = _re.search(r"messages\[(\d+)\]", said)
                if m and int(m.group(1)) < len(todo):
                    bad = todo[int(m.group(1))]
                    log.warning("usage event %s set aside: the platform refused it (%s)", bad.get("key"), said[:200])
                    with _USAGE_LOCK:
                        events = usage_events()
                        for e in events:
                            if e.get("feature") == "mail_ingestion" and e.get("key") == bad.get("key"):
                                e.update({"sent": True, "quarantined": said[:200], "quarantined_at": time.time()})
                        _rewrite_usage(events)
                    continue
            if r.status_code != 200:
                try:
                    error = str(((r.json() or {}).get("error") or {}).get("code") or r.status_code)
                except ValueError:
                    error = str(r.status_code)
                break
            data = (r.json() or {}).get("data") or []
            outcome = {}
            for e, rec in zip(todo, data):
                if isinstance(rec, dict) and rec.get("error"):
                    outcome[e["key"]] = {"refused_at": time.time(),
                                         "refused": str((rec.get("error") or {}).get("code") or "")}
                    refused += 1
                else:
                    outcome[e["key"]] = {"sent": True, "sent_at": time.time(),
                                         "charge_usd": str((rec or {}).get("charge_usd") or ""),
                                         "duplicate": bool((rec or {}).get("duplicate"))}
                    sent += 1
            with _USAGE_LOCK:
                events = usage_events()
                for e in events:
                    if e.get("feature") == "mail_ingestion" and e.get("key") in outcome:
                        e.update(outcome[e["key"]])
                _rewrite_usage(events)
            if len(data) < len(todo) or len(todo) < USAGE_BATCH:
                break
        pending = len([e for e in usage_events() if not e.get("sent")])
        return {"pending": pending, "sent": sent, "refused": refused, **({"error": error} if error else {})}
    finally:
        _FLUSHING.release()


_warm_sent: dict[str, float] = {}
_warm_lock = threading.Lock()
WARM_EVERY_S = 60.0


def warm_model(slug: str) -> bool:
    """Ask the platform to start waking a hosted model's service (POST /v1/models/<slug>/warm): sent when the app quotes a
    run of it, so a cold GPU boots while the person reads the quote rather than after they say yes (live 2026-12-02: a
    first door run waited 214 s on a cold service, the next 6.5 s). Runs and bills nothing; in the background, at most once
    a minute per model; never raises. Returns whether a request was started."""
    slug = str(slug or "").strip()
    if not slug or "/" in slug:
        return False
    now = time.monotonic()
    with _warm_lock:
        if now - _warm_sent.get(slug, -WARM_EVERY_S) < WARM_EVERY_S:
            return False
        _warm_sent[slug] = now

    def send():
        try:
            call("hosted_models", "POST", f"/v1/models/{slug}/warm", json_body={}, timeout=15.0)
        except Exception:  # noqa: BLE001 - an older platform (404) or signed out: the run is only as slow as before
            log.debug("warm-up of %s not sent", slug, exc_info=True)

    threading.Thread(target=send, name=f"otp-warm-{slug}", daemon=True).start()
    return True
