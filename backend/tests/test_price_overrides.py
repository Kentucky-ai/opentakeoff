"""Per-project price overrides — labor rate + finish price overrides on the
priced estimate.

An estimator bumps a rate on ONE job: model.labor_rate_overrides {normalized
label → rate} wins over the global rate card for labor lines, and
model.finish_price_overrides (a rep's emailed quote, typed in) wins over the
pricing feed for finish lines — INCLUDING price-TBD lines, whose TBD status an
explicit override clears (that's the headline use case: the lines that need a
typed quote are exactly the ones the feed can't price). rate/price>0 sets,
0/blank clears. All rates in this file are FICTITIOUS placeholders (house rule:
no real dollar figures in any tracked file).
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
import pricing as pricing_mod
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (
    EstimateLine, FlooringType, Measure, ScopeItem, ScopeStatus, WorksheetModel, empty_model,
)

_PRICING = {"source": "test", "stub": False,
            "items": {"widget labor": 2.0},
            "by_role": {"labor": 1.0, "finish": 3.0}}


def _model():
    m = WorksheetModel(project_id="p")
    m.estimate_lines = [
        EstimateLine(id="L", scope_item_ref="s", finish_tag="X", flooring_type="lvt",
                     item="Widget Labor", role="labor", unit="sf", qty=100.0),
        EstimateLine(id="M", scope_item_ref="s", finish_tag="X", flooring_type="lvt",
                     item="Mat", role="finish", unit="sf", qty=100.0),
    ]
    return m


def test_labor_override_wins_over_rate_card():
    m = _model()
    m.labor_rate_overrides = {"widget labor": 5.0}     # normalized label key
    out = pricing_mod.price_model(m, dict(_PRICING))
    lab = next(l for l in out["lines"] if l["id"] == "L")
    assert lab["matched_by"] == "override"
    assert lab["unit_price"] == 5.0 and lab["extended"] == 500.0
    assert out["totals"]["labor_cost"] == 500.0
    mat = next(l for l in out["lines"] if l["id"] == "M")
    assert mat["matched_by"] != "override"             # only labor lines read this map


def test_labor_override_absent_falls_back_to_card():
    out = pricing_mod.price_model(_model(), dict(_PRICING))
    lab = next(l for l in out["lines"] if l["id"] == "L")
    assert lab["matched_by"] == "item" and lab["unit_price"] == 2.0


def test_labor_override_edit_target_sets_and_clears():
    m = _model()
    ok = pipeline._dispatch_decision(m, {"target": "labor_override",
                                         "fields": {"label": "  Widget   Labor ", "rate": 5.0}})
    assert ok is not False
    assert m.labor_rate_overrides == {"widget labor": 5.0}   # label normalized
    pipeline._dispatch_decision(m, {"target": "labor_override",
                                    "fields": {"label": "Widget Labor", "rate": 0}})
    assert m.labor_rate_overrides == {}                      # 0/blank clears


# ── finish price overrides (typed rep quotes) ────────────────────────────────

def test_finish_override_wins_over_feed():
    m = _model()
    m.finish_price_overrides = {"mat": 2.5}
    out = pricing_mod.price_model(m, dict(_PRICING))
    mat = next(l for l in out["lines"] if l["id"] == "M")
    assert mat["matched_by"] == "override"
    assert mat["unit_price"] == 2.5 and mat["extended"] == 250.0


@pytest.mark.parametrize("role", ["trim", "transition", "adhesive", "sundry"])
def test_material_quote_override_is_not_limited_to_finish_role(role):
    m = _model()
    m.estimate_lines[1].role = role
    m.finish_price_overrides = {"mat": 2.5, "widget labor": 99.0}
    out = pricing_mod.price_model(m, dict(_PRICING))
    mat = next(l for l in out["lines"] if l["id"] == "M")
    lab = next(l for l in out["lines"] if l["id"] == "L")
    assert mat["matched_by"] == "override"
    assert mat["extended"] == 250.0
    assert out["totals"]["material_cost"] == 250.0
    assert lab["unit_price"] == 2.0 and lab["matched_by"] == "item"


def test_finish_override_prices_tbd_line():
    # THE bug this guards: the TBD short-circuit used to run before the override
    # lookup, so a typed rep quote never applied to exactly the lines that need
    # it. An explicit override clears TBD and prices the line into the totals.
    m = _model()
    m.estimate_lines[1].price_tbd = True
    m.finish_price_overrides = {"mat": 2.5}
    out = pricing_mod.price_model(m, dict(_PRICING))
    mat = next(l for l in out["lines"] if l["id"] == "M")
    assert mat["price_tbd"] is False and mat["matched_by"] == "override"
    assert mat["unit_price"] == 2.5 and mat["extended"] == 250.0
    assert out["totals"]["tbd"] == 0
    assert out["totals"]["material_cost"] == 250.0           # included in the bid


def test_tbd_without_override_still_excluded():
    m = _model()
    m.estimate_lines[1].price_tbd = True
    out = pricing_mod.price_model(m, dict(_PRICING))
    mat = next(l for l in out["lines"] if l["id"] == "M")
    assert mat["price_tbd"] is True and mat["matched_by"] == "tbd"
    assert mat["unit_price"] is None and mat["extended"] is None
    assert out["totals"]["tbd"] == 1
    assert out["totals"]["material_cost"] == 0.0


def test_finish_override_edit_target_sets_and_clears():
    m = _model()
    pipeline._dispatch_decision(m, {"target": "finish_price",
                                    "fields": {"label": "  Daltile   RE15 12x24 ", "price": 2.5}})
    assert m.finish_price_overrides == {"daltile re15 12x24": 2.5}
    pipeline._dispatch_decision(m, {"target": "finish_price",
                                    "fields": {"label": "Daltile RE15 12x24", "price": ""}})
    assert m.finish_price_overrides == {}


# ── end-to-end through the API: edit target → reprice → TBD line joins the bid ─

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    # A real (engine-derived) model: an under-specified LVT scope, whose takeoff
    # emits a price-TBD finish line — edits re-run the takeoff, so hand-seeded
    # lines would not survive; this fixture goes through the same engine.
    m = empty_model("p1")
    m.scope_items = [ScopeItem(id="s1", finish_tag="X-1", flooring_type=FlooringType.lvt,
                               status=ScopeStatus.missing, measure=Measure(area_sf=100.0),
                               buildup=[{"item": "Luxury Vinyl Tile Labor", "role": "labor", "unit": "sf"},
                                        {"item": "LVT field material", "role": "finish", "unit": "sf",
                                         "waste_pct": 0.05}])]
    takeoff_engine.run_takeoff(m)
    assert any(l.price_tbd and l.role == "finish" for l in m.estimate_lines)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "P"}))
    (tmp_path / "p1" / "model.json").write_text(json.dumps(m.model_dump(by_alias=True)))
    return TestClient(main.app)


def test_finish_price_override_end_to_end(client, monkeypatch):
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")   # force the $1 stub feed
    before = client.post("/api/projects/p1/priced-estimate").json()
    tbd_line = next(l for l in before["lines"] if l["price_tbd"] and l["role"] == "finish")
    assert before["totals"]["tbd"] >= 1
    assert (before["totals"]["by_role"].get("finish") or 0.0) == 0.0   # TBD → excluded
    r = client.post("/api/projects/p1/edit",
                    json={"target": "finish_price",
                          "fields": {"label": tbd_line["item"], "price": 2.5}})
    assert r.status_code == 200
    assert r.json()["finish_price_overrides"] == {tbd_line["item"].lower(): 2.5}
    after = client.post("/api/projects/p1/priced-estimate").json()
    line = next(l for l in after["lines"] if l["item"] == tbd_line["item"] and l["role"] == "finish")
    assert line["price_tbd"] is False and line["matched_by"] == "override"
    assert line["unit_price"] == 2.5 and line["extended"] and line["extended"] > 0
    assert after["totals"]["tbd"] == before["totals"]["tbd"] - 1
    assert (after["totals"]["by_role"].get("finish") or 0.0) == line["extended"]   # priced into the bid
