"""STAIRS drawn on the plan reach the estimate (2026-09-27, feat/shower-builder).

A stair flight is a rectangle on the enlarged stair plan under a `stairs` condition; the canvas
(frontend/src/lib/stairs.js, the Tread stairMetrics + the nosing fix, via
lib/shapeMetrics.js) figures `computed.stair` — treads, risers, steps (= risers), nosing LF,
the runner surface, landings, stringers — and the commit sums it × N onto the scope item's
Measure, where a build-up row reads it by basis like any measure. A carpet stair runner is
commonly priced per STEP plus per SY of runner — the rates stay out of the code; the test checks the QUANTITIES the rows are priced on.

Numbers: a multifamily job's Stair B-2 (A3.18): ground → L2 = 19T @ 11" / 20R @ 6.85", L2 → L3 =
18T @ 11" / 19R @ 6.73", clear width 4'-7", 8 stairs on the job (2 per building, 4 buildings).
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import Measure, ScopeItem, WorksheetModel, STAIR_FIELDS

W = 4 + 7 / 12


def _flight(treads, risers, riser_in, tread_in=11.0, width=W, top=True):
    run = treads * tread_in / 12
    stair_sf = (treads * tread_in + risers * riser_in) / 12 * width
    n = treads + (1 if top else 0)
    return {"kind": "flight", "treads": treads, "risers": risers, "steps": risers, "width_ft": round(width, 2), "run_ft": round(run, 2),
            "tread_sf": round(treads * tread_in / 12 * width, 2), "riser_sf": round(risers * riser_in / 12 * width, 2),
            "nosing_count": n, "nosing_lf": round(n * width, 2), "stair_sf": round(stair_sf, 2), "landing_sf": 0, "stringer_lf": 0}


F1, F2 = _flight(19, 20, 6.85), _flight(18, 19, 6.73)
ROWS = [{"key": "l1", "item": "Carpet Step", "role": "labor", "unit": "step", "basis": "steps"},
        {"key": "l2", "item": "Stair Runner Labor", "role": "labor", "unit": "sy", "basis": "stair_sf"},
        {"key": "n1", "item": "Stair nosing", "role": "trim", "unit": "lf", "basis": "nosing_lf", "waste_pct": 0.10}]


def _doc(shapes, mult=8):
    return {"conditions": [{"id": "st", "finish_tag": "STAIR-CPT", "flooring_type": "stairs", "labor_class": "carpet_runner",
                            "multiplier": mult, "buildup": [dict(r) for r in ROWS]}],
            "shapes": shapes}


def _shape(sid, st, area):
    return {"id": sid, "condition_id": "st", "sheet_id": "A.pdf#14", "measure_role": "floor_area",
            "stair": {"kind": st["kind"], "treads": st.get("treads")}, "computed": {"area_sf": area, "perimeter_lf": 40, "stair": st}}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Stair fixture"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1", scope_items=[
        ScopeItem(id="SI-parsed", finish_tag="STAIR-PARSED", measure=Measure(steps=24))]))
    return TestClient(main.app)


def _commit(c, doc, tag="STAIR-CPT"):
    assert put_ann(c, doc).status_code == 200
    r = c.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200, r.text
    m = c.get("/api/projects/p1/model").json()
    si = next(s for s in m["scope_items"] if s["finish_tag"] == tag)
    return m, si, [l for l in m["estimate_lines"] if l["scope_item_ref"] == si["id"]]


def test_stair_measures_are_summed_times_n(client):
    m, si, lines = _commit(client, _doc([_shape("f1", F1, 80), _shape("f2", F2, 76)]))
    me = si["measure"]
    assert me["treads"] == 8 * 37 == 296          # the alternate's count: 296 treads
    assert me["risers"] == 8 * 39 == 312
    assert me["steps"] == 312                     # steps = risers
    assert me["nosing_lf"] == pytest.approx(8 * (F1["nosing_lf"] + F2["nosing_lf"]), abs=0.05)
    assert me["stair_sf"] == pytest.approx(8 * (F1["stair_sf"] + F2["stair_sf"]), abs=0.05)
    assert me["area_sf"] == pytest.approx(8 * 156)   # the plan area stays what it is


def test_rows_price_off_the_stair_bases(client):
    m, si, lines = _commit(client, _doc([_shape("f1", F1, 80), _shape("f2", F2, 76)]))
    by = {l["item"]: l for l in lines}
    assert by["Carpet Step"]["qty"] == pytest.approx(312)
    # per SY of runner: stair_sf ÷ 9
    assert by["Stair Runner Labor"]["qty"] == pytest.approx(si["measure"]["stair_sf"] / 9, abs=0.02)
    # nosing: LF + its 10% waste
    assert by["Stair nosing"]["qty"] == pytest.approx(si["measure"]["nosing_lf"] * 1.10, abs=0.05)


def test_last_stair_shape_gone_clears_the_figures(client):
    _commit(client, _doc([_shape("f1", F1, 80)]))
    # the flight is re-drawn as a plain region (no stair block): every stair figure clears
    m, si, _ = _commit(client, _doc([{"id": "r", "condition_id": "st", "sheet_id": "A.pdf#14", "measure_role": "floor_area",
                                      "computed": {"area_sf": 80, "perimeter_lf": 40}}]))
    assert all(si["measure"].get(f) is None for f in STAIR_FIELDS)


def test_a_parsed_step_count_on_an_undrawn_item_is_left_alone(client):
    m, si, _ = _commit(client, _doc([_shape("f1", F1, 80)]))
    parsed = next(s for s in m["scope_items"] if s["finish_tag"] == "STAIR-PARSED")
    assert parsed["measure"]["steps"] == 24


def test_a_row_carried_by_one_condition_reads_its_own_stairs(client):
    doc = _doc([_shape("f1", F1, 80)], mult=1)
    # a second stairs condition of the SAME tag, with a row only it carries
    doc["conditions"].append({"id": "st2", "finish_tag": "STAIR-CPT", "flooring_type": "stairs", "multiplier": 2,
                              "buildup": [dict(r) for r in ROWS] + [{"key": "x", "item": "Stringer cap", "role": "trim", "unit": "lf", "basis": "stringer_lf"}]})
    s2 = _shape("f2", {**F2, "stringer_lf": 18.1}, 76)
    s2["condition_id"] = "st2"
    doc["shapes"].append(s2)
    m, si, lines = _commit(client, doc)
    by = {l["item"]: l for l in lines}
    assert by["Stringer cap"]["qty"] == pytest.approx(2 * 18.1, abs=0.02)    # its own carrier × N only


# ── landings: in the BASE bid by default, itemized ──────────────────────────────────────────────
LANDING = {"kind": "landing", "treads": 0, "risers": 0, "steps": 0, "width_ft": 6.13, "run_ft": 10.58, "tread_sf": 0, "riser_sf": 0,
           "nosing_count": 0, "nosing_lf": 0, "stair_sf": 64.85, "landing_sf": 64.85, "stringer_lf": 0}


def test_landings_are_in_the_base_bid_and_itemized(client):
    _m, si, lines = _commit(client, _doc([_shape("f1", F1, 80), _shape("f2", F2, 76), _shape("l2", LANDING, 64.85)]))
    meas = si["measure"]
    assert meas["landing_sf"] == pytest.approx(64.85 * 8)
    assert meas["stair_sf"] == pytest.approx((F1["stair_sf"] + F2["stair_sf"] + 64.85) * 8, abs=0.05), "the runner SF carries the landings"
    runner = next(l for l in lines if l["item"] == "Stair Runner Labor")
    assert runner["qty"] == pytest.approx(meas["stair_sf"] / 9, abs=0.01)
    assert any("landings 518.8 SF" in n and "base bid" in n for n in runner["notes"]), runner["notes"]


def test_a_landing_stays_in_the_base_when_its_stair_condition_is_an_alternate():
    from modules.estimator_guide import alternates as alt
    cond = {"id": "st", "finish_tag": "STAIR-CPT", "alternate": "ALT-1"}
    flight = {"id": "f", "stair": {"kind": "flight"}}
    landing = {"id": "l", "stair": {"kind": "landing"}}
    assert alt.shape_membership(flight, cond) == ("ALT-1", [])
    assert alt.shape_membership(landing, cond) == ("", []), "the landing is base; the alternate is the flights"
    assert alt.shape_membership({**landing, "alternate": "ALT-1"}, cond) == ("ALT-1", []), "…unless the estimator puts the landing itself in it"
    assert alt.shape_membership({"id": "x"}, cond) == ("ALT-1", []), "any other shape keeps its condition's membership"
