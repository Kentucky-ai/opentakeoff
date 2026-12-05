"""The Kentucky AI Terms of Service and Privacy Policy this app has agreed to.

The account card (frontend FirstRunAccount.jsx) has one required box, "I agree to the Terms of Service and Privacy Policy",
linked to the hosted pages (``terms_url()`` and ``privacy_url()``, from config). Create account and Sign in stay disabled
until it is ticked, and ``/api/account/start`` refuses (409 ``terms_required``) until an acceptance is recorded here.

- The required versions come from the platform: ``GET /api/ka/app/terms/`` -> ``{terms_version, privacy_version, accepted,
  accepted_version, accepted_at}`` (an acceptance the platform already has, from another computer, counts here too). Until it
  answers (offline, or a 404 from a platform that does not serve it yet) the app uses the versions it was built with
  (``DEFAULT_VERSION``) and asks again later. It is asked only when the app is signed in.
- Accepting records ``{terms_version, privacy_version, app_version, accepted_at}`` on this computer straight away, then
  sends it with ``POST /api/ka/app/terms/`` ``{terms_version, privacy_version, app_version}`` (201; 409 version_mismatch:
  the required version moved on, so the box is shown again). A send that does not get through (signed out, offline, 404, any error) stays
  queued and is retried on a later look, waiting longer each time.
- A signed-in app whose recorded acceptance is older than the required version shows the box again (TermsPrompt.jsx),
  once, until it is ticked.
"""
from __future__ import annotations

import os
import re
import threading
import time
from datetime import datetime, timezone

import config
import ka_account

DEFAULT_VERSION = "2026-12-v1"
DEFAULT_TERMS_URL = "https://kentucky-ai.com/terms"
DEFAULT_PRIVACY_URL = "https://kentucky-ai.com/privacy"
CHECK_S = 6 * 3600              # how often a signed-in app asks the platform for the required versions
RETRY_FIRST_S = 5 * 60          # a send that did not get through waits this long, doubling ...
RETRY_MAX_S = 6 * 3600          # ... up to this
_lock = threading.Lock()


class TermsRequired(Exception):
    """Nothing leaves the app for Kentucky AI until the signed-in account has accepted the current Terms (owner rule). The
    API answers 409 ``terms_required`` and the app shows the Terms box (TermsAgreement.jsx)."""

    code = "terms_required"

    def __init__(self, what: str = ""):
        self.what = what
        super().__init__("Agree to the Kentucky AI Terms of Service and Privacy Policy first: nothing is sent to Kentucky AI "
                         "until you do.")


def require_accepted(what: str = "") -> None:
    """The one gate every upload to Kentucky AI passes (kentucky_ai.call for anything but GET, the model client, the Teams
    relay, app events): raises TermsRequired while a signed-in account has not accepted the current Terms version. Signed
    out, nothing reaches the platform anyway."""
    if ka_account.signed_in() and needs_acceptance():
        raise TermsRequired(what)


class TermsError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def terms_url() -> str:
    return (os.getenv("KENTUCKY_AI_TERMS_URL") or "").strip() or DEFAULT_TERMS_URL


def privacy_url() -> str:
    return (os.getenv("KENTUCKY_AI_PRIVACY_URL") or "").strip() or DEFAULT_PRIVACY_URL


def app_version() -> str:
    """The desktop app's version (its launcher sets OTP_APP_VERSION), else the server's own."""
    return (os.getenv("OTP_APP_VERSION") or "").strip() or config.VERSION


def _clean(v) -> str:
    v = str(v or "").strip()
    return v[:64] if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", v) else ""


def newer(a: str, b: str) -> bool:
    """Is version ``a`` newer than ``b``? Versions read as their numbers in order ("2026-12-v1" < "2026-12-v2" <
    "2027-01-v1"); two that are not comparable that way count as newer whenever they differ. Anything is newer than
    nothing, and nothing is newer than anything else."""
    if not a:
        return False
    if not b:
        return True
    na, nb = [int(x) for x in re.findall(r"\d+", a)], [int(x) for x in re.findall(r"\d+", b)]
    if na and nb and na != nb:
        return na > nb
    return a != b and not (na and nb)


# ── what is recorded on this computer (the account's prefs file) ─────────────────────────────────────────────────────

def accepted() -> dict:
    t = ka_account.prefs().get("terms")
    return t if isinstance(t, dict) else {}


def required() -> dict:
    """The versions the app must have accepted: the platform's last answer, else the built-in ones."""
    r = ka_account.prefs().get("terms_required")
    r = r if isinstance(r, dict) else {}
    return {"terms_version": _clean(r.get("terms_version")) or DEFAULT_VERSION,
            "privacy_version": _clean(r.get("privacy_version")) or DEFAULT_VERSION}


def needs_acceptance() -> bool:
    req, acc = required(), accepted()
    return (not acc or newer(req["terms_version"], acc.get("terms_version", ""))
            or newer(req["privacy_version"], acc.get("privacy_version", "")))


# ── the platform ────────────────────────────────────────────────────────────────────────────────────────────────────

def refresh_required(force: bool = False) -> dict:
    """Ask the platform which versions it requires (signed in only; at most every CHECK_S unless forced). A 404, an outage
    or an odd answer keeps what is known and asks again later. Never raises."""
    if not ka_account.signed_in():
        return required()
    known = ka_account.prefs().get("terms_required")
    last = float((known or {}).get("checked_at") or 0) if isinstance(known, dict) else 0.0
    if not force and time.time() - last < CHECK_S:
        return required()
    try:
        status, body = ka_account.authorized("GET", "app/terms/")
    except ka_account.AccountError:     # offline or signed out just now: look again in a few minutes, not on every call
        ka_account.set_prefs(terms_required={**required(), "checked_at": time.time() - CHECK_S + RETRY_FIRST_S})
        return required()
    current = required()
    if status == 200:
        tv, pv = _clean(body.get("terms_version")), _clean(body.get("privacy_version"))
        if tv:
            current = {"terms_version": tv, "privacy_version": pv or current["privacy_version"]}
            acc = accepted()
            if body.get("accepted") is True and (not acc or newer(tv, acc.get("terms_version", ""))):
                # accepted on the platform (another computer, the website): recorded here as sent
                ka_account.set_prefs(terms={"terms_version": tv, "privacy_version": current["privacy_version"],
                                            "app_version": app_version(), "accepted_at": str(body.get("accepted_at") or ""),
                                            "sent": True, "from_platform": True})
    # a 404 (the platform does not serve it yet) or another answer: keep what is known, look again after CHECK_S
    ka_account.set_prefs(terms_required={**current, "checked_at": time.time()})
    return current


def send_pending(force: bool = False) -> bool:
    """Send a recorded acceptance the platform has not had yet. True when there is nothing left to send. Never raises."""
    with _lock:
        acc = accepted()
        if not acc or acc.get("sent"):
            return True
        if not ka_account.signed_in():
            return False
        if not force and time.time() < float(acc.get("next_try_at") or 0):
            return False
        body = {k: acc.get(k) for k in ("terms_version", "privacy_version", "app_version")}
        try:
            status, answer = ka_account.authorized("POST", "app/terms/", body)
        except ka_account.AccountError:
            status, answer = 0, {}
        if status == 409:
            # version_mismatch: the platform requires a newer version than the one ticked here; show the box again
            err = answer.get("error") if isinstance(answer.get("error"), dict) else {}
            tv, pv = _clean(err.get("terms_version")), _clean(err.get("privacy_version"))
            if tv:
                ka_account.set_prefs(terms_required={"terms_version": tv, "privacy_version": pv or tv, "checked_at": time.time()})
            ka_account.set_prefs(terms={**acc, "tries": int(acc.get("tries") or 0) + 1, "next_try_at": time.time() + RETRY_FIRST_S,
                                        "last_status": 409})
            return False
        if 200 <= status < 300:
            ka_account.set_prefs(terms={**acc, "sent": True, "sent_at": time.time(), "tries": 0, "next_try_at": None})
            return True
        tries = int(acc.get("tries") or 0) + 1
        wait = min(RETRY_MAX_S, RETRY_FIRST_S * 2 ** (tries - 1))
        ka_account.set_prefs(terms={**acc, "tries": tries, "next_try_at": time.time() + wait, "last_status": status})
        return False


def accept(terms_version: str, privacy_version: str) -> dict:
    """Record that the person ticked the box for these versions, then send it (queued if it cannot go now). The versions
    must be the ones required: a box ticked for an older version is refused so the newer one is shown."""
    req = required()
    if _clean(terms_version) != req["terms_version"] or _clean(privacy_version) != req["privacy_version"]:
        raise TermsError("terms_changed", "The Terms of Service or Privacy Policy changed. Please review them again.")
    ka_account.set_prefs(terms={"terms_version": req["terms_version"], "privacy_version": req["privacy_version"],
                                "app_version": app_version(),
                                "accepted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "sent": False, "tries": 0, "next_try_at": None})
    send_pending(force=True)
    return view(look=False)


def view(look: bool = True, force: bool = False) -> dict:
    """What the app shows. ``look`` asks the platform (signed in, at most every CHECK_S) and retries a queued send."""
    if look:
        refresh_required(force=force)
        send_pending()
    req, acc = required(), accepted()
    return {"terms_version": req["terms_version"], "privacy_version": req["privacy_version"],
            "terms_url": terms_url(), "privacy_url": privacy_url(),
            "accepted_terms_version": acc.get("terms_version") or "", "accepted_privacy_version": acc.get("privacy_version") or "",
            "needs_acceptance": needs_acceptance(), "updated": bool(acc) and needs_acceptance(),
            "pending_send": bool(acc) and not acc.get("sent")}
