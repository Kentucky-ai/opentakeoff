"""Verified request attribution follows sync handlers into the thread pool."""
from contextvars import ContextVar

ACTOR = ContextVar("collab_actor", default=None)
REQUEST_OP = ContextVar("collab_request_op", default=None)
BASE_REV = ContextVar("collab_base_rev", default=None)
# "flag": a person's stale edit to a number applies and raises a review flag showing both values
# (collab.team.edit_flags) instead of a 409, unless the value is accepted or locked (compare-and-set).
# Set per request from the browser's X-OTP-Stale-Edits header; agents and scripts keep the 409.
STALE_POLICY = ContextVar("collab_stale_policy", default=None)
# {(kind, id): actor}: one document write whose operations on these entities belong to someone other than the caller
# (a canvas commit crediting each scope item to the person who measured it, collab.team.credit). Set around that write only.
ENTITY_ACTORS = ContextVar("collab_entity_actors", default=None)

# Set (to the project id) while an agent action runs that a person already approved by name, with the exact preview
# and arguments (agent_runtime.protected_actions.perform). That approval is the human decision, so the write applies
# instead of being held as pencil a second time.
HUMAN_APPROVED = ContextVar('human_approved_action', default=None)

def actor(by: str = "") -> dict:
    verified = ACTOR.get()
    if verified:
        return dict(verified)
    return {"by": by or "system:background", "actor_kind": "system", "on_behalf_of": ""}
