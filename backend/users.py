"""Signed browser sessions for email seats. Each request resolves the current seat
and checks its password verifier against the session's signed credential tag."""
from __future__ import annotations
import durable

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from typing import Optional

from config import ROSTER, SESSION_SECRET
import otp_users

# Session lifetime. Hosted seats sign in from a work machine, so a working week is
# plenty; OTP_SESSION_TTL_HOURS overrides it (the cookie max-age follows).
TOKEN_TTL = int(float(os.getenv("OTP_SESSION_TTL_HOURS", "") or 168) * 3600)

# Tokens are stateless HMAC blobs, so "log out" needs a server-side denylist or a stolen
# cookie would live to its expiry. Each token carries a random id (jti); logout records it
# here until the token would have expired anyway. In memory is exact for one process per
# tenant; it is also mirrored to the workspace so a restart does not resurrect sessions.
_revoked: dict[str, int] = {}
_revoked_lock = threading.Lock()
_revoked_loaded = False


def _revoked_path():
    import config
    from pathlib import Path
    return Path(config.WORKSPACE_DIR) / "revoked_sessions.json"


def _load_revoked() -> None:
    global _revoked_loaded
    if _revoked_loaded:
        return
    _revoked_loaded = True
    try:
        data = json.loads(_revoked_path().read_text())
        now = time.time()
        _revoked.update({k: int(v) for k, v in data.items() if int(v) > now})
    except (OSError, ValueError, AttributeError):
        pass


def _persist_revoked() -> None:
    try:
        p = _revoked_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(_revoked))
        os.chmod(tmp, 0o600)
        durable.replace(tmp, p)
    except OSError:
        pass   # the in-memory denylist still holds for this process


def revoke_token(token: str) -> None:
    """Invalidate one session token (logout). Unknown/garbled tokens are ignored."""
    if not token or "." not in token:
        return
    raw, _, sig = token.rpartition(".")
    if not hmac.compare_digest(sig, _sign(raw)):
        return
    try:
        payload = json.loads(_unb64(raw))
    except Exception:
        return
    jti = payload.get("jti")
    if not jti:
        return
    from collab import workspace
    if workspace.enabled():
        import db
        with db.transaction() as conn:
            conn.execute("delete from revoked_sessions where expires_at<=clock_timestamp()")
            conn.execute("insert into revoked_sessions(jti,expires_at) values(%s,to_timestamp(%s)) on conflict(jti) do nothing",(jti,int(payload.get("exp",time.time()+TOKEN_TTL))))
        return
    with _revoked_lock:
        _load_revoked()
        now = time.time()
        for k in [k for k, exp in _revoked.items() if exp <= now]:
            del _revoked[k]
        _revoked[jti] = int(payload.get("exp", now + TOKEN_TTL))
        _persist_revoked()


def role_for(name: str) -> Optional[str]:
    return ROSTER.get(name)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _sign(raw: str) -> str:
    return _b64(hmac.new(SESSION_SECRET.encode(), raw.encode(), hashlib.sha256).digest())


def _credential_tag(seat: dict) -> str:
    # Bind the session to the salted verifier without putting that verifier in a readable cookie.
    return _sign("seat-password:" + seat.get("pw", ""))


def make_token(name: str, ttl: int = TOKEN_TTL, *, user_id: str = "", seat: dict | None = None) -> str:
    payload = {"name": name, "role": ROSTER.get(name, "estimator"), "exp": int(time.time()) + ttl,
               "jti": secrets.token_urlsafe(12)}
    # Login supplies the exact row whose password it checked. A concurrent reset must
    # invalidate this login, even if it lands before the response sets the cookie.
    if seat is None:
        seat = otp_users.session_seat(name, user_id)
    if seat is not None:
        user_id = seat["email"].strip().lower()
        payload["credential"] = _credential_tag(seat)
    if user_id:
        payload["user_id"] = user_id
    raw = _b64(json.dumps(payload, separators=(",", ":")).encode())
    return f"{raw}.{_sign(raw)}"


def verify_token(token: str) -> Optional[dict]:
    if not token or "." not in token:
        return None
    raw, _, sig = token.rpartition(".")
    if not hmac.compare_digest(sig, _sign(raw)):
        return None
    try:
        payload = json.loads(_unb64(raw))
    except Exception:
        return None
    if int(payload.get("exp", 0)) < time.time():
        return None
    jti = payload.get("jti")
    if jti:
        from collab import workspace
        if workspace.enabled():
            import db
            with db.read_connection() as conn:
                if conn.execute("select jti from revoked_sessions where jti=%s and expires_at>clock_timestamp()",(jti,)).fetchone(): return None
        with _revoked_lock:
            _load_revoked()
            if jti in _revoked:
                return None
    seat = otp_users.session_seat(payload.get("name", ""), payload.get("user_id", ""))
    if not seat or not hmac.compare_digest(payload.get("credential", ""), _credential_tag(seat)):
        return None
    result = {"name": seat["name"], "role": seat.get("role") if seat.get("role") in otp_users.ROLES else "estimator"}
    if seat["email"]:
        result["user_id"] = seat["email"].strip().lower()
    from collab.config import enabled
    if enabled():
        result["email"] = seat["email"]
    return result
