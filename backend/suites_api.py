"""Suites API — which trade suites this company has on (backend/suites.py).

    GET /api/company/suites   any signed-in seat: {"suites": [{name, label, description, on}]}
    PUT /api/company/suites   company admin: {"on": ["flooring"]} replaces the enabled set

The read-only owner seat and the shared agent token cannot change it (can_administer).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

import suites
from deps import can_administer, current_user, require_auth
from project_scope import ProjectScope

router = APIRouter()


class SuitesBody(BaseModel):
    on: list[str]


@router.get("/api/company/suites")
def get_suites(_: None = Depends(require_auth)) -> dict:
    return {"suites": suites.listing()}


@router.put("/api/company/suites")
def put_suites(body: SuitesBody, request: Request) -> dict:
    if not can_administer(current_user(request)):
        raise HTTPException(status_code=403, detail="only a company admin can change suites")
    try:
        suites.set_enabled(body.on)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"suites": suites.listing()}


@router.get("/api/company/trade-packages")
def company_trade_packages(_: None = Depends(require_auth)) -> dict:
    """The company's trades as a new project's packages, and every trade a person can add to a bid (project_scope)."""
    import project_scope
    return project_scope.trade_choices()


@router.get("/api/trades")
def trade_catalog_route(_: None = Depends(require_auth)) -> dict:
    """The one trade catalog (trade_catalog.py) and the company's own picks: {"trades": [...], "company": {"trades":
    [...], "set": bool}}. company.set is False until the company picks its trades (company setup asks)."""
    import trade_catalog
    import project_scope
    saved = project_scope.company_trades()
    return {"trades": trade_catalog.as_dicts(), "general": {"id": "general", "label": "General"},
            "company": {"trades": saved or [], "set": saved is not None}}


@router.get("/api/suites/registry")
def suite_registry(_: None = Depends(require_auth)) -> dict:
    from suites.registry import catalog
    return {"suites": catalog()}


@router.get("/api/projects/{project_id}/capabilities")
def project_capabilities(project_id: str, request: Request, _: None = Depends(require_auth)) -> dict:
    import store
    import project_scope
    record = store.get_project(project_id)
    if record is None:
        raise HTTPException(404, "project not found")
    return project_scope.capabilities(record, current_user(request))


@router.put("/api/projects/{project_id}/work-packages")
def project_packages(project_id: str, body: ProjectScope, _: None = Depends(require_auth)) -> dict:
    import floor_auto
    import project_scope
    out = project_scope.update(project_id, body)
    floor_auto.on_trades_changed(project_id)
    return out


class OpenSuiteBody(BaseModel):
    open: bool = True


@router.put("/api/projects/{project_id}/suites/{suite_id}")
def open_project_suite(project_id: str, suite_id: str, body: OpenSuiteBody, request: Request,
                       _: None = Depends(require_auth)) -> dict:
    """Any editable project can open a suite; company defaults are not permissions."""
    import project_scope
    import store
    from deps import is_read_only
    from project_lock import project_write_lock
    from project_access import can_access
    if is_read_only(current_user(request)) or not can_access(project_id, current_user(request), "edit"):
        raise HTTPException(403, "This project is read-only")
    if suite_id not in suites.KNOWN:
        raise HTTPException(404, "Unknown suite")
    with project_write_lock(project_id):
        record = store.get_project(project_id)
        if record is None:
            raise HTTPException(404, "project not found")
        opened = set(record.get("opened_suites", []))
        closed = set(record.get("closed_suites", []))
        if body.open:
            opened.add(suite_id)
            closed.discard(suite_id)
        else:
            opened.discard(suite_id)
            closed.add(suite_id)
        record = store.update_project(project_id, opened_suites=sorted(opened), closed_suites=sorted(closed))
    import floor_auto
    floor_auto.on_trades_changed(project_id)
    return project_scope.capabilities(record, current_user(request))
