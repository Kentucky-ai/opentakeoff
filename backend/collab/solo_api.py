"""The Team routes and middleware, or their single-user stand-ins.

main.py mounts the Team plan's HTTP surface through ``router(name)`` and ``middleware(name)``. In Kentucky AI's build
(collab.team present) these are the Team modules' own routers, which answer files mode themselves, so a desktop copy
and a hosted Team workspace behave exactly as they always have. In the open-source build (no collab.team) every Team
route is still mounted at the same path and method, so the single-user app never crashes on one:

* the routes the files-mode app reads on every page answer what the Team routes answer in files mode (an empty
  project team, an empty bell, no sheet locks, the canvas state from the local file, the estimate proposals the
  assistant left for review, which are local_proposals in files mode);
* every other Team route answers 404 "Team is a paid plan" (collab.team_gate.TeamUnavailable).

tests/test_team_solo_routes.py (private) pins these stand-ins to the Team routers' paths, methods and files-mode answers.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from collab import team_gate
from deps import current_user, require_auth

# Team router modules, with each router's prefix, whether it requires sign-in, and its routes: (methods, path).
ROUTERS = {
    "members_api": ("/api/projects/{project_id}/members", True, [
        ("GET", ""), ("POST", ""), ("DELETE", "/{user_id}")]),
    "activity_api": ("/api/projects/{project_id}", True, [("GET", "/activity")]),
    "live_api": ("/api/projects/{project_id}", False, [
        ("POST", "/live/presence"), ("DELETE", "/live/presence"), ("GET", "/live/authors"), ("GET", "/live"),
        ("WS", "/live/ws")]),
    "presence_prefs": ("/api/me/presence", True, [("GET", ""), ("PUT", "")]),
    "ops_api": ("/api/projects/{project_id}", False, [("GET", "/state"), ("GET", "/live/changes"), ("POST", "/ops")]),
    "comments_api": ("/api/projects/{project_id}/comments", True, [
        ("GET", ""), ("POST", ""), ("PATCH", "/{comment_id}")]),
    "notifications_api": ("/api/notifications", True, [
        ("GET", ""), ("PATCH", "/{notification_id}/read"), ("PATCH", "/{notification_id}/snooze"), ("POST", "/read-all"),
        ("GET", "/prefs"), ("PATCH", "/prefs"), ("GET", "/live")]),
    "catchup_api": ("/api/projects/{project_id}", True, [
        ("POST", "/visit"), ("GET", "/catchup"), ("POST", "/catchup/done"), ("POST", "/sheets-seen")]),
    "qa_api": ("/api/projects/{project_id}/qa", True, [
        ("GET", ""), ("POST", ""), ("POST", "/{qid}/resolve"), ("POST", "/{qid}/approve"), ("POST", "/{qid}/reopen"),
        ("POST", "/{qid}/withdraw"), ("PATCH", "/{qid}")]),
    "history_api": ("/api/projects/{project_id}", True, [("GET", "/history"), ("POST", "/revert"), ("POST", "/restore")]),
    "record_api": ("/api/projects/{project_id}", True, [("GET", "/record.pdf")]),
    "proposals_api": ("/api/projects/{project_id}/estimate-proposals", True, [
        ("GET", ""), ("POST", "/{proposal_id}/review")]),
    "leases": ("/api/projects/{project_id}/locks", True, [("GET", "")]),
    "claims_api": ("/api/projects/{project_id}", True, [
        ("GET", "/sheet-claims"), ("POST", "/sheet-locks"), ("POST", "/sheet-locks/heartbeat"),
        ("POST", "/sheet-locks/release"), ("POST", "/sheet-locks/handover"), ("POST", "/sheet-locks/takeover"),
        ("POST", "/sheet-locks/request"), ("POST", "/sheet-claims"), ("POST", "/sheet-claims/{claim_id}/release"),
        ("GET", "/edit-flags"), ("POST", "/edit-flags/{flag_id}/resolve")]),
    "unsubscribe_api": ("/api/email", False, [
        ("GET", "/unsubscribe"), ("POST", "/unsubscribe"), ("GET", "/activity-unsubscribe"),
        ("POST", "/activity-unsubscribe")]),
}
MIDDLEWARE = ("leases", "http_receipts")


def router(name: str) -> APIRouter:
    """The Team module's router, or its single-user stand-in in the open-source build."""
    if team_gate.available():
        return team_gate.team(name).router
    return stand_in(name)


def middleware(name: str):
    """The Team module's HTTP middleware, or a pass-through in the open-source build (both pass files mode through)."""
    if team_gate.available():
        return team_gate.team(name).middleware

    async def passthrough(request, call_next):
        return await call_next(request)
    return passthrough


# ── the files-mode answers ──────────────────────────────────────────────────────────────────────────────────────────

def _project_user(project_id: str, request: Request, need: str = "read") -> dict:
    import store
    from project_access import can_access
    if not store.is_safe_id(project_id):
        raise HTTPException(status_code=404, detail="project not found")
    user = current_user(request)
    if not can_access(project_id, user, need):
        raise HTTPException(status_code=403, detail="project access required")
    return user


def _sheet_state() -> dict:
    import os
    ttl = max(30, int(os.getenv("OTP_SHEET_LOCK_TTL_SECONDS", "180")))
    return {"enabled": False, "locks": [], "claims": [], "ttl_seconds": ttl, "heartbeat_seconds": max(10, ttl // 4)}


def _claims(project_id: str, request: Request, extra: dict | None = None) -> dict:
    from collab import identity
    user = _project_user(project_id, request)
    return {**_sheet_state(), **(extra or {}), "me": identity.user_id(user), "can_manage": False}


async def _members(project_id: str, request: Request) -> dict:
    # a local, single-person copy has no project teams: an empty team, not an error the browser logs on every page
    return {"members": [], "candidates": [], "can_manage": False, "enabled": False}


async def _bell(request: Request) -> dict:
    current_user(request)
    # 'live': False tells the bell not to open /live, which has no feed without Team storage
    return {"notifications": [], "unread": 0, "live": False}


async def _qa(project_id: str, request: Request) -> dict:
    current_user(request)
    return {"enabled": False, "items": [], "summary": {}}


async def _locks(project_id: str, request: Request) -> dict:
    return {"locks": []}


async def _sheet_claims(project_id: str, request: Request) -> dict:
    return await run_in_threadpool(_claims, project_id, request)


async def _heartbeat(project_id: str, request: Request) -> dict:
    return await run_in_threadpool(_claims, project_id, request, {"renewed": [], "lost": []})


async def _edit_flags(project_id: str, request: Request) -> dict:
    await run_in_threadpool(_project_user, project_id, request)
    return {"enabled": False, "flags": []}


def _state(project_id: str, request: Request) -> dict:
    import main
    from project_access import can_access
    if not can_access(project_id, current_user(request), "read"):
        raise HTTPException(status_code=403, detail="project access required")
    return {"collab": False, "live": False, "annotations": main._read_annotations(project_id)}


async def _ops(project_id: str, request: Request):
    raise HTTPException(status_code=409, detail={"error": "ops_unavailable", "message": "Reload to use this project's document saves."})


def _proposal_user(project_id: str, request: Request, need: str) -> dict:
    from project_access import can_access
    user = current_user(request)
    if not can_access(project_id, user, need):
        raise HTTPException(status_code=403, detail="project proposal permission required")
    if need == "edit" and user.get("role") in ("agent", "service", "system"):
        raise HTTPException(status_code=403, detail="estimate review requires a person")
    return user


class Review(BaseModel):
    """The body of an estimate-proposal review (collab.team.proposals_api.Review)."""
    model_config = ConfigDict(extra="forbid")
    accept: bool
    proposal_ids: list[str] = Field(min_length=1, max_length=5000)
    partial: bool = False


def _proposals_router(prefix: str) -> APIRouter:
    """Files mode keeps an agent's estimate writes for review in local_proposals (the Team build's files mode too)."""
    from fastapi import Query

    out = APIRouter(prefix=prefix, dependencies=[Depends(require_auth)])

    @out.get("")
    def listing(project_id: str, request: Request, offset: int = Query(default=0, ge=0),
                limit: int | None = Query(default=None, ge=1, le=100),
                entity_kind: str | None = Query(default=None, max_length=80, pattern=r"^[a-z_]+$"),
                entity_id: str | None = Query(default=None, min_length=1, max_length=256)):
        import local_proposals
        from project_access import can_access
        user = _proposal_user(project_id, request, "read")
        return local_proposals.listing(project_id, user, user.get("role") not in ("agent", "service", "system")
                                       and can_access(project_id, user, "edit"), offset, limit, entity_kind, entity_id)

    @out.post("/{proposal_id}/review")
    def review_proposal(project_id: str, proposal_id: str, request: Request, body: Review):
        import local_proposals
        _proposal_user(project_id, request, "edit")
        return local_proposals.review(project_id, request, body.accept, body.proposal_ids, body.partial)
    return out


# (module, method, path) -> the files-mode answer; every other Team route is the paid-plan 404
ANSWERS = {
    ("members_api", "GET", ""): _members,
    ("notifications_api", "GET", ""): _bell,
    ("qa_api", "GET", ""): _qa,
    ("leases", "GET", ""): _locks,
    ("ops_api", "GET", "/state"): _state,
    ("ops_api", "POST", "/ops"): _ops,
    ("claims_api", "GET", "/edit-flags"): _edit_flags,
    ("claims_api", "POST", "/sheet-locks/heartbeat"): _heartbeat,
    **{("claims_api", method, path): _sheet_claims for method, path in ROUTERS["claims_api"][2]
       if path.startswith(("/sheet-claims", "/sheet-locks")) and path != "/sheet-locks/heartbeat"},
}


async def _paid(request: Request):
    raise team_gate.TeamUnavailable()


async def _paid_socket(socket: WebSocket):
    await socket.close(code=4404)


def stand_in(name: str) -> APIRouter:
    prefix, signed_in, routes = ROUTERS[name]
    if name == "proposals_api":
        return _proposals_router(prefix)
    out = APIRouter(prefix=prefix, dependencies=[Depends(require_auth)] if signed_in else [])
    for method, path in routes:
        if method == "WS":
            out.add_api_websocket_route(path, _paid_socket)
            continue
        answer = ANSWERS.get((name, method, path))
        # signed in, as the Team routes are (they check in the handler where the router does not); the one-click
        # unsubscribe links are public by design (tests/test_route_auth.py PUBLIC)
        deps = [] if signed_in or name == "unsubscribe_api" else [Depends(require_auth)]
        out.add_api_route(path, answer or _paid, methods=[method], dependencies=deps)
    return out
