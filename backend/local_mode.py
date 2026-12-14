"""OTP_LOCAL=1: Premium as a single-user server on the person's own machine (the desktop app, or a browser at
http://127.0.0.1:<port>), on Windows, macOS and Linux.

What changes in local mode (and nothing else — every hosted feature still works when OTP_LOCAL is unset):

* Serving: one process on loopback only (``python -m local_server``: 127.0.0.1, one worker, no proxy headers).
  A middleware refuses any request that does not come from a loopback address or names a non-local Host
  (DNS-rebinding guard).
* Identity: one local seat (OTP_LOCAL_USER_NAME, default "Local estimator", role precon_manager) is the
  signed-in user for loopback requests — no sign-in page, no seat file, no Terms clickwrap (that is the hosted
  service's contract). When the shell sets OTP_LOCAL_TOKEN, the implicit identity additionally requires its
  header, or the per-process browser cookie set by a one-use ``GET /api/local/session?code=…`` handoff.
* No job-alert mail of its own (no SMTP). psycopg need not be installed. Paid features go through the signed-in
  Kentucky AI account (kentucky_ai.py).
* Secrets come from the environment, which the shell provides: SPLINE_SESSION_SECRET (>= 32 chars) and
  OTP_SECRET_KEY (>= 16 chars) are required, as in production.
"""
from __future__ import annotations

import ipaddress
import hashlib
import hmac
import logging
import os
import re
import secrets
import threading
import time

LOCAL_TOKEN_HEADER = "x-otp-local-token"
LOCAL_TOKEN_COOKIE = "otp_local"
DEFAULT_USER_NAME = "Local estimator"
DEFAULT_USER_EMAIL = "local@localhost"
LOCAL_ROLE = "precon_manager"
_LOCAL_HOSTNAMES = {"localhost", "127.0.0.1", "::1", "[::1]", "tauri.localhost"}
HANDOFF_TTL_SECONDS = 300
_HANDOFF_USED_LIMIT = 8192
_fallback_handoff_key = secrets.token_bytes(32)  # direct TestClient use; local_server sets a fresh key at start
_used_handoffs: dict[str, int] = {}
_handoff_lock = threading.Lock()


def handoff_key() -> bytes:
    """A fresh key per local-server process, shared with the shell through the child environment."""
    value = os.environ.get("OTP_LOCAL_HANDOFF_KEY", "")
    if not value:
        return _fallback_handoff_key
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise RuntimeError("OTP_LOCAL_HANDOFF_KEY must be 64 lowercase hex characters")
    return bytes.fromhex(value)


def browser_token() -> str:
    """The browser cookie is valid for this process only, not the persisted install token."""
    return hmac.new(handoff_key(), b"otp-local-browser-v1|" + token().encode(), hashlib.sha256).hexdigest()


def _handoff_mac(port: int, issued_at: int, nonce: str) -> str:
    message = f"otp-local-handoff-v1|{port}|{issued_at}|{nonce}".encode()
    return hmac.new(handoff_key(), message, hashlib.sha256).hexdigest()


def issue_handoff(port: int) -> str:
    """Mint a signed, one-use URL code locally; no secret is sent to a loopback listener."""
    if not enabled() or not token() or not 1 <= port <= 65535:
        raise RuntimeError("local handoffs need a local seat token and bound port")
    issued_at = int(time.time())
    nonce = secrets.token_hex(16)
    return f"1.{issued_at}.{nonce}.{_handoff_mac(port, issued_at, nonce)}"


def consume_handoff(code: str) -> bool:
    """Check the per-process signature and port, then atomically reject later uses."""
    if not enabled() or not token():
        return False
    match = re.fullmatch(r"1\.([0-9]{1,12})\.([0-9a-f]{32})\.([0-9a-f]{64})", code or "")
    if not match:
        return False
    raw_port = os.environ.get("OTP_LOCAL_PORT", "")
    if not raw_port.isascii() or not raw_port.isdigit():
        return False
    port = int(raw_port)
    if not 1 <= port <= 65535:
        return False
    issued_at, nonce, signature = int(match[1]), match[2], match[3]
    if str(issued_at) != match[1]:  # one spelling per signed code, so replay tracking cannot be evaded
        return False
    now = int(time.time())
    if issued_at > now or now - issued_at >= HANDOFF_TTL_SECONDS:
        return False
    if not secrets.compare_digest(signature, _handoff_mac(port, issued_at, nonce)):
        return False
    with _handoff_lock:
        for used, deadline in list(_used_handoffs.items()):
            if deadline <= now:
                del _used_handoffs[used]
        if code in _used_handoffs or len(_used_handoffs) >= _HANDOFF_USED_LIMIT:
            return False
        _used_handoffs[code] = issued_at + HANDOFF_TTL_SECONDS
        return True


def enabled() -> bool:
    return os.environ.get("OTP_LOCAL", "").strip() == "1"


def user_name() -> str:
    return os.environ.get("OTP_LOCAL_USER_NAME", "").strip() or DEFAULT_USER_NAME


def user_email() -> str:
    return os.environ.get("OTP_LOCAL_USER_EMAIL", "").strip().lower() or DEFAULT_USER_EMAIL


def identity() -> dict:
    return {"name": user_name(), "role": LOCAL_ROLE, "email": user_email()}


def token() -> str:
    return os.environ.get("OTP_LOCAL_TOKEN", "").strip()


def check_environment() -> None:
    """Refuse to boot local mode on missing secrets (the shell provides them) or hosted-only settings that would
    otherwise turn on behaviour local mode does not support."""
    problems = []
    if len(os.environ.get("SPLINE_SESSION_SECRET", "").strip()) < 32:
        problems.append("SPLINE_SESSION_SECRET (>= 32 random chars)")
    if len(os.environ.get("OTP_SECRET_KEY", "").strip()) < 16:
        problems.append("OTP_SECRET_KEY (>= 16 random chars, the token encryption secret)")
    key = os.environ.get("OTP_LOCAL_HANDOFF_KEY", "")
    if (os.environ.get("OTP_DESKTOP") == "1" or key) and not re.fullmatch(r"[0-9a-f]{64}", key):
        problems.append("OTP_LOCAL_HANDOFF_KEY (64 lowercase hex characters per launch)")
    if problems:
        raise RuntimeError("OTP_LOCAL=1 needs " + " and ".join(problems) + " in the environment")
    if os.environ.get("OTP_MULTI_REPLICA", "0") == "1":
        raise RuntimeError("OTP_LOCAL=1 is a single process; unset OTP_MULTI_REPLICA")
    if os.environ.get("OTP_COLLAB_STORE", "files").strip() != "files":
        raise RuntimeError("OTP_LOCAL=1 keeps projects in files; unset OTP_COLLAB_STORE (the hosted Postgres store)")


def _loopback(host: str) -> bool:
    if not host:
        return False
    if host in ("localhost", "testclient"):  # Starlette's TestClient reports "testclient"
        return True
    try:
        return ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _host_allowed(host_header: str) -> bool:
    host = (host_header or "").strip().lower()
    if not host:
        return True  # HTTP/1.0 without Host: only reachable from loopback anyway
    if host.startswith("["):
        name = host[: host.find("]") + 1] if "]" in host else host
    else:
        name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    extra = {h.strip().lower() for h in os.environ.get("OTP_LOCAL_ALLOWED_HOSTS", "").split(",") if h.strip()}
    return name in _LOCAL_HOSTNAMES or name in extra or name == "testserver"


_TOKEN_QUERY = re.compile(r"([?&](?:token|access_token|code|state)=)[^&\s\"']*", re.IGNORECASE)


class RedactAccessLog(logging.Filter):
    """Hide browser handoff codes, legacy tokens, and OAuth callback secrets from access lines."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(_TOKEN_QUERY.sub(r"\1<redacted>", a) if isinstance(a, str) else a for a in record.args)
        if isinstance(record.msg, str):
            record.msg = _TOKEN_QUERY.sub(r"\1<redacted>", record.msg)
        return True


def redact_access_log() -> None:
    """Install the filter on uvicorn's access logger (once)."""
    log = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, RedactAccessLog) for f in log.filters):
        log.addFilter(RedactAccessLog())


def request_is_local(scope) -> bool:
    client = scope.get("client")
    if not client or not _loopback(str(client[0])):
        return False
    for key, value in scope.get("headers") or ():
        if key == b"host":
            return _host_allowed(value.decode("latin-1"))
    return True


def token_ok(request) -> bool:
    expected = token()
    if not expected:
        return True
    header = request.headers.get(LOCAL_TOKEN_HEADER, "")
    cookie = request.cookies.get(LOCAL_TOKEN_COOKIE, "")
    return (bool(header) and secrets.compare_digest(header.encode(), expected.encode())) or (
        bool(re.fullmatch(r"[0-9a-f]{64}", cookie)) and
        secrets.compare_digest(cookie.encode("ascii"), browser_token().encode("ascii")))


def implicit_user(request) -> dict | None:
    """The local seat for a loopback caller in local mode, else None (the normal 401 follows)."""
    if not enabled() or not request_is_local(request.scope) or not token_ok(request):
        return None
    return identity()


class LoopbackOnly:
    """ASGI middleware: in local mode, refuse non-loopback callers and foreign Host headers (DNS rebinding)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") in ("http", "websocket") and enabled() and not request_is_local(scope):
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            body = b'{"detail":"this local server only answers this computer"}'
            await send({"type": "http.response.start", "status": 403,
                        "headers": [(b"content-type", b"application/json"),
                                    (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)
