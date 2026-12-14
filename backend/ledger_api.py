"""Authenticated ledger and file exports. No vendor messages or live ordering."""
from __future__ import annotations

import html
import tempfile
from decimal import InvalidOperation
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


def _with_g701(project_id, value, orders=None):
    """An order with its G701 contract-sum figures (change_orders.g701), so the screen shows the document's numbers."""
    return {**value, "g701": change_orders.g701(project_id, value, orders)}


@router.get("/api/projects/{project_id}/change-orders")
def list_change_orders(project_id: str, _: None = Depends(require_auth)):
    frozen = bid_freeze.latest(project_id)
    orders = change_orders.list_orders(project_id)
    return {"orders": [_with_g701(project_id, co, orders) for co in orders], "contract": change_orders.contract_value(project_id),
            "awarded": change_orders.awarded(store.get_project(project_id)),
            "currency": (frozen or {}).get("priced", {}).get("currency") or "USD"}


@router.post("/api/projects/{project_id}/change-orders")
def create_change_order(project_id: str, request: Request, body: dict = Body(...), _: None = Depends(require_auth)):
    return _with_g701(project_id, change_orders.create(project_id, body, actor=_actor(request)))


@router.get("/api/projects/{project_id}/change-orders/{co_id}")
def read_change_order(project_id: str, co_id: str, _: None = Depends(require_auth)):
    return _with_g701(project_id, change_orders.read(project_id, co_id))


@router.patch("/api/projects/{project_id}/change-orders/{co_id}")
def edit_change_order(project_id: str, co_id: str, request: Request, body: dict = Body(...), _: None = Depends(require_auth)):
    return _with_g701(project_id, change_orders.update(project_id, co_id, body, actor=_actor(request)))


@router.post("/api/projects/{project_id}/change-orders/{co_id}/status")
def change_order_status(project_id: str, co_id: str, request: Request, body: dict = Body(...), _: None = Depends(require_auth)):
    return _with_g701(project_id, change_orders.transition(project_id, co_id, body, actor=_actor(request)))


def _qty(value):
    """A quantity as people write it: 100.8, 1,234.5, -96 (B24: "100.80000000000001", "96.0")."""
    if value in (None, ""):
        return "—"
    try:
        number = decimal(value, negative=True)
    except (ValueError, InvalidOperation):
        return str(value)
    out = f"{number.quantize(decimal('0.01')):,.2f}".rstrip("0").rstrip(".")
    return "0" if out in ("-0", "") else out


def _money(value, currency="USD"):
    """$1,234.56 / −$616.62 for dollars; other currencies print their code after the amount."""
    if value in (None, ""):
        return "—"
    try:
        number = decimal(value, negative=True).quantize(decimal("0.01"))
    except (ValueError, InvalidOperation):
        return str(value)
    body = f"{abs(number):,.2f}"
    sign = "−" if number < 0 else ""
    return f"{sign}${body}" if (currency or "USD") == "USD" else f"{sign}{body} {currency}"


def _document(project_id, value):
    """Print from the ledger payload. User-entered strings always remain text."""
    esc = lambda value: html.escape(str(value if value is not None else "—"))
    record = store.get_project(project_id) or {}
    settings = bid_freeze.settings_for(project_id)
    logo = company_library.letterhead_data_uri()
    cur = value.get("currency") or "USD"
    m = lambda v: esc(_money(v, cur))

    def drawing(line):
        sheets = (line.get("origin") or {}).get("sheets") or []
        return ", ".join(f"{s.get('label') or s.get('sheet_number') or ''}{' rev ' + str(s['rev']) if (s.get('rev') or 1) > 1 else ''}"
                         for s in sheets) or ""
    rows = "".join("<tr>" + f"<td>{esc(line.get('description'))}</td><td>{esc(drawing(line))}</td><td>{esc(line.get('category'))}</td>"
                   f"<td>{esc(line.get('cost_code'))}</td><td class='num'>{esc(_qty(line.get('qty')))}</td><td>{esc(line.get('unit'))}</td>"
                   f"<td class='num'>{m(line.get('unit_cost'))}</td><td class='num'>{m(line.get('extended'))}</td></tr>"
                   for line in value["lines"])
    steps = "".join(f"<tr><td>{esc(step['name'])}</td><td class='num'>{m(step['amount'])}</td></tr>" for step in value["totals"]["steps"] if step["amount"] != "0.00")
    rounding = text(decimal(value["totals"]["total"]) - decimal(value["totals"]["direct_cost"]) -
                    sum((decimal(step["amount"]) for step in value["totals"]["steps"]), ZERO))
    if rounding != "0.00":
        steps += f"<tr><td>Rounding to cents</td><td class='num'>{m(rounding)}</td></tr>"
    if value.get("credit_markup") == "net_increase" and decimal(value["totals"]["direct_cost"], negative=True) < 0:
        steps += "<tr><td colspan='2'>Credit at net cost: no overhead or profit on a net decrease (A201 §7.3.8).</td></tr>"
    g = change_orders.g701(project_id, value)
    b = g["breakdown"]
    days = g["time_days"]
    time_text = "not stated" if days is None else f"{'+' if days > 0 else ''}{days} day{'' if abs(days) == 1 else 's'}"
    summary = (f"<h2>Contract sum</h2><table class='g701'>"
               f"<tr><td>The original contract sum was{' (the awarded bid)' if g['original_source'] == 'bid' else ''}</td><td class='num'>{m(g['original'])}</td></tr>"
               f"<tr><td>The net change by previously authorized change orders ({g['prior_count']})</td><td class='num'>{m(g['prior_approved'])}</td></tr>"
               f"<tr><td>The contract sum prior to this change order was</td><td class='num'>{m(g['sum_prior'])}</td></tr>"
               f"<tr><td>The contract sum will be {'increased' if decimal(g['this_change'], negative=True) >= 0 else 'decreased'} by this change order in the amount of</td><td class='num'>{m(g['this_change'])}</td></tr>"
               f"<tr><th>The new contract sum including this change order will be</th><th class='num'>{m(g['new_sum'])}</th></tr>"
               f"<tr><td>The contract time will be changed by</td><td class='num'>{esc(time_text)}</td></tr></table>"
               f"<h2>Breakdown (direct cost)</h2><table><tr><th class='num'>Labor</th><th class='num'>Material</th><th class='num'>Equipment</th><th class='num'>Subcontract</th><th class='num'>Other</th></tr>"
               f"<tr><td class='num'>{m(b['labor'])}</td><td class='num'>{m(b['material'])}</td><td class='num'>{m(b['equipment'])}</td>"
               f"<td class='num'>{m(b['sub'])}</td><td class='num'>{m(b['other'])}</td></tr></table>")
    doc = value.get("document") or {}
    source = ""
    if doc:
        sheets = ", ".join(f"{s.get('label') or s.get('sheet_number')}" for s in doc.get("sheets") or [])
        source = (f"<p>From {esc(doc.get('label'))}{' dated ' + esc(doc.get('date')) if doc.get('date') else ''}"
                  f"{' · sheets ' + esc(sheets) if sheets else ''}.</p>")
    warning = ("<p class='warning'>DRAFT — complete and submit for review.</p>" if value["status"] == "draft" else
               "<p class='warning'>SEAL DOES NOT MATCH — restore audited file before sending.</p>" if value["verified"] is not True else "")
    if any(line.get("origin", {}).get("placeholder") for line in value["lines"]):
        warning += "<p class='warning'>PLACEHOLDER PRICES inherited from the saved bid — verify before sending.</p>"
    seal = (value.get("submission") or {}).get("seal", "")
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{esc(value['id'])}</title>
<style>@page{{size:A4;margin:18mm}}body{{font:11px sans-serif;color:#182233}}h1{{font-size:22px}}table{{width:100%;border-collapse:collapse;margin:16px 0}}th,td{{padding:7px;border-bottom:1px solid #ddd;text-align:left}}.warning{{font-weight:bold;color:#9c0006}}.logo{{max-height:70px;max-width:250px}}.seal{{font-size:9px;overflow-wrap:anywhere}}thead{{display:table-header-group}}tr{{break-inside:avoid}}.num{{text-align:right;white-space:nowrap}}h2{{font-size:14px;margin-top:18px}}</style></head>
<body>{f'<img class="logo" src="{esc(logo)}">' if logo else ''}<p>{esc(settings.get('company_name') or '')}</p>
<h1>Change order {esc(value['id'])} · {esc(value['title'])}</h1><p>{esc(record.get('name') or project_id)} · {esc(value['status'].upper())} · Bid #{value['bid_number']}</p>
{warning}{source}<p>{esc(value['description'])}</p><table><thead><tr><th>Work</th><th>Drawing</th><th>Category</th><th>Cost code</th><th class='num'>Qty</th><th>Unit</th><th class='num'>Unit cost</th><th class='num'>Cost</th></tr></thead><tbody>{rows}</tbody></table>
<table><tr><td>Direct cost ({esc(value['currency'])})</td><td class='num'>{m(value['totals']['direct_cost'])}</td></tr>{steps}<tr><th>Change order total ({esc(value['currency'])})</th><th class='num'>{m(value['totals']['total'])}</th></tr></table>
{summary}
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
