"""Routes for job email alerts (job_alerts.py): a person's own switches, and the public one-click unsubscribe.

The unsubscribe route is PUBLIC BY DESIGN, like the mention one (collab/team/unsubscribe_api.py): people click it from their
inbox signed out, and mail providers POST to it (RFC 8058) with no cookie and no Origin. Its only credential is the sealed
token, and the only thing it can do is switch one person's one kind of alert off or back on. Pages never show the
address, a project or a name; a bad token gets the same generic page as any other dead link.
"""
from __future__ import annotations

import html
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

import job_alerts
from collab.link_limits import limited
from deps import current_user, require_auth

router = APIRouter()


class AlertPrefs(BaseModel):
    model_config = {"extra": "forbid"}
    bid_due: bool | None = None
    plans: bool | None = None
    inbox: bool | None = None
    summary: bool | None = None
    summary_time: str | None = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


def _person(request: Request) -> str:
    user = current_user(request)
    if user.get("role") in ("agent", "service"):
        raise HTTPException(status_code=403, detail="Email alerts belong to a signed-in person.")
    return job_alerts.person_key(user)


@router.get("/api/me/alerts", dependencies=[Depends(require_auth)])
def my_alerts(request: Request) -> dict:
    person = _person(request)
    return {"available": bool(person), **(job_alerts.prefs(person) if person else {})}


@router.put("/api/me/alerts", dependencies=[Depends(require_auth)])
def save_my_alerts(body: AlertPrefs, request: Request) -> dict:
    person = _person(request)
    if not person:
        raise HTTPException(status_code=409, detail="Your seat has no email address, so there is nowhere to send alerts.")
    return {"available": True, **job_alerts.set_prefs(person, body.model_dump(exclude_none=True))}


def _page(title: str, message: str, token: str = "", action: str = "", button: str = "", status: int = 200) -> HTMLResponse:
    form = ""
    if token and action:
        form = (f'<form method="post" action="/api/email/alerts/unsubscribe?t={html.escape(token, quote=True)}">'
                f'<input type="hidden" name="action" value="{action}"><button type="submit">{html.escape(button)}</button></form>')
    body = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>{html.escape(title)}</title>
<style>:root{{color-scheme:light dark}}body{{font:16px/1.5 system-ui,sans-serif;max-width:26rem;margin:15vh auto;padding:0 16px;text-align:center}}
button{{font:inherit;padding:.5rem 1rem;border-radius:6px;border:1px solid currentColor;background:none;color:inherit;cursor:pointer}}</style></head>
<body><h1 style="font-size:1.25rem">{html.escape(title)}</h1><p>{html.escape(message)}</p>{form}</body></html>"""
    return HTMLResponse(body, status_code=status, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


def _generic() -> HTMLResponse:
    return _page("This link is no longer valid", "Open OpenTakeoff and use Settings → My account to change your email alerts.")


def _off(token: str, kind: str) -> HTMLResponse:
    label = job_alerts.KIND_LABEL[kind]
    return _page(f"You won't get {label}", "Your other email alerts are unchanged. Settings → My account has them all.",
                 token, "resubscribe", "Turn back on")


def _on(token: str, kind: str) -> HTMLResponse:
    label = job_alerts.KIND_LABEL[kind]
    return _page(f"{label[0].upper() + label[1:]} are back on", "You'll get these emails again.",
                 token, "unsubscribe", f"Unsubscribe from {label}")


def _ip(request: Request) -> str:
    return request.client.host if request.client else ""


@router.get("/api/email/alerts/unsubscribe", response_class=HTMLResponse)
async def alert_unsubscribe_page(request: Request, t: str = ""):
    if limited(_ip(request)):
        return _page("Too many requests", "Wait a minute and try again.", status=429)
    hit = job_alerts.verify(t)
    if not hit:
        return _generic()
    person, kind = hit
    await run_in_threadpool(job_alerts.set_prefs, person, {kind: False})
    return _off(t, kind)


@router.post("/api/email/alerts/unsubscribe")
async def alert_unsubscribe_post(request: Request, t: str = ""):
    """RFC 8058 one-click: the mail provider POSTs ``List-Unsubscribe=One-Click``; no page. The confirmation page's own
    button posts ``action=resubscribe`` or ``action=unsubscribe``."""
    if limited(_ip(request)):
        return Response(status_code=429)
    raw = (await request.body())[:4096]
    action = (parse_qs(raw.decode("utf-8", "replace")).get("action") or [""])[0]
    hit = job_alerts.verify(t)
    if not hit:
        return _generic() if action else Response(status_code=200)
    person, kind = hit
    value = action == "resubscribe"
    await run_in_threadpool(job_alerts.set_prefs, person, {kind: value})
    if action in ("resubscribe", "unsubscribe"):
        return _on(t, kind) if value else _off(t, kind)
    return Response(status_code=200)
