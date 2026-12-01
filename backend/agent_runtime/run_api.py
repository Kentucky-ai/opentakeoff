"""Owner-private, current-access-checked run replay. GET never resumes effects."""
import time
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, StrictBool

from agent_runtime import runs
from deps import current_user, require_auth

router = APIRouter()


class RedactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: StrictBool


def access(record, user):
    import main
    import store
    if user.get("role") not in ("precon_manager", "estimator", "lead", "owner"):
        raise HTTPException(403, "Run evidence belongs to its signed-in seat")
    for project_id in record["project_ids"]:
        if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
            raise HTTPException(404, "project not found")
        if not main.can_access(project_id, user, "read"):
            raise HTTPException(403, "Project access changed; run evidence is unavailable")


def evidence(run_id, request, after, limit):
    import main
    import chat_runtime
    user = current_user(request)
    key = main._assistant_user_key(user)
    record = runs.get(run_id, key)
    access(record, user)
    result = runs.page(record, after, limit)
    initializing = record["state"] == "queued" and record["process"] == runs.PROCESS and time.time() - record["updated"] < 5
    if not initializing and record["state"] in ("queued", "running") and (
            record["process"] != runs.PROCESS or not chat_runtime.turn_active(record["turn_id"], key)):
        result["state"] = "interrupted"
        result["message"] = "This worker is no longer running. Review saved effects before continuing; replay cannot execute tools."
    result["intents"] = [{k: entry[k] for k in ("ordinal", "project_id", "tool", "call_id", "state", "references") if k in entry}
                         for entry in record["intents"]]
    return result


@router.get("/api/assistant/runs/{run_id}/events")
def events(run_id: str, request: Request, after: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=1000),
           _: None = Depends(require_auth)):
    return evidence(run_id, request, after, limit)


@router.get("/api/assistant/runs/by-turn/{turn_id}/events")
def events_by_turn(turn_id: str, request: Request, after: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=1000),
                   _: None = Depends(require_auth)):
    import main
    from agent_runtime.receipts import digest
    user = current_user(request)
    run_id = "run_" + digest([runs._owner(main._assistant_user_key(user)), turn_id])[:32]
    return evidence(run_id, request, after, limit)


def owned_record(run_id, request):
    import main
    user = current_user(request)
    key = main._assistant_user_key(user)
    record = runs.get(run_id, key)
    access(record, user)
    return record, key


@router.get("/api/assistant/runs/{run_id}/summary")
def summary(run_id: str, request: Request, _: None = Depends(require_auth)):
    return runs.summary(owned_record(run_id, request)[0])


@router.get("/api/assistant/runs/by-turn/{turn_id}/summary")
def summary_by_turn(turn_id: str, request: Request, _: None = Depends(require_auth)):
    import main
    from agent_runtime.receipts import digest
    run_id = "run_" + digest([runs._owner(main._assistant_user_key(current_user(request))), turn_id])[:32]
    return summary(run_id, request)


@router.post("/api/assistant/runs/{run_id}/redact")
def redact(run_id: str, body: RedactRequest, request: Request, _: None = Depends(require_auth)):
    import chat_runtime
    record, key = owned_record(run_id, request)
    if not body.confirm:
        raise HTTPException(422, "Removing diagnostic content requires an explicit signed-in confirmation")
    if chat_runtime.turn_active(record["turn_id"], key):
        raise HTTPException(409, "Wait for the current worker to finish before removing its evidence")
    return runs.redact(run_id, key)
