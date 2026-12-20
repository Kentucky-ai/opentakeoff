"""Authenticated estimating documents and editable company file presets."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response

import accounting_export
import app_events
import bid_freeze
import bid_summary
import change_orders
import store
import takeoff_export
from deps import require_auth
from project_lock import project_write_lock

from display_format import content_disposition

router = APIRouter()
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _context(project_id):
    record = store.get_project(project_id)
    if record is None:
        raise HTTPException(404, "project not found")
    model, priced, settings = bid_freeze.context_for(project_id)
    return model, priced, record, settings


_PRICE_NAMES = {"none": "quantities", "cost": "direct costs", "bid": "bid prices"}


def _filename(record: dict, label: str, ext: str) -> str:
    """Named for the project and the button that made it ("Estimate", "Takeoff data (bid prices)") — audit #72."""
    import re
    safe = " ".join(re.sub(r"[^\w \-]", " ", str((record or {}).get("name") or "")).split())[:60].strip() or "Project"
    return f"{safe} {label}.{ext}"


@router.get("/api/projects/{project_id}/exports/takeoff.{format}")
@app_events.counts_as("estimate_exported")
def export_takeoff(project_id: str, format: Literal["csv", "xlsx", "json"],
                   prices: Literal["none", "cost", "bid"] = "none", view: Literal["data", "estimate"] = "data",
                   internal: bool = False, _: None = Depends(require_auth)):
    """``view=estimate``: the Estimate spreadsheet a person reads (named columns, a status per line, the totals).
    ``view=data``: every field, for integrations. ``internal=1`` (a bid file): the Internal draft, which carries each
    line's direct cost and labor hours beside the sell the client copy prints."""
    model, priced, record, settings = _context(project_id)
    import export_units
    data = takeoff_export.build(model, priced, record, settings, prices=prices, internal=internal,
                                units=export_units.project_system(project_id, model, settings))
    if view == "estimate" and format != "json":
        content = getattr(takeoff_export, f"estimate_{format}")(data)
        name = _filename(record, "Estimate", format)   # the browser names an Internal draft as one (INTERNAL_PREFIX)
    else:
        content = json.dumps(data, ensure_ascii=False, allow_nan=False) if format == "json" else getattr(takeoff_export, format)(data)
        name = _filename(record, f"Takeoff data ({_PRICE_NAMES[prices]})", format)
    mime = "application/json" if format == "json" else XLSX if format == "xlsx" else "text/csv"
    if format == "xlsx":
        import watermark
        content = watermark.stamp_xlsx_bytes(content)   # the OpenTakeoff mark on what leaves the app (owner 2026-11-21)
    empty = takeoff_export.empty_reason(data)
    return Response(content, media_type=mime, headers={"Content-Disposition": content_disposition(name, plain_ok=True),
                                                        **({"X-OTP-Empty": empty} if empty else {})})


@router.get("/api/projects/{project_id}/exports/rooms.{format}")
@app_events.counts_as("estimate_exported")
def export_rooms(project_id: str, format: Literal["csv", "xlsx"], include: Literal["accepted", "all"] = "accepted",
                 _: None = Depends(require_auth)):
    """The takeoff room by room (room_export): every accepted shape (``include=all``: pencil too, with its status) with
    its sheet, condition, room and quantity, and the totals per condition and per sheet."""
    import main
    import room_export
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    with main.project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
    import voided   # takeoff on a voided sheet is not counted: the one rule the estimate commit uses
    ann = {**ann, "shapes": voided.counting(ann.get("shapes") or [], voided.voided_map(store.get_project(project_id)))}
    labels = {}
    try:
        import plan_index
        for sh in plan_index.summary(project_id).get("sheets") or []:
            key = sh.get("sheet_id") or sh.get("key")
            if key and sh.get("sheet_no"):
                labels[key] = " ".join(x for x in (sh.get("sheet_no"), sh.get("title")) if x)
    except Exception:  # noqa: BLE001 - sheet numbers are labels only; the sheet key stands in
        labels = {}
    data = room_export.build(ann, store.PROJECTS_DIR / project_id / "source", labels, include=include)
    content = room_export.csv(data) if format == "csv" else room_export.xlsx(data)
    if format == "xlsx":
        import watermark
        content = watermark.stamp_xlsx_bytes(content)
    return Response(content, media_type=XLSX if format == "xlsx" else "text/csv",
                    headers={"Content-Disposition": content_disposition(f"Takeoff by room.{format}", plain_ok=True)})


@router.get("/api/projects/{project_id}/exports/bid-summary")
@app_events.counts_as("estimate_exported")
def export_bid_summary(project_id: str, format: Literal["pdf", "html"] = "pdf", _: None = Depends(require_auth)):
    model, priced, record, settings = _context(project_id)
    data = bid_summary.build(model, priced, record, settings)
    content = bid_summary.render_html(data)
    name = _filename(record, "Bid summary", format)
    if format == "html":
        return Response(content, media_type="text/html", headers={"Content-Disposition": content_disposition(name, plain_ok=True)})
    from pdf_render import html_to_pdf
    with tempfile.TemporaryDirectory() as folder:
        src, dst = Path(folder) / "summary.html", Path(folder) / "summary.pdf"
        src.write_text(content, encoding="utf-8")
        if not html_to_pdf(src, dst):
            raise HTTPException(503, "PDF renderer unavailable — use ?format=html")
        import watermark
        return Response(watermark.stamp_pdf(dst.read_bytes()), media_type="application/pdf", headers={"Content-Disposition": content_disposition(name, plain_ok=True)})


@router.get("/api/projects/{project_id}/exports/accounting")
@app_events.counts_as("estimate_exported")
def export_accounting(project_id: str, profile: Literal["generic", "quickbooks", "sage", "procore"] = "generic",
                      format: Literal["csv", "xlsx"] = "csv", _: None = Depends(require_auth)):
    with project_write_lock(project_id):
        data = accounting_export.build(*_context(project_id), change_orders.list_orders(project_id))
    preset = accounting_export.get_preset(profile)
    content = getattr(accounting_export, format)(data, preset)
    return Response(content, media_type=XLSX if format == "xlsx" else "text/csv", headers={
        "Content-Disposition": content_disposition(f"Budget-{profile}.{format}", plain_ok=True), "X-OTP-Import-Warning": accounting_export.WARNING,
        "X-OTP-Bid-Budget": data["bid_budget"]})


@router.get("/api/library/accounting-presets/{profile}")
def read_preset(profile: str, _: None = Depends(require_auth)):
    return accounting_export.get_preset(profile)


@router.put("/api/library/accounting-presets/{profile}")
def write_preset(profile: str, request: Request, body: dict = Body(...), _: None = Depends(require_auth)):
    import library_api
    library_api._admin(request)
    return accounting_export.save_preset(profile, body)
