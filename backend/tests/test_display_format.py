"""Display choices never convert entered money or change internal quantities."""
import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

import bid_freeze
import bidsheet_export
import costbook
import display_format as display
import main
import pricing
import proposal_export
import settings
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel, empty_model


def test_currency_codes_and_fallback():
    assert display.currency_code(" eur ") == "EUR"
    assert display.currency_code("", blank=True) == ""
    for bad in (None, 0, "US", "EURO", "€€€", 'X"X'):
        with pytest.raises(ValueError):
            display.currency_code(bad, blank=True)
    assert display.money(1200) == "$1,200.00"
    assert display.money(10, "old free-text feed currency") == "$10.00"
    # a negative amount prints in the accounting/standard form with a real minus (deliberate change 2026-10-31)
    assert display.money(-10) == "\u2212$10.00"
    assert display.money(-41.5) == "\u2212$41.50"
    assert display.money(Decimal("-12.34"), "GBP", babel=False) == "\u2212£12.34"
    assert "$-" not in display.money(-0.01)
    assert display.money(Decimal("12.34"), "GBP", babel=False) == "£12.34"
    assert display.money(12.34, "XYZ", babel=False) == "XYZ 12.34"
    assert display.money(float("inf")) == "—"
    assert display.excel_money("EUR") == '"€"#,##0.00;[Red]-"€"#,##0.00'


def test_company_defaults_only_seed_new_work():
    old = empty_model("old")
    pipeline.save_model("old", old)
    settings.update_settings(currency="GBP", units_system="metric")
    new = pipeline.assemble({}, "new", "Fictional", [])
    assert new.currency == "GBP" and new.units_system == "metric"
    assert empty_model("another").currency == "GBP"
    again = pipeline.assemble({}, "old", "Fictional", [])
    assert again.currency == "" and again.units_system == "imperial"
    for bad in ("EURO", 0, None):
        assert settings.update_settings(currency=bad)["currency"] == "GBP"
    assert settings.update_settings(units_system="yards")["units_system"] == "metric"


def test_proposal_metric_measures_and_currency_keep_entered_costs(tmp_path):
    model = WorksheetModel(project_id="p1", currency="EUR", units_system="metric", labor_margin_pct=0,
                           material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0,
                           scope_items=[ScopeItem(id="s", finish_tag="P-1", trade="paint",
                             measure=Measure(area_sf=100, perimeter_lf=10, volume_cy=1),
                             buildup=[BuildupComponent(item="Fictional coating", unit="sf", cost_item_ref="paint")])])
    from modules.estimator_guide.engines import takeoff
    takeoff.run_takeoff(model)
    costbook.put("items", "paint", {"name": "Fictional coating", "unit": "sf", "unit_cost": 2})
    priced = pricing.price_model(model)
    assert priced["currency"] == "EUR" and priced["totals"]["bid_total"] == 200
    assert priced["lines"][0]["qty"] == 100 and priced["lines"][0]["unit_price"] == 2
    context = proposal_export.build_context(model, {}, {}, priced)
    assert context["currency"] == "EUR" and context["units_system"] == "metric"
    assert context["conditions"][0]["quantities"] == "9.29 m² · 3.05 m perimeter · 0.76 m³"
    html = proposal_export.render_html(context)
    assert "€200.00" in html and "$200.00" not in html
    assert "Division 9 flooring" not in html
    assert proposal_export.template_body(context, {"body": "Our custom flooring wording"}) == "Our custom flooring wording"
    assert model.scope_items[0].measure.area_sf == 100
    book = bidsheet_export.builtin_workbook(currency="EUR")
    assert "€" in book[bidsheet_export.SHEET]["H6"].number_format


def test_currency_and_units_edits_replay_and_freeze(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    path = store.PROJECTS_DIR / "p1"
    path.mkdir(parents=True)
    (path / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional", "status": "in_review"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1"))
    client = TestClient(main.app)
    edited = client.post("/api/projects/p1/edit", json={"target": "markup", "fields": {"currency": "gbp", "units_system": "metric"}})
    assert edited.status_code == 200, edited.text
    assert edited.json()["currency"] == "GBP"
    for bad in (0, "EURO", None):
        assert client.post("/api/projects/p1/edit", json={"target": "markup", "fields": {"currency": bad}}).status_code == 400
    assert client.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    settings.update_settings(currency="CAD", units_system="imperial")
    frozen_model, priced, _ = bid_freeze.context_for("p1")
    assert priced["currency"] == "GBP" and frozen_model.units_system == "metric"
    assert client.post("/api/projects/p1/edit", json={"target": "markup", "fields": {"currency": "EUR"}}).status_code == 423
    assert pipeline.load_model("p1").currency == "GBP"


@pytest.mark.parametrize("unit, qty", [("cubic feet", 27), ("m³", .76), ("cy", 1)])
def test_volume_price_basis_converts_only_without_coverage(unit, qty):
    from modules.estimator_guide.engines.takeoff import _component_qty_need
    base, order, need = _component_qty_need({"basis": "volume_cy", "unit": unit}, Measure(volume_cy=1), 0)
    assert base == qty and order == qty and need is None
    base, order, need = _component_qty_need({"basis": "volume_cy", "unit": unit, "coverage": .25}, Measure(volume_cy=1), 0)
    assert base == 1 and order == 4 and need == 4


def test_metric_price_unit_conversion_requires_opt_in():
    from modules.estimator_guide.engines.takeoff import _component_qty_need
    row = {"basis": "area_sf", "unit": "m²"}
    assert _component_qty_need(row, Measure(area_sf=100), 0)[1] == 100
    assert _component_qty_need(row, Measure(area_sf=100), 0, new_units=True)[1] == 9.29


def test_generic_fractional_quoted_quantity_does_not_print_as_a_whole_unit():
    # the itemized rows of a section (proposal_export._section_lines replaced _lines_table in the round-2 proposal fixes)
    rows, _ = proposal_export._section_lines([{"item": "Fictional volume", "unit": "m3", "qty": .76,
                                               "unit_price": 2, "extended": 1.52}], 0, precise=True)
    assert proposal_export._qty(rows[0]["qty"], True) == "0.76" and rows[0]["amount"] == 1.52
    # a flooring quantity prints whole when it is whole, and to the hundredth it is priced on when it is not (W10 e:
    # "558" printed beside an amount priced on 558.35)
    assert proposal_export._qty(100.0) == "100" and proposal_export._qty(100.4) == "100.40"


def test_display_defaults_do_not_opt_existing_work_into_an_unset_waste_mode():
    assert settings.saved_value("supporting_waste") is None
    settings.update_settings(currency="EUR", units_system="metric")
    assert settings.saved_value("supporting_waste") is None
    settings.update_settings(supporting_waste="invalid")
    assert settings.saved_value("supporting_waste") is None
    settings.update_settings(supporting_waste="finish")
    assert settings.saved_value("supporting_waste") == "finish"


def test_new_quantity_and_rate_fields_are_financial_conflicts():
    for field in ("params.height_ft", "params.coats", "volume_cy", "currency", "units_system", "qty_formula", "cost_item_ref", "productivity_ref", "cost_category"):
        assert pipeline._financial_field(field)
    assert not pipeline._financial_field("notes")


def test_company_numeric_settings_refuse_nonfinite_values():
    settings.update_settings(mileage_rate=2, productivity_by_type={"Fictional labor": 100})
    values = settings.update_settings(mileage_rate=float("nan"), productivity_by_type={"Fictional labor": float("inf")})
    assert values["mileage_rate"] == 2 and values["productivity_by_type"] == {"fictional labor": 100}


def test_clearing_parameters_is_a_financial_field_change():
    fields = list(pipeline._decision_fields({"target": "scope_measure", "id": "s", "fields": {"params": {}}}))
    assert fields and pipeline._financial_field(fields[0][0][2])


def test_display_reconciliation_reports_actual_cent_difference_without_repricing():
    totals={'labor_bid':1559.43,'material_bid':3693.93,'tax':221.64,
            'overhead':0,'contingency':0,'bond':0,'rounding_adj':0,'bid_total':5474.99}
    before=dict(totals)
    result=display.reconcile_displayed_totals(totals)
    assert result['status']=='displayed_amounts_differ'
    assert result['component_sum']=='5475.00' and result['engine_bid_total']=='5474.99'
    assert result['component_sum_minus_engine_total']=='0.01' and result['comparison_only'] is True
    assert totals==before
    assert display.reconcile_displayed_totals({**totals,'bid_total':5475})['status']=='matches'


@pytest.mark.parametrize('change',[{'tax':None},{'tax':float('nan')},{'tax':True},
                                  {'markup_steps':[{'kind':'profit','amount':7}]}])
def test_display_reconciliation_does_not_guess_missing_or_custom_components(change):
    totals={'labor_bid':1,'material_bid':1,'tax':0,'overhead':0,'contingency':0,'bond':0,'rounding_adj':0,'bid_total':2}
    assert display.reconcile_displayed_totals({**totals,**change})['status']=='unavailable'
