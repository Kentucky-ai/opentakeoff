"""Routes for the Bid tab's Build → Preview → Send flow and the client's online acceptance (UI rewrite 2026-10-30,
audit #7, #38, #39, #74, #75).

Project routes (authenticated; the project gate in main._project_access requires read for GETs and edit for writes):

    GET  /api/projects/{id}/client-readiness       the open items every client document and Send run (bid_gate.py)
    GET  /api/projects/{id}/proposal-layout        the proposal's sections and detail level, as this project prints them
    PUT  /api/projects/{id}/proposal-layout        this project's own section toggles / detail level
    GET  /api/projects/{id}/proposal/attachment/{key}   the exact file Send would attach (the send step's preview)
    POST /api/projects/{id}/accept-link            the client's online accept link for the bid as it stands

Public by design (tests/test_route_auth.py PUBLIC), like the GC share report: a capability URL whose 22+ character
unguessable token is the only credential, bound to one project and the bid total it was sent with.

    GET  /api/accept/{token}     the proposal as sent, and an accept form
    POST /api/accept/{token}     the client accepts: their typed name is recorded and the project is marked Won
"""
from __future__ import annotations

import html
import logging
import re
import secrets
import threading
import time
from datetime import date
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

import bid_gate
import outbound_docs
import store
from deps import current_user, require_auth

log = logging.getLogger(__name__)
router = APIRouter()
_TOKEN = re.compile(r"[A-Za-z0-9_-]{22,64}")


def _record(project_id: str) -> dict:
    rec = store.get_project(project_id) if store.is_safe_id(project_id) else None
    if rec is None:
        raise HTTPException(404, "project not found")
    return rec


# ── readiness and the proposal layout ─────────────────────────────────────────

@router.get("/api/projects/{project_id}/client-readiness")
def client_readiness(project_id: str, _: None = Depends(require_auth)) -> dict:
    """What stands between this project and a client document: blockers (no client document until fixed), warnings
    (shown, the estimator decides), and the empty proposal header fields with what the plans state. Reads only."""
    return bid_gate.for_project(project_id, record=_record(project_id))


def _layout_view(rec: dict) -> dict:
    import company_library
    import proposal_export
    tpl = company_library.resolve_template("proposal", company_library.project_choice(rec)["choice"]["proposal"])
    lay = proposal_export.layout_for(tpl, rec)
    return {"template": {"id": tpl["id"], "name": tpl.get("name") or "", "builtin": bool(tpl.get("builtin"))},
            "mode": "builder" if lay else "advanced", "layout": lay,
            "project_layout": rec.get("proposal_layout") if isinstance(rec.get("proposal_layout"), dict) else None,
            "sections": [{"key": k, "label": label, "fixed": fixed} for k, label, fixed in proposal_export.SECTIONS],
            "details": proposal_export.DETAIL_LEVELS}


@router.get("/api/projects/{project_id}/proposal-layout")
def proposal_layout(project_id: str, _: None = Depends(require_auth)) -> dict:
    return _layout_view(_record(project_id))


class LayoutBody(BaseModel):
    model_config = {"extra": "forbid"}
    sections: dict[str, bool] | None = None
    detail: str | None = None
    reset: bool = False


@router.put("/api/projects/{project_id}/proposal-layout")
def save_proposal_layout(project_id: str, body: LayoutBody, _: None = Depends(require_auth)) -> dict:
    """This project's own section toggles and detail level over its template's (Bid tab → Build). ``reset`` goes back
    to the template's layout. Only the proposal's wording changes; no dollar moves."""
    import proposal_export
    _record(project_id)
    if body.detail is not None and body.detail not in proposal_export.DETAIL_LEVELS:
        raise HTTPException(422, "detail must be one of: " + ", ".join(proposal_export.DETAIL_LEVELS))
    known = {k for k, _, fixed in proposal_export.SECTIONS if not fixed}

    def write(r):
        if body.reset:
            r.pop("proposal_layout", None)
            return
        cur = dict(r.get("proposal_layout") or {})
        sections = {**(cur.get("sections") or {}), **{k: bool(v) for k, v in (body.sections or {}).items() if k in known}}
        cur["sections"] = sections
        if body.detail is not None:
            cur["detail"] = body.detail
        r["proposal_layout"] = cur
    store.mutate_project(project_id, write)
    return _layout_view(_record(project_id))


# ── the send step's preview: the exact attachment ─────────────────────────────

@router.get("/api/projects/{project_id}/proposal/attachment/{key}")
def proposal_attachment(project_id: str, key: str, request: Request, client: bool = False,
                        _: None = Depends(require_auth)):
    """The file Send would attach for ``key``, built by the same code path (outbound_docs.render). With open blockers
    the proposal is the Internal draft a send would refuse; ``client=1`` (company admin only) previews the client
    document an override would send."""
    if key not in outbound_docs.DOCUMENTS:
        raise HTTPException(422, f"unknown document: {key}")
    if client and current_user(request).get("role") != "precon_manager":
        raise HTTPException(403, "Only a company admin can preview a send with open items.")
    name, data, ctype = outbound_docs.render(project_id, key, client_override={"preview": True} if client else None)
    return Response(data, media_type=ctype, headers={"Content-Disposition": _disposition(name, inline=True),
                                                      "Cache-Control": "no-store"})


def _disposition(name: str, inline: bool = False) -> str:
    from display_format import content_disposition
    return content_disposition(name, inline)


# ── the client's online acceptance (audit #39) ────────────────────────────────

def mint_accept_link(project_id: str) -> dict:
    """The accept link for the bid as it stands: a new token when the bid changed since the last one (a link always
    accepts exactly the total it was sent with), the same one otherwise."""
    bid = outbound_docs._bid(project_id)   # noqa: SLF001 - the bid number and total a send records

    def write(r):
        cur = r.get("acceptance") or {}
        if cur.get("token") and cur.get("bid_total") == bid["bid_total"] and cur.get("bid_number") == bid["bid_number"] \
                and not cur.get("accepted"):
            return
        r["acceptance"] = {"token": secrets.token_urlsafe(24), "bid_total": bid["bid_total"],
                           "bid_number": bid["bid_number"], "currency": bid["currency"], "minted_at": time.time()}
    store.mutate_project(project_id, write)
    acc = (store.get_project(project_id) or {}).get("acceptance") or {}
    return {"token": acc["token"], "path": f"/api/accept/{acc['token']}", "bid_total": acc.get("bid_total"),
            "currency": acc.get("currency") or "USD"}


@router.post("/api/projects/{project_id}/accept-link")
def create_accept_link(project_id: str, request: Request, _: None = Depends(require_auth)) -> dict:
    rec = _record(project_id)
    if (current_user(request) or {}).get("role") in ("agent", "service"):
        raise HTTPException(403, "A person shares the accept link; the assistant can only draft the email.")
    if rec.get("status") in ("won", "lost"):
        raise HTTPException(409, f"This bid is already marked {rec['status']}.")
    # The client accepts the client document; it is offered only when that document may go out (bid_gate.py).
    gate = bid_gate.for_project(project_id, record=rec, review=False)
    if gate["blockers"]:
        raise HTTPException(409, {"code": "not_ready", "blockers": gate["blockers"],
                                  "message": f"{len(gate['blockers'])} open item(s) keep this bid from going to the GC: "
                                             + "; ".join(b["label"] for b in gate["blockers"]) + "."})
    out = mint_accept_link(project_id)
    return {**out, "url": str(request.base_url).rstrip("/") + out["path"]}


_WINDOW, _LIMIT = 60, 30
_lock = threading.Lock()
_hits: dict[str, list[float]] = {}


def _limited(request: Request) -> bool:
    ip = request.client.host if request.client else ""
    now = time.time()
    with _lock:
        recent = [t for t in _hits.get(ip, []) if now - t < _WINDOW] + [now]
        _hits[ip] = recent
        if len(_hits) > 20_000:
            for k in [k for k, v in _hits.items() if now - v[-1] >= _WINDOW]:
                _hits.pop(k, None)
        return len(recent) > _LIMIT


def _find(token: str) -> dict | None:
    if not _TOKEN.fullmatch(token or ""):
        return None
    for p in store.list_projects():
        acc = p.get("acceptance") or {}
        if acc.get("token") and secrets.compare_digest(str(acc["token"]), token):
            return store.get_project(p["id"]) or p
    return None


def _state(rec: dict) -> tuple[str, str]:
    """(state, sentence): open, accepted, revised, expired or closed."""
    import proposal_export
    acc = rec.get("acceptance") or {}
    if acc.get("accepted"):
        a = acc["accepted"]
        return "accepted", f"Accepted by {a.get('name')} on {str(a.get('date') or '')}."
    if rec.get("status") in ("won", "lost"):
        return "closed", "This bid is no longer open for acceptance."
    now = outbound_docs._bid(rec["id"])  # noqa: SLF001
    if now["bid_total"] != acc.get("bid_total"):
        return "revised", "This proposal was revised after it was sent. Ask for the current proposal."
    exp = (rec.get("bid_expiration_date") or "").strip()
    if not exp:
        try:
            exp = proposal_export.build_context(*_ctx_args(rec))["expiration"]
        except Exception:  # noqa: BLE001
            exp = ""
    if exp and exp < date.today().isoformat():
        return "expired", f"This proposal expired on {exp}. Ask for a renewed proposal."
    return "open", ""


def _ctx_args(rec: dict):
    import bid_freeze
    model, priced, conf = bid_freeze.context_for(rec["id"])
    return model, rec, conf, priced


def _proposal_html(rec: dict) -> str:
    """The client proposal as it was sent: the client document (never the Internal draft), through the project's
    template, from the bid as frozen or priced now."""
    import company_library
    import proposal_export
    tpl = company_library.resolve_template("proposal", company_library.project_choice(rec)["choice"]["proposal"])
    ctx = proposal_export.for_send_override(proposal_export.build_context(*_ctx_args(rec)), {"accept_page": True})
    return proposal_export.render_html(ctx, tpl, company_library.letterhead_data_uri())


def _page(rec: dict | None, *, title: str, message: str = "", form: bool = False, status: int = 200,
          error: str = "", values: dict | None = None) -> HTMLResponse:
    e = lambda s: html.escape(str(s or ""), quote=True)
    import settings as settings_mod
    company = (settings_mod.get_settings().get("company_name") or "").strip()
    acc = (rec or {}).get("acceptance") or {}
    total = ""
    if rec and acc.get("bid_total") is not None:
        from display_format import money
        total = money(acc["bid_total"], acc.get("currency") or "USD")
    frame = ""
    if rec is not None:
        try:
            frame = (f'<iframe title="Proposal" sandbox="" srcdoc="{e(_proposal_html(rec))}"></iframe>')
        except Exception:  # noqa: BLE001 - the accept form still works; the proposal was emailed
            log.warning("accept page proposal render failed", exc_info=True)
            frame = "<p>The proposal could not be shown here. It is attached to the email you received.</p>"
    v = values or {}
    form_html = ""
    if form and rec is not None:
        form_html = f"""<form method="post" class="accept">
<h2>Accept this proposal</h2>
<p>By accepting, you agree to the proposal above{(' from ' + e(company)) if company else ''} for <b>{e(total)}</b>.</p>
{f'<p class="err" role="alert">{e(error)}</p>' if error else ''}
<label>Your name<input name="name" required maxlength="120" autocomplete="name" value="{e(v.get('name'))}"></label>
<label>Title<input name="title" maxlength="120" autocomplete="organization-title" value="{e(v.get('title'))}"></label>
<label>Email<input name="email" type="email" maxlength="200" autocomplete="email" value="{e(v.get('email'))}"></label>
<label class="agree"><input type="checkbox" name="agree" value="yes" required> I am authorized to accept this proposal for {e(rec.get('gc') or 'my company')}.</label>
<button type="submit">Accept the proposal</button>
</form>"""
    project = e((rec or {}).get("name") or "")
    body = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>{e(title)}</title>
<style>:root{{color-scheme:light}}body{{font:15px/1.5 system-ui,sans-serif;margin:0;background:#f4f3ef;color:#1a1a1a}}
main{{max-width:60rem;margin:0 auto;padding:24px 16px 48px}}h1{{font-size:1.35rem;margin:0 0 4px}}h2{{font-size:1.1rem;margin:0 0 8px}}
.sub{{color:#555;margin:0 0 16px}}iframe{{width:100%;height:70vh;border:1px solid #ccc;background:#fff;border-radius:4px}}
.note{{background:#fff;border-left:4px solid #2a5bd7;padding:10px 14px;margin:0 0 16px}}
.accept{{background:#fff;border:1px solid #ccc;border-radius:4px;padding:16px;margin-top:16px;display:grid;gap:10px;max-width:32rem}}
label{{display:grid;gap:4px;font-weight:600}}label.agree{{display:flex;gap:8px;font-weight:400;align-items:flex-start}}
input{{font:inherit;padding:8px;border:1px solid #999;border-radius:4px}}
button{{font:inherit;font-weight:600;padding:10px 16px;border-radius:4px;border:0;background:#1a1a1a;color:#fff;cursor:pointer}}
.err{{color:#a32222;margin:0}}</style></head>
<body><main><h1>{e(title)}</h1><p class="sub">{project}{(' · ' + e(company)) if company else ''}{(' · ' + e(total)) if total else ''}</p>
{f'<p class="note" role="status">{e(message)}</p>' if message else ''}{frame}{form_html}</main></body></html>"""
    return HTMLResponse(body, status_code=status,
                        # same-origin, not no-referrer: a no-referrer page posts its form with "Origin: null", which the
                        # cross-site write guard (main._same_origin_writes) rightly refuses; the token still never leaves
                        # this origin in a Referer.
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "same-origin", "X-Robots-Tag": "noindex"})


def _gone() -> HTMLResponse:
    return _page(None, title="This link is no longer valid", message="Ask the contractor who sent it for a current link.",
                 status=404)


@router.get("/api/accept/{token}", response_class=HTMLResponse)
def accept_page(token: str, request: Request):
    if _limited(request):
        return _page(None, title="Too many requests", message="Wait a minute and try again.", status=429)
    rec = _find(token)
    if rec is None:
        return _gone()
    state, sentence = _state(rec)
    return _page(rec, title="Proposal" if state == "open" else "Proposal — " + state, message=sentence,
                 form=state == "open")


@router.post("/api/accept/{token}", response_class=HTMLResponse)
async def accept_submit(token: str, request: Request):
    from starlette.concurrency import run_in_threadpool
    if _limited(request):
        return _page(None, title="Too many requests", message="Wait a minute and try again.", status=429)
    raw = (await request.body())[:8192].decode("utf-8", "replace")
    form = {k: (v[0] if v else "") for k, v in parse_qs(raw).items()}
    return await run_in_threadpool(_accept, token, form, request.client.host if request.client else "",
                                   request.headers.get("user-agent", "")[:300])


def _accept(token: str, form: dict, ip: str, agent: str) -> HTMLResponse:
    import main
    rec = _find(token)
    if rec is None:
        return _gone()
    state, sentence = _state(rec)
    if state != "open":
        return _page(rec, title="Proposal — " + state, message=sentence, status=409)
    name = " ".join(str(form.get("name") or "").split())[:120]
    values = {k: str(form.get(k) or "")[:200] for k in ("name", "title", "email")}
    if len(name) < 2:
        return _page(rec, title="Proposal", form=True, error="Type your name to accept.", values=values, status=422)
    if form.get("agree") != "yes":
        return _page(rec, title="Proposal", form=True, error="Tick the box to confirm you can accept for your company.",
                     values=values, status=422)
    acc = rec.get("acceptance") or {}
    accepted = {"name": name, "title": " ".join(values["title"].split())[:120],
                "email": values["email"].strip()[:200] if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", values["email"].strip()) else "",
                "date": date.today().isoformat(), "at": time.time(), "ip": ip[:64], "user_agent": agent,
                "bid_total": acc.get("bid_total"), "bid_number": acc.get("bid_number")}

    def write(r):
        cur = dict(r.get("acceptance") or {})
        if cur.get("token") == token and not cur.get("accepted"):
            cur["accepted"] = accepted
            r["acceptance"] = cur
    store.mutate_project(rec["id"], write)
    # The one setter for Won: the same award path as Mark as won and an award from the Inbox.
    main.record_award(rec["id"], f"{name} (accepted online)", total=acc.get("bid_total"),
                      extra={"accepted_online": {k: accepted[k] for k in ("name", "title", "email", "date")}})
    log.info("proposal accepted online for %s by %s", rec["id"], name)
    rec = store.get_project(rec["id"]) or rec
    return _page(rec, title="Thank you — the proposal is accepted",
                 message=f"Accepted by {name} on {accepted['date']}. The contractor sees it marked won in OpenTakeoff.")
