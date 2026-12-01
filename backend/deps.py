"""Auth / identity dependencies — who is calling, and what may they do.

Extracted from main.py so any future APIRouter can depend on these without
importing the whole app (and so auth logic has one home). The secrets are
read off the config MODULE at call time (``config.AUTH_TOKEN``, not a
by-value import), the same pattern conftest already uses for
``config.WORKSPACE_DIR`` — tests patch ``config.*`` once and every consumer
sees it. main re-exports these names, so existing imports keep working.
"""
import secrets
import threading
import re

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field, StrictInt

import agent_tokens
import config
import otp_users
import users

SESSION_COOKIE = "spline_session"
AGENT_TOKEN_HEADER = "x-spline-agent-token"
AGENT_ACTOR = "agent:mcp"


class ModelWriteBody(BaseModel):
    base_rev: StrictInt | None = Field(default=None, ge=0)


def model_base_rev(request: Request, body=None) -> int | None:
    """Body revision wins over If-Match, including an explicitly null body value."""
    if isinstance(body, dict) and "base_rev" in body:
        value = body["base_rev"]
    elif isinstance(body, ModelWriteBody) and "base_rev" in body.model_fields_set:
        value = body.base_rev
    else:
        raw = request.headers.get("if-match")
        if raw is None:
            return None
        raw = raw.strip()
        if raw.startswith('"') and raw.endswith('"'):
            raw = raw[1:-1]
        if not re.fullmatch(r"[0-9]+", raw):
            raise HTTPException(status_code=400, detail="If-Match must contain an integer model revision")
        value = int(raw)
    if value is not None and (type(value) is not int or value < 0):
        raise HTTPException(status_code=400, detail="base_rev must be a nonnegative integer")
    return value


def actor_fields(u: dict) -> dict:
    """Decision attribution for a user, agent, service or background job."""
    role = u.get("role")
    kind = role if role in ("agent", "service", "system") else "user"
    result = {"by": u["name"], "actor_kind": kind, "on_behalf_of": u.get("on_behalf_of", "")}
    from collab.config import enabled

    if enabled():
        result["actor_id"] = u.get("user_id") or u["name"]
        result["on_behalf_of_id"] = u.get("on_behalf_of_id", "")
        from collab import context, identity
        verified=context.ACTOR.get()
        if verified and kind=="agent" and identity.same_actor(result,verified):
            for key in ("agent_token_hash","group_id","proposal_ids","pencil_state"):
                if key in verified:result[key]=verified[key]
    return result


def _service_bearer(request: Request) -> bool:
    """The machine-to-machine service token, compared in constant time."""
    if not config.AUTH_TOKEN:
        return False
    return secrets.compare_digest(request.headers.get("authorization", "").encode(),
                                  f"Bearer {config.AUTH_TOKEN}".encode())


_ROSTER_LOCK = threading.Lock()


def _reload_roster(force: bool = True) -> None:
    """Re-read who is on this app: its local seats."""
    # In place, so every holder of the dict sees it, and never emptied on the way: a clear() then update() left a window in
    # which a concurrent request found nobody on the roster ("'Local estimator' is not on the roster", 403, now and then
    # on parallel MCP calls). Seats that are gone are removed after the current ones are written.
    fresh = otp_users.roster()
    with _ROSTER_LOCK:
        config.ROSTER.update(fresh)
        for name in [n for n in list(config.ROSTER) if n not in fresh]:
            config.ROSTER.pop(name, None)


def current_user(request: Request) -> dict:
    """Resolve the caller to {name, role}.

    Order: a valid session cookie → that user; the ``X-Spline-Agent-Token``
    header → the ``agent:mcp`` principal (the MCP server; presenting the header
    is explicit intent, so a bad/disabled token is a hard 401; a personal token
    also carries ``on_behalf_of`` / ``person_role``); the service Bearer token →
    a ``service`` principal (machine-to-machine callers); anonymous callers get 401.
    """
    tok = request.cookies.get(SESSION_COOKIE, "")
    if tok:
        u = users.verify_token(tok)
        from collab.config import enabled

        if u and enabled():
            from collab import identity

            seat = identity.by_id(u["user_id"]) if u.get("user_id") else identity.by_name(u["name"])
            if not seat:
                raise HTTPException(status_code=401, detail="login required")
            return {"name": seat["name"], "role": seat["role"], "user_id": seat["user_id"], "email": seat.get("email", "")}
        if u and u.get("name") not in config.ROSTER:
            # A seat removed or disabled since the cookie was issued: re-read the
            # tenant's seats once, and refuse the cookie if it is still not there.
            _reload_roster()
            if u.get("name") not in config.ROSTER:
                raise HTTPException(status_code=401, detail="login required")
        if u:
            # The role is the seat's role NOW, not the one signed into the cookie at sign-in:
            # a manager demoted to estimator loses manager routes on their next request.
            return {**u, "role": config.ROSTER.get(u.get("name"), u.get("role"))}
    agent_tok = request.headers.get(AGENT_TOKEN_HEADER, "")
    if agent_tok:
        # Constant-time compare (shared-secret pattern); unset
        # SPLINE_AGENT_TOKEN = feature off — the compare can never succeed.
        if config.AGENT_TOKEN and secrets.compare_digest(agent_tok.encode("utf-8", "surrogateescape"), config.AGENT_TOKEN.encode()):   # bytes: a str compare raises on non-ASCII (a 500, not a 401)
            return {"name": AGENT_ACTOR, "role": "agent"}
        from collab.config import enabled

        if enabled():
            person = agent_tokens.lookup_identity(agent_tok)
            if person:
                return {"name": AGENT_ACTOR, "role": "agent", "user_id": AGENT_ACTOR,
                        "on_behalf_of": person["name"], "on_behalf_of_id": person["user_id"], "person_role": person["role"]}
            raise HTTPException(status_code=401, detail="invalid agent token")
        # A personal token (agent_tokens.py): the same agent principal, plus who
        # it acts for. A holder who has left the roster is refused outright.
        person = agent_tokens.lookup(agent_tok)
        if person:
            # A hosted seat disabled from the command line must lose its agent token
            # on the very next call, not at the next browser sign-in: re-read the seats.
            _reload_roster()
        if person and person in config.ROSTER:
            u = {"name": AGENT_ACTOR, "role": "agent",
                 "on_behalf_of": person, "person_role": config.ROSTER.get(person)}
            if agent_tok.startswith(agent_tokens.TURN_PREFIX):
                # the in-app assistant's turn: its sheet picker selection (if any) rides along,
                # and the takeoff write seam enforces it (metering.check_write)
                u["turn"] = True
                u["turn_sheets"] = agent_tokens.turn_sheets(agent_tok)
                u["turn_floor_lock"] = agent_tokens.turn_lock(agent_tok)
            return u
        raise HTTPException(status_code=401, detail="invalid agent token")
    if _service_bearer(request):
        return {"name": "service", "role": "service"}
    import local_mode
    local = local_mode.implicit_user(request)   # OTP_LOCAL=1: this computer's one person (local_mode.py)
    if local:
        return local
    raise HTTPException(status_code=401, detail="login required")


def require_auth(request: Request) -> None:
    """Gate-only dependency (no identity needed)."""
    current_user(request)


def is_manager(u: dict) -> bool:
    # "owner" (the read-only company view) sees everything a manager can read.
    # "agent" (the MCP principal) gets the same read visibility — it works across
    # projects it doesn't own. Write/admin routes gate on is_real_manager(),
    # which stays manager/service-only (an agent token never reaches those).
    if u.get("role") == "agent" and u.get("on_behalf_of"):
        # A personal agent token reads what its person reads — no wider.
        return u.get("person_role") in ("precon_manager", "owner")
    return u.get("role") in ("precon_manager", "service", "owner", "agent")


def sees_all_projects(u: dict) -> bool:
    """Whole-board access: managers, plus a ``lead`` (signed in, or through their
    personal agent token). Project visibility/edit/archive only — every manager
    surface still gates on is_manager / is_real_manager."""
    return is_manager(u) or "lead" in (u.get("role"), u.get("person_role"))


def acting_name(u: dict) -> str:
    """The roster name ownership keys on: the person behind a personal agent
    token, else the caller's own name."""
    return u.get("on_behalf_of") or u.get("name", "") or ""


def is_real_manager(request: Request) -> bool:
    """A manager via a REAL session cookie or the service token — never an agent
    token. Sensitive admin routes use this."""
    if _service_bearer(request):
        return True
    from collab.config import enabled

    if enabled():
        try:
            return current_user(request).get("role") == "precon_manager"
        except HTTPException:
            return False
    if not request.cookies.get(SESSION_COOKIE, ""):
        # OTP_LOCAL=1: this computer's one person is the company admin (local_mode.py). Never for an agent token.
        import local_mode
        if not request.headers.get(AGENT_TOKEN_HEADER, ""):
            local = local_mode.implicit_user(request)
            if local:
                return local.get("role") == "precon_manager"
        return False
    try:
        # current_user re-checks the seat is still on the roster and takes its current role,
        # so a removed or demoted manager's unexpired cookie stops passing here too.
        u = current_user(request)
    except HTTPException:
        return False
    return u.get("role") == "precon_manager"


def is_read_only(u: dict) -> bool:
    """The ``owner`` seat (the read-only company view), signed in or through a personal agent token."""
    return "owner" in (u.get("role"), u.get("person_role"))


def can_administer(u: dict) -> bool:
    """May change company-wide things (delete any project, post announcements, triage feedback):
    a manager, the service token, or a personal agent token acting for a manager. Unlike
    is_manager, never the read-only owner seat and never the shared agent token."""
    if u.get("role") == "agent":
        return bool(u.get("on_behalf_of")) and u.get("person_role") == "precon_manager"
    return u.get("role") in ("precon_manager", "service")
