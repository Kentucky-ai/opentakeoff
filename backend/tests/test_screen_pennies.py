"""Every figure on the drawer and the client document is the contractor's own arithmetic, to the cent (e2e rounds 3–4).

Round 3: the drawer said Labor "sells for $11,818.83" while the proposal printed $11,818.82 — fixed by moving the
document's cents onto the drawer ("−2¢ rounding, as on the proposal"). Round 4: that read like a fudge, and the
figures still did not check by hand: labor cost $9,267.99 ÷ 0.7 = $13,239.99 printed $13,239.97, overhead 10% ×
$27,761.26 = $2,776.13 printed $2,776.12, three labor lines 1¢ low. The fix is at the source (backend markup.py): each
line sells at its own cost × (1 + handling) ÷ (1 − margin), rounded once; a section is the sum of its printed lines; each
markup is its rate × its printed base, rounded once; the bid is the sum of the printed rows. These tests redo that
arithmetic by hand (Decimal, half up) on estimates the real pricing engine prices, check the PDF's rows and lines
against it, and run the drawer's own code (Node, frontend lib/estimateGrid.js reconcileEstimate) — without the
document's figures — to show it prints the same numbers. Fictional data only.
"""
import json
import random
import shutil
import subprocess
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
import main
import pricing as pricing_mod
import proposal_export as px
import store
from modules.estimator_guide.model import EstimateAddon, EstimateLine, Measure, ScopeItem, WorksheetModel
from test_proposal_reconciliation import PRICING

ROOT = Path(__file__).resolve().parents[2]
SECTION_OF = {"labor_margin": "labor", "material_margin": "material"}


def _hand(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def D(value) -> Decimal:
    return Decimal(str(value))


def _model(seed):
    rnd = random.Random(seed)
    m = WorksheetModel(project_id=f"pennies-{seed}")
    prices, rates = {}, {}
    for i in range(6):
        sid, name = f"s{i}", f"Fictional item {i}"
        q = round(rnd.uniform(10, 4000), 2)
        m.scope_items.append(ScopeItem(id=sid, finish_tag=f"R-{100 + i}", trade="roofing", measure=Measure(area_sf=q)))
        m.estimate_lines += [
            EstimateLine(id=f"L{i}m", item=name, role="finish", unit="sf", qty=round(q * 1.1, 2), base_qty=q, waste_pct=0.1,
                         finish_tag=f"R-{100 + i}", scope_item_ref=sid),
            EstimateLine(id=f"L{i}l", item=name, role="labor", unit="sf", qty=q, finish_tag=f"R-{100 + i}", scope_item_ref=sid)]
        prices[name.lower()], rates[name.lower()] = round(rnd.uniform(0.3, 20), 2), round(rnd.uniform(0.3, 20), 2)
    m.finish_price_overrides, m.labor_rate_overrides = prices, rates
    if seed % 2:
        m.addons = [EstimateAddon(id="crane", name="Crane (fictional)", qty=1, unit="ls", unit_cost=round(rnd.uniform(500, 3000), 2),
                                  section="equipment")]
    m.labor_margin_pct, m.material_margin_pct, m.tax_rate_pct, m.overhead_pct, m.profit_pct = 30.0, 25.0, 6.0, 10.0, 5.0
    m.freight_rate_pct = 2.0 if seed % 3 == 0 else 0.0
    if seed % 4 == 2:
        m.profit_pct = 0.0     # the legacy (bid sheet) engine: the same arithmetic
    return m


def _by_hand(model, priced):
    """The bid as a contractor works it from the estimate, in printed figures: {line id: sell}, and the rows."""
    handling_rate = D(model.freight_rate_pct) / 100
    sells, costs = {}, {"labor": Decimal(0), "material": Decimal(0), "equipment": Decimal(0)}
    for line in priced["lines"]:
        if line.get("extended") is None:
            continue
        cost = D(line["extended"])
        # a line costs its printed quantity × its printed unit cost (unit costs here have two decimals)
        assert cost == _hand(_hand(line["qty"]) * D(line["unit_price"])), line
        cat = line["cost_category"]
        costs[cat] += cost
        sells[line["id"]] = (_hand(cost / (1 - D(model.labor_margin_pct) / 100)) if cat == "labor"
                             else _hand(cost * (1 + handling_rate) / (1 - D(model.material_margin_pct) / 100)) if cat == "material"
                             else cost)
    section = {cat: sum((sells[l["id"]] for l in priced["lines"] if l["id"] in sells and l["cost_category"] == cat), Decimal(0))
               for cat in costs}
    handling = _hand(handling_rate * costs["material"])
    tax = _hand(D(model.tax_rate_pct) / 100 * section["material"])
    overhead = _hand(D(model.overhead_pct) / 100 * (sum(costs.values()) + handling))
    above = section["labor"] + section["material"] + section["equipment"] + tax + overhead
    profit = _hand(D(model.profit_pct) / 100 * above)
    rows = [("Labor", section["labor"]), ("Materials", section["material"])]
    rows += [("Equipment", section["equipment"])] if section["equipment"] else []
    rows += [("Sales tax (6% of materials)", tax), ("Overhead", overhead)] + ([("Profit", profit)] if profit else [])
    return sells, rows, {"direct": sum(costs.values()), "handling": handling, "overhead_base": sum(costs.values()) + handling}


def _drawer(cases):
    script = ("import { reconcileEstimate } from '" + str(ROOT / "frontend/src/lib/estimateGrid.js") + "';"
              "import fs from 'node:fs'; const cases = JSON.parse(fs.readFileSync(0, 'utf8'));"
              "console.log(JSON.stringify(cases.map((p) => { const r = reconcileEstimate(p, {});"
              " return { total: r.total, direct: r.direct, rows: r.rows.map((s) => ({ id: s.id, base: s.base, sells: s.sells ?? null,"
              " amount: s.amount, settle: !!s.settle })) }; })));")
    out = subprocess.run(["node", "--input-type=module", "-e", script], input=json.dumps(cases), capture_output=True, text=True,
                         timeout=120)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="the drawer's code runs in Node")
def test_the_bid_is_the_contractors_own_arithmetic_on_the_pdf_and_in_the_drawer():
    cases, expected = [], []
    engines = set()
    for seed in range(40):
        model = _model(seed)
        priced = pricing_mod.price_model(model, PRICING)
        engines.add(priced["totals"]["pricing_engine"])
        sells, rows, extra = _by_hand(model, priced)
        # every line's selling price, every section, every markup and the bid: as worked by hand
        assert {l["id"]: D(l["sell"]) for l in priced["lines"] if "sell" in l} == sells
        printed = px.printed_breakdown(priced["totals"])
        assert [(r["label"], D(r["amount"])) for r in printed] == rows, seed
        assert D(priced["totals"]["bid_total"]) == sum(v for _, v in rows)
        # the PDF prints those rows, and each itemized line at its own selling price, adding up to its row
        ctx = px.build_context(model, {"name": "Pennies (fictional)"}, {}, priced)
        assert [(r["label"], r["amount"]) for r in printed] == px._breakdown_rows(ctx["totals"])
        assert not any(r["delta"] for r in px.breakdown(ctx["totals"])), "no cent is moved onto a row"
        # the itemized copy (an Internal draft, or a company that itemizes its markups): each line at its own price
        for section in px.itemized_sections(ctx, px.breakdown(ctx["totals"])):
            lines, rounding = px._section_lines(section["lines"], section["delta"])
            assert rounding == 0 and section["delta"] == 0
            assert [D(r["amount"]) for r in lines] == [sells[l["id"]] for l in section["lines"]]
            assert sum(D(r["amount"]) for r in lines) == dict(rows)[section["label"]]
        # the client copy carries overhead and profit inside its rows and lines (live test #64): still the bid, to the cent
        client = px.client_rows({**ctx, "mode": "client"})
        assert sum(D(str(r["amount"])) for r in client) == D(priced["totals"]["bid_total"]), seed
        assert not any(r["name"] in ("Overhead", "Profit") for r in client)
        for section in px.itemized_sections({**ctx, "mode": "client"}):
            lines, rounding = px._section_lines(section["lines"], section["delta"])
            row = next(r for r in client if r["section"] == section["key"])
            assert sum(D(str(r["amount"])) for r in lines) + D(str(rounding)) == D(str(row["amount"])), seed
        cases.append(priced)
        expected.append((rows, extra))
    assert engines == {"stack", "legacy"}, "both engines are worked by hand"
    for drawer, (rows, extra) in zip(_drawer(cases), expected):
        by = {r["id"]: r for r in drawer["rows"]}
        amounts = dict(rows)
        assert not any(r["settle"] for r in drawer["rows"]), "no line-rounding row: the steps add up"
        assert D(drawer["direct"]) == extra["direct"]
        assert D(by["labor_margin"]["sells"]) == amounts["Labor"]
        assert D(by["material_margin"]["sells"]) == amounts["Materials"]
        assert D(by["tax"]["base"]) == amounts["Materials"] and D(by["tax"]["amount"]) == amounts["Sales tax (6% of materials)"]
        assert D(by["freight"]["amount"]) == extra["handling"]
        if "Profit" in amounts:   # the stack's overhead names its base; the legacy one prints its amount
            assert D(by["overhead"]["base"]) == extra["overhead_base"]
            assert D(by["profit"]["amount"]) == amounts["Profit"]
        assert D(by["overhead"]["amount"]) == amounts["Overhead"]
        assert D(drawer["total"]) == sum(amounts.values())

def test_the_priced_estimate_carries_the_printed_breakdown(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    client = TestClient(main.app)
    import settings
    from test_sample_project import _library
    settings.update_settings(trades_in_scope=["roofing"], default_labor_margin_pct=30, default_overhead_pct=10)
    _library([("R-100", "Fictional TPO membrane", "sf", 1.85, 1.10, "roofing"), ("R-120", "Fictional coping cap", "lf", 9.50, 6.25, "roofing")])
    assert client.post("/api/demo/reset").json()["ok"]
    priced = client.get("/api/projects/demo-tour/priced-estimate").json()
    assert priced["printed_breakdown"] == px.printed_breakdown(priced["totals"], priced.get("currency") or "USD")
    assert round(sum(r["amount"] for r in priced["printed_breakdown"]) * 100) == round(priced["totals"]["bid_total"] * 100)
