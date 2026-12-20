"""A quantity typed on an Estimate line that had none prints with its unit (tester, schedules-to-conditions 3a).

CPT, CT and GWB conditions measured on the canvas as areas carry both an area and its perimeter, so the takeoff gives
each a "needs quantity" line with no unit (two measures, no build-up). The estimator types the quantity in the Estimate;
the line priced, but the client breakdown printed "100 | (blank) | $200.00". The typed quantity is in the unit of the
company item the line is priced from, else of the condition's own measure. Fictional data only."""
import re

import pytest

import company_library
import costbook
import pricing
import proposal_export as px
import settings
from modules.estimator_guide.engines.takeoff import run_takeoff
from modules.estimator_guide.model import Measure, ScopeItem, WorksheetModel

FEED = {"source": "fictional hand prices", "stub": False, "currency": "USD", "flat": None, "items": {}, "by_role": {},
        "note": ""}


@pytest.fixture(autouse=True)
def _plain_company(monkeypatch):
    monkeypatch.setattr(settings, "get_settings", lambda: {})


def _model():
    m = WorksheetModel(project_id="fictional-typed-unit", recipe_pricing="retired", labor_margin_pct=0,
                       material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0)
    m.scope_items = [
        ScopeItem(id="cpt", finish_tag="CPT-1", flooring_type="carpet_tile", work_package_id="flooring",
                  measure=Measure(area_sf=500, perimeter_lf=90)),
        ScopeItem(id="ct", finish_tag="CT-1", flooring_type="ceramic", work_package_id="flooring",
                  measure=Measure(area_sf=300, perimeter_lf=70)),
        ScopeItem(id="gwb", finish_tag="GWB-1", trade="drywall", measure=Measure(area_sf=400, perimeter_lf=80)),
    ]
    run_takeoff(m)
    assert all(ln.unit == "" and ln.needs_qty for ln in m.estimate_lines), "the precondition: lines with no unit"
    for ln in m.estimate_lines:
        m.line_overrides[pricing.line_key(ln)] = {"qty": 100}
    m.finish_price_overrides = {"cpt-1": 2.0, "ct-1": 3.0, "gwb-1": 1.5}
    return m


def test_a_typed_quantity_takes_its_conditions_unit():
    priced = pricing.price_model(_model(), FEED)
    by_tag = {ln["finish_tag"]: ln for ln in priced["lines"]}
    assert {t: (ln["qty"], ln["unit"], ln["extended"]) for t, ln in by_tag.items()} == {
        "CPT-1": (100, "sf", 200.0), "CT-1": (100, "sf", 300.0), "GWB-1": (100, "sf", 150.0)}


def test_the_client_breakdown_prints_the_typed_quantitys_unit():
    m = _model()
    ctx = px.build_context(m, {"id": "fictional-typed-unit", "name": "Fictional"}, {})
    html = px.render_html(ctx, company_library.resolve_template("proposal", None), "")
    rows = re.findall(r'<tr><td>[^<]*</td><td class="num">100</td><td>([^<]*)</td>', html)
    assert len(rows) == 3 and all(u == "sf" for u in rows), rows


def test_a_typed_quantity_priced_from_a_company_item_takes_the_items_unit(monkeypatch):
    book = {"items": {"gwb": {"id": "gwb", "name": "Fictional gypsum board", "category": "material", "unit": "lf",
                              "unit_cost": 1.25}},
            "equipment": {}, "labor_classes": {}, "crews": {}, "productivity": {}, "cost_codes": {}, "taxes": {}}
    monkeypatch.setattr(costbook, "for_project", lambda *a, **k: book)
    m = _model()
    gwb = next(ln for ln in m.estimate_lines if ln.finish_tag == "GWB-1")
    m.line_overrides[pricing.line_key(gwb)]["cost_item"] = "gwb"
    m.finish_price_overrides.pop("gwb-1")
    line = next(ln for ln in pricing.price_model(m, FEED)["lines"] if ln["finish_tag"] == "GWB-1")
    assert (line["unit"], line["extended"]) == ("lf", 125.0), line.get("rate_issue")


def test_an_unmeasured_line_with_nothing_to_say_its_unit_stays_blank():
    m = _model()
    m.scope_items[0].measure = Measure()
    line = next(ln for ln in pricing.price_model(m, FEED)["lines"] if ln["finish_tag"] == "CPT-1")
    assert line["unit"] == ""     # no guess: neither an item nor a measure names it
