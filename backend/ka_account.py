"""The Kentucky AI account this app is signed in to: OAuth 2.1 / OIDC sign-in from the local app.

The local app (OTP_LOCAL=1) signs a person in to their Kentucky AI account with the native-app flow (RFC 8252): the
system browser opens the platform's authorize page, the platform redirects to this server's loopback address
(``http://127.0.0.1:<port>/auth/callback``) with a one-time code, and this server exchanges it with PKCE (S256) for an
access token (15 minutes) and a refresh token. The client is public (``client_id=opentakeoff``, no secret).

Tokens never reach the browser. They live in a ``TokenStore``: by default one file in the workspace encrypted with the
per-install secret (``OTP_SECRET_KEY``, the same secret that seals mailbox tokens). The desktop shell can later swap in
the OS keychain with ``set_token_store()`` without touching anything else here.

Refresh tokens rotate on every use and reusing an old one kills the whole family, so refreshes are serialized behind
one lock and the new pair is saved before anyone uses it. When the platform cannot be reached the app keeps working on
the last profile and the last answer about the company's extensions (``state: "offline"``); a refused refresh (the
family was killed, the token expired after 90 unused days, or access was withdrawn) signs the app out.

The platform's beta allowlist is enforced at every step: any refusal reads as "your account can't use this app yet",
with the platform's own message. The app never creates an API key.
"""
from __future__ import annotations
import durable

import base64
import hashlib
import json
import os
import secrets
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Protocol

import config

CLIENT_ID = "opentakeoff"
SCOPES = "openid profile org marketplace api"
DEFAULT_PLATFORM = "https://app.kentucky-ai.com"
TIMEOUT_S = 8
REFRESH_EARLY_S = 60          # refresh an access token this long before it expires
FLOW_TTL_S = 10 * 60          # a sign-in started in the browser must come back within ten minutes
MAX_PENDING = 8
API_KEYS_PATH = "/ka/api-keys/"
NOT_ALLOWED = "Your Kentucky AI account can't use this app yet."
SIGNIN_UNAVAILABLE = "Kentucky AI sign-in isn't available right now. Everything free still works."
CANCELLED = "Sign-in was cancelled or access was denied. Nothing was signed in; everything free still works."


def available() -> bool:
    """Sign-in belongs to the local app (OTP_LOCAL=1); a hosted tenant signs in with its own service and keeps its key.
    ``OTP_KA_ACCOUNT=1`` turns it on elsewhere (a self-hosted single-company server)."""
    import local_mode
    return local_mode.enabled() or os.getenv("OTP_KA_ACCOUNT", "") == "1"


def sign_in_switched_off() -> bool:
    """``OTP_REQUIRE_SIGN_IN=0`` stated: no Kentucky AI sign-in is asked for, by the app or by its MCP."""
    return os.getenv("OTP_REQUIRE_SIGN_IN", "1").strip().lower() in ("0", "false", "no", "off")


def sign_in_required() -> bool:
    """Whether the app refuses to open past the welcome card until it is signed in.

    On (founder 2026-12-07: "a free account is required regardless"): the welcome card offers "Create a free account" and
    "Sign in", nothing else. Takeoff, estimating and bids stay free; the account is free. ``OTP_REQUIRE_SIGN_IN=0`` stated
    turns it off (a developer checkout, an e2e run, a self-host without Kentucky AI): the card then also offers "Continue
    without an account", and the MCP stops asking too (``sign_in_switched_off``)."""
    return available() and not sign_in_switched_off()


def platform_url() -> str:
    return (os.getenv("KENTUCKY_AI_URL") or DEFAULT_PLATFORM).rstrip("/")


def api_base() -> str:
    """Where ``/api/ka/`` lives (kentucky_link reads the same base for ``/v1/models``)."""
    return (os.getenv("KENTUCKY_AI_API_BASE") or f"{platform_url()}/api/ka").rstrip("/")


def _origin(url: str) -> str:
    """scheme://host[:port] of a URL, its path dropped and a default port left out, as a browser's URL.origin ("" when
    it has no http(s) scheme or host). mcp/app/kentucky.js originOf() is the same."""
    parts = urllib.parse.urlsplit(url.strip())
    try:
        port = parts.port
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    host = parts.hostname if ":" not in parts.hostname else f"[{parts.hostname}]"
    default = {"http": 80, "https": 443}[parts.scheme]
    return f"{parts.scheme}://{host}" + (f":{port}" if port and port != default else "")


def oauth_issuer() -> str:
    """The OAuth provider's issuer: ``KENTUCKY_AI_OAUTH_ISSUER`` when set, otherwise ``<site origin>/oauth``. The platform
    serves OAuth at the site root (``/oauth/authorize/``, ``/oauth/.well-known/openid-configuration``), not under the API
    base, so the origin is taken from the API base (``https://app.kentucky-ai.com/api/ka`` -> ``https://app.kentucky-ai.com``)."""
    explicit = (os.getenv("KENTUCKY_AI_OAUTH_ISSUER") or "").strip().rstrip("/")
    if explicit:
        return explicit
    origin = _origin(api_base()) or _origin(platform_url())
    return f"{origin}/oauth" if origin else ""


class AccountError(Exception):
    """``code``: not_allowed (beta allowlist / refused), cancelled (the person cancelled or denied access on the
    platform's page), session_ended, offline, bad_state, ask_owner, signed_out,
    unavailable (the provider's sign-in could not be found: nothing opens in the browser)."""

    def __init__(self, code: str, message: str, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.status = status


# ── token storage: the seam the desktop shell's keychain plugs into ─────────────────────────────────────────────────


class TokenStore(Protocol):
    name: str

    def load(self) -> dict | None: ...

    def save(self, record: dict) -> None: ...

    def clear(self) -> None: ...


def _fernet():
    from cryptography.fernet import Fernet
    secret = os.getenv("OTP_SECRET_KEY", "").strip()
    if not secret:
        raise RuntimeError("OTP_SECRET_KEY is not set")
    # a distinct derivation from sealed_store's, so the account record is never readable as a provider key and vice versa
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"ka-account\0" + secret.encode()).digest()))


class EncryptedWorkspaceStore:
    """One Fernet-sealed JSON file under the workspace's ``secrets/`` (0700), written atomically."""

    name = "workspace"

    def __init__(self, path: Path | None = None):
        self._path = path

    @property
    def path(self) -> Path:
        return self._path or Path(config.WORKSPACE_DIR) / "secrets" / "ka_account.enc"

    def load(self) -> dict | None:
        p = self.path
        if not p.exists():
            return None
        try:
            return json.loads(_fernet().decrypt(p.read_bytes()).decode())
        except Exception:  # noqa: BLE001 — a rotated install secret or a damaged file reads as signed out
            return None

    def save(self, record: dict) -> None:
        p = self.path
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(p.parent, 0o700)
        except OSError:
            pass
        sealed = _fernet().encrypt(json.dumps(record, separators=(",", ":")).encode())
        fd, tmp = tempfile.mkstemp(prefix="ka-account-", dir=p.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(sealed)
                stream.flush()
                os.fsync(stream.fileno())
            durable.replace(tmp, p)
        finally:
            Path(tmp).unlink(missing_ok=True)

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)


class MemoryStore:
    """For tests and for a shell that keeps tokens itself."""

    name = "memory"

    def __init__(self):
        self.record: dict | None = None

    def load(self):
        return json.loads(json.dumps(self.record)) if self.record else None

    def save(self, record):
        self.record = json.loads(json.dumps(record))

    def clear(self):
        self.record = None


_store: TokenStore | None = None


def token_store() -> TokenStore:
    global _store
    if _store is None:
        _store = EncryptedWorkspaceStore()
    return _store


def set_token_store(store: TokenStore | None) -> None:
    """The desktop shell's keychain (or a test's MemoryStore) replaces the workspace file. ``None`` restores it."""
    global _store
    with _lock:
        _store = store


# ── non-secret preferences: whether first run was answered ──────────────────────────────────────────────────────────


def _prefs_path() -> Path:
    return Path(config.WORKSPACE_DIR) / "ka_account_prefs.json"


def prefs() -> dict:
    try:
        return json.loads(_prefs_path().read_text())
    except (OSError, ValueError):
        return {}


def set_prefs(**changes) -> dict:
    current = {**prefs(), **changes}
    p = _prefs_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="ka-prefs-", dir=p.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(current, stream)
        durable.replace(tmp, p)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return current


# ── HTTP ────────────────────────────────────────────────────────────────────────────────────────────────────────────


def _http(method: str, url: str, *, form: dict | None = None, body: dict | None = None, token: str = "") -> tuple[int, dict]:
    """(status, json body). Network failures raise AccountError("offline"). Never logs tokens."""
    headers = {"Accept": "application/json", "User-Agent": "opentakeoff-app"}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            raw = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise AccountError("offline", "Kentucky AI can't be reached right now.") from e
    try:
        parsed = json.loads(raw or b"{}")
    except ValueError:
        parsed = {}
    return status, parsed if isinstance(parsed, dict) else {"data": parsed}


def _server_message(body: dict, fallback: str) -> str:
    for key in ("error_description", "detail", "message", "error"):   # the platform's own answers: {"error": {code, message}}
        value = body.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:400]
        if isinstance(value, dict) and isinstance(value.get("message"), str):
            return value["message"][:400]
    return fallback


_discovery: dict = {}


_ENDPOINT_KEYS = ("authorization_endpoint", "token_endpoint", "revocation_endpoint", "userinfo_endpoint")


def _discover(issuer: str) -> tuple[dict | None, str]:
    """(the endpoints from ``<issuer>/.well-known/openid-configuration``, or None; why not). The document is trusted only
    when its ``issuer`` is exactly the one asked for and every endpoint it names is on the issuer's own origin."""
    try:
        status, found = _http("GET", f"{issuer}/.well-known/openid-configuration")
    except AccountError:
        return None, "unreachable"
    if status != 200:
        return None, f"discovery answered {status}"
    if str(found.get("issuer") or "").rstrip("/") != issuer:
        return None, f"issuer mismatch: {str(found.get('issuer'))[:200]!r} is not {issuer!r}"
    origin = _origin(issuer)
    doc = {"issuer": issuer}
    for key in _ENDPOINT_KEYS:
        value = found.get(key)
        if value is None:
            continue
        if not isinstance(value, str) or _origin(value) != origin:
            return None, f"{key} is not on {origin}"
        doc[key] = value
    return doc, ""


def endpoints(required: bool = False) -> dict:
    """The provider's endpoints, from its discovery document (cached for an hour), and the documented paths under the
    issuer (``/oauth/authorize/``, ``/token/``, ``/revoke/``) for any it leaves out. ``required``: before sending anyone to
    the browser: without a trusted document raise ``AccountError("unavailable")`` rather than open a page that 404s.
    Otherwise (a token exchange or a revoke) the documented paths serve when discovery fails."""
    issuer = oauth_issuer()
    if not issuer:   # KENTUCKY_AI_API_BASE / KENTUCKY_AI_URL is no http(s) URL: nothing to ask
        if required:
            raise AccountError("unavailable", SIGNIN_UNAVAILABLE)
        raise AccountError("offline", "Kentucky AI can't be reached right now.")
    if _discovery.get("issuer") == issuer and time.time() - _discovery.get("at", 0) < 3600:
        return _discovery["doc"]
    fallback = {"issuer": issuer, "authorization_endpoint": f"{issuer}/authorize/", "token_endpoint": f"{issuer}/token/",
                "revocation_endpoint": f"{issuer}/revoke/"}
    found, why = _discover(issuer)
    if found is None:
        _discovery["last_problem"] = why
        if required:
            raise AccountError("unavailable", SIGNIN_UNAVAILABLE)
        return fallback   # not cached: a later call asks again
    doc = {**fallback, **found}
    _discovery.update(issuer=issuer, at=time.time(), doc=doc, last_problem="")
    return doc


# ── the sign-in flow ────────────────────────────────────────────────────────────────────────────────────────────────

_lock = threading.RLock()            # one refresh at a time: rotation means a second concurrent refresh kills the family
_pending: dict[str, dict] = {}       # state -> {verifier, redirect_uri, created}
_last_error: dict = {}               # what the last refused step said, for status()
_offline_since: float | None = None


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def pkce_pair() -> tuple[str, str]:
    verifier = _b64url(secrets.token_bytes(48))
    return verifier, _b64url(hashlib.sha256(verifier.encode()).digest())


def loopback_redirect(port: int | str) -> str:
    return f"http://127.0.0.1:{int(port)}/auth/callback"


def _safe_next(value) -> str:
    """Where the callback page sends the person back to: a path inside the app, never a URL."""
    v = value.strip() if isinstance(value, str) else ""
    return v[:300] if v.startswith("/") and not v.startswith("//") and "://" not in v and "\\" not in v and "\n" not in v else ""


SIGNED_OUT_PRESS = "You signed out. Press Sign in to sign in again."


def signed_out_by_user() -> bool:
    """The person signed the app out (``sign_out``) and has not signed in since. Kept in the workspace's prefs, so it holds
    across a restart of the server."""
    return bool(prefs().get("signed_out_by_user"))


def begin(redirect_uri: str, intent: str = "signin", next_path: str = "", pressed: bool = False) -> str:
    """The authorize URL to open in the system browser. ``intent="create"`` asks the platform for its sign-up page
    (OIDC ``prompt=create``); either way the browser comes back to the same callback. After a sign-out, Sign in asks the
    platform to log in again (``prompt=login``), until a sign-in finishes.

    ``pressed``: the person pressed Sign in (or Create a free account). After they signed out, only that starts a sign-in:
    a page that starts one by itself (the Marketplace) is refused with ``signed_out``. The platform, still signed in in
    the browser, otherwise sent the code straight back and signed the app in again within seconds (bug 2026-12-16)."""
    parsed = urllib.parse.urlsplit(redirect_uri)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "::1", "localhost") or parsed.path != "/auth/callback":
        raise AccountError("bad_state", "The sign-in callback must be this computer's loopback address.")
    if not pressed and signed_out_by_user():
        raise AccountError("signed_out", SIGNED_OUT_PRESS)
    authorize = endpoints(required=True)["authorization_endpoint"]   # before anything is started: no browser page that 404s
    verifier, challenge = pkce_pair()
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(16)
    now = time.time()
    with _lock:
        for key in [k for k, v in _pending.items() if now - v["created"] > FLOW_TTL_S]:
            _pending.pop(key, None)
        while len(_pending) >= MAX_PENDING:
            _pending.pop(min(_pending, key=lambda k: _pending[k]["created"]))
        _pending[state] = {"verifier": verifier, "redirect_uri": redirect_uri, "created": now, "nonce": nonce, "next": _safe_next(next_path)}
    query = {"response_type": "code", "client_id": CLIENT_ID, "redirect_uri": redirect_uri, "scope": SCOPES,
             "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256"}
    if intent == "create":
        query["prompt"] = "create"
    elif signed_out_by_user():
        # after a sign-out the platform asks who is signing in (OIDC prompt=login): it is often still signed in in the
        # browser, and without this approved at once as the person who had just signed out (bug 2026-12-16)
        query["prompt"] = "login"
    return authorize + "?" + urllib.parse.urlencode(query)


def complete(state: str, code: str = "", error: str = "", error_description: str = "") -> dict:
    """Finish the sign-in the browser came back with: check the state, exchange the code (PKCE), store the tokens and
    read who signed in. Raises AccountError."""
    with _lock:
        flow = _pending.pop(state or "", None)
    # access_denied with no reason given is the person cancelling or denying on the platform's page: said so, whatever
    # the state (it read "this sign-in link has expired"); the platform's beta refusal gives its reason and keeps its words
    if error == "access_denied" and not error_description:
        raise AccountError("cancelled", CANCELLED)
    if not flow or time.time() - flow["created"] > FLOW_TTL_S:
        raise AccountError("bad_state", "This sign-in link has expired or was already used. Start the sign-in again from the app.")
    if error:
        if error in ("access_denied", "unauthorized_client", "invalid_scope", "consent_required", "login_required"):
            _note_refusal(error_description or NOT_ALLOWED)
            raise AccountError("not_allowed", error_description or NOT_ALLOWED)
        raise AccountError("bad_state", error_description or f"Sign-in did not finish ({error}).")
    if not code:
        raise AccountError("bad_state", "Kentucky AI did not send a sign-in code.")
    status, body = _http("POST", endpoints()["token_endpoint"], form={
        "grant_type": "authorization_code", "code": code, "redirect_uri": flow["redirect_uri"],
        "client_id": CLIENT_ID, "code_verifier": flow["verifier"]})
    if status != 200 or not body.get("access_token") or not body.get("refresh_token"):
        message = _server_message(body, NOT_ALLOWED if status in (401, 403) else "Kentucky AI did not accept this sign-in.")
        if status in (401, 403) or body.get("error") in ("access_denied", "unauthorized_client"):
            _note_refusal(message)
            raise AccountError("not_allowed", message, status)
        raise AccountError("bad_state", message, status)
    record = _token_record(body, previous=None)
    with _lock:
        token_store().save(record)
    _last_error.clear()
    forget_billing(person_changed=True)    # a new sign-in may be another person: their card, their role
    set_prefs(first_run_done=True, skipped=False, signed_out_by_user=False)
    try:
        import app_events
        app_events.track("signed_in")   # the event name only; the platform reads the account from the token it already issued
    except Exception:  # noqa: BLE001
        pass
    try:
        view = status_view(refresh=True)
    except AccountError as e:
        if e.code == "not_allowed":
            raise
        view = status_view()
    return {**view, "next": flow.get("next", "")}


def _token_record(body: dict, previous: dict | None) -> dict:
    record = dict(previous or {})
    record.update(version=1, access_token=body["access_token"], refresh_token=body.get("refresh_token") or record.get("refresh_token"),
                  access_expires_at=time.time() + int(body.get("expires_in") or 900), scope=body.get("scope") or SCOPES,
                  refreshed_at=time.time())
    record.setdefault("signed_in_at", time.time())
    return record


def _note_refusal(message: str) -> None:
    _last_error.clear()
    _last_error.update(code="not_allowed", message=message or NOT_ALLOWED, at=time.time())


def _end_session(code: str, message: str) -> None:
    """Forget the tokens (keep the name for "sign in again as …")."""
    with _lock:
        record = token_store().load() or {}
        token_store().clear()
    _last_error.clear()
    _last_error.update(code=code, message=message, at=time.time(), last_name=(record.get("profile") or {}).get("name", ""))


# ── tokens ──────────────────────────────────────────────────────────────────────────────────────────────────────────


def signed_in() -> bool:
    record = token_store().load()
    return bool(record and record.get("refresh_token"))


def _refresh_locked(record: dict) -> dict:
    global _offline_since
    status, body = _http("POST", endpoints()["token_endpoint"], form={
        "grant_type": "refresh_token", "refresh_token": record["refresh_token"], "client_id": CLIENT_ID})
    if status == 200 and body.get("access_token"):
        fresh = _token_record(body, previous=record)
        token_store().save(fresh)    # saved before use: the old refresh token is dead from here on
        _offline_since = None
        return fresh
    message = _server_message(body, "")
    if status in (400, 401) and body.get("error") in ("invalid_grant", "invalid_token", None, ""):
        _end_session("session_ended", message or "Your Kentucky AI sign-in ended. Sign in again.")
        raise AccountError("session_ended", message or "Your Kentucky AI sign-in ended. Sign in again.", status)
    if status == 403 or body.get("error") in ("access_denied", "unauthorized_client"):
        _end_session("not_allowed", message or NOT_ALLOWED)
        raise AccountError("not_allowed", message or NOT_ALLOWED, status)
    # Anything else (a 429 rate limit, a 408 or 404 from a proxy, a 5xx, no answer) says nothing about the sign-in: it is
    # kept and asked again next time. Only the refusals above end it (2026-12-03: one unrecognised answer to a refresh
    # deleted the stored sign-in, and the door model then read the person as signed out mid-takeoff).
    _offline_since = _offline_since or time.time()
    raise AccountError("offline", "Kentucky AI can't be reached right now.", status)


def access_token(force_refresh: bool = False) -> str:
    """A current access token, refreshed when it is about to expire. "" when signed out. Raises AccountError("offline")
    when a refresh is due and the platform cannot be reached (the caller keeps working on its last answer)."""
    global _offline_since
    with _lock:
        record = token_store().load()
        if not record or not record.get("refresh_token"):
            return ""
        if not force_refresh and record.get("access_token") and record.get("access_expires_at", 0) - time.time() > REFRESH_EARLY_S:
            return record["access_token"]
        try:
            return _refresh_locked(record)["access_token"]
        except AccountError as e:
            if e.code == "offline":
                _offline_since = _offline_since or time.time()
            raise


def token_or_empty() -> str:
    """For callers that fall back on their own when there is no usable token right now."""
    try:
        return access_token()
    except AccountError:
        return ""


def expired_token(status: int, body=None) -> bool:
    """The platform's answer to an expired or revoked access token: 401, or 403 with ``error.code == "unauthorized"``
    ("Invalid or expired access token. Refresh it..."). Any other 403 (forbidden, cancel_not_allowed, a plan that lacks the
    feature) is a refusal, never a reason to refresh. ``body``: the parsed JSON, its ``error`` object, or an httpx
    response."""
    if status == 401:
        return True
    if status != 403:
        return False
    if hasattr(body, "json") and callable(body.json):
        try:
            body = body.json()
        except ValueError:
            return False
    if not isinstance(body, dict):
        return False
    err = body.get("error") if isinstance(body.get("error"), dict) else body
    return str(err.get("code") or "") == "unauthorized"


def refreshed_token() -> str:
    """A new access token now (the old one was refused as expired), or "" when it cannot be had (signed out, refused,
    offline). Never raises."""
    try:
        return access_token(force_refresh=True)
    except AccountError:
        return ""


def authorized(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    """Call ``/api/ka/<path>`` with the account token; an expired token (expired_token) refreshes once and retries."""
    global _offline_since
    token = access_token()
    if not token:
        raise AccountError("signed_out", "Sign in to Kentucky AI first.")
    url = f"{api_base()}/{path.lstrip('/')}"
    try:
        status, answer = _http(method, url, body=body, token=token)
        if expired_token(status, answer):
            token = access_token(force_refresh=True)
            status, answer = _http(method, url, body=body, token=token)
    except AccountError as e:
        if e.code == "offline":
            _offline_since = _offline_since or time.time()
        raise
    _offline_since = None
    return status, answer


# ── who is signed in ────────────────────────────────────────────────────────────────────────────────────────────────


def _profile_from(me: dict) -> dict:
    """GET /api/ka/app/me/: sub, scopes, signed_in_at always; ``user`` {id, name, email, email_verified} plus flat name and
    email with the profile scope; ``company`` {id, name, role, can_add_paid, owner_name} plus flat role, can_add_paid and
    owner_name with the org scope. Every member may USE paid features; only can_add_paid people add or remove them."""
    user = me.get("user") if isinstance(me.get("user"), dict) else {}
    company = me.get("company") if isinstance(me.get("company"), dict) else {}
    can_add = company.get("can_add_paid", me.get("can_add_paid"))
    return {
        # the stable platform user id: what product analytics identifies a person by (never the email; analytics_config.py)
        "user_id": str(user.get("id") or me.get("sub") or ""),
        "signed_up_at": str(user.get("date_joined") or user.get("created_at") or ""),
        "name": str(user.get("name") or me.get("name") or user.get("email") or ""),
        "email": str(user.get("email") or me.get("email") or ""),
        "email_verified": bool(user.get("email_verified")),
        "company": str(company.get("name") or ""),
        "company_id": str(company.get("id") or ""),
        "role": str(company.get("role") or me.get("role") or ""),
        "can_add_paid": bool(can_add),
        "owner_name": str(company.get("owner_name") or me.get("owner_name") or ""),
        # the language chosen in the app or on the platform: one setting, kept on the account ("" = the browser's)
        "language": clean_language(user.get("language") if "language" in user else me.get("language")) or "",
    }


_LANGUAGE_RE = re.compile(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?")   # "FR" and "en-us" too: case is fixed below


def clean_language(value) -> str | None:
    """A language code ("es", "fr", "pt-BR") or None; "" stays "" (no choice: follow the browser)."""
    if value is None:
        return None
    text = str(value).strip().replace("_", "-")
    if text == "":
        return ""
    if not _LANGUAGE_RE.fullmatch(text):
        return None
    head, _, tail = text.partition("-")
    # BCP 47 spelling: region upper case ("pt-BR"), script title case ("zh-Hans"); the platform sends both in lower case
    fix = tail.upper() if len(tail) == 2 else tail.title() if len(tail) == 4 and tail.isalpha() else tail
    return head.lower() + (f"-{fix}" if tail else "")


def save_language(language: str) -> dict:
    """The language picker: kept on this computer always, and on the Kentucky AI account when signed in (POST
    /api/ka/app/language/), so the platform's pages and the app's other installs show the same language.
    Returns {language, synced}; ``synced`` is False while signed out or offline (the next sign-in carries it)."""
    code = clean_language(language)
    if code is None:
        raise AccountError("bad_language", "That is not a language code.", 400)
    set_prefs(language=code)
    if not signed_in():
        return {"language": code, "synced": False}
    # the cached account copy follows the pick first: the page reloads into the new language and then adopts the account's,
    # so a save that fails (offline, or a platform that does not offer this language) must not snap it back to the old one
    with _lock:
        record = token_store().load()
        if record and isinstance(record.get("profile"), dict):
            record["profile"] = {**record["profile"], "language": code}
            token_store().save(record)
    try:
        status, answer = authorized("POST", "app/language/", {"language": code})
    except AccountError as e:
        if e.code in ("offline", "signed_out"):
            return {"language": code, "synced": False}
        raise
    if status != 200:
        raise AccountError("offline" if status >= 500 else "bad_state", _server_message(answer, f"Kentucky AI answered {status}."), status)
    return {"language": code, "synced": True}


def fetch_profile() -> dict:
    status, me = authorized("GET", "app/me/")
    if status == 403:
        message = _server_message(me, NOT_ALLOWED)
        _end_session("not_allowed", message)
        raise AccountError("not_allowed", message, 403)
    if status != 200:
        raise AccountError("offline" if status >= 500 else "bad_state", _server_message(me, f"Kentucky AI answered {status}."), status)
    profile = _profile_from(me)
    with _lock:
        record = token_store().load()
        if record:
            record.update(profile=profile, profile_at=time.time())
            token_store().save(record)
    return profile


def remember_link(view: dict) -> None:
    """kentucky_link stores its last good answer here so a signed-in app keeps its features while offline."""
    with _lock:
        record = token_store().load()
        if record:
            record["link"] = {**view, "at": time.time()}
            token_store().save(record)


def last_link() -> dict | None:
    record = token_store().load()
    return (record or {}).get("link")


# ── the company's card (billing) ────────────────────────────────────────────────────────────────────────────────────
# Whether a card is on file, read from the platform's stacks catalogue (GET /api/ka/app/stacks/ -> billing.card_on_file;
# ka_stacks.py): the app checks it before it sends anything paid on its own (the automatic Plan Indexer job) and shows the
# Assistant's "add a card" card instead of an input that would fail. None = not known (signed out, offline, the Marketplace
# closed, an older platform without the catalogue): the app then does what it did before and the platform answers.
BILLING_TTL_S = 60.0
_billing: dict = {"at": 0.0, "value": None}
# The one platform read of the card in flight (None when none): every caller meanwhile waits for it or keeps the last answer,
# never a second read. The catalogue (GET app/stacks/) can take 10-25 s on the platform; the card form's watch (every 4 s),
# the shelf and each surface asked it again on top of the last unanswered read, and the platform's own Billing page in the
# pane waited behind them (tester 2026-12-15: its skeletons for 10-25 s).
_billing_read: threading.Event | None = None


def remember_billing(payload) -> dict | None:
    """Keep what a catalogue answer said about the card (also called by GET /api/marketplace/stacks)."""
    import ka_stacks
    got = ka_stacks.billing_of(payload)
    value = None if got is None else {**got, "indexer": ka_stacks.indexer_prices(payload), **_typical_job(payload)}
    with _lock:
        _billing.update(at=time.monotonic(), value=value)
    if value is not None and value.get("card_on_file") and not value.get("problem"):
        _clear_refusals()               # the card works again (funds added on the web): the next paid call asks
    return value


def _typical_job(payload) -> dict:
    """The added (else recommended, else first) stack's typical bid package price, for "about $4 a bid package": priced from
    its own model and Plan Indexer rates (ka_stacks.normalize), as the shelf shows it."""
    import ka_stacks
    rows = ka_stacks.normalize(payload, lambda _r: None)["stacks"] if isinstance(payload, dict) else []
    pick = next((s for s in rows if s.get("all_added")), None) or next((s for s in rows if s.get("featured")), None) or (rows[0] if rows else None)
    usd = (pick or {}).get("job_usd") or ""
    return {"job_usd": usd} if usd else {}


def forget_billing(person_changed: bool = False) -> None:
    """Ask the platform again next time; ``person_changed`` (sign-in, sign-out) also drops the last answer, which was
    someone else's card and role."""
    global _billing_read
    with _lock:
        _billing["at"] = 0.0
        _billing_read = None            # a read already on its way began before this: the next caller asks anew, and it is not kept
        if person_changed:
            _billing["value"] = None
            _catalogue["body"] = None
    if person_changed:
        _clear_refusals()               # another person, another company: its card is asked afresh


def _clear_refusals() -> None:
    try:
        import kentucky_ai
        kentucky_ai.clear_refusals()
    except Exception:  # noqa: BLE001
        pass


def billing(force: bool = False) -> dict | None:
    """``{card_on_file, problem, indexer: {drawing_page_usd, spec_page_usd, min_job_usd}, job_usd?}`` or None when not known.
    Asked at most once a minute (BILLING_TTL_S) unless ``force``; after that the last answer comes at once and is asked again
    behind it. One platform read at a time (``_shared_read``); never raises."""
    try:
        import kentucky_ai
        if not kentucky_ai.marketplace_open() or not signed_in():
            return None
    except Exception:  # noqa: BLE001
        return None
    with _lock:
        if not force and _billing["at"] and time.monotonic() - _billing["at"] < BILLING_TTL_S:
            return _billing["value"]
    return _shared_read(force)[0]


def catalogue(force: bool = False) -> dict | None:
    """The platform's stacks catalogue (``GET app/stacks/``) as it answered, for the Stack Shelf; None when it did not answer
    (signed out, offline, an older platform). The same one read as ``billing``: a read already on its way is waited for, never
    sent twice. ``force`` asks now; else a minute-old answer is kept (BILLING_TTL_S)."""
    with _lock:
        if not force and _billing["at"] and time.monotonic() - _billing["at"] < BILLING_TTL_S:
            return _catalogue["body"]
    _shared_read(force, wait=True)
    with _lock:
        return _catalogue["body"]


BILLING_WAIT_S = 30.0
_catalogue: dict = {"body": None}


def _shared_read(force: bool, wait: bool = False) -> tuple[dict | None, bool]:
    """Read the catalogue once for every caller: (the billing answer, read now). A read already on its way is waited for
    (``force`` or ``wait``, or when nothing is known yet), else its last answer is given at once. Not forced, with a last
    answer known, that answer is given at once and the read runs behind it."""
    global _billing_read
    with _lock:
        running = _billing_read
        known = _billing["value"] if _billing["at"] else None
        mine = running is None
        if mine:
            _billing_read = running = threading.Event()
    stale_ok = known is not None and not force and not wait
    if not mine:
        if stale_ok:
            return known, False
        running.wait(BILLING_WAIT_S)
        with _lock:
            return _billing["value"], False
    if stale_ok:
        threading.Thread(target=_read_billing, args=(running,), daemon=True, name="ka-billing").start()
        return known, False
    return _read_billing(running), True


def _read_billing(done: threading.Event) -> dict | None:
    global _billing_read
    try:
        try:
            status, body = authorized("GET", "app/stacks/")
        except Exception:  # noqa: BLE001 - offline or signed out: not known
            status, body = 0, None
        with _lock:
            if _billing_read is not done:   # forgotten while on its way (a model run used the allowance, another person)
                return _billing["value"]
            if status != 200:
                _billing.update(at=time.monotonic(), value=None)
                _catalogue["body"] = None
                return None
            _catalogue["body"] = body if isinstance(body, dict) else None
        return remember_billing(body)
    finally:
        with _lock:
            if _billing_read is done:
                _billing_read = None
        done.set()


def billing_known() -> dict | None:
    """The last billing answer, without asking the platform (None when none is known)."""
    with _lock:
        return _billing["value"]


def card_on_file(force: bool = False) -> bool | None:
    """True / False when the platform said, None when not known."""
    got = billing(force)
    return None if got is None else bool(got.get("card_on_file"))


def free_left(kind: str, force: bool = False) -> int:
    """What is left of the starter allowance (``pages`` | ``model_sheets`` | ``questions``) when the company has no card: 0 when
    none, not known, or a card is on file (then nothing needs it). The platform decides; this only says whether to ask it."""
    got = billing(force)
    if not got or got.get("card_on_file"):
        return 0
    part = (got.get("starter") or {}).get(kind) or {}
    left = part.get("left")
    return left if isinstance(left, int) and left > 0 else 0


def starter_runs_used() -> bool:
    """True when the platform last said the company has no card on file and its free AI takeoff runs (the starter
    allowance's ``model_sheets``) are all used: a paid model run would be refused for the card. Read from the billing
    answer already known, never a platform read on the caller's time (an older answer is asked again behind it); False
    when nothing is known, a card is on file, or the platform sent no allowance (the platform then answers itself).
    Retest 2026-12-16: Find more doors with no free runs left read the sheet for ~35 s before the refusal, then timed out."""
    known = billing_known()
    if known is None:
        return False
    got = billing() or known      # a stale answer comes back at once and is asked again behind it
    if not isinstance(got, dict) or got.get("card_on_file") is not False:
        return False
    part = (got.get("starter") or {}).get("model_sheets") if isinstance(got.get("starter"), dict) else None
    if not isinstance(part, dict):
        return False
    granted, left = part.get("granted"), part.get("left")
    return isinstance(granted, int) and granted > 0 and isinstance(left, int) and left <= 0


def free_pages_of(bill: dict | None) -> int | None:
    """The free Plan Indexer pages the platform says are left, or None when it said nothing. The platform sends the starter
    allowance (``billing.starter.pages`` {granted, left}); an older one sent ``first_set_free.pages``. Never a built-in count:
    the guide read 500 from the data while the card said a hard-coded 50 (live test 2026-12-14)."""
    if not isinstance(bill, dict):
        return None
    st = (bill.get("starter") or {}).get("pages") if isinstance(bill.get("starter"), dict) else None
    ok = lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0  # noqa: E731
    if isinstance(st, dict) and ok(st.get("left")) and ((ok(st.get("granted")) and st["granted"] > 0) or st["left"] > 0):
        return st["left"]
    free = bill.get("first_set_free")
    n = free.get("pages") if isinstance(free, dict) else None
    return n if ok(n) and n > 0 else None


def status_view(refresh: bool = False) -> dict:
    """What the app shows: ``state`` signed_in | offline | signed_out | not_allowed, the profile, and first run."""
    record = token_store().load()
    p = prefs()
    on = available()
    base = {"available": on, "platform_url": platform_url(), "api_keys_url": platform_url() + API_KEYS_PATH,
            "token_store": token_store().name, "first_run": on and not p.get("first_run_done"), "skipped": bool(p.get("skipped")),
            "required": sign_in_required(), "language": p.get("language") or "",
            "signed_out_by_user": bool(p.get("signed_out_by_user"))}
    if not record or not record.get("refresh_token"):
        err = dict(_last_error)
        state = "not_allowed" if err.get("code") == "not_allowed" else "signed_out"
        return {**base, "state": state, "profile": None, "message": err.get("message") or "",
                "reason": err.get("code") or "", "last_name": err.get("last_name") or ""}
    profile = record.get("profile")
    if refresh or not profile:
        try:
            profile = fetch_profile()
        except AccountError as e:
            if e.code in ("not_allowed", "session_ended", "signed_out"):
                return status_view()
            if e.code == "offline":
                return {**base, "state": "offline", "profile": profile, "message": "Kentucky AI can't be reached right now. "
                        "The app keeps working; your account comes back when the connection does.",
                        "since": _offline_since}
            # any other odd answer: keep the last profile rather than an error page
    if _offline_since:
        return {**base, "state": "offline", "profile": profile, "message": "Kentucky AI can't be reached right now.",
                "since": _offline_since}
    return {**base, "state": "signed_in", "profile": profile, "message": ""}


def sign_out() -> dict:
    """Revoke the refresh token at the platform (best effort, RFC 7009) and forget everything locally. The app stays
    signed out, across restarts too, until the person presses Sign in (``begin(pressed=True)``)."""
    with _lock:
        record = token_store().load()
        token_store().clear()
        _pending.clear()        # a sign-in begun before (a tab left on the authorize page) can no longer finish
    set_prefs(first_run_done=True, signed_out_by_user=True)   # before the revoke: nothing signs the app in meanwhile
    if record and record.get("refresh_token"):
        try:
            revoke = endpoints().get("revocation_endpoint")
            if revoke:
                _http("POST", revoke, form={"token": record["refresh_token"], "token_type_hint": "refresh_token",
                                            "client_id": CLIENT_ID})
        except AccountError:
            pass    # offline: the local copy is gone, which is what signing out promises here
    _last_error.clear()
    forget_billing(person_changed=True)    # the next person's card and "may add a card" are theirs, not this one's (e2e 2026-12-02)
    return status_view()


def skip() -> dict:
    """First run: "Continue without an account"."""
    set_prefs(first_run_done=True, skipped=True)
    return status_view()


def valid_portal_path(value) -> str | None:
    """A page of the portal (``/ka/...``) and nothing else, or None. The one rule for every route that sends a person to
    the platform (``/api/portal/open`` and ``/api/account/web-link`` both end here), mirrored by ``validNext`` in the page
    (lib/portal.js): no other site, no ``//`` or backslash, no control characters or spaces (header injection), and no
    ``..`` segment, plain or percent-encoded, that would climb out of /ka/."""
    import re
    import urllib.parse
    if not isinstance(value, str) or not (value == "/ka" or value.startswith("/ka/")):
        return None
    if "\\" in value or "//" in value or re.search(r"[\x00-\x20\x7f]", value):
        return None
    path = urllib.parse.unquote(urllib.parse.unquote(value.split("?", 1)[0].split("#", 1)[0]))
    if ".." in path.split("/"):
        return None
    return value


def web_link(next_path: str, pane_proof: str | None = None) -> str:
    """A one-time (60 s) link that opens ``next_path`` on the platform, signed in. Raises AccountError("ask_owner")
    with the platform's "Ask <owner> to add this." when this person may not add paid features.

    ``pane_proof``: the SHA-256 (hex) of a secret only the app's own pane will present (``pane_proof``). The platform
    keeps it with the link and skips its "Continue as ...?" step when the request carries the secret; a platform that
    does not know the field ignores it and asks as before."""
    if valid_portal_path(next_path) is None:
        raise AccountError("bad_state", "That is not a Kentucky AI page.")
    ask = {"next": next_path}
    if pane_proof:
        ask["pane_proof"] = pane_proof
    # The portal-session endpoint swaps the app's token for a short-lived, single-use portal login link; the older
    # web-link endpoint does the same where portal-session is not there yet.
    status, body = authorized("POST", "app/portal-session", ask)
    if status in (404, 405, 501):
        status, body = authorized("POST", "app/web-link/", ask)
    # 201 Created is what the platform answers for a new one-time link; any success with a link is a link
    if status in (200, 201) and isinstance(body.get("url"), str):
        url = body["url"]
        if not url.startswith(platform_url() + "/"):
            raise AccountError("bad_state", "Kentucky AI sent a link to another site; it was not opened.")
        return url
    message = _server_message(body, NOT_ALLOWED if status == 403 else f"Kentucky AI answered {status}.")
    if status == 403:
        raise AccountError("ask_owner", message, 403)
    if status >= 500:
        raise AccountError("offline", "Kentucky AI can't be reached right now.", status)
    raise AccountError("bad_state", message, status)


def pane_proof() -> tuple[str, str]:
    """(secret, its SHA-256 hex) for one sign-in link the app's pane opens. The platform gets only the hash when the link
    is minted; the pane's shell hands the secret over as a cookie no other site can set (desktop portal.rs valid_proof), so
    only the app's own pane skips the platform's "Continue as ...?" (login-CSRF) step. A browser that opens the link without
    it is still asked."""
    import hashlib
    import secrets
    secret = secrets.token_urlsafe(32)
    return secret, hashlib.sha256(secret.encode("ascii")).hexdigest()


def reset_for_tests() -> None:
    global _offline_since
    with _lock:
        _pending.clear()
        _last_error.clear()
        _discovery.clear()
        _offline_since = None
