"""Trusted request context for shared domain guards; no model-set policy flags."""
from contextlib import contextmanager
from contextvars import ContextVar
import re

from fastapi import HTTPException
from starlette.requests import Request

_WRITES = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_PERSON_ONLY = re.compile(
    r"/api/(?:agent/settings|demo/reset|stamp-library|materials-library(?:/[^/]+)?|condition-plays(?:/[^/]+)?|projects/[^/]+/archive|inbox/sync)")
_REQUEST = ContextVar("agent_policy_request", default=None)
_OVERRIDE = ContextVar("agent_policy_approved_override", default=None)


class RequestPolicy:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        # These paid entry points have no exact-action adapter yet. Do not let
        # agent credentials bypass the approved parse path through another URL.
        if scope["method"] == "POST" and re.fullmatch(
                r"/api/projects/[^/]+/(final-parse|ingest|ingest-audio|reassess|canvas/parse-schedule)", scope["path"]):
            from deps import current_user
            from starlette.responses import JSONResponse
            try:
                user = current_user(Request(scope))
            except HTTPException as error:
                return await JSONResponse({"detail": error.detail}, status_code=error.status_code)(scope, receive, send)
            if user.get("role") == "agent":
                return await JSONResponse({"detail": "This paid action needs an authorized human workflow; agent confirmation flags cannot authorize it."},
                                          status_code=403)(scope, receive, send)
        # Company-level settings and libraries, and the guardrail on what the agent may spend, are a person's to change: none is
        # in the MCP server's or the in-app assistant's tool surface, and the agent token must not reach them by URL.
        if scope["method"] in _WRITES and _PERSON_ONLY.fullmatch(scope["path"]):
            from deps import current_user
            from starlette.responses import JSONResponse
            try:
                user = current_user(Request(scope))
            except HTTPException:
                user = None   # the route's own auth answers (401)
            if user and user.get("role") == "agent":
                return await JSONResponse({"detail": "This is a person's to change, not the agent's."},
                                          status_code=403)(scope, receive, send)
        # The agent principal reaches only the routes its tools use (agent_routes.py: an allow-list). The deny-list above is the
        # second line: it holds for the few routes the agent must never reach even if a tool one day names the path.
        if scope["method"] != "OPTIONS" and scope["path"].startswith("/api/"):
            from deps import AGENT_TOKEN_HEADER
            if any(k == AGENT_TOKEN_HEADER.lower().encode() for k, _ in scope.get("headers") or ()):
                from deps import current_user
                from starlette.responses import JSONResponse
                from . import agent_routes
                try:
                    caller = current_user(Request(scope))
                except HTTPException:
                    caller = None   # the route's own auth answers (401)
                if caller and caller.get("role") == "agent" and not agent_routes.allowed(scope["path"], scope["method"]):
                    return await JSONResponse({"detail": "The agent is not given this route."}, status_code=403)(scope, receive, send)
        token = _REQUEST.set(Request(scope))
        try:
            await self.app(scope, receive, send)
        finally:
            _REQUEST.reset(token)


def check_locked_override(project_id):
    request = _REQUEST.get()
    if request is None:
        return
    from deps import current_user
    if current_user(request).get("role") == "agent" and _OVERRIDE.get() != project_id:
        raise HTTPException(403, "A model locked_ok flag cannot override a submitted bid. Request an exact server-backed action approval; other override actions must be performed by an authorized human.")


@contextmanager
def approved_override(project_id, record):
    token = _OVERRIDE.set(project_id if record and record["state"] == "approved" and
                          record["arguments"].get("locked_ok") else None)
    try:
        yield
    finally:
        _OVERRIDE.reset(token)
