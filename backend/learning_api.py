"""Authenticated, owner-private controls; no client event-ingestion endpoint."""
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from deps import current_user, require_auth
import learning_events as learning
import learning_patterns
import learning_workflows
import learning_execution
from workflow_dsl import Definition, Inputs


def limit(request: Request):
    """Reuse Premium's bounded SQL minute budget with a distinct hashed namespace."""
    user = current_user(request)
    uid = learning._person(user)
    if learning.available():
        import db
        from collab.team_gate import team
        budget = team("proposals").budget
        token_key = team("proposals").token_key
        actor = {"by": "learning", "actor_id": "learning:"+uid}
        try:
            with db.transaction() as conn:
                conn.execute("DELETE FROM agent_rate_limits WHERE token_hash=%s AND minute<date_trunc('minute',clock_timestamp())-interval '2 minutes'",
                             (token_key(actor),))
                budget(conn, actor)
        except HTTPException as error:
            if error.status_code != 429:
                raise
            raise HTTPException(429, "Too many learning requests. Retry in the next minute.") from None


router = APIRouter(prefix="/api", dependencies=[Depends(require_auth), Depends(limit)])


class Setting(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: Literal["ENABLED", "PAUSED", "REVOKED"]
    revision: StrictInt = Field(ge=0)
    consent_version: str | None = Field(default=None, max_length=64)


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool
    retention_days: StrictInt = Field(ge=7, le=90)
    revision: StrictInt = Field(ge=0)


class Teach(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["start", "resume", "heartbeat", "pause", "finish", "discard"]
    project_id: str = Field(min_length=1, max_length=256)


class DeleteCompanyRecords(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation: Literal["DELETE_LEARNING_RECORDS"]
    revision: StrictInt = Field(ge=1)


class Suggestions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool
    revision: StrictInt = Field(ge=1)


class PatternDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["save", "dismiss"]
    revision: StrictInt = Field(ge=1)


class WorkflowSource(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source_kind: Literal['pattern','teach']
    source_id: uuid.UUID
    start_index: StrictInt = Field(ge=0, le=99)
    end_index: StrictInt = Field(ge=0, le=99)
    region: str = Field(default='unspecified', max_length=16)


class WorkflowSave(WorkflowSource):
    request_id: uuid.UUID
    name: str = Field(min_length=1, max_length=80, pattern=r'\S')
    source_digest: str = Field(pattern=r'^[a-f0-9]{64}$')


class WorkflowEdit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: StrictInt = Field(ge=1)
    name: str = Field(min_length=1, max_length=80, pattern=r'\S')
    enabled: StrictBool
    definition: Definition


class WorkflowPreview(BaseModel):
    model_config = ConfigDict(extra='forbid')
    project_id: str = Field(min_length=1, max_length=256)
    project_seq: StrictInt = Field(ge=0)
    workflow_revision: StrictInt = Field(ge=1)
    inputs: Inputs


class ExecutionPreview(WorkflowPreview):
    workflow_id: uuid.UUID
    request_id: uuid.UUID


class WorkflowApproval(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: uuid.UUID
    approval_digest: str = Field(pattern=r'^[a-f0-9]{64}$')


class WorkflowApply(WorkflowApproval):
    nonce: str = Field(min_length=40, max_length=128)


@router.post('/learning/workflow-previews')
def create_execution_preview(request: Request, body: ExecutionPreview):
    return learning_execution.create(current_user(request),body)


@router.post('/learning/workflow-previews/{preview_id}/approve')
def approve_execution(request: Request, preview_id: uuid.UUID, body: WorkflowApproval):
    return learning_execution.approve(current_user(request),preview_id,body)


@router.post('/learning/workflow-previews/{preview_id}/apply')
def apply_execution(request: Request, preview_id: uuid.UUID, body: WorkflowApply):
    return learning_execution.apply(current_user(request),preview_id,body)


@router.get('/learning/workflow-sources')
def workflow_sources(request: Request):
    return {'sources':learning_workflows.sources(current_user(request))}


@router.get('/learning/workflows')
def workflows(request: Request):
    return {'workflows':learning_workflows.listing(current_user(request))}


@router.post('/learning/workflows/compile')
def compile_workflow(request: Request, body: WorkflowSource):
    return learning_workflows.compile_source(current_user(request),body)


@router.post('/learning/workflows')
def save_workflow(request: Request, body: WorkflowSave):
    return learning_workflows.save(current_user(request),body)


@router.patch('/learning/workflows/{workflow_id}')
def edit_workflow(request: Request, workflow_id: uuid.UUID, body: WorkflowEdit):
    return learning_workflows.edit(current_user(request),workflow_id,body)


@router.delete('/learning/workflows/{workflow_id}')
def delete_workflow(request: Request, workflow_id: uuid.UUID, revision: int):
    return learning_workflows.delete(current_user(request),workflow_id,revision)


@router.get('/learning/workflows/context/{project_id}')
def workflow_context(request: Request, project_id: str):
    return learning_workflows.context(current_user(request),project_id)


@router.post('/learning/workflows/{workflow_id}/preview')
def preview_workflow(request: Request, workflow_id: uuid.UUID, body: WorkflowPreview):
    return learning_workflows.preview(current_user(request),workflow_id,body)


@router.put("/learning/suggestions")
def set_suggestions(request: Request, body: Suggestions):
    return learning_patterns.set_enabled(current_user(request), body.enabled, body.revision)


@router.get("/learning/patterns")
def patterns(request: Request):
    return {"patterns": learning_patterns.listing(current_user(request))}


@router.post("/learning/patterns/{pattern_id}/decision")
def pattern_decision(request: Request, pattern_id: uuid.UUID, body: PatternDecision):
    return learning_patterns.decide(current_user(request), pattern_id, body.decision, body.revision)


@router.get("/learning/settings")
def settings(request: Request):
    return learning.settings(current_user(request))


@router.patch("/learning/settings")
def update_settings(request: Request, body: Setting):
    return learning.set_state(current_user(request), body.state, body.revision, body.consent_version)


@router.put("/company/learning")
def company_policy(request: Request, body: Policy):
    return learning.set_policy(current_user(request), body.enabled, body.retention_days, body.revision)


@router.get("/company/learning/export")
def company_summary(request: Request):
    return learning.company_summary(current_user(request))


@router.delete("/company/learning")
def delete_company_records(request: Request, body: DeleteCompanyRecords):
    return learning.delete_company_records(current_user(request), body.revision)


@router.get("/learning/export")
def export(request: Request):
    return learning.export(current_user(request))


@router.post("/learning/teach/{session_id}")
def teach(request: Request, session_id: uuid.UUID, body: Teach):
    return learning.teach(current_user(request), session_id, body.action, body.project_id)


# These routes share the verified personal identity and SQL rate budget above.
from learning_memory_types import Scope, PreferenceCreate, PreferenceEdit, Publication, Decision, StandardPin, Adopt
import learning_memory


@router.get('/learning/preferences')
def memory_preferences(request: Request):
    return {'preferences':learning_memory.preferences(current_user(request),history=True)}


@router.post('/learning/preferences')
def create_memory_preference(request: Request, body: PreferenceCreate):
    return learning_memory.create_preference(current_user(request),body)


@router.patch('/learning/preferences/{identifier}')
def edit_memory_preference(request: Request, identifier: uuid.UUID, body: PreferenceEdit):
    return learning_memory.edit_preference(current_user(request),identifier,body)


@router.delete('/learning/preferences/{identifier}')
def delete_memory_preference(request: Request, identifier: uuid.UUID, revision: int):
    return learning_memory.delete_preference(current_user(request),identifier,revision)


@router.post('/learning/memory/resolve')
def resolve_memory(request: Request, body: Scope):
    return learning_memory.resolve(current_user(request),body)


@router.get('/learning/publication-requests')
def publication_requests(request: Request):
    return {'requests':learning_memory.requests(current_user(request))}


@router.post('/learning/publication-requests')
def create_publication_request(request: Request, body: Publication):
    return learning_memory.submit(current_user(request),body)


@router.delete('/learning/publication-requests/{identifier}')
def withdraw_publication_request(request: Request, identifier: uuid.UUID, revision: int):
    return learning_memory.withdraw(current_user(request),identifier,revision)


@router.get('/learning/company-standards')
def company_standards(request: Request):
    return {'standards':learning_memory.standards(current_user(request))}


@router.get('/learning/company-review')
def company_review(request: Request):
    return {'requests':learning_memory.requests(current_user(request),manager=True)}


@router.post('/learning/company-review/{identifier}')
def decide_company_standard(request: Request, identifier: uuid.UUID, body: Decision):
    return learning_memory.decide(current_user(request),identifier,body)


@router.post('/learning/company-standards/{identifier}/pin')
def pin_company_standard(request: Request, identifier: uuid.UUID, body: StandardPin):
    return learning_memory.pin(current_user(request),identifier,body)


@router.post('/learning/company-standards/{identifier}/adopt')
def adopt_company_workflow(request: Request, identifier: uuid.UUID, body: Adopt):
    return learning_memory.adopt(current_user(request),identifier,body)
