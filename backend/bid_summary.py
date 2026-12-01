"""Internal bid summary, printed from the saved pricing result."""
from __future__ import annotations

import html

import proposal_export
import readiness


def build(model, priced, record, settings):
    context = proposal_export.build_context(model, record, settings, priced)
    totals = priced["totals"]
    steps = totals.get("markup_steps")
    if steps is None:
        from markup import rollup
        # The existing legacy-parity stack explains the original calculation.
        buckets = dict(totals["by_category"])
        # The report includes generated travel in its categories; rollup adds it
        # from the legacy calculation, so pass only the component costs here.
        buckets["travel"] = buckets.get("travel", 0) - totals.get("travel_cost", 0)
        # Per-line totals: the same lines the engine marked up, so each step is the figure the bid was built from.
        lines = [{"id": l["id"], "category": "labor" if l.get("role") == "labor" else "material", "cost": l["extended"],
                  "taxable_cost": l["extended"] if l.get("taxable", True) else 0.0}
                 for l in priced.get("lines") or [] if "sell" in l and not l.get("installed")]
        steps = rollup(model, buckets, totals, priced["legacy_markup_stack"],
                       lines=lines if proposal_export.per_line(totals) else None)["markup_steps"]
    return {"project": context["project"], "company": context["company"], "currency": priced.get("currency") or "USD",
            "totals": totals, "steps": steps, "freeze": priced.get("freeze") or {},
            "quotes": [q.model_dump() if hasattr(q, "model_dump") else q for q in model.subcontract_quotes],
            "alternates": context["alternates"], "readiness": readiness.compute(model, record, pricing=priced)}


def _rate(value) -> str:
    """A markup rate as a person reads it: 13.04%, 15%, never 13.043478260869565% (doors trade check 2026-11-21)."""
    try:
        return f"{round(float(value), 2):g}%"
    except (TypeError, ValueError):
        return "—"


def _hours(value) -> str:
    """Labor hours and crew-days to two places: 327.09, not 327.0934."""
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return "—"


def render_html(data):
    e = lambda value: html.escape(str(value if value is not None else "—"))
    money = lambda value: e(f"{data['currency']} {value:,.2f}") if isinstance(value, (int, float)) else e(value)
    def table(headers, rows):
        return "<table><thead><tr>" + "".join(f"<th>{e(h)}</th>" for h in headers) + "</tr></thead><tbody>" + "".join(
            "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows) + "</tbody></table>"
    t = data["totals"]
    cats = table(["Category", "Direct cost"], [[e(k.title()), money(v)] for k, v in t["by_category"].items() if v])
    codes = table(["Cost code", "Direct cost"], [[e(k), money(v)] for k, v in t["by_cost_code"].items()])
    # per-line rounding: a margin is each line's own margin to the cent, summed, so base x rate would not reproduce it;
    # the row says so instead of printing a base to multiply (coordinator decision, drywall trade test)
    by_line = proposal_export.per_line(t)
    def basis(s):
        return e("figured line by line") if by_line and s["kind"] == "margin" else money(s["base"])
    def rate(s):
        if s["kind"] == "round":
            return e(s.get("round_to"))
        # a margin stored from a markup prints as a person reads a rate (doors' _rate: 13.04%, 5%), never as float noise
        # (concrete: 13.043478260869565%)
        return e(_rate(s.get("rate_pct", 0)) + (" on each line" if by_line and s["kind"] == "margin" else ""))
    # crew-days only exist when crews define them: hourly labor lines carry worker-hours, and "Crew-days 0.0" beside
    # 783.85 labor hours read as an error (concrete trade check 2026-11-21)
    crew = f" · Crew-days {e(_hours(t['crew_days']))}" if t.get("crew_days") else ""
    steps = table(["Markup step", "Basis", "Rate / increment", "Amount", "Running total"], [
        [e(s["name"]), basis(s), rate(s), money(s["amount"]), money(s["total"])] for s in data["steps"]])
    quotes = table(["Package", "Vendor", "Quote", "Selected"], [[e(q.get("package")), e(q.get("vendor")),
                   money(q.get("amount")), e("Yes" if q.get("selected") else "No")] for q in data["quotes"]])
    alts = table(["Alternate", "Description", "Add / deduct"], [[e(a["label"]), e(a["description"]),
                  e(a["sign"]) + " " + money(abs(a["total"]))] for a in data["alternates"]])
    checks = data["readiness"]["checks"]
    notes = "".join(f"<li><b>{e(c['status'].upper())} · {e(c['label'])}</b>: {e(c['detail'])}</li>" for c in checks if c["status"] != "ok") or "<li>All readiness checks passed.</li>"
    freeze = data["freeze"]
    seal = (f"Bid #{e(freeze.get('number'))} · verified {e(freeze.get('verified'))} · {e(freeze.get('seal'))}" if freeze else "Live working estimate — no submitted freeze")
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Bid summary · {e(data['project']['name'])}</title>
<style>@page{{size:Letter;margin:14mm}}body{{font:9pt Arial,sans-serif;color:#111}}h1{{font-size:18pt;margin:0 0 5px}}h2{{font-size:11pt;margin:12px 0 5px}}p{{margin:5px 0}}table{{width:100%;border-collapse:collapse;font-size:8pt}}th,td{{padding:4px 5px;border-bottom:1px solid #ddd;text-align:left}}thead{{display:table-header-group}}tr{{break-inside:avoid}}.columns{{display:table;width:100%}}.column{{display:table-cell;width:50%;padding-right:12px}}.seal{{font-size:7pt;overflow-wrap:anywhere}}ul{{padding-left:18px}}.total{{font-size:14pt;font-weight:bold}}</style></head><body>
<p>{e(data['company'].get('name'))} · Internal</p><h1>Bid summary · {e(data['project']['name'])}</h1>
<p class="total">Base bid {money(t['bid_total'])}</p><p>Labor hours {e(_hours(t.get('labor_hours', 0)))}{crew}</p>
<p class="seal">{seal}</p><div class="columns"><div class="column"><h2>Categories</h2>{cats}</div><div class="column"><h2>Cost codes</h2>{codes}</div></div>
<h2>Markup stack · {e(t.get('pricing_engine', 'legacy'))}</h2>{steps}
{('<h2>Subcontract quotes</h2>' + quotes) if data['quotes'] else ''}
{('<h2>Alternates · excluded from base bid</h2>' + alts) if data['alternates'] else ''}
<h2>Readiness</h2><ul>{notes}</ul></body></html>"""
