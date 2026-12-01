"""Authenticated review and decision events, without an agent approval capability."""
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, StrictBool

from agent_runtime import approvals, protected_actions
from deps import current_user, require_auth

router = APIRouter()


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approve: StrictBool
    # apply it now: a price or typed quantity is saved by this one click (protected_actions.DIRECT); other actions
    # stay approved for the assistant to carry out
    execute: StrictBool = False


@router.get("/api/projects/{project_id}/agent-approvals/{approval_id}")
def inspect_approval(project_id: str, approval_id: str, request: Request, _: None = Depends(require_auth)):
    return approvals.lookup(project_id, approval_id, current_user(request))


@router.post("/api/projects/{project_id}/agent-approvals/{approval_id}/decision")
def decide_approval(project_id: str, approval_id: str, body: Decision, request: Request, _: None = Depends(require_auth)):
    record = approvals.decision(project_id, approval_id, request, body.approve,
                                lambda record: protected_actions.preview(project_id, record["action"], record["arguments"], check=False)[1])
    if body.approve and body.execute:
        return protected_actions.execute_approved(project_id, request, approval_id)
    return record
