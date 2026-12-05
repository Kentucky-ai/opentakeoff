"""Routes for the Kentucky AI account (ka_account.py) and the Marketplace page.

    POST /api/account/start      {intent: signin|create} -> {authorize_url}; the frontend opens it in the system browser
    GET  /auth/start             the same, as a redirect (a browser tab opened straight at it)
    GET  /auth/callback          the platform's redirect back: exchanges the code (PKCE) and stores the tokens
    GET  /api/account            who is signed in (state signed_in | offline | signed_out | not_allowed), first run
    POST /api/account/signout    revoke and forget the tokens
    POST /api/account/skip       first run: continue without an account
    POST /api/account/signup     {email, password}: create the account in the app (the Terms box ticked first)
    POST /api/account/login      {email, password, otp?}: sign in in the app (no browser)
    POST /api/account/verify     {email, code}: the 6-digit code emailed at sign-up; signs in
    POST /api/account/resend     {email}: a new code
    GET  /api/account/terms      the Terms of Service and Privacy Policy versions required and accepted (ka_terms.py)
    POST /api/account/terms/accept {terms_version, privacy_version}: the box was ticked (required before /start)
    POST /api/account/web-link   {next} -> {url}: a one-time link that opens a platform page signed in
    POST /api/account/language   {language} -> {language, synced}: the language, shared with the platform account
    GET  /api/marketplace        My stack: extensions, models, the Assistant's model, prices for the signed out
    GET  /api/marketplace/stacks Featured stacks to offer (the platform's catalogue, else the built-in one), each marked active or not
    POST /api/kentucky/refresh   ask Kentucky AI again now (window focus, right after a Marketplace change)

The callback carries no app session (the system browser has none): the one-time ``state`` from /start is its proof.
"""
from __future__ import annotations

import html
import os
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

import hosted_workspace
import ka_account
import ka_stacks
import ka_terms
import kentucky_link
from deps import current_user

router = APIRouter()

# What each extension does and costs, shown to everyone (signed out: with a sign-in button, never an error page).
EXTENSIONS = [
    {"id": "plan-indexer", "name": "Plan Indexer", "price": "5¢ a drawing page, 3¢ a spec page, $2 minimum per upload", "unit": "page", "price_cents": 5,
     "what": "Reads every sheet's schedules, legends and tags once, so Schedules opens on the canvas and the Assistant "
             "can find more doors from the door schedule and the tags across the set.",
     "powers": ["Schedules on the canvas", "Find more doors"], "path": "/ka/extensions/plan-indexer/"},
    # hosted workspaces only (hosted_workspace.py): GET /api/marketplace leaves it out everywhere else
    {"id": "teams", "name": "Teams", "price": "$10 a seat a month", "unit": "seat", "price_cents": 1000,
     "what": "Work on the same projects together, live, each from their own app: shared projects, presence and comments.",
     "powers": ["Shared projects", "Live presence"], "path": "/ka/extensions/teams/"},
]
MODELS_PATH = "/ka/models/"
BILLING_PATH = "/ka/billing/"

# Which app features a model powers, when the platform does not say (by the model's id).
_FEATURE_HINTS = [
    ("floor", ["Floor takeoff: the rooms on a sheet (the floor model)"]),
    ("door", ["Find more doors"]),
    ("wall", ["Wall takeoff"]),
]


def _features_for(row: dict) -> list[str]:
    powers = row.get("powers") or row.get("features")
    if isinstance(powers, list) and all(isinstance(p, str) for p in powers):
        return powers[:8]
    ident = str(row.get("id") or "").lower()
    for needle, features in _FEATURE_HINTS:
        if needle in ident:
            return features
    if row.get("kind") in ("llm", "chat", "model"):
        return ["The Assistant and AI reading of your plans"]
    return []


def _usd(value) -> str:
    """"4.00" -> "$4", "0.5" -> "$0.50", "0.015" -> "$0.015"; "" when it is not an amount."""
    from decimal import Decimal, InvalidOperation
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return ""
    if not d.is_finite() or d < 0:
        return ""
    if d == d.to_integral_value():
        return f"${int(d)}"
    cents = d.quantize(Decimal("0.01"))
    return f"${cents if cents == d else d.normalize():f}"


def _row_price(row: dict) -> str:
    """An added extension's price, from the fields the platform's catalogue row carries: ``price_month_usd`` (a monthly fee:
    Cloud Backup) or ``price_per_<unit>_usd`` (per use: Mail ingestion's ``price_per_message_usd``). The Marketplace listed
    both with an empty price (app e2e 2026-11-25)."""
    month = _usd(row.get("price_month_usd"))
    if month:
        return f"{month} / month"
    for key, value in row.items():
        m = re.fullmatch(r"price_per_([a-z_]+)_usd", str(key))
        if m and _usd(value):
            return f"{_usd(value)} per {m.group(1).replace('_', ' ')}"
    return ""


def _own_model_id(row: dict) -> int | None:
    """A company's own model carries its numeric id on /v1/models; a ready-made (hosted) model is known by its slug."""
    for key in ("model_id", "numeric_id", "pk", "db_id"):
        value = row.get(key)
        if isinstance(value, int) or (isinstance(value, str) and value.isdigit()):
            return int(value)
    return None


def _page_path(row: dict) -> str | None:
    """The row's own ``page_url`` (a /ka/ path, or a URL on the platform's host), when the platform sends one."""
    url = row.get("page_url")
    if not isinstance(url, str) or not url:
        return None
    from urllib.parse import urlsplit
    import ka_account
    parts = urlsplit(url)
    if parts.scheme and f"{parts.scheme}://{parts.netloc}" != ka_account.platform_url():
        return None             # never a link to another site
    return parts.path if parts.path.startswith("/ka/") else None


def _model_path(row: dict) -> str:
    """Its platform page: the row's ``page_url`` when sent (platform 8c26651: every row has ``source`` "own" | "hosted" |
    "extension" and ``page_url``); else /ka/models/<numeric id>/ for the company's own model and
    /ka/models/hosted/<slug>/ for a ready-made one."""
    page = _page_path(row)
    if page:
        return page
    own = _own_model_id(row)
    if row.get("source") == "hosted":
        own = None
    if own is not None:
        return f"{MODELS_PATH}{own}/"
    from urllib.parse import quote
    return f"{MODELS_PATH}hosted/{quote(str(row.get('id') or ''), safe='')}/"


def _pages_used(row: dict) -> int | None:
    usage = row.get("usage") if isinstance(row.get("usage"), dict) else {}
    for value in (usage.get("pages"), usage.get("pages_used"), row.get("pages_used"), row.get("pages")):
        if isinstance(value, (int, float)):
            return int(value)
    return None


def _local_port(request: Request) -> int:
    return int(request.url.port or os.getenv("OTP_LOCAL_PORT") or 8765)


def _error(e: ka_account.AccountError) -> JSONResponse:
    # in-app sign-in's own refusals are 400/409/429 (never 401: that would read as this app's session ending)
    status = {"not_allowed": 403, "ask_owner": 403, "offline": 503, "unavailable": 503, "not_available": 503, "signed_out": 401,
              "session_ended": 401, "email_in_use": 409, "version_mismatch": 409, "terms_required": 409,
              "too_many_attempts": 429, "email_not_verified": 409, "browser_sign_in_required": 409, "no_company": 403,
              "beta_closed": 403, "https_required": 502}.get(e.code, 400)
    detail = {"code": e.code, "message": str(e)}
    if getattr(e, "retry_after", None):
        detail["retry_after_s"] = e.retry_after
    return JSONResponse({"detail": detail}, status_code=status)


class StartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: str = "signin"
    next: str = ""      # the in-app page to come back to after signing in (a portal pane address)


class PasswordBody(BaseModel):
    """Email and password for the in-app sign-up / sign-in. Never stored or logged (ka_account.password_auth)."""
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=320)
    password: str = Field(max_length=1024, repr=False)
    otp: str = Field(default="", max_length=12)


class LanguageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: str = ""      # "es", "fr", ... or "" to follow the browser's language


class LinkBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    next: str


@router.get("/api/account")
def account(request: Request, refresh: bool = False):
    current_user(request)
    try:
        return ka_account.status_view(refresh=refresh)
    except ka_account.AccountError as e:
        return _error(e)


class TermsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    terms_version: str
    privacy_version: str


def _terms_required() -> JSONResponse | None:
    """Signing in or creating an account needs the Terms box ticked first (FirstRunAccount.jsx)."""
    if not ka_terms.needs_acceptance():
        return None
    return JSONResponse({"detail": {"code": "terms_required", "message": "Agree to the Terms of Service and Privacy Policy "
                                    "to continue.", "terms": ka_terms.view(look=False)}}, status_code=409)


@router.post("/api/account/signup")
def signup(body: PasswordBody, request: Request):
    """Create a Kentucky AI account in the app: email, password and the Terms box (ticked first: 409 terms_required)."""
    current_user(request)
    try:
        return ka_account.password_auth("signup", body.email, body.password)
    except ka_account.AccountError as e:
        return _error(e)


class CodeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=320)
    code: str = Field(default="", max_length=12)


@router.post("/api/account/verify")
def verify(body: CodeBody, request: Request):
    """The 6-digit code emailed at sign-up (or after a sign-in refused as email_not_verified): confirms the address, signs in."""
    current_user(request)
    try:
        return ka_account.verify_email(body.email, body.code)
    except ka_account.AccountError as e:
        return _error(e)


@router.post("/api/account/resend")
def resend(body: CodeBody, request: Request):
    """Send a new code."""
    current_user(request)
    try:
        return ka_account.resend_code(body.email)
    except ka_account.AccountError as e:
        return _error(e)


@router.post("/api/account/login")
def login(body: PasswordBody, request: Request):
    """Sign in in the app with an email and password (and the authenticator code when the account asks: otp_required)."""
    current_user(request)
    if (refused := _terms_required()) is not None:
        return refused
    try:
        return ka_account.password_auth("login", body.email, body.password, body.otp)
    except ka_account.AccountError as e:
        return _error(e)


@router.get("/api/account/terms")
def terms(request: Request, refresh: bool = False):
    current_user(request)
    return ka_terms.view(force=refresh)


@router.post("/api/account/terms/accept")
def terms_accept(body: TermsBody, request: Request):
    current_user(request)
    try:
        return ka_terms.accept(body.terms_version, body.privacy_version)
    except ka_terms.TermsError as e:
        return JSONResponse({"detail": {"code": e.code, "message": str(e), "terms": ka_terms.view(look=False)}}, status_code=409)


@router.post("/api/account/start")
def start(body: StartBody, request: Request):
    current_user(request)
    if (refused := _terms_required()) is not None:
        return refused
    try:
        return {"authorize_url": ka_account.begin(ka_account.loopback_redirect(_local_port(request)),
                                                  "create" if body.intent == "create" else "signin", body.next)}
    except ka_account.AccountError as e:
        return _error(e)


@router.get("/auth/start")
def start_redirect(request: Request, intent: str = "signin"):
    current_user(request)
    intent = "create" if intent == "create" else "signin"
    if ka_terms.needs_acceptance():      # a browser tab opened straight at it: the box is in the app, so go there
        return RedirectResponse("/", status_code=302)
    try:
        return RedirectResponse(ka_account.begin(ka_account.loopback_redirect(_local_port(request)), intent), status_code=302)
    except ka_account.AccountError as e:
        if e.code == "unavailable":   # a browser tab: a page with Retry, never the provider's 404
            return _page("Kentucky AI sign-in isn't available right now",
                         f"<p>Everything free still works.</p><p><a href=\"/auth/start?intent={intent}\">Retry</a> · "
                         "<a href=\"/\">Back to OpenTakeoff</a></p>", False, status=503)
        return _error(e)


def _page(title: str, body: str, ok: bool, status: int | None = None) -> HTMLResponse:
    tone = "#1f7a4d" if ok else "#a33a2b"
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title, quote=False)} · OpenTakeoff</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;background:#f6f5f2;color:#1d1d1b;margin:0;display:grid;place-items:center;min-height:100vh}}
main{{background:#fff;border:1px solid #e3e0d8;border-radius:14px;padding:32px 36px;max-width:440px;margin:16px}}
h1{{font-size:20px;margin:0 0 8px;color:{tone}}}p{{margin:0 0 12px}}a{{color:#1d4ed8}}</style></head>
<body><main><h1>{html.escape(title, quote=False)}</h1>{body}</main></body></html>"""
    return HTMLResponse(doc, status_code=status or (200 if ok else 400), headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@router.get("/auth/callback")
def callback(state: str = "", code: str = "", error: str = "", error_description: str = ""):
    try:
        view = ka_account.complete(state, code, error, error_description)
    except ka_account.AccountError as e:
        if e.code == "not_allowed":
            return _page("Your account can't use this app yet", f"<p>{html.escape(str(e))}</p>"
                         "<p>You can keep using OpenTakeoff without an account. Return to the app.</p>", False)
        if e.code == "offline":
            return _page("Kentucky AI can't be reached", "<p>Check the connection, then start the sign-in again from the app.</p>", False)
        return _page("Sign-in didn't finish", f"<p>{html.escape(str(e))}</p>", False)
    who = (view.get("profile") or {}).get("name") or "your account"
    # (No script here: the app's CSP allows none. The pane that framed this page asks the app whether it is signed in.)
    return _page("You're signed in", f"<p>Signed in as {html.escape(who)}. You can close this tab and return to OpenTakeoff.</p>"
                 f"<p><a href=\"{html.escape(ka_account._safe_next(view.get('next')) or '/')}\">Open OpenTakeoff here</a></p>", True)


@router.post("/api/account/signout")
def sign_out(request: Request):
    current_user(request)
    view = ka_account.sign_out()
    kentucky_link.forget()
    return view


@router.post("/api/account/skip")
def skip(request: Request):
    current_user(request)
    if ka_account.sign_in_required():
        raise HTTPException(409, "OpenTakeoff needs a free Kentucky AI account: sign in or create one.")
    return ka_account.skip()


@router.post("/api/account/language")
def language(body: LanguageBody, request: Request):
    """The language picker: saved on this computer and on the Kentucky AI account (one setting for app and platform)."""
    current_user(request)
    try:
        return ka_account.save_language(body.language)
    except ka_account.AccountError as e:
        return _error(e)


@router.post("/api/account/web-link")
def web_link(body: LinkBody, request: Request):
    current_user(request)
    try:
        return {"url": ka_account.web_link(body.next)}
    except ka_account.AccountError as e:
        return _error(e)


# ---- the Kentucky AI portal inside the app ---------------------------------------------------------------------
# The app does not draw a marketplace: the Marketplace route shows the platform's own pages in a pane (a child webview in
# the desktop app, an iframe in a browser). These two routes give the pane its address and say whether it can be shown.

class PortalOpenBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    next: str = "/ka/"
    theme: str | None = None        # "light" | "dark": passed to the portal as ?theme=
    lang: str | None = None         # the app's language: passed to the portal as ?lang= (signed out, it has no account to read)
    app: str | None = None          # "opentakeoff": the portal's app mode (?app=), kept by the portal for the session
    shelf: str | None = None        # "off": the portal's own stack shelf stays out of the pane (?shelf=off); the app shows its own


# The portal's app mode (platform kentucky/app_mode.py): only Explore models, My models, Team and Billing, in the app's theme and
# language, with the estimator's words. The pane's address carries it; "Open in browser" opens the normal portal (?app=off).
APP_MODE = "opentakeoff"


def _portal_path(value: str) -> str | None:
    """A page of the portal (``/ka/...``) and nothing else: the one shared rule, ``ka_account.valid_portal_path``."""
    return ka_account.valid_portal_path(value)


def _with_theme(url: str, theme: str | None, lang: str | None = None, app: str | None = None, shelf: str | None = None) -> str:
    extra = []
    if app == APP_MODE:
        extra.append(("app", app))
    if shelf == "off":
        extra.append(("shelf", "off"))
    if theme in ("light", "dark"):
        extra.append(("theme", theme))
    code = ka_account.clean_language(lang) if lang else None
    if code:
        extra.append(("lang", code))
    if not extra:
        return url
    import urllib.parse
    parts = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    for key, value in extra:
        if not any(k == key for k, _ in query):
            query.append((key, value))
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))


@router.post("/api/portal/open")
def portal_open(body: PortalOpenBody, request: Request):
    """The address of a portal page for the pane. Signed in: a one-time link that opens it already signed in (the app's
    token swapped for a short-lived portal login). Signed out: the portal's own page, which shows its own sign-in. (Signing
    in or creating an account in the pane uses ``POST /api/account/start``: the app's own OAuth page, one login for both.)"""
    current_user(request)
    path = _portal_path(body.next)
    if path is None:
        return JSONResponse({"detail": {"code": "bad_state", "message": "That is not a Kentucky AI page."}}, status_code=400)
    origin = ka_account.platform_url()
    try:
        if ka_account.status_view().get("state") == "signed_in":
            # `proof`: the pane's proof that this app minted the link (ka_account.pane_proof); the desktop shell hands it
            # to the platform, which then opens the pane signed in without its "Continue as ...?" step
            secret, digest = ka_account.pane_proof()
            url = ka_account.web_link(path, pane_proof=digest)
            return {"url": _with_theme(url, body.theme, body.lang, body.app, body.shelf), "origin": origin, "signed_in": True, "proof": secret}
    except ka_account.AccountError as e:
        return _error(e)
    return {"url": _with_theme(origin + path, body.theme, body.lang, body.app, body.shelf), "origin": origin, "signed_in": False}


def _allows_loopback(sources: list[str], port: int | None) -> bool:
    """Does a CSP ``frame-ancestors`` source list let this app's http loopback address frame the portal? Whole sources only:
    a substring test said yes to ``https://*.example.com`` (it holds a ``*``) and to another loopback port."""
    for src in sources:
        if src in ("*", "http:"):
            return True
        m = re.fullmatch(r"http://(127\.0\.0\.1|localhost)(?::(\*|\d+))?", src)
        if m and (m.group(2) in (None, "*") or (port is not None and int(m.group(2)) == port)):
            return True
    return False


_PORTAL_PROBE: dict = {"at": 0.0, "value": None}


def _probe_portal(port: int | None = None) -> dict:
    """Is the portal reachable, and would it allow this app's loopback address to frame it (browser mode)?"""
    import time
    import urllib.error
    import urllib.request
    if _PORTAL_PROBE["value"] is not None and time.monotonic() - _PORTAL_PROBE["at"] < 10:
        return _PORTAL_PROBE["value"]
    origin = ka_account.platform_url()
    value = {"origin": origin, "reachable": False, "frameable": True}
    try:
        with urllib.request.urlopen(urllib.request.Request(origin + "/ka/", headers={"User-Agent": "OpenTakeoff"}), timeout=4) as r:
            headers, value["reachable"] = r.headers, True
    except urllib.error.HTTPError as e:
        headers, value["reachable"] = e.headers, e.code < 500
    except (urllib.error.URLError, OSError, ValueError):
        headers = None
    if headers is not None:
        xfo = (headers.get("X-Frame-Options") or "").strip().lower()
        csp = (headers.get("Content-Security-Policy") or "").lower()
        ancestors = next((d.split(None, 1)[1] for d in (x.strip() for x in csp.split(";")) if d.startswith("frame-ancestors") and " " in d), None)
        if xfo in ("deny", "sameorigin"):
            value["frameable"] = False
        elif ancestors is not None:
            value["frameable"] = _allows_loopback(ancestors.split(), port)
    _PORTAL_PROBE.update(at=time.monotonic(), value=value)
    return value


@router.get("/api/portal/info")
def portal_info(request: Request, fresh: bool = False):
    current_user(request)
    if fresh:
        _PORTAL_PROBE["value"] = None
    return {**_probe_portal(request.url.port), "desktop": os.getenv("OTP_DESKTOP") == "1", "available": ka_account.available()}


@router.post("/api/kentucky/refresh")
def kentucky_refresh(request: Request):
    current_user(request)
    return kentucky_link.refresh()


def _assistant() -> dict:
    try:
        from agent_runtime import provider_settings
        s = provider_settings.status()
        return {"provider": s["provider"], "label": s.get("label", s["provider"]), "model": s.get("model", ""),
                "configured": bool(s.get("configured"))}
    except Exception:  # noqa: BLE001 — an unreadable choice reads as unknown here; Settings shows the error
        return {"provider": "", "label": "Unknown", "model": "", "configured": False}


@router.get("/api/marketplace")
def marketplace(request: Request):
    """My stack. Signed out (or no account at all): what each extension does and costs, with a sign-in button."""
    current_user(request)
    acct = ka_account.status_view()
    link = kentucky_link.view()
    rows = kentucky_link.rows()
    by_id = {str(r.get("id")): r for r in rows}
    profile = acct.get("profile") or {}
    can_add = bool(profile.get("can_add_paid")) if acct["state"] in ("signed_in", "offline") else False
    owner = profile.get("owner_name") or "the account owner"
    extensions = []
    # Teams is kept for hosted workspaces (hosted_workspace.py): elsewhere it is not listed, added or not
    hidden = set() if hosted_workspace.enabled() else set(ka_stacks.HOSTED_ONLY)
    for ext in EXTENSIONS:
        if ext["id"] in hidden:
            continue
        row = by_id.get(ext["id"]) if ext["id"] in link["extensions"] else None
        item = {**ext, "on": row is not None}
        if row is not None and _page_path(row):
            item["path"] = _page_path(row)       # the platform's own page_url for the extension
        if ext["id"] == "plan-indexer" and row is not None:
            item["pages_used"] = _pages_used(row)
        if ext["id"] == "teams" and row is not None:
            item["seats"] = int(row.get("seats") or 0)
            item["seats_used"] = row.get("seats_used") if isinstance(row.get("seats_used"), int) else None
        extensions.append(item)
    # Any other extension the company has added (the bid inbox, Cloud Backup, or one added to the Marketplace after this
    # app was built): listed as added, with the platform's own name and page, so nothing a customer adds goes missing.
    known = {ext["id"] for ext in EXTENSIONS}
    for r in rows:
        rid = str(r.get("id") or "")
        if rid and rid not in known and rid not in hidden and (r.get("kind") == "extension" or r.get("source") == "extension"):
            extensions.append({"id": rid, "name": str(r.get("name") or rid), "what": str(r.get("description") or r.get("summary") or ""),
                               "price": _row_price(r), "powers": [], "on": True,
                               **({"path": _page_path(r)} if _page_path(r) else {})})
    models = [{"id": str(r.get("id")), "name": str(r.get("name") or r.get("id")), "kind": str(r.get("kind") or "model"),
               "powers": _features_for(r), "path": _model_path(r),
               "own": r.get("source") == "own" if r.get("source") in ("own", "hosted") else _own_model_id(r) is not None}
              for r in rows if r.get("kind") != "extension" and r.get("source") != "extension" and r.get("id")]
    return {"account": acct, "connected": link["connected"], "source": link.get("source", ""), "offline": link.get("offline", False)
            or acct["state"] == "offline", "can_add": can_add, "ask_owner": f"Ask {owner} to add this.",
            "owner_name": profile.get("owner_name") or "", "extensions": extensions, "models": models,
            "models_path": MODELS_PATH, "assistant": _assistant(), "api_keys_url": acct["api_keys_url"]}


@router.get("/api/marketplace/stacks")
def marketplace_stacks(request: Request):
    """The Stack Shelf's data. The platform's catalogue (``GET /api/ka/app/stacks/``) when it serves one, so a new stack needs no app
    update; else the built-in Balanced stack (``source: "builtin"``). ``active``: everything in a stack is on the account. ``billing``
    is ``{card_on_file, problem}`` or null when the platform did not say. Never an error page: signed out, offline or an older
    platform all answer the built-in list."""
    current_user(request)
    shelf, source = None, "builtin"
    if ka_account.signed_in():
        try:
            status, body = ka_account.authorized("GET", "app/stacks/")
            if status == 200:
                ka_account.remember_billing(body)      # the card check the app makes before anything paid runs on its own
                found = ka_stacks.normalize(body, _page_path)
                if found["stacks"]:
                    shelf, source = found, "platform"
        except ka_account.AccountError:
            pass
    if shelf is None:
        shelf = ka_stacks.normalize(ka_stacks.BUILTIN, _page_path)
    have = {str(r.get("id")) for r in kentucky_link.rows() if r.get("id")}
    stacks = ka_stacks.offered(shelf["stacks"], hosted_workspace.enabled())
    return {"stacks": ka_stacks.mark_active(stacks, have), "billing": shelf["billing"], "job": shelf["job"], "can_add": shelf["can_add"],
            "source": source}


@router.get("/api/marketplace/billing")
def marketplace_billing(request: Request, fresh: bool = False):
    """Whether the company has a card on file (``card_on_file`` true / false, or null when not known: signed out, offline,
    the Marketplace closed, a platform without the catalogue), with the Plan Indexer's prices and a typical bid package's
    price, for the "add a card" cards (Assistant, Documents). ``fresh`` asks the platform now (after the person added a card)."""
    current_user(request)
    got = ka_account.billing(force=fresh)
    if got is None:
        return {"card_on_file": None, "indexer": ka_stacks.indexer_prices(None), "billing_path": BILLING_PATH}
    return {**got, "billing_path": BILLING_PATH}


@router.post("/api/marketplace/stacks/{key}/add")
def marketplace_stack_add(key: str, request: Request):
    """Add every item of a stack in one idempotent call (``POST /api/ka/app/stacks/<key>/add/``), then ask Kentucky AI again so the
    features are on at once. The platform's words are passed on when it refuses: 403 (this person may not add), 400 (an item is not
    on sale), 402 (no card yet; ``card_required`` tells the shelf to take the card first). The app never changes the Assistant's
    model by itself."""
    current_user(request)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", key):
        raise HTTPException(404, "That stack isn't offered.")
    try:
        status, body = ka_account.authorized("POST", f"app/stacks/{key}/add/", {})
    except ka_account.AccountError as e:
        return _error(e)
    detail = body.get("detail") if isinstance(body, dict) and isinstance(body.get("detail"), str) else ""
    if status in (200, 201):
        kentucky_link.refresh()
        found = ka_stacks.normalize({"stacks": [body.get("stack")] if isinstance(body.get("stack"), dict) else []}, _page_path)
        billing = ka_stacks.billing_of(body)
        card_missing = bool(billing and not billing["card_on_file"])
        return {"added": [str(x) for x in (body.get("added") or []) if isinstance(x, str)][:ka_stacks.MAX_ITEMS],
                "stack": found["stacks"][0] if found["stacks"] else None, "billing": billing, "card_required": card_missing}
    def refuse(code: str, message: str, http: int) -> JSONResponse:
        return JSONResponse({"detail": {"code": code, "message": message}}, status_code=http)
    if status == 402:
        return refuse("card_required", detail or "Add a card first.", 402)
    if status == 403:
        return refuse("not_allowed", detail or "Ask your company owner to add this.", 403)
    if status in (404, 405):
        return refuse("unavailable", "This stack can't be added from the app yet. Open it in the Marketplace.", 502)
    return refuse("refused", detail or "Kentucky AI could not add this stack.", 400 if status == 400 else 502)


@router.post("/api/marketplace/ask-owner")
async def marketplace_ask_owner(request: Request):
    """A teammate who may not add a card asks the company owner by email (``POST /api/ka/app/stacks/ask-owner/``): what they
    wanted to run, its pages and its price go in the email, with a link to Billing. Once an hour per person (429 says so)."""
    current_user(request)
    try:
        raw = await request.json()
    except Exception:  # noqa: BLE001
        raw = {}
    raw = raw if isinstance(raw, dict) else {}
    kind = raw.get("kind") if raw.get("kind") in ("indexer", "assistant", "models") else "indexer"
    pages = raw.get("pages") if isinstance(raw.get("pages"), int) and not isinstance(raw.get("pages"), bool) else 0
    payload = {"kind": kind, "what": ka_stacks._text(raw.get("what"), 120), "pages": max(0, min(pages, 100000)),
               "cost": ka_stacks._text(raw.get("cost"), 40)}
    try:
        status, body = ka_account.authorized("POST", "app/stacks/ask-owner/", payload)
    except ka_account.AccountError as e:
        return _error(e)
    detail = body.get("detail") if isinstance(body, dict) and isinstance(body.get("detail"), str) else ""
    if status == 200:
        return {"sent": True, "owner_name": ka_stacks._text(body.get("owner_name"), 80)}
    if status == 429:
        return JSONResponse({"detail": {"code": "already_asked", "message": detail or "You already asked within the last hour."}}, status_code=429)
    if status in (404, 405):
        return JSONResponse({"detail": {"code": "unavailable", "message": "Ask your company owner to add a card on the Billing page."}}, status_code=502)
    return JSONResponse({"detail": {"code": "refused", "message": detail or "The request could not be sent."}}, status_code=400 if status == 400 else 502)
