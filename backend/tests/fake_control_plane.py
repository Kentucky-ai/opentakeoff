"""A tiny fake of Kentucky AI's hosted-model routes for tests — never a real service.

- ``POST /anthropic/v1/messages`` and ``POST /cerebras/v1/chat/completions``: canned replies for older tests' request
  logs (the app no longer has these per-family routes; every model goes through /api/ka/v1/chat/completions)

plus test-only knobs under ``/_fake/*`` and a request log. No model is called: every completion is canned from the
request. Tests: ``install(monkeypatch)`` points claude.hosted_* at this app. (The entitlement and sheet routes below are kept for older tests' request logs; the app no longer
calls them.)
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI(title="fake control plane (tests only)")

STATE: dict[str, Any] = {}


def reset(**over: Any) -> None:
    STATE.clear()
    STATE.update({
        "state": "trial", "plan": "trial", "included": 20, "credit_included": 50, "credit_used": 0, "counted": {}, "days_left": 5,
        "log": [], "entitlement_down": False,
    })
    STATE.update(over)


reset()


def _log(request: Request, body: Any) -> None:
    STATE["log"].append({"path": request.url.path, "headers": {k.lower(): v for k, v in request.headers.items()},
                         "body": body, "at": time.time()})


def _used() -> int:
    return len(STATE["counted"])


def _entitlement() -> dict:
    now = datetime.now(timezone.utc)
    ends = now + timedelta(days=STATE["days_left"], hours=-1)
    return {"state": STATE["state"], "plan": STATE["plan"],
            "trial_ends_at": ends.isoformat().replace("+00:00", "Z"),
            "read_only_at": ends.isoformat().replace("+00:00", "Z"),
            "archive_at": (ends + timedelta(days=30)).isoformat().replace("+00:00", "Z"),
            "credits": {"included": STATE["credit_included"], "used": STATE["credit_used"], "remaining": max(0, STATE["credit_included"] - STATE["credit_used"]), "blocked": STATE["credit_used"] >= STATE["credit_included"], "period_ends_at": None},
            "ai_budget": {"usd_cap": 25.0, "usd_used": 0.5, "blocked": bool(STATE.get("ai_blocked"))},
            **({"seats": STATE["seats"]} if STATE.get("seats") else {}),
            **({"billing": {"card_on_file": True, "plan_after_trial": STATE["card_plan"], "charges_on": ends.isoformat().replace("+00:00", "Z"),
                            "cancelled": False}} if STATE.get("card_plan") and STATE["plan"] == "trial" else {})}


@app.get("/v1/tenant/entitlement")
async def entitlement(request: Request):
    _log(request, None)
    if STATE["entitlement_down"]:
        return JSONResponse({"error": "down"}, status_code=503)
    return _entitlement()


@app.post("/v1/tenant/entitlement/refresh")
async def entitlement_refresh(request: Request):
    _log(request, None)
    if STATE["entitlement_down"]:
        return JSONResponse({"error": "down"}, status_code=503)
    return _entitlement()


@app.post("/v1/tenant/sheets")
async def charge(request: Request):
    body = await request.json()
    _log(request, body)
    if STATE["state"] in ("read_only", "archived"):
        return JSONResponse({"error": "read_only", "state": STATE["state"]}, status_code=402)
    key = f"{body['doc_sha256']}#{int(body['page'])}"
    if key in STATE["counted"]:
        return {"charged": False, "used": _used(), "included": STATE["included"]}
    if _used() >= STATE["included"]:
        return JSONResponse({"error": "sheets_exhausted", "used": _used(), "included": STATE["included"]},
                            status_code=402)
    STATE["counted"][key] = body.get("sheet_label", "")
    return {"charged": True, "used": _used(), "included": STATE["included"]}


@app.post("/v1/tenant/sheets/batch")
async def charge_batch(request: Request):
    body = await request.json()
    _log(request, body)
    if STATE["state"] in ("read_only", "archived"):
        return JSONResponse({"error":"read_only", "state":STATE["state"]}, status_code=402)
    unique = {f"{p['doc_sha256']}#{int(p['page'])}": p for p in body['pages']}
    pending = [key for key in unique if key not in STATE['counted']]
    if _used() + len(pending) > STATE['included']:
        return JSONResponse({"error":"sheets_exhausted", "used":_used(), "included":STATE['included']}, status_code=402)
    for key in pending:
        STATE['counted'][key] = unique[key].get('sheet_label','')
    return {"charged":len(pending), "used":_used(), "included":STATE['included'],
            "pages":[{**page, "charged":key in pending} for key,page in unique.items()]}


@app.post("/v1/tenant/sheets/preview")
async def preview(request: Request):
    body = await request.json()
    _log(request, body)
    keys = {f"{p['doc_sha256']}#{int(p['page'])}" for p in body.get("pages") or []}
    already = sum(1 for k in keys if k in STATE["counted"])
    remaining = max(0, STATE["included"] - _used())
    return {"new": len(keys) - already, "already_counted": already, "remaining": remaining,
            "fits": len(keys) - already <= remaining}


# ── canned models ────────────────────────────────────────────────────────────

def _last_user_text(messages: list) -> str:
    for m in reversed(messages or []):
        if m.get("role") != "user":
            continue
        c = m.get("content")
        if isinstance(c, str):
            return c
        texts = [b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text"]
        if texts:
            return " ".join(texts)
    return ""


def _first_user_text(messages: list) -> str:
    for m in messages or []:
        if m.get("role") == "user":
            c = m.get("content")
            return c if isinstance(c, str) else " ".join(
                b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _claude_reply(body: dict) -> dict:
    ask = _first_user_text(body.get("messages") or []) or _last_user_text(body.get("messages") or [])
    text = ("I'll take that one. Pick the sheets for the takeoff with the **Sheets** button, and I'll propose "
            "the rooms on them for you to Accept on the canvas." if ask else "Done.")
    return {"id": "msg_fake", "type": "message", "role": "assistant", "model": body.get("model"),
            "content": [{"type": "text", "text": text}], "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 50, "output_tokens": 30, "cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 0}}


@app.post("/anthropic/v1/messages")
async def anthropic(request: Request):
    body = await request.json()
    _log(request, body)
    if STATE["state"] in ("read_only", "archived"):
        return JSONResponse({"type": "error", "error": {"type": STATE["state"], "message": "the workspace is read-only"}},
                            status_code=402)
    msg = _claude_reply(body)
    if not body.get("stream"):
        return msg
    text = msg["content"][0]["text"]

    def sse():
        def ev(kind: str, data: dict) -> str:
            return f"event: {kind}\ndata: {json.dumps({'type': kind, **data})}\n\n"
        start = {**msg, "content": [], "stop_reason": None,
                 "usage": {"input_tokens": 50, "output_tokens": 1}}
        yield ev("message_start", {"message": start})
        yield ev("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}})
        for i in range(0, len(text), 24):
            yield ev("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": text[i:i + 24]}})
        yield ev("content_block_stop", {"index": 0})
        yield ev("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None},
                                   "usage": {"output_tokens": 30}})
        yield ev("message_stop", {})

    return StreamingResponse(sse(), media_type="text/event-stream")


# ── test knobs ───────────────────────────────────────────────────────────────

@app.post("/_fake/state")
async def set_state(request: Request):
    body = await request.json()
    for k in ("state", "plan", "included", "days_left", "entitlement_down", "ai_blocked", "seats", "card_plan"):
        if k in body:
            STATE[k] = body[k]
    if body.get("reset"):
        reset()
    return {k: STATE[k] for k in ("state", "plan", "included", "days_left", "entitlement_down")} | {"used": _used()}


@app.get("/_fake/log")
async def get_log():
    return {"log": STATE["log"][-200:], "counted": STATE["counted"]}


# ── in-process wiring for tests ──────────────────────────────────────────────

def install(monkeypatch, url: str = "http://control.test", token: str = "otp-test-control-token") -> None:
    """Point the app's Kentucky AI hosted models at this fake, in-process: claude.hosted_*. Every model now goes
    through Kentucky AI's Chat Completions (llm.kentucky_client); the per-family routes this fake once stood in for
    (``/anthropic/v1/messages``, ``/cerebras/v1/chat/completions``) are gone from the app."""
    import claude
    import metering

    reset()
    monkeypatch.setattr(claude, "hosted_enabled", lambda: True)
    monkeypatch.setattr(claude, "hosted_url", lambda: url)
    monkeypatch.setattr(claude, "hosted_token", lambda: token)
    metering.reset_cache()
