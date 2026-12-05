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

    On in the desktop app (``OTP_DESKTOP=1``, set by the desktop shell): opening the app asks for a free Kentucky AI account
    and there is no "Continue without an account" (founder 2026-12-04: "Okay lets start requiring an account"). Off in a
    browser, developer checkout or self-hosted install unless ``OTP_REQUIRE_SIGN_IN=1`` is stated (a managed install that
    wants every seat signed in). ``OTP_REQUIRE_SIGN_IN=0`` stated turns it off everywhere, the desktop app included
    (e2e, a developer running the desktop shell). Free takeoff, estimating and bids stay free; only the account is asked
    for."""
    if not available():
        return False
    value = os.getenv("OTP_REQUIRE_SIGN_IN", "").strip().lower()
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    return os.getenv("OTP_DESKTOP", "") == "1"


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
    """``code``: not_allowed (beta allowlist / refused), session_ended, offline, bad_state, ask_owner, signed_out,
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
    for key in ("error_description", "detail", "message"):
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


def begin(redirect_uri: str, intent: str = "signin", next_path: str = "") -> str:
    """The authorize URL to open in the system browser. ``intent="create"`` asks the platform for its sign-up page
    (OIDC ``prompt=create``); either way the browser comes back to the same callback."""
    parsed = urllib.parse.urlsplit(redirect_uri)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "::1", "localhost") or parsed.path != "/auth/callback":
        raise AccountError("bad_state", "The sign-in callback must be this computer's loopback address.")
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
    return authorize + "?" + urllib.parse.urlencode(query)


def complete(state: str, code: str = "", error: str = "", error_description: str = "") -> dict:
    """Finish the sign-in the browser came back with: check the state, exchange the code (PKCE), store the tokens and
    read who signed in. Raises AccountError."""
    with _lock:
        flow = _pending.pop(state or "", None)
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
    return {**_finish_sign_in(body), "next": flow.get("next", "")}


def _finish_sign_in(body: dict) -> dict:
    """Store the tokens a sign-in returned (the browser's code exchange or the in-app password sign-in) and read who
    signed in. The same for both, so refresh, revoke and sign-out treat them alike."""
    record = _token_record(body, previous=None)
    with _lock:
        token_store().save(record)
    _last_error.clear()
    forget_billing(person_changed=True)    # a new sign-in may be another person: their card, their role
    set_prefs(first_run_done=True, skipped=False)
    try:
        import app_events
        app_events.track("signed_in")   # the event name only; the platform reads the account from the token it already issued
    except Exception:  # noqa: BLE001
        pass
    try:
        return status_view(refresh=True)
    except AccountError as e:
        if e.code == "not_allowed":
            raise
        return status_view()


# ── in-app sign-up and sign-in (email and password; owner decision: no browser hop) ────────────────────────────────
#
#   POST /api/ka/app/auth/signup {email, password, accept_terms_version, accept_privacy_version, app_version, client_id}
#        -> 201 {verification_required, email}: a 6-digit code is emailed; no token until the address is confirmed
#   POST /api/ka/app/auth/verify {email, code}            -> the token
#   POST /api/ka/app/auth/resend {email}                  -> 202 always
#   POST /api/ka/app/auth/login  {email, password, otp?, client_id}   -> the token (403 email_not_verified: a new code
#        was emailed, verify it; 403 browser_sign_in_required: a passkey account signs in with the browser)
#   The token is the OAuth token body {access_token, refresh_token, expires_in, scope}: refreshed and revoked as the
#   browser sign-in's are. The password is sent once, in the request body, and never stored, logged or kept after.

_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
MIN_PASSWORD = 8
PASSWORD_RESET_PATH = "/user/password/reset/"
AUTH_MESSAGES = {
    "invalid_email": "That email address doesn't look right.",
    "weak_password": f"Choose a stronger password: at least {MIN_PASSWORD} characters, not one that is easy to guess.",
    "email_in_use": "An account with this email already exists. Sign in instead, or reset your password.",
    "invalid_credentials": "That email and password don't match a Kentucky AI account.",
    "otp_required": "Enter the code from your authenticator app.",
    "otp_invalid": "That code didn't work. Check your authenticator app and try again.",
    "too_many_attempts": "Too many tries. Wait a few minutes, then try again.",
    "version_mismatch": "The Terms of Service or Privacy Policy changed. Please review them again.",
    "not_available": "Signing in here isn't available yet. Use Sign in with your browser instead.",
    "invalid_code": "That code didn't work or has expired. Check the latest email from Kentucky AI, or send a new code.",
    "email_not_verified": "Confirm your email first: we sent a 6-digit code to it.",
    "browser_sign_in_required": "This account signs in with a passkey. Use your browser to sign in.",
    "no_company": "This account isn't part of a company yet. Finish setting it up on kentucky-ai.com, then sign in.",
    "beta_closed": "New accounts aren't open right now. Try again later.",
    "https_required": "Kentucky AI refused an unsecured connection. Check this app's Kentucky AI address.",
}
_ALIASES = {"otp_invalid": "otp_invalid", "invalid_otp": "otp_invalid", "invalid_password": "weak_password",
            "rate_limited": "too_many_attempts", "terms_not_accepted": "version_mismatch"}


def password_reset_url() -> str:
    return platform_url().rstrip("/") + PASSWORD_RESET_PATH


def password_auth(mode: str, email: str, password: str, otp: str = "") -> dict:
    """Create an account ("signup") or sign in ("login") with an email and password, in the app. Raises AccountError with
    a code the card shows in words (AUTH_MESSAGES). Creating an account needs the Terms box ticked first (ka_terms)."""
    import ka_terms
    email = (email or "").strip()
    if not _EMAIL_RE.match(email):
        raise AccountError("invalid_email", AUTH_MESSAGES["invalid_email"], 400)
    if not password:
        raise AccountError("invalid_credentials", AUTH_MESSAGES["invalid_credentials"], 400)
    if ka_terms.needs_acceptance():
        raise AccountError("terms_required", "Agree to the Terms of Service and Privacy Policy to continue.", 409)
    if mode == "signup":
        if len(password) < MIN_PASSWORD:
            raise AccountError("weak_password", AUTH_MESSAGES["weak_password"], 400)
        req = ka_terms.required()
        payload = {"email": email, "password": password, "accept_terms_version": req["terms_version"],
                   "accept_privacy_version": req["privacy_version"], "app_version": ka_terms.app_version(), "client_id": CLIENT_ID}
        path = "app/auth/signup"
    else:
        payload = {"email": email, "password": password, "client_id": CLIENT_ID}
        if otp:
            payload["otp"] = re.sub(r"\s", "", otp)[:12]
        path = "app/auth/login"
    status, body = _http("POST", f"{api_base()}/{path}", body=payload)   # raises AccountError("offline") when unreachable
    payload.clear()                                                       # the password goes no further
    if status in (200, 201) and body.get("access_token") and body.get("refresh_token"):
        return _finish_sign_in(body)
    if mode == "signup" and status in (200, 201) and body.get("verification_required"):
        ka_terms.mark_sent_by_signup(email)   # the platform recorded the accepted versions with the new account
        return {"verification_required": True, "email": str(body.get("email") or email)}
    return _auth_refusal(status, body)


def verify_email(email: str, code: str) -> dict:
    """The 6-digit code emailed at sign-up (or after a sign-in refused as email_not_verified): confirms the address and
    signs in. Raises AccountError."""
    email, code = (email or "").strip(), re.sub(r"\s", "", code or "")[:12]
    if not _EMAIL_RE.match(email):
        raise AccountError("invalid_email", AUTH_MESSAGES["invalid_email"], 400)
    if not code:
        raise AccountError("invalid_code", AUTH_MESSAGES["invalid_code"], 400)
    status, body = _http("POST", f"{api_base()}/app/auth/verify", body={"email": email, "code": code, "client_id": CLIENT_ID})
    if status == 200 and body.get("access_token") and body.get("refresh_token"):
        return _finish_sign_in(body)
    return _auth_refusal(status, body)


def resend_code(email: str) -> dict:
    """Ask for a new code (the platform answers 202 whether or not the address has an account)."""
    email = (email or "").strip()
    if not _EMAIL_RE.match(email):
        raise AccountError("invalid_email", AUTH_MESSAGES["invalid_email"], 400)
    status, body = _http("POST", f"{api_base()}/app/auth/resend", body={"email": email})
    if status in (200, 202):
        return {"sent": True, "email": email}
    return _auth_refusal(status, body)


def _auth_refusal(status: int, body: dict):
    """Raise the AccountError for a refused sign-up, sign-in or code, in words (AUTH_MESSAGES)."""
    err = body.get("error") if isinstance(body.get("error"), dict) else {}
    code = str(err.get("code") or "")
    code = _ALIASES.get(code, code)
    if status == 404:
        raise AccountError("not_available", AUTH_MESSAGES["not_available"], 404)
    if status == 403 and code in ("", "not_allowed", "access_denied"):
        message = _server_message(body, NOT_ALLOWED)
        _note_refusal(message)
        raise AccountError("not_allowed", message, 403)
    if code == "version_mismatch":
        tv = str(err.get("terms_version") or "")
        if tv:
            set_prefs(terms_required={"terms_version": tv, "privacy_version": str(err.get("privacy_version") or tv),
                                      "checked_at": time.time()})
    if code in AUTH_MESSAGES:
        message = AUTH_MESSAGES[code]
        if code == "weak_password" and isinstance(err.get("rules"), list) and err["rules"]:
            message += " " + " ".join(str(r)[:200] for r in err["rules"][:5])
        out = AccountError(code, message, status)
        retry = err.get("retry_after_s") or body.get("retry_after_s")
        if code == "too_many_attempts" and retry:
            out.retry_after = int(retry)
        raise out
    if status == 401:
        raise AccountError("invalid_credentials", AUTH_MESSAGES["invalid_credentials"], 401)
    raise AccountError("bad_state", _server_message(body, f"Kentucky AI answered {status}."), status)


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
        "name": str(user.get("name") or me.get("name") or user.get("email") or me.get("email") or ""),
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
    return head.lower() + (f"-{tail.upper() if len(tail) == 2 else tail}" if tail else "")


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
    try:
        status, answer = authorized("POST", "app/language/", {"language": code})
    except AccountError as e:
        if e.code in ("offline", "signed_out"):
            return {"language": code, "synced": False}
        raise
    if status != 200:
        raise AccountError("offline" if status >= 500 else "bad_state", _server_message(answer, f"Kentucky AI answered {status}."), status)
    with _lock:
        record = token_store().load()
        if record and isinstance(record.get("profile"), dict):
            record["profile"] = {**record["profile"], "language": code}
            token_store().save(record)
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


def remember_billing(payload) -> dict | None:
    """Keep what a catalogue answer said about the card (also called by GET /api/marketplace/stacks)."""
    import ka_stacks
    got = ka_stacks.billing_of(payload)
    value = None if got is None else {**got, "indexer": ka_stacks.indexer_prices(payload), **_typical_job(payload)}
    with _lock:
        _billing.update(at=time.monotonic(), value=value)
    return value


def _typical_job(payload) -> dict:
    """The recommended (or first) stack's typical bid package price, for "about $4 a bid package"."""
    rows = [s for s in (payload.get("stacks") or []) if isinstance(s, dict)] if isinstance(payload, dict) and isinstance(payload.get("stacks"), list) else []
    pick = next((s for s in rows if s.get("all_added") is True), None) or next((s for s in rows if s.get("featured") is True), None) or (rows[0] if rows else None)
    job = pick.get("typical_job") if isinstance(pick, dict) and isinstance(pick.get("typical_job"), dict) else {}
    import ka_stacks
    usd = ka_stacks._usd(job.get("usd"))
    return {"job_usd": usd} if usd else {}


def forget_billing(person_changed: bool = False) -> None:
    """Ask the platform again next time; ``person_changed`` (sign-in, sign-out) also drops the last answer, which was
    someone else's card and role."""
    with _lock:
        _billing["at"] = 0.0
        if person_changed:
            _billing["value"] = None


def billing(force: bool = False) -> dict | None:
    """``{card_on_file, problem, indexer: {drawing_page_usd, spec_page_usd, min_job_usd}, job_usd?}`` or None when not known.
    Asked at most once a minute (BILLING_TTL_S) unless ``force``; never raises."""
    try:
        import kentucky_ai
        if not kentucky_ai.marketplace_open() or not signed_in():
            return None
    except Exception:  # noqa: BLE001
        return None
    with _lock:
        if not force and _billing["at"] and time.monotonic() - _billing["at"] < BILLING_TTL_S:
            return _billing["value"]
    try:
        status, body = authorized("GET", "app/stacks/")
    except Exception:  # noqa: BLE001 - offline or signed out: not known
        status, body = 0, None
    if status != 200:
        with _lock:
            _billing.update(at=time.monotonic(), value=None)
        return None
    return remember_billing(body)


def billing_known() -> dict | None:
    """The last billing answer, without asking the platform (None when none is known)."""
    with _lock:
        return _billing["value"]


def card_on_file(force: bool = False) -> bool | None:
    """True / False when the platform said, None when not known."""
    got = billing(force)
    return None if got is None else bool(got.get("card_on_file"))


def status_view(refresh: bool = False) -> dict:
    """What the app shows: ``state`` signed_in | offline | signed_out | not_allowed, the profile, and first run."""
    import ka_terms
    record = token_store().load()
    terms = ka_terms.view(look=bool(record and record.get("refresh_token")), force=refresh)
    p = prefs()
    on = available()
    base = {"available": on, "platform_url": platform_url(), "api_keys_url": platform_url() + API_KEYS_PATH,
            "password_reset_url": password_reset_url(),
            "token_store": token_store().name, "first_run": on and not p.get("first_run_done"), "skipped": bool(p.get("skipped")),
            "required": sign_in_required(), "language": p.get("language") or "", "terms": terms}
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
    if refresh:
        base["terms"] = ka_terms.view(look=False)   # the profile is known now: an acceptance from another account shows
    if _offline_since:
        return {**base, "state": "offline", "profile": profile, "message": "Kentucky AI can't be reached right now.",
                "since": _offline_since}
    return {**base, "state": "signed_in", "profile": profile, "message": ""}


def sign_out() -> dict:
    """Revoke the refresh token at the platform (best effort, RFC 7009) and forget everything locally."""
    with _lock:
        record = token_store().load()
        token_store().clear()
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
    set_prefs(first_run_done=True, terms=None)   # the Terms acceptance was this account's: the next one ticks the box itself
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
