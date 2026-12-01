"""The roll-goods finish line prices the figured CUT PLAN, and attic stock stays on the net.

Two bugs on a senior-living bid (2026-09-24), one broadloom family (a root + twins, ×N units):

1. ATTIC STOCK divided by 9 twice. The 2% attic row is `unit: sy, basis: area_sf,
   coverage: 450` (9 SF per SY ÷ 2%). `_component_qty` converted SF → SY first and then divided
   by the coverage — which is already BASE units per purchase unit — so 19,272 SF of carpet
   ordered ceil(2,141 ÷ 450) = 5 SY of attic stock instead of ceil(19,272 ÷ 450) = 43.

2. The FINISH line priced net ÷ 9 while the canvas had figured the real order. The packing
   engine lives only in the canvas (lib/rollgoods.js), so — exactly like `roll_seams` — the canvas
   sends its figured plan per condition family as top-level `roll_plans`; the commit checks it
   still matches the takeoff and writes Measure.roll_order_*; the engine prices the finish line
   off it with the net as base_qty (which is what attic stock reads). A plan that no longer
   matches (spec changed, area changed, incomplete) or is missing leaves the net in place WITH A
   NOTE — never silently.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import FlooringType, Measure, ScopeItem, WorksheetModel

RS = {"roll_width_ft": 12, "roll_length_ft": 0, "seam_allowance_in": 2, "wall_overage_in": 1.5,
      "doorway_overage_in": 1, "direction": "auto", "price_unit": "sy",
      "pattern_repeat_length_in": 144, "pattern_repeat_width_in": 144, "pattern_match": "straight",
      "pattern_match_scope": "seamed"}

_BUILDUP = [
    {"key": "f", "item": "Broadloom carpet", "role": "finish", "unit": "sy", "basis": "area_sf", "waste_pct": 0.10},
    {"key": "l", "item": "Broadloom Carpet Labor", "role": "labor", "unit": "sy", "basis": "area_sf"},
    {"key": "g", "item": "Broadloom adhesive", "role": "adhesive", "unit": "gal", "basis": "area_sf", "coverage": 67},
    {"key": "a", "item": "Attic stock 2% — broadloom", "role": "attic_stock", "unit": "sy", "basis": "area_sf",
     "coverage": 450, "waste_pct": 0},
]


def _cond(cid, tag, mult=1, variant_of=None):
    c = {"id": cid, "finish_tag": tag, "flooring_type": "carpet", "family_id": "fam-1", "multiplier": mult,
         "roll_setup": dict(RS), "buildup": [dict(b, key=f"{b['key']}-{cid}") for b in _BUILDUP]}
    if variant_of:
        # twins carry the family's scope link (as on the bid): one family, one scope line
        c["variant_of"], c["scope_item_id"] = variant_of, "SI-cpt5"
    return c


# root (no rooms of its own) + two twins: 800 SF ×24 and 480.95 SF ×2 → 19,200 + 961.9 = 20,161.9 SF
_NET_SF = 800 * 24 + 480.95 * 2
_PLAN = {"key": "fam-1|12|0|sy", "cond_ids": ["t1", "t2"], "roll_width_ft": 12, "price_unit": "sy",
         "order_lf": 1900.25, "order_sf": 1900.25 * 12, "order_qty": round(1900.25 * 12 / 9, 2),
         "plain_lf": 1850.0, "net_sf": _NET_SF, "net_qty": round(_NET_SF / 9, 2),
         "rooms": 2, "units": 26, "cuts": 60, "seamed_rooms": 1, "rolls": 1,
         "runs": {"ns": 1, "ew": 1}, "setups": {"t1": dict(RS), "t2": dict(RS)}}


def _doc(plan=_PLAN, **over):
    doc = {
        "conditions": [_cond("root", "CPT-5"), _cond("t1", "CPT-5 — 1BR", 24, "root"),
                       _cond("t2", "CPT-5 — 2BR", 2, "root")],
        "shapes": [
            {"id": "s1", "condition_id": "t1", "sheet_id": "A.pdf#13", "measure_role": "floor_area",
             "computed": {"area_sf": 800, "perimeter_lf": 120}},
            {"id": "s2", "condition_id": "t2", "sheet_id": "A.pdf#14", "measure_role": "floor_area",
             "computed": {"area_sf": 480.95, "perimeter_lf": 90}},
        ],
        "roll_seams": {"t2": 20.0},
    }
    if plan is not None:
        doc["roll_plans"] = [plan]
    doc.update(over)
    return doc


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Roll plan fixture"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1", scope_items=[
        ScopeItem(id="SI-cpt5", finish_tag="CPT-5", flooring_type=FlooringType("carpet"), measure=Measure())]))
    return TestClient(main.app)


def _commit(c, doc):
    assert put_ann(c, doc).status_code == 200
    r = c.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200, r.text
    m = c.get("/api/projects/p1/model").json()
    si = next(s for s in m["scope_items"] if s["finish_tag"] == "CPT-5")
    lines = {l["item"]: l for l in m["estimate_lines"] if l["scope_item_ref"] == si["id"]}
    return si, lines


# ── bug 1: attic stock converts SF → SY once ────────────────────────────────────────────
def test_attic_sy_row_with_a_coverage_is_not_divided_by_nine_twice():
    comp = {"role": "attic_stock", "unit": "sy", "basis": "area_sf", "coverage": 450, "waste": 0.0}
    m = type("M", (), {"area_sf": 19272.35})()
    base, qty = takeoff_engine._component_qty(comp, m, 0)
    assert qty == 43.0, "2% of 2,141.37 SY installed = 42.8 → 43 SY (was 5)"
    assert base == pytest.approx(19272.35), "the base stays in the basis (SF) the coverage is stated against"
    # an SF attic row and a no-coverage SY row are exactly as before
    sf = takeoff_engine._component_qty({"unit": "sf", "basis": "area_sf", "coverage": 50}, type("M", (), {"area_sf": 53450})(), 0)
    assert sf == (53450, 1069.0)
    labor = takeoff_engine._component_qty({"unit": "sy", "basis": "area_sf"}, type("M", (), {"area_sf": 900})(), 0)
    assert labor == (100.0, 100.0)


# ── bug 2: the finish line = the roll plan, net alongside ───────────────────────────────
def test_finish_line_prices_the_roll_plan_with_the_net_beside_it(client):
    si, lines = _commit(client, _doc())
    m = si["measure"]
    assert m["roll_plan"] == "figured"
    assert m["roll_order_lf"] == pytest.approx(1900.25) and m["roll_order_sf"] == pytest.approx(1900.25 * 12)
    assert m["area_sf"] == pytest.approx(_NET_SF, abs=0.01), "the measure's area stays the NET"
    fin = lines["Broadloom carpet"]
    assert fin["qty"] == pytest.approx(1900.25 * 12 / 9, abs=0.01), "finish qty = rollQtyForUnit(order, 12, sy)"
    assert fin["base_qty"] == pytest.approx(_NET_SF / 9, abs=0.01), "net SY rides beside it"
    assert fin["waste_pct"] == 0.0, "no waste % stacked on a cut plan"
    assert any("not added" in n for n in fin["notes"]), "the row's 10% is named as not added"
    assert "roll cut plan" in fin["qty_note"] and "net" in fin["qty_note"]
    assert "ROLL CUT PLAN" in fin["rationale"]


def test_labor_adhesive_and_attic_stay_on_the_installed_net(client):
    _, lines = _commit(client, _doc())
    assert lines["Broadloom Carpet Labor"]["qty"] == pytest.approx(_NET_SF / 9, abs=0.01)
    assert lines["Broadloom adhesive"]["qty"] == float(-(-_NET_SF // 67))
    attic = lines["Attic stock 2% — broadloom"]
    assert attic["qty"] == float(-(-_NET_SF // 450)) == 45.0, "2% of the NET (2,240.2 SY → 44.8 → 45), never of the cut"


def test_a_stale_plan_prices_the_net_and_says_why(client):
    # the spec changed after the plan was figured (an agent set the wall trim, say)
    doc = _doc()
    doc["conditions"][1]["roll_setup"]["wall_overage_in"] = 3
    si, lines = _commit(client, doc)
    assert si["measure"]["roll_plan"] == "stale" and si["measure"]["roll_order_lf"] is None
    fin = lines["Broadloom carpet"]
    assert fin["qty"] == pytest.approx(_NET_SF / 9 * 1.10, abs=0.01), "net + the row's own waste, as before"
    assert any("roll cut plan not applied (stale)" in n and "roll spec" in n for n in fin["notes"])
    # …and the area moved under it (a multiplier change)
    doc = _doc()
    doc["conditions"][1]["multiplier"] = 25
    si, lines = _commit(client, doc)
    assert si["measure"]["roll_plan"] == "stale"
    assert any("covers" in n for n in lines["Broadloom carpet"]["notes"])


def test_an_incomplete_or_missing_plan_is_flagged_not_silent(client):
    si, lines = _commit(client, _doc(plan=dict(_PLAN, incomplete=True)))
    assert si["measure"]["roll_plan"] == "incomplete"
    assert any("before every sheet was read" in n for n in lines["Broadloom carpet"]["notes"])
    si, lines = _commit(client, _doc(plan=None))
    assert si["measure"]["roll_plan"] == "missing" and si["measure"]["roll_order_sf"] is None
    assert any("no roll cut plan was sent" in n for n in lines["Broadloom carpet"]["notes"])


def test_the_priced_estimate_shows_the_net_beside_the_cut(client):
    _commit(client, _doc())
    priced = client.post("/api/projects/p1/priced-estimate", json={}).json()
    fin = next(l for l in priced["lines"] if l["item"] == "Broadloom carpet")
    assert fin["qty"] == pytest.approx(1900.25 * 12 / 9, abs=0.01)
    assert fin["base_qty"] == pytest.approx(_NET_SF / 9, abs=0.01) and "roll cut plan" in fin["qty_note"]


def test_a_non_roll_scope_is_untouched(client):
    doc = _doc()
    doc["conditions"].append({"id": "v", "finish_tag": "VP-4", "flooring_type": "lvt", "buildup": [
        {"key": "vf", "item": "LVT", "role": "finish", "unit": "sf", "basis": "area_sf", "waste_pct": 0.08}]})
    doc["shapes"].append({"id": "s3", "condition_id": "v", "sheet_id": "A.pdf#13", "measure_role": "floor_area",
                          "computed": {"area_sf": 1000}})
    put_ann(client, doc)
    client.post("/api/projects/p1/canvas/commit")
    m = client.get("/api/projects/p1/model").json()
    vp = next(s for s in m["scope_items"] if s["finish_tag"] == "VP-4")
    assert vp["measure"]["roll_plan"] is None
    lvt = next(l for l in m["estimate_lines"] if l["item"] == "LVT")
    assert lvt["qty"] == pytest.approx(1080.0)
    assert all("roll" not in n for n in lvt["notes"]) and not lvt.get("qty_note")
