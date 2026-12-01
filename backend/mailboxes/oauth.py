"""Connecting a mailbox: the OAuth 2.0 authorization-code flow with a single-use state (CSRF) bound to the person who
started it, and PKCE (S256). Tokens go straight to tokens.py; a refresh happens a minute before the access token
expires. The app's client id/secret come from the server environment, which an admin sets; with none set the Connect
buttons say so instead of failing.

Scopes are the least each provider allows for "read job mail, draft and send replies":
  Gmail      gmail.readonly + gmail.compose. gmail.readonly is a Google RESTRICTED scope: a public app needs Google's
             verification and a CASA security assessment; in Testing mode up to 100 named test users can connect.
  Microsoft  Mail.ReadWrite + Mail.Send + offline_access (+ openid email, to learn the address from the ID token).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
from urllib.parse import urlencode

import inbox
from mailboxes import http, store, tokens

STATE_TTL_S = 600
REFRESH_EARLY_S = 60

GMAIL_SCOPES = ("https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.compose")
MS_SCOPES = ("offline_access", "openid", "email", "https://graph.microsoft.com/Mail.ReadWrite",
             "https://graph.microsoft.com/Mail.Send")


def _ms_tenant() -> str:
    return (os.getenv("MS_OAUTH_TENANT") or "common").strip() or "common"


def client(provider: str) -> tuple[str, str]:
    if provider == "gmail":
        return (os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip(), os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip())
    if provider == "outlook":
        return (os.getenv("MS_OAUTH_CLIENT_ID", "").strip(), os.getenv("MS_OAUTH_CLIENT_SECRET", "").strip())
    raise ValueError("unknown mail provider")


# Kentucky AI holds the Google / Microsoft OAuth apps for OpenTakeoff (no client secret ships in a desktop app): with
# no client of its own, the workspace signs in through the platform (/mail/oauth/<provider>/start) and exchanges and
# refreshes there (/api/ka/mail/oauth/token). Its own client id/secret, when an admin sets them, always win.
_BROKER = {"at": 0.0, "providers": {}}
_BROKER_TTL_S = 300
_PLATFORM_NAME = {"gmail": "google", "outlook": "microsoft"}


def _platform_api() -> str:
    import kentucky_link
    return kentucky_link.base_url().rstrip("/")


def _platform_root() -> str:
    api = _platform_api()
    return api[: -len("/api/ka")] if api.endswith("/api/ka") else api


def own_client(provider: str) -> bool:
    return all(client(provider))


def brokered(provider: str) -> bool:
    """Whether Kentucky AI offers this provider's sign-in (asked at most every 5 minutes)."""
    if own_client(provider) or os.getenv("MAILBOX_OAUTH_BROKER", "1").strip() == "0":
        return False
    now = time.time()
    if now - _BROKER["at"] > _BROKER_TTL_S:
        try:
            with http.client() as c:
                r = c.get(_platform_api() + "/mail/oauth/providers")
            if r.status_code == 200 and isinstance(r.json(), dict):
                _BROKER["providers"] = r.json()
        except Exception:   # noqa: BLE001 - unreachable: keep what it said last
            pass
        _BROKER["at"] = now
    return bool(_BROKER["providers"].get(provider))


def configured(provider: str) -> bool:
    return own_client(provider) or brokered(provider)


def any_configured() -> bool:
    return configured("gmail") or configured("outlook")


def authorize_url(provider: str) -> str:
    return ("https://accounts.google.com/o/oauth2/v2/auth" if provider == "gmail"
            else f"https://login.microsoftonline.com/{_ms_tenant()}/oauth2/v2.0/authorize")


def token_url(provider: str) -> str:
    return ("https://oauth2.googleapis.com/token" if provider == "gmail"
            else f"https://login.microsoftonline.com/{_ms_tenant()}/oauth2/v2.0/token")


def redirect_uri(request_origin: str = "") -> str:
    """Where the provider sends the person back. One fixed URI per workspace host, registered on the OAuth app:
    MAILBOX_OAUTH_REDIRECT_URI, else the workspace's public origin (OTP_PUBLIC_URL / SPLINE_PUBLIC_URL), else the
    origin the request came in on."""
    import config
    explicit = os.getenv("MAILBOX_OAUTH_REDIRECT_URI", "").strip()
    if explicit:
        return explicit
    origin = (os.getenv("OTP_PUBLIC_URL", "").strip() or config.PUBLIC_URL or request_origin).rstrip("/")
    return f"{origin}/api/mailbox/oauth/callback"


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def start(provider: str, *, owner: str, owner_name: str, shared: bool, redirect: str) -> str:
    """The provider's consent URL for this person; the state and PKCE verifier wait (10 minutes, single use)."""
    client_id, _secret = client(provider)
    via_platform = not own_client(provider) and brokered(provider)
    if not client_id and not via_platform:
        raise http.ProviderError("This workspace has no OAuth app for that provider yet; an admin adds it.", 501)
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    with inbox.connection() as conn:
        conn.execute("DELETE FROM mailbox_oauth_states WHERE created < ?", (time.time() - STATE_TTL_S,))
        conn.execute("INSERT INTO mailbox_oauth_states (state, verifier, provider, owner, owner_name, shared, redirect_uri, created)"
                     " VALUES (?,?,?,?,?,?,?,?)", (state, verifier, provider, owner, owner_name[:120], 1 if shared else 0,
                                                   redirect, time.time()))
    if via_platform:
        # Kentucky AI's start page: its own state and PKCE with the provider; it sends the person back to ``redirect``
        # with a one-time code only this verifier can redeem
        q = {"redirect_uri": redirect, "state": state, "code_challenge_method": "S256",
             "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest())}
        return f"{_platform_root()}/mail/oauth/{_PLATFORM_NAME[provider]}/start?{urlencode(q)}"
    query = {"client_id": client_id, "redirect_uri": redirect, "response_type": "code", "state": state,
             "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256"}
    if provider == "gmail":
        query.update(scope=" ".join(GMAIL_SCOPES), access_type="offline", prompt="consent", include_granted_scopes="true")
    else:
        query.update(scope=" ".join(MS_SCOPES), response_mode="query", prompt="select_account")
    return f"{authorize_url(provider)}?{urlencode(query)}"


def _take_state(state: str, owner: str) -> dict:
    with inbox.connection() as conn:
        r = conn.execute("SELECT * FROM mailbox_oauth_states WHERE state=?", (state or "",)).fetchone()
        if r:
            conn.execute("DELETE FROM mailbox_oauth_states WHERE state=?", (state,))   # single use, whatever happens next
    if not r or r["created"] < time.time() - STATE_TTL_S:
        raise http.ProviderError("That sign-in link expired; start Connect again.", 400)
    if r["owner"] != owner:
        raise http.ProviderError("That sign-in was started by someone else; start Connect again.", 403)
    return {k: r[k] for k in r.keys()}


def _exchange(provider: str, form: dict) -> dict:
    client_id, client_secret = client(provider)
    with http.client() as c:
        if own_client(provider):
            r = http.check(c.post(token_url(provider), data={"client_id": client_id, "client_secret": client_secret, **form}),
                           "Token exchange")
        else:   # signed in through Kentucky AI: it holds the secret, so the exchange and every refresh go there
            r = http.check(c.post(_platform_api() + "/mail/oauth/token", data={"provider": provider, **form}), "Token exchange")
    data = r.json()
    if not data.get("access_token"):
        raise http.ProviderError("The provider returned no access token", 502)
    return {"access_token": data["access_token"], "refresh_token": data.get("refresh_token") or "",
            "expires_at": time.time() + float(data.get("expires_in") or 3600), "scope": data.get("scope") or "",
            "id_token": data.get("id_token") or ""}


def _id_token_address(id_token: str) -> str:
    """The signed-in address from a Microsoft ID token received directly from the token endpoint over TLS (OpenID
    Connect Core 3.1.3.7: no signature check is needed for a token from the token endpoint)."""
    try:
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return ""
    return str(claims.get("email") or claims.get("preferred_username") or "").strip().lower()


def finish(state: str, code: str, *, owner: str) -> dict:
    """Complete a connection: exchange the code, learn the address, store the tokens and the mailbox record."""
    from mailboxes import gmail, outlook
    pending = _take_state(state, owner)
    provider = pending["provider"]
    grant = _exchange(provider, {"grant_type": "authorization_code", "code": code, "redirect_uri": pending["redirect_uri"],
                                 "code_verifier": pending["verifier"]})
    if not grant["refresh_token"]:
        raise http.ProviderError("The provider did not grant offline access; remove the app's access and connect again.", 400)
    address = (gmail.address(grant["access_token"]) if provider == "gmail"
               else _id_token_address(grant.pop("id_token", "")) or outlook.address(grant["access_token"]))
    grant.pop("id_token", None)
    if not address or "@" not in address:
        raise http.ProviderError("The provider did not say which mailbox this is", 502)
    row = store.upsert(provider, address, owner=pending["owner"], owner_name=pending["owner_name"], shared=bool(pending["shared"]))
    tokens.save(row["id"], grant)
    return row


def access_token(row: dict) -> str:
    """A live access token for this mailbox, refreshed when it is about to expire. A refused refresh marks the
    mailbox for reconnecting (its sync and its sends stop until the person connects again)."""
    held = tokens.load(row["id"])
    if not held.get("refresh_token"):
        store.update(row["id"], status="reconnect", last_error="Connect this mailbox again.")
        raise http.ProviderError("This mailbox needs connecting again (Settings).", 409, reconnect=True)
    if held.get("access_token") and float(held.get("expires_at") or 0) > time.time() + REFRESH_EARLY_S:
        return held["access_token"]
    try:
        fresh = _exchange(row["provider"], {"grant_type": "refresh_token", "refresh_token": held["refresh_token"],
                                            **({"scope": " ".join(MS_SCOPES)} if row["provider"] == "outlook" else {})})
    except http.ProviderError as error:
        if error.reconnect or error.status in (400, 401):
            store.update(row["id"], status="reconnect", last_error="The provider no longer accepts this connection; connect again.")
            raise http.ProviderError("This mailbox needs connecting again (Settings).", 409, reconnect=True) from None
        raise
    fresh.pop("id_token", None)
    if not fresh["refresh_token"]:
        fresh["refresh_token"] = held["refresh_token"]   # Google keeps the old one; Microsoft rotates it
    tokens.save(row["id"], fresh)
    return fresh["access_token"]


def revoke(row: dict) -> bool:
    """Withdraw the grant at the provider where it allows an app to (Google). Microsoft has no app-side revoke; the
    stored tokens are deleted either way and the person can remove the app at myapps.microsoft.com."""
    held = tokens.load(row["id"])
    token = held.get("refresh_token") or held.get("access_token")
    if row["provider"] != "gmail" or not token:
        return False
    try:
        with http.client() as c:
            r = c.post("https://oauth2.googleapis.com/revoke", data={"token": token})
        return r.status_code == 200
    except Exception:   # noqa: BLE001 - the tokens are deleted regardless
        return False
