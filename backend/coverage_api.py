"""Manufacturer coverage routes: the metered lookup (read-only: it spends AI credits, never writes the estimate) and the
approval-bound change that applies one candidate (coverage_lookup, agent_runtime.protected_actions)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

import coverage_lookup
from deps import ModelWriteBody, current_user, require_auth

router = APIRouter()


class LookupBody(BaseModel):
    manufacturer: str = Field(default="", max_length=80)
    product: str = Field(min_length=1, max_length=160)
    sales_unit: str = Field(default="", max_length=20)
    trowel: str = Field(default="", max_length=80)
    tile_size: str = Field(default="", max_length=80)
    joint_width: str = Field(default="", max_length=80)
    thickness: str = Field(default="", max_length=80)
    substrate: str = Field(default="", max_length=80)
    application: str = Field(default="", max_length=80)
    finish_tag: str = Field(default="", max_length=40)
    item: str = Field(default="", max_length=200)


def _run(project_id, body: LookupBody) -> dict:
    details = {k: getattr(body, k) for k in coverage_lookup.DETAIL_KEYS if getattr(body, k)}
    return coverage_lookup.lookup(project_id, manufacturer=body.manufacturer, product=body.product,
                                  sales_unit=body.sales_unit, details=details, item=body.item or body.product,
                                  finish_tag=body.finish_tag)


@router.post("/api/projects/{project_id}/coverage-lookup")
def project_coverage_lookup(project_id: str, body: LookupBody, request: Request, _: None = Depends(require_auth)) -> dict:
    """find_manufacturer_coverage: the manufacturer's published coverage for a container-priced material, cited.
    Saved for this project's approval card; nothing in the estimate changes."""
    import store
    if store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    return _run(project_id, body)


@router.post("/api/library/coverage-lookup")
def library_coverage_lookup(body: LookupBody, request: Request, _: None = Depends(require_auth)) -> dict:
    """The price-list import's Check step: "Look up manufacturer coverage" on a container row. The admin's own pick of
    a candidate corrects the staged row (coverage + coverage_source); nothing is saved to the library until commit."""
    from library_api import _admin
    _admin(request)
    return _run(None, body)


class CoverageEditBody(ModelWriteBody):
    approval_id: str | None = Field(default=None, max_length=80)
    lookup_id: str = Field(max_length=40)
    candidate_id: str = Field(max_length=20)
    target: str = Field(default="estimate_line", max_length=20)
    finish_tag: str = Field(default="", max_length=40)
    item: str = Field(default="", max_length=200)
    item_id: str = Field(default="", max_length=64)
    end: str = Field(default="low", max_length=4)
    locked_ok: bool = False


@router.post("/api/projects/{project_id}/coverage-edit")
def coverage_edit(project_id: str, request: Request, body: CoverageEditBody, _: None = Depends(require_auth)) -> dict:
    """propose_coverage_edit: put one looked-up manufacturer coverage on this project's estimate line (or a price-list
    item), with its URL, quote and date. The assistant's request waits for the person's approval card."""
    from agent_runtime import protected_actions
    data = body.model_dump(exclude_none=True)
    if "base_rev" not in body.model_fields_set:
        data.pop("base_rev", None)
    run = lambda: protected_actions.run_coverage_edit(  # noqa: E731
        project_id, request, protected_actions.inputs("propose_coverage_edit", data))
    if current_user(request).get("role") == "agent":
        return protected_actions.perform(project_id, request, "propose_coverage_edit", data, run)
    return run()
