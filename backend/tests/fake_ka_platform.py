"""A fake Kentucky AI platform for tests and the Playwright check: the OAuth 2.1 provider (PKCE S256, rotating refresh
tokens with family revocation, the beta allowlist), /api/ka/app/me/, /api/ka/app/web-link/ and /api/ka/v1/models.

Every value here is fictional. Run standalone for e2e:  python backend/tests/fake_ka_platform.py --port 8766
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CLIENT_ID = "opentakeoff"


NO_CARD = "Add a card first. Usage is pay as you go: the card is charged as your usage adds up, $25 at a time."

class Platform:
    def __init__(self):
        self.lock = threading.Lock()
        self.codes: dict[str, dict] = {}       # code -> {challenge, redirect_uri, user, used}
        self.access: dict[str, dict] = {}      # access token -> {user, family, exp}
        self.refresh: dict[str, dict] = {}     # refresh token -> {user, family, used}
        self.dead_families: set[str] = set()
        self.access_ttl = 900
        self.expired_status = 403    # the platform's answer to an expired access token: 403 {"error": {"code": "unauthorized"}}; 401 also accepted
        self.allowlist = {"pat"}
        self.language_calls: list[dict] = []   # POST /api/ka/app/language/ bodies, in order
        self.users = {
            "pat": {"name": "Pat Estimator", "email": "pat@example.test", "role": "member", "can_add_paid": False,
                    "owner_name": "Olive Owner", "company": {"id": "co_fictional", "name": "Fictional Floors LLC"}},
            "olive": {"name": "Olive Owner", "email": "olive@example.test", "role": "owner", "can_add_paid": True,
                      "owner_name": "Olive Owner", "company": {"id": "co_fictional", "name": "Fictional Floors LLC"}},
        }
        self.user_for_next_authorize = "pat"
        self.extensions = {"plan-indexer": {"usage": {"period": "2026-11", "pages": 1240, "drawing_pages": 1100, "spec_pages": 140,
                                                      "jobs": 6, "charge_usd": 37.2}},
                           "teams": {"seats": 3, "seats_used": 2},
                           "mail-ingestion": {}}          # free: on for every company unless it removes it
        # a ready-made (hosted) LLM known by its slug, and the company's own model with its numeric id
        self.models = [{"id": "claude-sonnet-5-5", "kind": "llm", "name": "Claude Sonnet 5.5"},
                       {"id": "floor-rooms-v3", "kind": "model", "name": "Floor rooms v3", "model_id": 42}]
        self.token_calls: list[dict] = []
        self.revoked: list[str] = []
        self.web_links: list[str] = []
        self.web_link_proofs: list[str | None] = []   # the pane_proof (SHA-256 hex) the app sent with each web-link
        self.chat_requests: list[dict] = []     # what /api/ka/v1/chat/completions received (model, messages; no token)
        self.chat_reply = "fictional reply"
        # optional: body -> the assistant message to answer with ({"content": ..., "tool_calls": [...]}); e2e only
        self.chat_script = None
        self.link_targets: dict[str, str] = {}   # one-time web-link token -> the page it opens
        # Cloud Backup (extension "cloud-backup"; the contract is provisional until the platform's lands): a company's
        # backups of the "Download everything" zip, uploaded in parts and checked by sha256, with a storage quota
        self.backups: dict[str, dict] = {}
        self.backup_quota = 50 * 10 ** 9                   # the platform's "50 GB included": decimal GB
        self.backup_lie_about_sha = False
        self.backup_state = ""                              # "" (not added) | "active" | "read_only" | "deleted"
        self.backup_deletes_at = "2026-12-20T00:00:00Z"
        self.backup_chunk_size = 8 * 1024 * 1024
        self.backup_max_file = 50 * 1024 ** 3
        self.backup_refuse = ""                             # "payment_required" | "spend_limit": POST /backups answers 402
        self.backup_calls: list[tuple[str, str]] = []      # (method, path) of every backup route called
        self.backup_part_puts = 0                           # parts accepted, ever
        self.backup_fail_after_parts: int | None = None     # after this many accepted parts every part answers 500 (a kill / outage)
        self.base = ""
        # featured stacks (the platform's GET /api/ka/app/stacks/ and POST .../<key>/add/): off = 404, as before it exists
        self.stacks_on = False
        self.owner_asks = []
        self.first_set_free = None   # e.g. {"usd": "10.00", "drawing_pages": 200}: /__test/stacks?free=1   # POST /api/ka/app/stacks/ask-owner/ bodies, with who asked
        self.card_on_file = True
        # e2e: with this on, paid calls (an Indexer job, a chat) answer 402 while no card is on file, as the platform does
        self.card_enforced = False
        self.stack_adds: list[str] = []
        # the portal pages (/ka/...): signed-in cookies, single-use portal login links, and how the pages may be framed
        self.portal_sessions: set[str] = set()
        self.sso_tokens: dict[str, dict] = {}
        self.portal_calls: list[dict] = []
        self.deny_frames = False
        self.auto_click = False              # e2e: the pages click their own button (the person's click), after a moment
        self.portal_session_on = False       # POST /api/ka/app/portal-session: off = 404, so the app falls back to web-link
        # the discovery document: None serves the real one; an int answers that status; a dict is merged over it
        # (a key set to None is left out)
        self.discovery: int | dict | None = None
        self.discovery_hits = 0
        self.request_log: list[tuple[str, str, int]] = []   # (method, path, status) of every answer
        # Plan Indexer jobs: uid -> {"status": queued | running | done | cancelled, "owner": user}
        self.index_jobs: dict[str, dict] = {}
        # Terms (GET and POST /api/ka/app/terms/): None answers 404, as a platform that does not serve them yet
        self.terms: dict | None = None             # e.g. {"terms_version": "2026-12-v1", "privacy_version": "2026-12-v1"}
        self.terms_accepts: list[dict] = []         # accepted bodies, with who sent them
        # in-app sign-up / sign-in (POST /api/ka/app/auth/signup|login): fictional passwords; auth_on=False answers 404
        self.auth_on = True
        self.passwords = {"pat": "fictional-pass-1", "olive": "fictional-pass-2"}
        self.otp_users: dict[str, str] = {}         # user -> the authenticator code it asks for
        self.unverified: dict[str, str] = {}        # user -> the 6-digit code emailed to them (address not confirmed yet)
        self.passkey_only: set[str] = set()         # users whose only second factor is a passkey (browser sign-in)
        self.codes_sent: list[str] = []            # emails a code was sent to
        self.auth_calls: list[dict] = []           # bodies received, the password replaced by its length
        # Workspace sync (/api/ka/app/workspace-sync/, free for every signed-in account): the upload protocol of /v1/backups; the platform
        # keeps each person's LATEST complete copy. sync_on=False answers 404, as a platform that does not serve it yet.
        self.sync_on = True
        self.syncs: dict[str, dict] = {}           # upload id -> {..., "user"}
        self.sync_latest: dict[str, str] = {}      # user -> id of their latest complete copy
        self.sync_calls: list[tuple[str, str]] = []
        self.sync_posts: list[dict] = []           # POST bodies (deleted_projects, training_opt_in), with who sent them
        self.sync_terms_required = False            # answer 403 (the account has not accepted the current Terms)
        self.sync_terms_code = "terms_not_accepted"  # the platform's code; older builds answered terms_required
        self.sync_too_soon: int | None = None       # answer POST with 429 too_soon {retry_after_s}
        self.sync_max_bytes = 2 * 1024 ** 3         # the free copy's bound (GET answers it as max_bytes)
        self.training: dict[str, bool] = {}         # user -> training, from GET/POST /api/ka/app/data-preferences (and uploads)
        self.training_posts: list[dict] = []        # data-preferences bodies, with who sent them
        self.prefs_on = True                        # False: /api/ka/app/data-preferences answers 404

    # ── what a browser does on the authorize page ──
    def approve(self, authorize_url: str, user: str | None = None) -> str:
        """The redirect the platform sends the browser to after a sign-in on the authorize page."""
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(authorize_url).query))
        user = user or self.user_for_next_authorize
        if q.get("client_id") != CLIENT_ID or q.get("code_challenge_method") != "S256" or not q.get("code_challenge"):
            return q["redirect_uri"] + "?" + urllib.parse.urlencode({"error": "invalid_request", "state": q.get("state", "")})
        if user not in self.allowlist:
            return q["redirect_uri"] + "?" + urllib.parse.urlencode({
                "error": "access_denied", "state": q["state"],
                "error_description": "OpenTakeoff is in a private beta; this account is not on the list yet."})
        code = secrets.token_urlsafe(16)
        with self.lock:
            self.codes[code] = {"challenge": q["code_challenge"], "redirect_uri": q["redirect_uri"], "user": user, "used": False}
        return q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": code, "state": q["state"]})

    # ── the portal pages the app shows in its pane ──
    def new_portal_session(self) -> str:
        token = secrets.token_urlsafe(12)
        self.portal_sessions.add(token)
        return token

    def portal_signed_in(self, cookie_header: str) -> bool:
        for part in cookie_header.split(";"):
            k, _, v = part.strip().partition("=")
            if k == "ka_portal" and v in self.portal_sessions:
                return True
        return False

    frame_ancestors = "'self' http://127.0.0.1:* http://localhost:*"

    def frame_headers(self) -> dict:
        if self.deny_frames:
            return {"X-Frame-Options": "DENY"}
        return {"Content-Security-Policy": f"frame-ancestors {self.frame_ancestors}"}

    def portal_page(self, path: str, cookie: str) -> bytes:
        """A small stand-in for the portal: Marketplace, My models, Billing (with an off-site Stripe link), sign-in."""
        signed = self.portal_signed_in(cookie)
        nav = ('<nav><a href="/ka/">Marketplace</a> <a href="/ka/models/">My models</a> <a href="/ka/billing/">Billing</a> '
               '<a href="/ka/team/">Team</a></nav>')
        body = f"<h1>Kentucky AI (fake): {path}</h1>"
        if path.rstrip("/") == "/ka":
            tiles = "".join(
                f'<article id="ext-{name}"><h2>{name}</h2><span class="state">{"On" if name in self.extensions else "Off"}</span>'
                f'<button id="add-{name}" onclick="fetch(\'/ka/add/{name}\').then(()=>location.reload())">Add</button></article>'
                for name in ("plan-indexer", "teams", "cloud-backup"))
            body += (f'<p id="who">Signed in as {self.users[self.user_for_next_authorize]["name"]}</p>{tiles}' if signed
                     else '<p id="who">You are not signed in.</p><p><a id="portal-signin" href="/ka/login/">Sign in</a></p>')
        elif path.startswith("/ka/login"):
            body += '<p><a id="portal-login-go" href="/ka/login-go">Sign in to the portal</a></p>'
        elif path.startswith("/ka/billing"):
            # the portal's own billing page: the card form is Stripe's Payment Element and 3-D Secure runs in a frame of this
            # page (js.stripe.com -> hooks.stripe.com -> the bank). The stand-in bank is on another ORIGIN (localhost, not 127.0.0.1)
            host = urllib.parse.urlsplit(self.base).port
            body += ('<p>Plan: Team</p><p id="card">Card form (Payment Element stand-in)</p>'
                     '<button id="save-card" onclick="fetch(\'/ka/card/save\').then(()=>{this.textContent=\'Card saved\'})">Save card</button>'
                     f'<iframe id="threeds" title="3-D Secure" width="420" height="220" src="http://localhost:{host}/ka/3ds-challenge"></iframe>'
                     '<p><a id="invoice" href="/ka/billing/invoice.pdf">Invoice PDF</a></p>'
                     '<p><a id="docs" target="_blank" href="https://docs.kentucky-ai.test/billing">Open Stripe\'s billing portal in your browser</a></p>')
        elif path.startswith("/ka/3ds-challenge"):
            body = ('<h1 id="challenge">3-D Secure challenge (test card 4000 0027 6000 3184)</h1><button id="complete">Complete authentication</button>'
                    '<p id="result"></p><script>document.getElementById("complete").onclick=function(){fetch("/ka/3ds-complete").then(function(){'
                    'document.getElementById("result").textContent="3-D Secure complete"})};'
                    + ('setTimeout(function(){document.getElementById("complete").click()},900);' if self.auto_click else '') + '</script>')
        elif path.startswith("/ka/team"):
            body += '<p><a id="google" href="https://accounts.google.com/o/oauth2/v2/auth?x=1">Sign in with Google</a></p>'
        auto = ""
        if self.auto_click and path.rstrip("/") == "/ka" and signed:
            auto = ("<script>setTimeout(function(){var b=document.getElementById('add-plan-indexer');"
                    "if(b&&b.parentNode.querySelector('.state').textContent==='Off')b.click()},1500)</script>")
        if self.auto_click and path.startswith("/ka/team"):
            auto = "<script>setTimeout(function(){document.getElementById('google').click()},1500)</script>"
        return f"<!doctype html><html><head><meta charset='utf-8'><title>Kentucky AI</title></head><body>{nav}{body}{auto}</body></html>".encode()

    STACKS = [
        {"key": "balanced", "name": "Balanced", "badge": "Recommended", "featured": True, "usd": "4.36",
         "tagline": "Fast answers at a fair price. The one most estimators start with.", "also": ["Fastest"],
         "llm": ("deepseek-v4-1-flash-1017-fast", "DeepSeek V4.1 Flash 1017 Fast", "DeepSeek", "China", "$0.78 / $3.12 per 1M tokens")},
        {"key": "us-only", "name": "US-hosted", "badge": "", "featured": False, "usd": "4.55",
         "tagline": "Models served from US data centers, with the Plan Indexer.", "also": ["US-hosted"],
         "llm": ("nemotron-3-5-super-vl", "Nemotron 3.5 Super VL", "NVIDIA", "US", "$0.90 / $3.60 per 1M tokens")},
        {"key": "capable", "name": "Most capable", "badge": "", "featured": False, "usd": "6.80",
         "tagline": "The strongest model for hard questions. Costs more per answer.", "also": [],
         "llm": ("claude-opus-5-5", "Claude Opus 5.5", "Anthropic", "US", "$5.00 / $25.00 per 1M tokens")},
    ]

    def stack_obj(self, st: dict) -> dict:
        slug, name, provider, origin, label = st["llm"]
        have_llm = any(m["id"] == slug for m in self.models)
        have_ix = "plan-indexer" in self.extensions
        items = [{"kind": "llm", "slug": slug, "name": name, "provider_name": provider, "origin": origin, "added": have_llm,
                  "href": f"/ka/models/hosted/{slug}/", "price_label": label},
                 {"kind": "extension", "key": "plan-indexer", "name": "Plan Indexer", "provider_name": "Kentucky AI", "added": have_ix,
                  "drawing_page_usd": "0.05", "spec_page_usd": "0.03", "min_job_usd": "2.00", "href": "/ka/extensions/plan-indexer/",
                  "price_label": "$0.05 per drawing page, $0.03 per spec page"}]
        return {"key": st["key"], "name": st["name"], "badge": st["badge"], "featured": st["featured"], "tagline": st["tagline"],
                "best_for": "", "items": items, "missing": [], "complete": True, "all_added": have_llm and have_ix, "also": st["also"],
                "typical_job": {"label": "a typical bid package", "usd": st["usd"], "estimate": True,
                                "parts": [{"kind": "llm", "name": name, "questions": 25, "usd": "0.16"},
                                          {"kind": "indexer", "name": "Plan Indexer", "drawing_pages": 60, "spec_pages": 40, "usd": "4.20"}]},
                "landing": {"href": "/ka/extensions/plan-indexer/#try", "label": "Index your first plan set",
                            "then_href": f"/ka/playground/?chat={slug}", "then_label": "Ask a question"}}

    def billing_obj(self) -> dict:
        return {"card_on_file": self.card_on_file, "problem": None if self.card_on_file else "Add a card on the Billing page first.",
                "href": "/ka/billing/"}

    def stacks_view(self, can_add: bool = True) -> dict:
        billing = self.billing_obj()
        if self.first_set_free:   # the platform's newer billing: the first plan set on us, who adds the card
            billing.update(first_set_free=self.first_set_free, can_add=can_add, owner_name="" if can_add else "Olive Owner")
        return {"can_add": can_add, "job": {"label": "a typical bid package", "drawing_pages": 60, "spec_pages": 40}, "stacks": [self.stack_obj(x) for x in self.STACKS],
                "billing": billing, "nothing_added": not self.extensions}

    def add_stack(self, key: str):
        st = next((x for x in self.STACKS if x["key"] == key), None)
        if st is None:
            return None
        slug, name = st["llm"][0], st["llm"][1]
        if not any(m["id"] == slug for m in self.models):
            self.models.append({"id": slug, "kind": "llm", "name": name, "source": "hosted"})
        self.extensions.setdefault("plan-indexer", {"usage": {}})
        self.stack_adds.append(key)
        return {"added": [slug, "plan-indexer"], "stack": self.stack_obj(st), "billing": self.billing_obj()}

    def _issue(self, user: str, family: str) -> dict:
        access, refresh = "at_" + secrets.token_urlsafe(18), "rt_" + secrets.token_urlsafe(18)
        self.access[access] = {"user": user, "family": family, "exp": time.time() + self.access_ttl}
        self.refresh[refresh] = {"user": user, "family": family, "used": False}
        return {"access_token": access, "refresh_token": refresh, "token_type": "Bearer", "expires_in": self.access_ttl,
                "scope": "openid profile org marketplace api"}

    def auth_route(self, path: str, doc: dict) -> tuple[int, dict]:
        """The in-app sign-up and sign-in: the OAuth token body on success, {error:{code,message}} otherwise."""
        self.auth_calls.append({**{k: v for k, v in doc.items() if k != "password"}, "path": path,
                                "password_len": len(str(doc.get("password") or ""))})
        err = lambda st, code, **x: (st, {"error": {"code": code, "message": code, **x}})   # noqa: E731
        email = str(doc.get("email") or "").strip().lower()
        if "@" not in email:
            return err(400, "invalid_email")
        user = next((k for k, u in self.users.items() if u["email"] == email), None)
        if path.endswith("/signup/") or path.endswith("/signup"):
            if user is not None:
                return err(409, "email_in_use")
            if len(str(doc.get("password") or "")) < 8 or str(doc.get("password")) in ("password", "12345678"):
                return err(400, "weak_password")
            if self.terms and doc.get("accept_terms_version") != self.terms["terms_version"]:
                return err(409, "version_mismatch", **self.terms)
            user = email.split("@")[0].replace(".", "_")
            self.users[user] = {"name": user.title(), "email": email, "role": "owner", "can_add_paid": True,
                                "owner_name": user.title(), "company": {"id": "co_" + user, "name": f"{user.title()} Co (fictional)"}}
            self.passwords[user] = str(doc["password"])
            self.allowlist.add(user)
            self.terms_accepts.append({"terms_version": doc.get("accept_terms_version"), "privacy_version": doc.get("accept_privacy_version"),
                                       "app_version": doc.get("app_version"), "user": user, "via": "signup"})
            self.unverified[user] = "%06d" % (100000 + len(self.users))
            self.codes_sent.append(email)
            return 201, {"verification_required": True, "email": email}
        if path.rstrip("/").endswith("/verify"):
            if user is None or user not in self.unverified or doc.get("code") != self.unverified[user]:
                return err(400, "invalid_code")
            del self.unverified[user]
            return 200, self._issue(user, secrets.token_hex(6))
        if path.rstrip("/").endswith("/resend"):
            if user is not None and user in self.unverified:
                self.unverified[user] = "%06d" % (200000 + len(self.codes_sent))
                self.codes_sent.append(email)
            return 202, {"sent": True}
        if user is None or self.passwords.get(user) != doc.get("password"):
            return err(401, "invalid_credentials")
        if user in self.unverified:
            self.codes_sent.append(email)
            return err(403, "email_not_verified")
        if user in self.passkey_only:
            return err(403, "browser_sign_in_required")
        if user in self.otp_users:
            if not doc.get("otp"):
                return err(401, "otp_required")
            if doc["otp"] != self.otp_users[user]:
                return err(401, "otp_invalid")
        if user not in self.allowlist:
            return err(403, "not_allowed")
        return 200, self._issue(user, secrets.token_hex(6))

    def _kill(self, family: str) -> None:
        self.dead_families.add(family)
        for table in (self.access, self.refresh):
            for token in [t for t, v in table.items() if v["family"] == family]:
                table.pop(token, None)

    def token(self, form: dict) -> tuple[int, dict]:
        self.token_calls.append({k: v for k, v in form.items() if k in ("grant_type", "client_id")})
        if form.get("client_id") != CLIENT_ID:
            return 401, {"error": "invalid_client"}
        with self.lock:
            if form.get("grant_type") == "authorization_code":
                entry = self.codes.get(form.get("code", ""))
                if not entry or entry["used"]:
                    return 400, {"error": "invalid_grant", "error_description": "code unknown or used"}
                entry["used"] = True
                verifier = form.get("code_verifier", "")
                challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
                if challenge != entry["challenge"]:
                    return 400, {"error": "invalid_grant", "error_description": "PKCE verification failed"}
                if form.get("redirect_uri") != entry["redirect_uri"]:
                    return 400, {"error": "invalid_grant", "error_description": "redirect_uri mismatch"}
                if entry["user"] not in self.allowlist:
                    return 403, {"error": "access_denied", "error_description": "This account is not on the beta list."}
                return 200, self._issue(entry["user"], secrets.token_hex(6))
            if form.get("grant_type") == "refresh_token":
                entry = self.refresh.get(form.get("refresh_token", ""))
                if not entry:
                    return 400, {"error": "invalid_grant", "error_description": "refresh token unknown"}
                if entry["used"]:
                    self._kill(entry["family"])     # reuse: the whole family dies
                    return 400, {"error": "invalid_grant", "error_description": "refresh token reused; signed out everywhere"}
                if entry["user"] not in self.allowlist:
                    return 403, {"error": "access_denied", "error_description": "This account is not on the beta list."}
                entry["used"] = True
                return 200, self._issue(entry["user"], entry["family"])
        return 400, {"error": "unsupported_grant_type"}

    # ── Cloud Backup: /api/ka/v1/backups and /api/ka/extensions/cloud-backup/ (the platform's contract) ──
    def backup_used(self) -> int:
        return sum(b["size"] for b in self.backups.values() if b["state"] == "complete")

    @staticmethod
    def _err(status: int, code: str, message: str, **extra):
        return status, {"error": {"code": code, "message": message}, **extra}, "application/json"

    def backup_route(self, method: str, path: str, headers, body: bytes):
        """(status, body, content-type) for a Cloud Backup route, or None when `path` is not one."""
        ext = re.fullmatch(r"/api/ka/extensions/cloud-backup/?", path)
        m = re.fullmatch(r"/api/ka/v1/backups(?:/([A-Za-z0-9_-]+)(?:/(content|download))?)?", path)
        if not m and not ext:
            return None
        status, user = self.bearer_user(headers.get("Authorization", ""))
        if status == 401:
            return (*self.unauthorized(), "application/json")
        if status != 200:
            return self._err(status, "forbidden", "refused")
        admin = self.users[user]["role"] in ("owner", "admin")
        state = self.backup_state            # "active" | "read_only" | "deleted" | "" (not added)
        with self.lock:
            if ext:
                return 200, {"available": True, "added": bool(state), "state": state or "inactive", "price_month_usd": 4,
                             "included_bytes": self.backup_quota, "used_bytes": self.backup_used(),
                             "deletes_at": self.backup_deletes_at if state == "read_only" else None}, "application/json"
            self.backup_calls.append((method, path))
            if not state or state == "deleted":
                return self._err(403, "not_added", "Cloud Backup is not added to this company.")
            bid, sub = m.group(1), m.group(2)
            storage = {"state": state, "used_bytes": self.backup_used(), "included_bytes": self.backup_quota,
                       "deletes_at": self.backup_deletes_at if state == "read_only" else None}
            if bid is None and method == "GET":
                if not admin:
                    return self._err(403, "not_admin", "Only company owners and admins can list backups.")
                rows = sorted((b for b in self.backups.values()), key=lambda b: b["created_at"], reverse=True)
                return 200, {"data": [self._public(b) for b in rows], "storage": storage}, "application/json"
            if bid is None and method == "POST":
                if state == "read_only":
                    return self._err(403, "read_only", "Your Cloud Backup was cancelled; it is read-only.")
                doc = json.loads(body or "{}")
                size, sha = int(doc.get("size") or 0), str(doc.get("sha256") or "")
                if not doc.get("filename") or size <= 0 or len(sha) != 64:
                    return self._err(400, "bad_request", "filename, size and sha256 are required")
                for b in self.backups.values():          # the same upload, unfinished: resume it
                    if b["state"] == "uploading" and (b["filename"], b["size"], b["sha256"]) == (doc["filename"], size, sha):
                        return 200, self._public(b), "application/json"
                if size > self.backup_max_file:         # there is no quota refusal (over the included space is billed); a file is capped
                    return self._err(413, "too_large", "A single backup can be at most 50 GiB.")
                if self.backup_refuse:
                    return self._err(402, self.backup_refuse, "refused")
                if "training_opt_in" in doc:
                    self.training[user] = bool(doc["training_opt_in"])
                new = "bk_" + secrets.token_hex(6)
                self.backups[new] = {"id": new, "filename": doc["filename"], "size": size, "sha256": sha, "state": "uploading",
                                     "kind": "nightly", "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                     "completed_at": None, "data": b"",
                                     "uploaded_by": {"name": self.users[user]["name"], "email": self.users[user]["email"]}}
                return 201, self._public(self.backups[new]), "application/json"
            b = self.backups.get(bid)
            if b is None:
                return self._err(404, "not_found", "No such backup.")
            if sub is None and method == "GET":
                if not admin:
                    return self._err(403, "not_admin", "Only company owners and admins can read backups.")
                return 200, self._public(b), "application/json"
            if sub == "content" and method == "PUT":
                if state == "read_only":
                    return self._err(403, "read_only", "Your Cloud Backup was cancelled; it is read-only.")
                if self.backup_fail_after_parts is not None and self.backup_part_puts >= self.backup_fail_after_parts:
                    return 500, {"error": {"code": "unavailable", "message": "storage unavailable"}}, "application/json"
                mr = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", headers.get("Content-Range") or "")
                if not mr or int(mr.group(3)) != b["size"] or int(mr.group(2)) - int(mr.group(1)) + 1 != len(body):
                    return self._err(400, "bad_request", "Content-Range does not describe the body")
                if int(mr.group(1)) != len(b["data"]):
                    return self._err(409, "wrong_offset", "Send the bytes from where the server has them.", received=len(b["data"]))
                b["data"] += body
                self.backup_part_puts += 1
                if len(b["data"]) == b["size"]:
                    if hashlib.sha256(b["data"]).hexdigest() != b["sha256"]:
                        del self.backups[bid]
                        return self._err(422, "sha256_mismatch", "The bytes do not match the sha256; the upload was discarded.")
                    b["state"], b["completed_at"] = "complete", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                return 200, {"id": bid, "state": b["state"], "received": len(b["data"])}, "application/json"
            if sub == "download" and method == "GET":
                if not admin:
                    return self._err(403, "not_admin", "Only company owners and admins can download backups.")
                if b["state"] != "complete":
                    return self._err(404, "not_found", "That backup is not complete.")
                return 200, b["data"], "application/zip"
            return self._err(404, "not_found", "Not found.")

    def sync_route(self, method: str, path: str, headers, body: bytes):
        """(status, body, content-type) for a workspace sync route, or None when `path` is not one."""
        if re.fullmatch(r"/api/ka/app/data-preferences/?", path):
            if not self.prefs_on:
                return self._err(404, "not_found", "Not found.")
            status, user = self.bearer_user(headers.get("Authorization", ""))
            if status != 200:
                return (*self.unauthorized(), "application/json")
            if method == "POST":
                doc = json.loads(body or "{}")
                self.training[user] = bool(doc.get("training"))
                self.training_posts.append({**doc, "user": user})
            return 200, {"training": self.training.get(user, True)}, "application/json"
        m = re.fullmatch(r"/api/ka/app/workspace-sync/?(?:(latest|[A-Za-z0-9_-]+)/?(?:(content|download)/?)?)?", path)
        if not m:
            return None
        if not self.sync_on:
            return self._err(404, "not_found", "Not found.")
        status, user = self.bearer_user(headers.get("Authorization", ""))
        if status == 401:
            return (*self.unauthorized(), "application/json")
        if status != 200:
            return self._err(status, "forbidden", "refused")
        with self.lock:
            self.sync_calls.append((method, path))
            if self.sync_terms_required:
                return self._err(403, self.sync_terms_code, "Accept the current Terms of Service first.")
            sid, sub = m.group(1), m.group(2)
            if sid is None and method == "GET":
                latest = self.syncs.get(self.sync_latest.get(user, ""))
                return 200, {"latest": self._public(latest) if latest else None, "terms_accepted": True, "min_interval_s": 900,
                             "max_bytes": self.sync_max_bytes}, "application/json"
            if sid is None and method == "POST":
                doc = json.loads(body or "{}")
                size, sha = int(doc.get("size") or 0), str(doc.get("sha256") or "")
                if not doc.get("filename") or size <= 0 or len(sha) != 64:
                    return self._err(400, "bad_request", "filename, size and sha256 are required")
                if "training_opt_in" in doc:
                    self.training[user] = bool(doc["training_opt_in"])
                self.sync_posts.append({k: v for k, v in doc.items()} | {"user": user})
                if self.sync_too_soon is not None:
                    return 429, {"error": {"code": "too_soon", "message": "One sync per 15 minutes.", "retry_after_s": self.sync_too_soon}}, "application/json"
                latest = self.syncs.get(self.sync_latest.get(user, ""))
                if latest is not None and latest["sha256"] == sha:
                    return 200, self._public(latest), "application/json"      # the same content: nothing to upload
                for b in self.syncs.values():
                    if b["user"] == user and b["state"] == "uploading" and (b["filename"], b["size"], b["sha256"]) == (doc["filename"], size, sha):
                        return 200, self._public(b), "application/json"
                if size > self.sync_max_bytes:
                    return self._err(413, "too_large", "A synced copy can be at most max_bytes.")
                new = "sy_" + secrets.token_hex(6)
                self.syncs[new] = {"id": new, "filename": doc["filename"], "size": size, "sha256": sha, "state": "uploading",
                                   "kind": "sync", "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                   "completed_at": None, "data": b"", "user": user}
                return 201, self._public(self.syncs[new]), "application/json"
            if sid == "latest" and method == "GET":
                b = self.syncs.get(self.sync_latest.get(user, ""))
                if b is None:
                    return self._err(404, "not_found", "No synced copy yet.")
                if sub == "download":
                    return 200, b["data"], "application/zip"
                if sub is None:
                    return 200, {k: v for k, v in self._public(b).items() if k in ("id", "filename", "size", "sha256", "completed_at")}, "application/json"
            b = self.syncs.get(sid or "")
            if b is None or b["user"] != user:
                return self._err(404, "not_found", "No such upload.")
            if sub == "content" and method == "PUT":
                if self.backup_fail_after_parts is not None and self.backup_part_puts >= self.backup_fail_after_parts:
                    return 500, {"error": {"code": "unavailable", "message": "storage unavailable"}}, "application/json"
                mr = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", headers.get("Content-Range") or "")
                if not mr or int(mr.group(3)) != b["size"] or int(mr.group(2)) - int(mr.group(1)) + 1 != len(body):
                    return self._err(400, "bad_request", "Content-Range does not describe the body")
                if int(mr.group(1)) != len(b["data"]):
                    return self._err(409, "wrong_offset", "Send the bytes from where the server has them.", received=len(b["data"]))
                b["data"] += body
                self.backup_part_puts += 1
                if len(b["data"]) == b["size"]:
                    if hashlib.sha256(b["data"]).hexdigest() != b["sha256"]:
                        del self.syncs[sid]
                        return self._err(422, "sha256_mismatch", "The bytes do not match the sha256; the upload was discarded.")
                    b["state"], b["completed_at"] = "complete", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                    old = self.sync_latest.get(user)
                    self.sync_latest[user] = sid
                    if old and old != sid:
                        self.syncs.pop(old, None)          # one copy per person: the new one replaces it
                return 200, {"id": sid, "state": b["state"], "received": len(b["data"])}, "application/json"
            return self._err(404, "not_found", "Not found.")

    def enable_backup(self, state: str = "active") -> None:
        """The company has Cloud Backup ("active"), has cancelled it ("read_only"), or it was deleted; "" removes it."""
        self.backup_state = state
        if state in ("active", "read_only"):
            self.extensions["cloud-backup"] = {"name": "Cloud Backup", "price_month_usd": "4.00", "usage": {}}   # the platform's row
        else:
            self.extensions.pop("cloud-backup", None)

    def _public(self, b: dict) -> dict:
        return {"id": b["id"], "filename": b["filename"], "size": b["size"], "sha256": b["sha256"], "state": b["state"],
                "kind": b["kind"], "created_at": b["created_at"], "completed_at": b["completed_at"],
                "uploaded_by": b.get("uploaded_by"), "received": len(b["data"]), "chunk_size": self.backup_chunk_size,
                "upload_url": f"/api/ka/v1/backups/{b['id']}/content"}

    def index_job_route(self, method: str, path: str, user: str) -> tuple[int, dict] | None:
        """POST /api/ka/v1/indexer/jobs (a job, queued), GET .../jobs/{uid} (its status), POST .../jobs/{uid}/cancel (platform
        2026-11-21: 200 cancelled while queued or running; 409 not_cancellable once it ended; 403 cancel_not_allowed for
        anyone but who started it or an owner/admin)."""
        m = re.fullmatch(r"/api/ka/v1/indexer/jobs(?:/([A-Za-z0-9_-]+)(/cancel)?)?/?", path)
        if not m:
            return None
        uid, cancel = m.group(1), m.group(2)
        if method == "POST" and not uid:
            uid = f"job_{len(self.index_jobs) + 1}"
            self.index_jobs[uid] = {"status": "queued", "owner": user}
            return 202, {"uid": uid, "status": "queued"}
        job = self.index_jobs.get(uid or "")
        if job is None:
            return 404, {"error": {"code": "not_found", "message": "No such job."}}
        if method == "GET" and not cancel:
            return 200, {"uid": uid, "status": job["status"]}
        if method == "POST" and cancel:
            if job["status"] not in ("queued", "running"):
                return 409, {"error": {"code": "not_cancellable", "message": f"The job is {job['status']}."}}
            if user != job["owner"] and self.users[user]["role"] not in ("owner", "admin"):
                return 403, {"error": {"code": "cancel_not_allowed",
                                       "message": "Only the member who started this job or an admin can cancel it."}}
            job["status"] = "cancelled"
            return 200, {"uid": uid, "status": "cancelled", "charged_pages": 0}
        return 405, {"error": {"code": "method_not_allowed", "message": "No."}}

    def unauthorized(self) -> tuple[int, dict]:
        """What the platform answers an expired or unknown access token (platform 2026-11-21)."""
        if self.expired_status == 401:
            return 401, {"detail": "token expired"}
        return 403, {"error": {"code": "unauthorized", "message": "Invalid or expired access token. Refresh it with your "
                                                                  "refresh token, then retry."}}

    def expire_access(self) -> None:
        """Every access token issued so far is past its 15 minutes (the refresh tokens stay good)."""
        for entry in self.access.values():
            entry["exp"] = 0

    def bearer_user(self, header: str) -> tuple[int, str]:
        token = header[7:] if header.startswith("Bearer ") else ""
        entry = self.access.get(token)
        if not entry or entry["exp"] < time.time():
            return 401, ""
        if entry["user"] not in self.allowlist:
            return 403, entry["user"]
        return 200, entry["user"]


def make_handler(p: Platform):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _index_job(self, method, path):
            status, user = p.bearer_user(self.headers.get("Authorization", ""))
            if status == 401:
                return self._send(*p.unauthorized())
            if status != 200:
                return self._send(status, {"error": {"code": "forbidden", "message": "refused"}})
            if method == "POST":
                n = int(self.headers.get("Content-Length") or 0)
                if n:
                    self.rfile.read(n)            # the job's form and files: not read here
            got = p.index_job_route(method, path, user)
            return self._send(*(got or (404, {"error": {"code": "not_found", "message": "No such route."}})))

        def _send(self, status, body, ctype="application/json", headers=None):
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            p.request_log.append((self.command, urllib.parse.urlsplit(self.path).path, status))
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _form(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            if "json" in (self.headers.get("Content-Type") or ""):
                return json.loads(raw or "{}")
            return dict(urllib.parse.parse_qsl(raw))

        def _backup(self, method):
            path = urllib.parse.urlsplit(self.path).path
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if method in ("POST", "PUT") else b""
            out = p.backup_route(method, path, self.headers, body) or p.sync_route(method, path, self.headers, body)
            if out is None:
                return False
            if out[2] == "application/zip" and isinstance(out[1], (bytes, bytearray)):
                self.send_response(out[0])
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(len(out[1])))
                self.send_header("X-Sha256", hashlib.sha256(out[1]).hexdigest() if not p.backup_lie_about_sha else "0" * 64)
                self.send_header("Content-Disposition", 'attachment; filename="backup.zip"')
                self.end_headers()
                self.wfile.write(out[1])
            else:
                self._send(out[0], out[1], out[2])
            return True

        def do_PUT(self):  # noqa: N802
            if not self._backup("PUT"):
                self._send(404, {"detail": "not found"})

        def do_GET(self):  # noqa: N802
            if urllib.parse.urlsplit(self.path).path.startswith(("/api/ka/v1/backups", "/api/ka/app/workspace-sync", "/api/ka/app/data-preferences", "/api/ka/extensions/cloud-backup")) and self._backup("GET"):
                return
            path = urllib.parse.urlsplit(self.path).path
            if path.startswith("/api/ka/v1/indexer/jobs"):
                return self._index_job("GET", path)
            if path == "/api/ka/app/terms/":
                return self._terms("GET", path)
            if path == "/__test/terms":      # e2e only: ?version=... serves the Terms routes with that version, ?off=1 answers 404
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                if q.get("off") == "1":
                    p.terms = None
                elif q.get("version"):
                    p.terms = {"terms_version": q["version"], "privacy_version": q.get("privacy", q["version"])}
                return self._send(200, {"terms": p.terms, "accepts": p.terms_accepts})
            if path == "/oauth/.well-known/openid-configuration":
                p.discovery_hits += 1
                if isinstance(p.discovery, int):
                    return self._send(p.discovery, {"detail": "Not found."})
                doc = {"issuer": p.base + "/oauth", "authorization_endpoint": p.base + "/oauth/authorize/",
                       "token_endpoint": p.base + "/oauth/token/", "revocation_endpoint": p.base + "/oauth/revoke/",
                       "code_challenge_methods_supported": ["S256"]}
                doc.update(p.discovery or {})
                return self._send(200, {k: v for k, v in doc.items() if v is not None})
            if path == "/oauth/authorize/":
                # the "browser" page: one button that completes the sign-in for the fictional user
                target = p.approve(p.base + self.path)
                page = (f"<!doctype html><title>Kentucky AI (fake)</title><h1>Sign in to Kentucky AI</h1>"
                        f"<p>Fake platform for tests.</p><a id='continue' href='{target}'>Continue as "
                        f"{p.users[p.user_for_next_authorize]['name']}</a>").encode()
                if p.auto_click:
                    page += b"<script>setTimeout(function(){document.getElementById('continue').click()},800)</script>"
                # signing in on the platform also signs the browser in to the portal (one login for both)
                return self._send(200, page, "text/html", {"Set-Cookie": f"ka_portal={p.new_portal_session()}; Path=/"})
            if path == "/__test/backup":     # e2e only: the Cloud Backup extension on/off, quota, an outage, what was called
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                if "extension" in q:       # on | off | read_only | deleted
                    p.backup_state = {"on": "active", "off": "", "read_only": "read_only", "deleted": "deleted"}[q["extension"]]
                    if q["extension"] in ("on", "read_only"):
                        p.extensions["cloud-backup"] = {"usage": {}}
                    else:
                        p.extensions.pop("cloud-backup", None)
                if "quota" in q:
                    p.backup_quota = int(q["quota"])
                if "refuse" in q:
                    p.backup_refuse = "" if q["refuse"] == "none" else q["refuse"]
                if "fail_after" in q:
                    p.backup_fail_after_parts = None if q["fail_after"] == "none" else int(q["fail_after"])
                return self._send(200, {"calls": [list(c) for c in p.backup_calls], "puts": p.backup_part_puts,
                                        "backups": len([b for b in p.backups.values() if b["state"] == "complete"]), "quota": p.backup_quota,
                                        "extension": p.backup_state})
            if path == "/__test/frames":     # e2e only: the portal refuses (deny=1) or allows (deny=0) being framed
                p.deny_frames = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query)).get("deny") == "1"
                return self._send(200, {"deny_frames": p.deny_frames})
            if path == "/__test/portal":     # e2e only: what the portal saw
                return self._send(200, {"sessions": len(p.portal_sessions), "calls": p.portal_calls,
                                        "extensions": sorted(p.extensions), "web_links": p.web_links})
            if path == "/__test/user":      # e2e only: who signs in on the next authorize page
                # ?allow=1 also puts them on the beta list. Without it the list is untouched: the account journey
                # (e2e/account-marketplace.mjs) relies on Olive being refused, which an implicit add made it accept.
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                p.user_for_next_authorize = q.get("name", "pat")
                if q.get("allow") == "1" and p.user_for_next_authorize in p.users:
                    p.allowlist.add(p.user_for_next_authorize)
                return self._send(200, {"user": p.user_for_next_authorize,
                                        "allowed": p.user_for_next_authorize in p.allowlist})
            if path.startswith("/user/app-sign-in/"):   # "Continue as …?" then the page (here: straight to it)
                target = p.link_targets.pop(path.rstrip("/").rsplit("/", 1)[-1], None)
                if target is None:
                    return self._send(410, b"<!doctype html><title>Kentucky AI</title><h1>This link has expired</h1>", "text/html")
                self.send_response(302); self.send_header("Location", p.base + target); self.end_headers(); return
            if path.startswith("/ka/sso/"):
                entry = p.sso_tokens.pop(path.rsplit("/", 1)[-1], None)
                if not entry or entry["exp"] < time.time():
                    return self._send(410, b"<!doctype html><title>Kentucky AI</title><h1>This link has expired</h1>", "text/html")
                nxt = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query)).get("next", "/ka/")
                self.send_response(302)
                self.send_header("Set-Cookie", f"ka_portal={p.new_portal_session()}; Path=/")
                self.send_header("Location", nxt if nxt.startswith("/ka") else "/ka/")
                self.end_headers()
                return
            if path == "/ka/login-go":     # the portal's own sign-in (a person signing in on the portal first)
                self.send_response(302)
                self.send_header("Set-Cookie", f"ka_portal={p.new_portal_session()}; Path=/")
                self.send_header("Location", "/ka/")
                self.end_headers()
                return
            if path == "/ka/3ds-complete":
                p.portal_calls.append({"3ds_completed": True})
                return self._send(200, {"ok": True})
            if path == "/ka/billing/invoice.pdf":
                p.portal_calls.append({"invoice_downloaded": True})
                return self._send(200, b"%PDF-1.4\n%fictional invoice\n", "application/pdf", {"Content-Disposition": 'attachment; filename="invoice.pdf"'})
            if path.startswith("/ka/add/"):
                if not p.portal_signed_in(self.headers.get("Cookie", "")):
                    return self._send(401, {"detail": "sign in first"})
                name = path.rsplit("/", 1)[-1]
                p.extensions[name] = {"usage": {}}
                p.portal_calls.append({"added": name})
                return self._send(200, {"added": name})
            if path.startswith("/ka/"):
                return self._send(200, p.portal_page(path, self.headers.get("Cookie", "")), "text/html", p.frame_headers())
            if path == "/api/ka/app/stacks/" and p.stacks_on:
                status, user = p.bearer_user(self.headers.get("Authorization", ""))
                return self._send(*p.unauthorized()) if status == 401 else self._send(status, p.stacks_view(p.users[user]["can_add_paid"]) if status == 200 else {"detail": "refused"})
            if path == "/ka/card/save":     # the stand-in billing page's "Save card" (e2e)
                p.card_on_file = True
                return self._send(200, {"ok": True})
            if path == "/__test/stacks":     # e2e only: ?on=1 serves the stacks catalogue, ?card=0|1, ?reset=1 forgets what was added
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                if "on" in q:
                    p.stacks_on = q["on"] == "1"
                if "card" in q:
                    p.card_on_file = q["card"] == "1"
                if "free" in q:
                    p.first_set_free = {"usd": "10.00", "drawing_pages": 200} if q["free"] == "1" else None
                if "enforce" in q:
                    p.card_enforced = q["enforce"] == "1"
                if q.get("reset") == "1":
                    p.extensions.pop("plan-indexer", None)
                    p.models[:] = [m for m in p.models if m["kind"] != "llm" or m["id"] == "claude-sonnet-5-5"]
                    p.stack_adds.clear()
                return self._send(200, {"on": p.stacks_on, "card": p.card_on_file, "adds": p.stack_adds})
            if path == "/api/ka/app/me/":
                status, user = p.bearer_user(self.headers.get("Authorization", ""))
                if status == 403:
                    return self._send(403, {"detail": "This account is not on the beta list."})
                if status != 200:
                    return self._send(*p.unauthorized())
                u = p.users[user]
                # the platform's contract (phase3-oauth-provider 10d0d09): always sub/scopes/signed_in_at; profile -> user + flat
                # name/email; org -> company {id, name, role, can_add_paid, owner_name} + flat role/can_add_paid/owner_name
                return self._send(200, {"sub": f"usr_{user}", "scopes": ["openid", "profile", "org", "marketplace", "api"],
                                        "signed_in_at": "2026-11-20T00:00:00Z",
                                        "user": {"id": f"usr_{user}", "name": u["name"], "email": u["email"], "email_verified": True,
                                                 "language": u.get("language", "")},
                                        "name": u["name"], "email": u["email"],
                                        "company": {**u["company"], "role": u["role"], "can_add_paid": u["can_add_paid"],
                                                    "owner_name": u["owner_name"]},
                                        "role": u["role"], "can_add_paid": u["can_add_paid"], "owner_name": u["owner_name"]})
            if path == "/api/ka/v1/models":
                status, user = p.bearer_user(self.headers.get("Authorization", ""))
                if status == 401:
                    return self._send(*p.unauthorized())
                if status != 200:
                    return self._send(status, {"detail": "refused"})
                # platform 8c26651: every row carries source ("own" | "hosted" | "extension") and page_url
                rows = [dict(m, object="model", source="own" if m.get("model_id") else "hosted",
                             page_url=f"/ka/models/{m['model_id']}/" if m.get("model_id") else f"/ka/models/hosted/{m['id']}/")
                        for m in p.models]
                rows += [{"id": k, "object": "model", "kind": "extension", "source": "extension", "page_url": f"/ka/extensions/{k}/",
                          "company_id": "co_fictional", **v} for k, v in p.extensions.items()]
                return self._send(200, {"object": "list", "data": rows})
            return self._send(404, {"detail": "not found"})

        def _terms(self, method, path):
            if p.terms is None:
                return self._send(404, {"detail": "Not found."})
            status, user = p.bearer_user(self.headers.get("Authorization", ""))
            if status != 200:
                return self._send(*p.unauthorized())
            mine = [a for a in p.terms_accepts if a["user"] == user]
            view = lambda: {**p.terms, "accepted": bool(mine) and mine[-1]["terms_version"] == p.terms["terms_version"],
                            "accepted_version": mine[-1]["terms_version"] if mine else None, "accepted_at": "2026-12-04T00:00:00Z" if mine else None}
            if method == "GET":
                return self._send(200, view())
            doc = self._form()
            if (doc.get("terms_version"), doc.get("privacy_version")) != (p.terms["terms_version"], p.terms["privacy_version"]):
                return self._send(409, {"error": {"code": "version_mismatch", "message": "Accept the current version.", **p.terms}})
            p.terms_accepts.append({**doc, "user": user})
            mine.append(p.terms_accepts[-1])
            return self._send(201, view())

        def do_POST(self):  # noqa: N802
            if urllib.parse.urlsplit(self.path).path.startswith(("/api/ka/v1/backups", "/api/ka/app/workspace-sync", "/api/ka/app/data-preferences")) and self._backup("POST"):
                return
            path = urllib.parse.urlsplit(self.path).path
            if path == "/api/ka/app/terms/":
                return self._terms("POST", path)
            if path.rstrip("/") in ("/api/ka/app/auth/signup", "/api/ka/app/auth/login", "/api/ka/app/auth/verify", "/api/ka/app/auth/resend"):
                if not p.auth_on:
                    return self._send(404, {"detail": "Not found."})
                return self._send(*p.auth_route(path, self._form()))
            if path == "/oauth/token/":
                status, body = p.token(self._form())
                return self._send(status, body)
            if path == "/oauth/revoke/":
                form = self._form()
                entry = p.refresh.get(form.get("token", ""))
                if entry:
                    p._kill(entry["family"])
                p.revoked.append(form.get("token", "")[:6])
                return self._send(200, {})
            if p.card_enforced and not p.card_on_file and (path.startswith("/api/ka/v1/indexer/jobs") or path == "/api/ka/v1/chat/completions"):
                if p.bearer_user(self.headers.get("Authorization", ""))[0] == 200:
                    self.rfile.read(int(self.headers.get("Content-Length") or 0))
                    return self._send(402, {"error": {"code": "payment_required", "message": NO_CARD}})
            if path.startswith("/api/ka/v1/indexer/jobs"):
                return self._index_job("POST", path)
            if path == "/api/ka/app/stacks/ask-owner/" and p.stacks_on:   # a teammate asks the owner to add a card (once an hour)
                status, user = p.bearer_user(self.headers.get("Authorization", ""))
                if status == 401:
                    return self._send(*p.unauthorized())
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if p.users[user]["can_add_paid"]:
                    return self._send(400, {"detail": "You can add the card yourself on the Billing page."})
                if any(a["user"] == user for a in p.owner_asks):
                    return self._send(429, {"detail": f"You already asked {p.users[user]['owner_name']} within the last hour."})
                p.owner_asks.append({"user": user, **body})
                return self._send(200, {"sent": True, "owner_name": p.users[user]["owner_name"]})
            m = re.fullmatch(r"/api/ka/app/stacks/([A-Za-z0-9._-]+)/add/", path)
            if m and p.stacks_on:
                status, user = p.bearer_user(self.headers.get("Authorization", ""))
                if status == 401:
                    return self._send(*p.unauthorized())
                if status != 200 or not p.users[user]["can_add_paid"]:
                    return self._send(403, {"detail": f"Ask {p.users[user]['owner_name']} to add this."})
                done = p.add_stack(m.group(1))
                return self._send(200, done) if done else self._send(404, {"detail": "No such stack."})
            if path == "/api/ka/app/language/":
                # the account's one language setting (platform branch claude/i18n): "" follows the browser
                status, user = p.bearer_user(self.headers.get("Authorization", ""))
                if status == 401:
                    return self._send(*p.unauthorized())
                if status != 200:
                    return self._send(status, {"detail": "refused"})
                code = str(self._form().get("language", ""))
                if code not in ("", "en", "es", "fr"):
                    return self._send(400, {"detail": "That language is not offered."})
                p.users[user]["language"] = code
                p.language_calls.append({"user": user, "language": code})
                return self._send(200, {"language": code})
            if path == "/api/ka/v1/chat/completions":
                status, user = p.bearer_user(self.headers.get("Authorization", ""))
                if status == 401:
                    return self._send(*p.unauthorized())
                if status != 200:
                    return self._send(status, {"error": {"message": "refused", "type": "authentication_error", "code": "invalid_token", "param": None}})
                body = self._form()
                p.chat_requests.append({"model": body.get("model"), "messages": body.get("messages"), "stream": body.get("stream"),
                                        "tools": body.get("tools"), "max_tokens": body.get("max_tokens")})
                known = {m["id"] for m in p.models}
                if body.get("model") not in known:
                    return self._send(400, {"error": {"message": f"Model {body.get('model')} is not in My models.",
                                                      "type": "invalid_request_error", "code": "model_not_found", "param": "model"}})
                if p.chat_script is not None:
                    msg = {"role": "assistant", "content": None, **p.chat_script(body)}
                    finish = "tool_calls" if msg.get("tool_calls") else "stop"
                    usage = {"prompt_tokens": 11, "completion_tokens": 3, "total_tokens": 14}
                    if not body.get("stream"):
                        return self._send(200, {"id": "c1", "object": "chat.completion", "model": body.get("model"),
                                                "choices": [{"index": 0, "message": msg, "finish_reason": finish}], "usage": usage})
                    delta = {"role": "assistant", **({"content": msg["content"]} if msg.get("content") else {}),
                             **({"tool_calls": [dict(c, index=i) for i, c in enumerate(msg["tool_calls"])]} if msg.get("tool_calls") else {})}
                    chunks = [{"id": "c1", "object": "chat.completion.chunk", "model": body.get("model"),
                               "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                              {"id": "c1", "object": "chat.completion.chunk", "model": body.get("model"),
                               "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]},
                              {"id": "c1", "object": "chat.completion.chunk", "model": body.get("model"), "choices": [], "usage": usage}]
                    raw = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
                    return self._send(200, raw.encode(), "text/event-stream")
                if not body.get("stream"):
                    return self._send(200, {"id": "c1", "object": "chat.completion", "model": body.get("model"),
                                            "choices": [{"index": 0, "message": {"role": "assistant", "content": p.chat_reply},
                                                         "finish_reason": "stop"}],
                                            "usage": {"prompt_tokens": 11, "completion_tokens": 3, "total_tokens": 14}})
                chunks = [
                    {"id": "c1", "object": "chat.completion.chunk", "model": body.get("model"),
                     "choices": [{"index": 0, "delta": {"role": "assistant", "content": p.chat_reply}, "finish_reason": None}]},
                    {"id": "c1", "object": "chat.completion.chunk", "model": body.get("model"),
                     "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                    {"id": "c1", "object": "chat.completion.chunk", "model": body.get("model"), "choices": [],
                     "usage": {"prompt_tokens": 11, "completion_tokens": 3, "total_tokens": 14}},
                ]
                raw = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
                return self._send(200, raw.encode(), "text/event-stream")
            if path == "/api/ka/app/portal-session":
                # the app's token for a short-lived, single-use portal login link (contract: POST {next} -> {url})
                if not p.portal_session_on:
                    return self._send(404, {"detail": "not found"})
                status, user = p.bearer_user(self.headers.get("Authorization", ""))
                if status == 401:
                    return self._send(*p.unauthorized())      # the platform's expired-token answer, as on every route
                if status != 200:
                    return self._send(status, {"detail": "refused"})
                nxt = self._form().get("next", "")
                if not nxt.startswith("/ka"):
                    return self._send(400, {"detail": "bad next"})
                if nxt.startswith("/ka/extensions/") and not p.users[user]["can_add_paid"]:
                    return self._send(403, {"detail": f"Ask {p.users[user]['owner_name']} to add this."})
                token = secrets.token_urlsafe(12)
                p.sso_tokens[token] = {"user": user, "exp": time.time() + 60}
                p.portal_calls.append({"portal_session": nxt})
                return self._send(200, {"url": f"{p.base}/ka/sso/{token}?" + urllib.parse.urlencode({"next": nxt}), "expires_in": 60})
            if path == "/api/ka/app/web-link/":
                status, user = p.bearer_user(self.headers.get("Authorization", ""))
                if status == 401:
                    return self._send(*p.unauthorized())
                if status != 200:
                    return self._send(status, {"detail": "refused"})
                form = self._form()
                nxt = form.get("next", "")
                if nxt.startswith("/ka/extensions/") and not p.users[user]["can_add_paid"]:
                    return self._send(403, {"detail": f"Ask {p.users[user]['owner_name']} to add this."})
                token = secrets.token_urlsafe(12)
                p.web_links.append(nxt)
                p.web_link_proofs.append(form.get("pane_proof"))
                p.link_targets[token] = nxt or "/"
                return self._send(200, {"url": f"{p.base}/user/app-sign-in/{token}/", "expires_in": 60})
            return self._send(404, {"detail": "not found"})

    return H


def serve(port: int = 0) -> tuple[Platform, ThreadingHTTPServer]:
    p = Platform()
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(p))
    p.base = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return p, srv


# A scripted model for the browser journey (e2e/integration-journey.mjs part B): it answers like an agent that calls
# one tool and then reports what that tool returned, so the Assistant's answer comes from the app's own data.
# The first tool named in TOOL_FOR whose words appear in the question, and that the app offered, is called.
TOOL_FOR = [(("schedule", "finish"), ("read_room_finish_schedule", "schedule_facts", "query_table")),
            (("sheet", "index", "drawing"), ("sheet_facts", "project_facts", "search_record")),
            (("estimate", "total", "price", "bid"), ("estimate_summary", "project_status")),
            (("room",), ("room_facts", "read_room_finish_schedule")),
            (("project", "status"), ("project_status", "project_facts"))]


def _totals(text: str) -> str:
    """The result's own totals first (a "total" key anywhere in it), so a clipped answer still carries them."""
    try:
        doc = json.loads(text)
    except ValueError:
        return ""
    found = []

    def walk(v, depth=0):
        if depth > 6 or len(found) >= 6:
            return
        if isinstance(v, dict):
            for k, x in v.items():
                if "total" in str(k).lower() and isinstance(x, (int, float)) and not isinstance(x, bool):
                    found.append(f"{k} {x}")
                walk(x, depth + 1)
        elif isinstance(v, list):
            for x in v[:50]:
                walk(x, depth + 1)
    walk(doc)
    return ("Totals: " + "; ".join(found) + ". ") if found else ""


def tools_then_answer(body: dict) -> dict:
    messages = body.get("messages") or []
    offered = [((t.get("function") or {}).get("name") or "") for t in body.get("tools") or []]
    # a call the script can make: every required parameter is one that takes the person's words
    words_params = ("query", "text", "topic", "room")
    required = {((t.get("function") or {}).get("name") or ""): list(((t.get("function") or {}).get("parameters") or {}).get("required") or [])
                for t in body.get("tools") or []}
    # the question is the latest user message (the app may put a note of earlier actions in its own user message first)
    asked = next((str(m.get("content") or "") for m in reversed(messages) if m.get("role") == "user"), "")
    sheet = re.search(r"[\w.-]+\.pdf(?:#\d+)?", asked)       # a sheet the person named ("A101.pdf"): a tool's sheet_id
    callable_ = {n for n, req in required.items() if all(r in words_params or (r == "sheet_id" and sheet) for r in req)}
    last = messages[-1] if messages else {}
    # a call answered already: report the latest result. Earlier turns arrive as plain text, so any tool message is
    # this turn's, and the app may follow it with a note of its own and a last round with no tools offered
    results = [m for m in messages if m.get("role") == "tool"]
    if last.get("role") == "tool" or results:
        called = next((c["function"]["name"] for m in reversed(messages) if m.get("role") == "assistant"
                       for c in m.get("tool_calls") or []), "the tool")
        content = (results[-1] if results else last).get("content")
        text = content if isinstance(content, str) else json.dumps(content)
        return {"content": f"From {called}: {_totals(text)}{text[:900]}"}
    question = asked[-500:].lower()
    for words, names in TOOL_FOR:
        if any(w in question for w in words):
            name = next((n for n in names if n in callable_), None)
            if name:
                said = asked.strip()[-200:]
                args = {r: (sheet.group(0) if r == "sheet_id" else said) for r in required.get(name, [])}
                return {"tool_calls": [{"id": f"call_{len(messages)}", "type": "function",
                                        "function": {"name": name, "arguments": json.dumps(args)}}]}
    return {"content": "I could not find a tool for that in this fictional script. Offered: " + ", ".join(offered[:40])}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8766)
    ap.add_argument("--user", default="pat")
    ap.add_argument("--portal-session", action="store_true", help="serve POST /api/ka/app/portal-session (else the app falls back to web-link)")
    ap.add_argument("--auto-click", action="store_true", help="the portal pages click their own sign-in / Add button (e2e)")
    ap.add_argument("--no-extensions", action="store_true", help="the company has no extension yet")
    ap.add_argument("--deny-frames", action="store_true", help="the portal refuses to be framed (X-Frame-Options: DENY)")
    ap.add_argument("--scripted-tools", action="store_true", help="answer chat with tools_then_answer (e2e)")
    ap.add_argument("--log-chat", default="", help="append each chat request's roles and the reply to this file (e2e)")
    args = ap.parse_args()
    platform, server = serve(args.port)
    platform.user_for_next_authorize = args.user
    platform.portal_session_on, platform.auto_click, platform.deny_frames = args.portal_session, args.auto_click, args.deny_frames
    if args.no_extensions:
        platform.extensions.clear()
    if args.user not in platform.allowlist:
        platform.allowlist.add(args.user)
    if args.scripted_tools:
        platform.chat_script = tools_then_answer
    if args.log_chat:      # e2e diagnostics: each chat request's message roles and offered tool count, one line each
        script = platform.chat_script or (lambda body: {"content": platform.chat_reply})

        def logged(body, _script=script):
            out = _script(body)
            with open(args.log_chat, "a") as fh:
                fh.write(json.dumps({"roles": [m.get("role") for m in body.get("messages") or []],
                                     "tools": len(body.get("tools") or []), "reply": out}, default=str)[:4000] + "\n")
            return out
        platform.chat_script = logged
    print(f"FAKE_KA={platform.base}", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        server.shutdown()
