"""HTTP hardening for a hosted tenant: security headers, request-size limits, CORS policy.

Kept out of main.py so the policy is readable in one place and testable without the app's
10k lines. main.py installs these three pieces and nothing else here touches routes.
"""
from __future__ import annotations

import json
import os

# ── CSP ──────────────────────────────────────────────────────────────────────
# What the SPA needs, and why each non-'self' source is there:
#  script-src 'wasm-unsafe-eval'  onnxruntime-web compiles WebAssembly (no JS eval needed)
#  style-src  'unsafe-inline'     React inline style={{}} props
#  font-src   data:               the brand fonts are self-hosted under /fonts (no third-party font host)
#  img-src    data: blob:         canvas exports, rasterised plan pages, pasted screenshots
#  media-src  blob:               recorded voice clips played back
#  worker-src blob:               pdf.js / onnxruntime spin workers from blob URLs
#  connect-src blob: data:        pdf.js and exports fetch() their own blob:/data: URLs
#  product analytics (the Kentucky AI build only): the hosts its module names (analytics_config.STATIC_CSP_SOURCES, and
#    csp_sources() for a configured region or self-hosted host); the open-source app has no such module and adds nothing
#  modules the Kentucky AI platform serves at runtime (app_modules_api.py, the local app only): script-src gets the platform's own
#    origin (ka_account.platform_url()) and connect-src the https hosts the module's manifest lists, once a manifest is kept
# frame-ancestors none + object-src none: the app is never embedded and never needs plugins.


def _analytics():
    """The product-analytics settings module (premium only), or None in the open-source app."""
    try:
        import analytics_config  # public-build: optional (the Kentucky AI build only)
        return analytics_config
    except ImportError:
        return None


def _extra(kind: str) -> str:
    hosts = (getattr(_analytics(), "STATIC_CSP_SOURCES", None) or {}).get(kind) or []
    return "".join(f" {h}" for h in hosts)


CSP = "; ".join([
    "default-src 'self'",
    f"script-src 'self' 'wasm-unsafe-eval'{_extra('script')}",
    "style-src 'self' 'unsafe-inline'",
    "font-src 'self' data:",
    "img-src 'self' data: blob:",
    "media-src 'self' blob:",
    "worker-src 'self' blob:",
    f"connect-src 'self' blob: data:{_extra('connect')}",
    "frame-src 'self' blob:",   # the marked-set PDF preview renders from a blob: URL
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])

# The app's own OAuth return. In the Kentucky AI portal pane the sign-in runs in a frame whose last hop is this page (a
# browser install: an iframe of the portal that ends on the app's callback), so this one path may be framed by the app itself.
CALLBACK_PATH = "/auth/callback"


def portal_origin() -> str:
    """The Kentucky AI portal's origin when this server shows it in a pane (the local app), else "" (a hosted tenant)."""
    try:
        import local_mode
        if not local_mode.enabled():
            return ""
        import ka_account
        return ka_account.platform_url() if ka_account.available() else ""
    except Exception:  # noqa: BLE001 — headers must never fail a request
        return ""


def csp(path: str = "") -> str:
    """The policy for this process: the static CSP above, with the portal's origin as a frame source in the local app
    (the Marketplace pane is an iframe in a browser) and the OAuth callback frameable by the app itself."""
    portal = portal_origin()
    cloud = _cloud_sources()
    for kind, hosts in analytics_sources().items():
        cloud[kind] = [*cloud.get(kind, []), *hosts]
    modules = module_sources() if portal else {}
    for kind, hosts in modules.items():
        cloud[kind] = [*cloud.get(kind, []), *(h for h in hosts if h not in cloud.get(kind, []))]
    if _is_document(path):
        _note_document(modules)
    out = []
    for directive in CSP.split("; "):
        kind = directive.split(" ", 1)[0][:-4]   # "script-src" → "script"
        if cloud.get(kind):
            directive = " ".join([directive, *cloud[kind]])
        if directive.startswith("frame-src") and portal:
            directive = f"{directive} {portal}"
        elif directive == "frame-ancestors 'none'" and path == CALLBACK_PATH and portal:
            directive = "frame-ancestors 'self'"
        out.append(directive)
    return "; ".join(out)


def analytics_sources() -> dict:
    """A configured product-analytics host the static policy does not name (analytics_config.csp_sources()), {} without one."""
    mod = _analytics()
    if mod is None:
        return {}
    try:
        return mod.csp_sources() or {}
    except Exception:  # noqa: BLE001 — headers must never fail a request
        return {}


def module_sources() -> dict:
    """The hosts a module the Kentucky AI platform serves to this app needs (app_modules_api.py: the platform's own origin for the
    script, and the https hosts its manifest lists), from the kept manifest; {} without one. Only in the local app (csp())."""
    try:
        import app_modules_api
        return app_modules_api.csp_sources() or {}
    except Exception:  # noqa: BLE001 — headers must never fail a request
        return {}


def _is_document(path: str) -> bool:
    """A page (the SPA's index.html for "/" and its routes), not an API call or a static file: its policy is the one scripts run under."""
    last = path.rsplit("/", 1)[-1]
    return not path.startswith(("/api/", "/assets/", "/auth/")) and "." not in last


def _note_document(sources: dict) -> None:
    try:
        import app_modules_api
        app_modules_api.note_document_policy(sources)
    except Exception:  # noqa: BLE001
        pass


def _cloud_sources() -> dict:
    """Google Drive / Microsoft 365 sync hosts, only when a provider is configured (cloud_sync.py)."""
    try:
        import cloud_sync
        return cloud_sync.csp_sources()
    except Exception:  # noqa: BLE001 — headers must never fail a request
        return {}


def permissions_policy() -> str:
    """The base policy, except that in the local app the Kentucky AI portal's origin (and no other) may use the Payment
    Request API, so wallet buttons (Apple Pay, Google Pay) can work on the portal's billing page in the pane. The pane's
    iframe carries ``allow="payment"``, which delegates to its own origin only."""
    base = BASE_HEADERS["permissions-policy"]
    portal = portal_origin()
    return base.replace("payment=()", f'payment=("{portal}")') if portal else base


BASE_HEADERS = {
    "content-security-policy": CSP,
    "x-content-type-options": "nosniff",
    "referrer-policy": "strict-origin-when-cross-origin",
    "x-frame-options": "DENY",   # legacy twin of frame-ancestors
    # The assistant uses the microphone (voice) and screen share; nothing else is requested.
    "permissions-policy": "microphone=(self), display-capture=(self), camera=(), geolocation=(), payment=(), usb=()",   # see permissions_policy()
    "cross-origin-opener-policy": "same-origin",
}
HSTS = "max-age=31536000; includeSubDomains"


def is_https(scope) -> bool:
    """True when the request reached us over TLS, directly or via the proxy
    (uvicorn --proxy-headers rewrites scope['scheme'] from X-Forwarded-Proto)."""
    if scope.get("scheme") in ("https", "wss"):
        return True
    import config
    return bool(config.SECURE_COOKIES)


class SecurityHeaders:
    """Pure-ASGI so streaming responses (assistant SSE, file downloads) are not buffered."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        https = is_https(scope)
        path = scope.get("path", "")

        async def _send(msg):
            if msg["type"] == "http.response.start":
                have = {k.lower() for k, _ in msg.get("headers", [])}
                headers = list(msg.get("headers", []))
                frameable = path == CALLBACK_PATH and portal_origin()
                for k, v in {**BASE_HEADERS, "content-security-policy": csp(path), "permissions-policy": permissions_policy(),
                             **({"x-frame-options": "SAMEORIGIN"} if frameable else {})}.items():
                    if k.encode() not in have:
                        headers.append((k.encode(), v.encode()))
                if https and b"strict-transport-security" not in have:
                    headers.append((b"strict-transport-security", HSTS.encode()))
                if path.startswith("/api/") and b"cache-control" not in have:
                    headers.append((b"cache-control", b"no-store"))
                msg = {**msg, "headers": headers}
            await send(msg)

        await self.app(scope, receive, _send)


# ── request size ──────────────────────────────────────────────────────────────
# Plan sets are big (the client slices the largest into chunks), JSON bodies are not.
# Enforced here, not only at the proxy, so a deploy without Caddy is still bounded.
def _mb(name: str, default: int) -> int:
    try:
        return int(float(os.getenv(name, "") or default) * 1024 * 1024)
    except ValueError:
        return default * 1024 * 1024


def upload_limit() -> int:
    return _mb("OTP_MAX_UPLOAD_MB", 1024)


def body_limit() -> int:
    return _mb("OTP_MAX_BODY_MB", 64)


class BodyLimit:
    """Reject over-size request bodies: by Content-Length up front, and by counting bytes
    for chunked/streamed bodies that declare none. multipart/octet-stream bodies get the
    upload limit; everything else (JSON, forms) the much smaller body limit."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)
        hdrs = {k.lower(): v for k, v in scope.get("headers", [])}
        ctype = hdrs.get(b"content-type", b"").lower()
        limit = upload_limit() if (ctype.startswith(b"multipart/") or ctype.startswith(b"application/octet-stream")) else body_limit()
        declared = hdrs.get(b"content-length")
        try:
            if declared is not None and int(declared) > limit:
                return await self._too_large(send, limit)
        except ValueError:
            return await self._too_large(send, limit)

        seen = 0
        tripped = False   # a framework parser may swallow our exception and answer 400 itself
        replied = False

        async def _receive():
            nonlocal seen, tripped
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > limit:
                    tripped = True
                    raise _TooLarge()
            return msg

        async def _send(msg):
            nonlocal replied
            if tripped:
                # Whatever the app tried to say, the honest answer is 413 (once).
                if not replied:
                    replied = True
                    await self._too_large(send, limit)
                return
            await send(msg)

        try:
            await self.app(scope, _receive, _send)
        except _TooLarge:
            if not replied:
                await self._too_large(send, limit)

    @staticmethod
    async def _too_large(send, limit):
        body = json.dumps({"detail": f"request body exceeds the {limit // (1024 * 1024)} MB limit"}).encode()
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                                (b"connection", b"close")]})
        await send({"type": "http.response.body", "body": body})


class _TooLarge(Exception):
    pass


# ── CORS ──────────────────────────────────────────────────────────────────────
def cors_origins() -> list[str]:
    """Allowed cross-origin callers. Production default: none (the SPA is served same-origin
    by this process, so no CORS is needed). OTP_CORS_ORIGINS (comma list) opts specific
    origins in; OTP_DEV_CORS=1 adds the local Vite dev origins and must never be set on a host."""
    out = [o.strip() for o in os.getenv("OTP_CORS_ORIGINS", "").split(",") if o.strip() and o.strip() != "*"]
    if os.getenv("OTP_DEV_CORS", "").strip().lower() in ("1", "true", "yes"):
        out += ["http://localhost:5173", "http://127.0.0.1:5173"]
    return out
