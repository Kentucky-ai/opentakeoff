"""Routes for the money and the acknowledgement of addenda (free; addenda_money.py, addenda_ack.py).

GET  /api/projects/{id}/addenda/{aid}/money          the addendum's price impact (window, lines by attribution, totals)
GET  /api/projects/{id}/addenda/{aid}/money.csv      the same lines with their raw quantities (export)
POST /api/projects/{id}/addenda/{aid}/priced         "Mark Addendum N priced" (closes the window) / {reopen: true}
POST /api/projects/{id}/addenda/{aid}/acknowledge    {acknowledged: bool} — the estimator's own act
POST /api/projects/{id}/addenda/{aid}/money-state    {money_state, phase?}
POST /api/projects/{id}/addenda/{aid}/reprice        reprice the submitted bid, the freeze tagged with the addendum
GET  /api/projects/{id}/addenda-money                one row per addendum + the reconciliation line
POST /api/projects/{id}/award                        {total}: the award amount (defaults to the frozen bid)
"""
from __future__ import annotations

import math
import re
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response

import addenda_money
import store
from deps import actor_fields, current_user, require_auth
from project_lock import project_write_lock

router = APIRouter()


def _project(project_id: str) -> dict:
    if not store.is_safe_id(project_id):
        raise HTTPException(404, "project not found")
    rec = store.get_project(project_id)
    if rec is None:
        raise HTTPException(404, "project not found")
    return rec


def _person(request: Request, what: str) -> str:
    """Acknowledging, pricing and repricing are a person's acts: an agent proposes, a person decides."""
    user = current_user(request)
    if (user or {}).get("role") in ("agent", "service"):
        raise HTTPException(403, {"code": "person_only", "message": f"A person {what}."})
    if ((user or {}).get("person_role") or (user or {}).get("role")) == "owner":
        raise HTTPException(403, "the owner view is read-only")
    return (user or {}).get("on_behalf_of") or (user or {}).get("name") or (user or {}).get("role") or "estimator"


@router.get("/api/projects/{project_id}/addenda/{addendum_id}/money")
def addendum_money(project_id: str, addendum_id: str, _: None = Depends(require_auth)) -> dict:
    _project(project_id)
    return addenda_money.money(project_id, addendum_id)


@router.get("/api/projects/{project_id}/addenda/{addendum_id}/money.csv")
def addendum_money_csv(project_id: str, addendum_id: str, _: None = Depends(require_auth)) -> Response:
    _project(project_id)
    view = addenda_money.money(project_id, addendum_id)
    name = f"{view['addendum']['label'] or addendum_id} price impact.csv"
    # an ASCII fallback for old clients and the exact name (RFC 5987) for the rest; never a raw header value
    ascii_name = re.sub(r'[^A-Za-z0-9 ._()-]', "_", name).strip() or "price impact.csv"
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name, safe='')}"
    return Response(addenda_money.csv_text(view), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": disposition})


@router.post("/api/projects/{project_id}/addenda/{addendum_id}/priced")
def addendum_priced(project_id: str, addendum_id: str, request: Request, body: dict = Body(default={}),
                    _: None = Depends(require_auth)) -> dict:
    _project(project_id)
    actor = _person(request, "marks an addendum priced")
    if body.get("reopen"):
        addenda_money.reopen(project_id, addendum_id)
    else:
        addenda_money.mark_priced(project_id, addendum_id, actor=actor, note=str(body.get("note") or ""))
    return addenda_money.money(project_id, addendum_id)


@router.post("/api/projects/{project_id}/addenda/{addendum_id}/acknowledge")
def addendum_acknowledge(project_id: str, addendum_id: str, request: Request, body: dict = Body(default={}),
                         _: None = Depends(require_auth)) -> dict:
    _project(project_id)
    actor = _person(request, "acknowledges an addendum on the proposal")
    on = body.get("acknowledged", True)
    if not isinstance(on, bool):
        raise HTTPException(422, "acknowledged must be true or false")
    with project_write_lock(project_id):
        return addenda_money.set_ack(project_id, addendum_id, on, actor=actor)


@router.post("/api/projects/{project_id}/addenda/{addendum_id}/money-state")
def addendum_money_state(project_id: str, addendum_id: str, request: Request, body: dict = Body(default={}),
                         _: None = Depends(require_auth)) -> dict:
    _project(project_id)
    _person(request, "sets an addendum's money state")
    with project_write_lock(project_id):
        return addenda_money.set_money_state(project_id, addendum_id, str(body.get("money_state") or ""),
                                             body.get("phase"))


@router.post("/api/projects/{project_id}/addenda/{addendum_id}/reprice")
def addendum_reprice(project_id: str, addendum_id: str, request: Request, body: dict = Body(default={}),
                     _: None = Depends(require_auth)) -> dict:
    _project(project_id)
    actor = _person(request, "reprices the bid")
    with project_write_lock(project_id):
        out = addenda_money.reprice(project_id, addendum_id, str(body.get("reason") or ""), actor=actor,
                                    actor_record=actor_fields(current_user(request)),
                                    expected_number=body.get("expected_number"))
    return out


@router.get("/api/projects/{project_id}/addenda-money")
def addenda_money_summary(project_id: str, _: None = Depends(require_auth)) -> dict:
    _project(project_id)
    return addenda_money.summary(project_id)


@router.post("/api/projects/{project_id}/award")
def set_award_total(project_id: str, request: Request, body: dict = Body(default={}), _: None = Depends(require_auth)) -> dict:
    """The award amount on a won project: typed from the contract, or back to the frozen bid with {total: null}."""
    _person(request, "enters the award amount")
    import bid_freeze
    with project_write_lock(project_id):
        rec = _project(project_id)
        if rec.get("status") != "won" and not rec.get("award"):
            raise HTTPException(409, "Mark the bid won before entering the award amount")
        raw = body.get("total")
        frozen = bid_freeze.latest(project_id)
        bid = frozen["priced"]["totals"]["bid_total"] if frozen else None
        if raw in (None, ""):
            if bid is None:
                raise HTTPException(422, "Enter the award amount")
            total, source = bid, "bid"
        else:
            try:
                total = float(raw)
            except (TypeError, ValueError):
                raise HTTPException(422, "The award amount must be a number") from None
            if not math.isfinite(total) or total < 0:
                raise HTTPException(422, "The award amount must be a positive number")
            total, source = round(total, 2), "entered"
        award = {**(rec.get("award") or {}), "total": total, "total_source": source,
                 "vs_bid": round(total - bid, 2) if bid is not None else None}
        store.update_project(project_id, award=award)
    import change_orders
    return {"award": award, "contract": change_orders.contract_value(project_id)}
