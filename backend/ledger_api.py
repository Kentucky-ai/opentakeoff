"""Authenticated ledger and file exports. No vendor messages or live ordering."""
from __future__ import annotations

import html
import tempfile
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response

import bid_freeze
import change_orders
import company_library
import store
from deps import current_user, require_auth
from money import ZERO, decimal, text

router = APIRouter()


def _actor(request):
    user = current_user(request)
    if (user.get("person_role") or user.get("role")) == "owner":
        raise HTTPException(403, "the owner view is read-only")
    return user.get("on_behalf_of") or user.get("name") or "server"


@router.get("/api/projects/{project_id}/change-orders")
def list_change_orders(project_id: str, _: None = Depends(require_auth)):
    frozen = bid_freeze.latest(project_id)
    return {"orders": change_orders.list_orders(project_id), "contract": change_orders.contract_value(project_id),
            "awarded": change_orders.awarded(store.get_project(project_id)),
            "currency": (frozen or {}).get("priced", {}).get("currency") or "USD"}


@router.post("/api/projects/{project_id}/change-orders")
def create_change_order(project_id: str, request: Request, body: dict = Body(...), _: None = Depends(require_auth)):
    return change_orders.create(project_id, body, actor=_actor(request))


@router.get("/api/projects/{project_id}/change-orders/{co_id}")
def read_change_order(project_id: str, co_id: str, _: None = Depends(require_auth)):
    return change_orders.read(project_id, co_id)


@router.patch("/api/projects/{project_id}/change-orders/{co_id}")
def edit_change_order(project_id: str, co_id: str, request: Request, body: dict = Body(...), _: None = Depends(require_auth)):
    return change_orders.update(project_id, co_id, body, actor=_actor(request))


@router.post("/api/projects/{project_id}/change-orders/{co_id}/status")
def change_order_status(project_id: str, co_id: str, request: Request, body: dict = Body(...), _: None = Depends(require_auth)):
    return change_orders.transition(project_id, co_id, body, actor=_actor(request))


def _document(project_id, value):
    """Print from the ledger payload. User-entered strings always remain text."""
    esc = lambda value: html.escape(str(value if value is not None else "—"))
    record = store.get_project(project_id) or {}
    settings = bid_freeze.settings_for(project_id)
    logo = company_library.letterhead_data_uri()
    rows = "".join("<tr>" + "".join(f"<td>{esc(line.get(k))}</td>" for k in
                                  ("description", "category", "cost_code", "qty", "unit", "unit_cost", "extended")) + "</tr>"
                   for line in value["lines"])
    steps = "".join(f"<tr><td>{esc(step['name'])}</td><td>{esc(step['amount'])}</td></tr>" for step in value["totals"]["steps"] if step["amount"] != "0.00")
    rounding = text(decimal(value["totals"]["total"]) - decimal(value["totals"]["direct_cost"]) -
                    sum((decimal(step["amount"]) for step in value["totals"]["steps"]), ZERO))
    if rounding != "0.00":
        steps += f"<tr><td>Rounding to cents</td><td>{esc(rounding)}</td></tr>"
    warning = ("<p class='warning'>DRAFT — complete and submit for review.</p>" if value["status"] == "draft" else
               "<p class='warning'>SEAL DOES NOT MATCH — restore audited file before sending.</p>" if value["verified"] is not True else "")
    if any(line.get("origin", {}).get("placeholder") for line in value["lines"]):
        warning += "<p class='warning'>PLACEHOLDER PRICES inherited from the saved bid — verify before sending.</p>"
    seal = (value.get("submission") or {}).get("seal", "")
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{esc(value['id'])}</title>
<style>@page{{size:A4;margin:18mm}}body{{font:11px sans-serif;color:#182233}}h1{{font-size:22px}}table{{width:100%;border-collapse:collapse;margin:16px 0}}th,td{{padding:7px;border-bottom:1px solid #ddd;text-align:left}}.warning{{font-weight:bold;color:#9c0006}}.logo{{max-height:70px;max-width:250px}}.seal{{font-size:9px;overflow-wrap:anywhere}}thead{{display:table-header-group}}tr{{break-inside:avoid}}</style></head>
<body>{f'<img class="logo" src="{esc(logo)}">' if logo else ''}<p>{esc(settings.get('company_name') or '')}</p>
<h1>Change order {esc(value['id'])} · {esc(value['title'])}</h1><p>{esc(record.get('name') or project_id)} · {esc(value['status'].upper())} · Bid #{value['bid_number']}</p>
{warning}<p>{esc(value['description'])}</p><table><thead><tr><th>Work</th><th>Category</th><th>Cost code</th><th>Qty</th><th>Unit</th><th>Unit cost</th><th>Cost</th></tr></thead><tbody>{rows}</tbody></table>
<table><tr><td>Direct cost ({esc(value['currency'])})</td><td>{esc(value['totals']['direct_cost'])}</td></tr>{steps}<tr><th>Change order total ({esc(value['currency'])})</th><th>{esc(value['totals']['total'])}</th></tr></table>
<p>Reviewed by: ____________________ &nbsp; Date: ____________________</p><p class="seal">Submitted seal: {esc(seal or 'Not submitted')}</p></body></html>"""


@router.get("/api/projects/{project_id}/change-orders/{co_id}/document")
def change_order_document(project_id: str, co_id: str, format: str = "pdf", _: None = Depends(require_auth)):
    value = change_orders.read(project_id, co_id)
    if format not in ("html", "pdf"):
        raise HTTPException(400, "format must be html or pdf")
    content = _document(project_id, value)
    if format == "html":
        return Response(content, media_type="text/html")
    from pdf_render import html_to_pdf
    with tempfile.TemporaryDirectory() as folder:
        src, dst = Path(folder) / "co.html", Path(folder) / "co.pdf"
        src.write_text(content)
        if not html_to_pdf(src, dst):
            raise HTTPException(503, "PDF renderer unavailable — use ?format=html")
        return Response(dst.read_bytes(), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{co_id}.pdf"'})


@router.get("/api/projects/{project_id}/exports/po.{format}")
def export_purchase_orders(project_id: str, format: str, _: None = Depends(require_auth)):
    if format not in ("csv", "xlsx"):
        raise HTTPException(400, "format must be csv or xlsx")
    if store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    import po
    data = po.build_pos(project_id)
    content = po.csv(data) if format == "csv" else po.xlsx(data)
    mime = "text/csv; charset=utf-8" if format == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(content, media_type=mime, headers={"Content-Disposition": f'attachment; filename="Purchase orders.{format}"'})
