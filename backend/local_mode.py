"""OTP_LOCAL=1: Premium as a single-user server on the person's own machine (the desktop app, or a browser at
http://127.0.0.1:<port>), on Windows, macOS and Linux.

What changes in local mode (and nothing else — every hosted feature still works when OTP_LOCAL is unset):

* Serving: one process on loopback only (``python -m local_server``: 127.0.0.1, one worker, no proxy headers).
  A middleware refuses any request that does not come from a loopback address or names a non-local Host
  (DNS-rebinding guard).
* Identity: one local seat (OTP_LOCAL_USER_NAME, default "Local estimator", role precon_manager) is the
  signed-in user for loopback requests — no sign-in page, no seat file, no Terms clickwrap (that is the hosted
  service's contract). When the shell sets OTP_LOCAL_TOKEN, the implicit identity additionally requires that
  token (``X-OTP-Local-Token`` header, or the cookie set by ``GET /api/local/session?token=…``), so another
  local user's process cannot drive the app.
* No job-alert mail of its own (no SMTP). psycopg need not be installed. Paid features go through the signed-in
  Kentucky AI account (kentucky_ai.py).
* Secrets come from the environment, which the shell provides: SPLINE_SESSION_SECRET (>= 32 chars) and
  OTP_SECRET_KEY (>= 16 chars) are required, as in production.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import re
import secrets

LOCAL_TOKEN_HEADER = "x-otp-local-token"
LOCAL_TOKEN_COOKIE = "otp_local"
DEFAULT_USER_NAME = "Local estimator"
DEFAULT_USER_EMAIL = "local@localhost"
LOCAL_ROLE = "precon_manager"
_LOCAL_HOSTNAMES = {"localhost", "127.0.0.1", "::1", "[::1]", "tauri.localhost"}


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
    """The uvicorn access line records the request target, and the shell opens ``/api/local/session?token=<local token>``:
    the token (and an OAuth code or state on the callback) must not reach a log file or a terminal, whoever reads them."""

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
    got = request.headers.get(LOCAL_TOKEN_HEADER, "") or request.cookies.get(LOCAL_TOKEN_COOKIE, "")
    return bool(got) and secrets.compare_digest(got.encode(), expected.encode())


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
