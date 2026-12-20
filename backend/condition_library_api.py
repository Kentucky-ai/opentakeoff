"""My conditions API (condition_library.py).

    GET    /api/library/conditions?trade=                  the company's conditions (any signed-in seat)
    POST   /api/library/conditions                         save one (dedupes by trade + tag)
    PUT    /api/library/conditions/{id}                    edit one
    DELETE /api/library/conditions/{id}                    delete one (a company admin, or whoever saved it)
    POST   /api/library/conditions/from-items/preview      {preview_id? | item_ids?, trade?} what a price list makes
    POST   /api/library/conditions/from-items              {items: [{item_id, trade?, measure_kind?, tag?}], trade?}
    POST   /api/library/conditions/from-assemblies         {assembly_ids?}
    POST   /api/library/schedule-maps                      {trade, text, assembly_id, assembly_name?}: rows reading
                                                           like this are priced with that assembly (schedule_assemblies)
    DELETE /api/library/schedule-maps                      {trade, text}

Writes are a person's (a signed-in precon manager, estimator or lead): an estimator's own conditions are working
setup, not company pricing, so they are not admin-only like the cost library. The agent and service principals, the
read-only owner seat and public-demo visitors only read. Every entry holds cost references, never a price.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request

import company_library as lib
import condition_library as conditions
from deps import current_user, require_auth
from library_api import _can_edit

router = APIRouter()


def _writer(request: Request) -> dict:
    user = current_user(request)
    if user.get("role") not in conditions.WRITER_ROLES:
        raise HTTPException(status_code=403, detail="only a signed-in estimator or manager can change your conditions")
    return user


def _can_save(request: Request) -> bool:
    try:
        return current_user(request).get("role") in conditions.WRITER_ROLES
    except HTTPException:
        return False


def _err(exc: lib.LibraryError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


@router.get("/api/library/conditions")
def list_conditions(request: Request, trade: str = "", _: None = Depends(require_auth)) -> dict:
    import trade_catalog
    rows = conditions.with_price_status(conditions.list_entries(trade or None))
    trades = sorted({r["trade"] for r in conditions.list_entries()})
    # the words a trade prints as ("doors_windows" -> "Doors & windows"); a typed trade outside the catalog has none
    labels = {t: known.label for t in trades if (known := trade_catalog.find(t)) is not None}
    return {"conditions": rows, "trades": trades, "trade_labels": labels,
            "can_save": _can_save(request), "can_admin": _can_edit(request)}


@router.post("/api/library/conditions")
def save_condition(body: dict, request: Request) -> dict:
    user = _writer(request)
    try:
        conditions.check_typed_numbers(body)
        entry, action = conditions.save({**(body or {}), "source": (body or {}).get("source") or "manual"}, by=user.get("name", ""))
    except lib.LibraryError as exc:
        raise _err(exc)
    return {"condition": entry, "action": action}


@router.get("/api/library/conditions/waste-default")
def waste_default_preview(from_pct: float, _: None = Depends(require_auth)) -> dict:
    """How many saved conditions are still at the previous company default waste (offered the new one)."""
    return {"count": len(conditions.waste_default_candidates(from_pct))}


@router.post("/api/library/conditions/waste-default")
def waste_default_apply(body: dict, request: Request) -> dict:
    user = _writer(request)
    try:
        ids = conditions.apply_waste_default(float(body.get("from_pct")), float(body.get("to_pct")), by=user.get("name", ""))
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="from_pct and to_pct are percents")
    except lib.LibraryError as exc:
        raise _err(exc)
    return {"ids": ids, "count": len(ids)}


@router.post("/api/library/conditions/waste-default/undo")
def waste_default_undo(body: dict, request: Request) -> dict:
    _writer(request)
    try:
        n = conditions.restore_waste_default(list(body.get("ids") or []), float(body.get("from_pct")), float(body.get("to_pct")))
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="from_pct and to_pct are percents")
    return {"restored": n}


@router.put("/api/library/conditions/{entry_id}")
def update_condition(entry_id: str, body: dict, request: Request) -> dict:
    user = _writer(request)
    try:
        conditions.check_typed_numbers(body)
        return {"condition": conditions.update(entry_id, body or {}, by=user.get("name", ""))}
    except lib.LibraryError as exc:
        raise _err(exc)


@router.delete("/api/library/conditions/{entry_id}")
def delete_condition(entry_id: str, request: Request) -> dict:
    user = _writer(request)
    try:
        entry = conditions.get(entry_id)
        if not _can_edit(request) and entry.get("created_by") != user.get("name"):
            raise HTTPException(status_code=403, detail="a company admin, or whoever saved it, can delete this condition")
        conditions.delete(entry_id)
    except lib.LibraryError as exc:
        raise _err(exc)
    return {"ok": True}


def _import_item_ids(preview_id: str) -> list[str]:
    """The cost items a committed price-list import wrote — "Make conditions from these items" right after it."""
    preview_id = lib.check_id(preview_id, allow_builtin=False)
    try:
        record = json.loads((lib.root() / "costbook_imports" / preview_id / "preview.json").read_text())
    except (OSError, ValueError):
        raise lib.LibraryError(404, "import not found")
    if record.get("kind") != "items":
        raise lib.LibraryError(422, "conditions come from a cost-item import")
    if not record.get("committed_at"):
        raise lib.LibraryError(409, "commit the import first")
    return [str(row.get("id")) for row in record.get("rows") or [] if isinstance(row, dict) and row.get("id")]


def _book() -> dict:
    import costbook
    return costbook.load()


@router.post("/api/library/conditions/from-items/preview")
def preview_from_items(body: dict, request: Request, _: None = Depends(require_auth)) -> dict:
    body = body or {}
    try:
        ids = _import_item_ids(body["preview_id"]) if body.get("preview_id") else body.get("item_ids")
        if ids is not None and not isinstance(ids, list):
            raise lib.LibraryError(422, "item_ids is a list")
        return {"suggestions": conditions.suggest_from_items(_book(), ids, str(body.get("trade") or "")),
                "can_save": _can_save(request)}
    except lib.LibraryError as exc:
        raise _err(exc)


@router.post("/api/library/conditions/from-items")
def make_from_items(body: dict, request: Request) -> dict:
    user = _writer(request)
    body = body or {}
    try:
        return conditions.from_items(_book(), body.get("items"), trade=str(body.get("trade") or ""),
                                     by=user.get("name", ""), source_ref=str(body.get("preview_id") or "")[:40])
    except lib.LibraryError as exc:
        raise _err(exc)


@router.post("/api/library/conditions/from-assemblies")
def make_from_assemblies(body: dict, request: Request) -> dict:
    user = _writer(request)
    ids = (body or {}).get("assembly_ids")
    if ids is not None and not isinstance(ids, list):
        raise HTTPException(status_code=422, detail="assembly_ids is a list")
    try:
        return conditions.from_assemblies(ids, by=user.get("name", ""))
    except lib.LibraryError as exc:
        raise _err(exc)


@router.post("/api/library/schedule-maps")
def save_schedule_map(body: dict, request: Request) -> dict:
    import schedule_assemblies
    user = _writer(request)
    body = body or {}
    try:
        return schedule_assemblies.remember(str(body.get("trade") or ""), str(body.get("text") or ""),
                                            str(body.get("assembly_id") or ""), str(body.get("assembly_name") or ""),
                                            by=user.get("name", ""))
    except lib.LibraryError as exc:
        raise _err(exc)


@router.delete("/api/library/schedule-maps")
def forget_schedule_map(body: dict, request: Request) -> dict:
    import schedule_assemblies
    _writer(request)
    body = body or {}
    return {"ok": schedule_assemblies.forget(str(body.get("trade") or ""), str(body.get("text") or ""))}
