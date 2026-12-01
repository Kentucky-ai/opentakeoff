"""A tile finish prices the figured TILE LAYOUT (Kevin Murphy's OpenTakeoff tile engine, ported to
frontend/src/lib/tile/), and falls back to the net + the row's waste — WITH a note — when it can't.

The canvas lays tile only for a condition that opted in (`tile_setup`, enabled) and sends one plan
per condition as top-level `tile_plans`: whole tiles for every full piece and every cut, offcuts
reused, ×N units nested. The commit books it onto Measure.tile_order_* only while the plan still
matches what is committed (the tile_setup it was figured on, the measured SF); the engine prices the
finish line off it with the net as base_qty and no waste % on top (#365's LAYOUT rung). Hand-built
geometry only — no client data in the repo.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import FlooringType, Measure, ScopeItem, WorksheetModel

SETUP = {"enabled": True, "pattern": "brick_50", "origin": [0, 0], "rotation_deg": 0, "edge_strategy": "balanced",
         "orientation": "vertical", "skus": [{"id": "sku1", "name": "Porcelain 12x24", "w_in": 24, "h_in": 12}],
         "joint": {"width_in": 0.125}, "reuse": {"scope": "room"}}
_BUILDUP = [
    {"key": "f", "item": "Porcelain 12x24", "role": "finish", "unit": "sf", "basis": "wall_sf", "waste_pct": 0.08},
    {"key": "l", "item": "Wall Tile Labor", "role": "labor", "unit": "sf", "basis": "wall_sf"},
]
# A source-backed Surface run: 10 LF × 6.025 ft = 60.25 SF, ×10 units.
_WALL_SF = 60.25
_PLAN = {"cond_ids": ["wt"], "setup": SETUP, "state": "figured", "note": "", "measured_sf": _WALL_SF * 10,
         "net_sf": 602.5, "order_pieces": 350, "order_sf": 700.0, "safe_pieces": 380, "tile_sf": 2.0,
         "pieces": {"full": 140, "cut": 140, "corner": 100}, "waste_pct": 0.1618, "others": []}


def _cond(**over):
    c = {"id": "wt", "finish_tag": "WT-1", "flooring_type": "porcelain", "labor_class": "wall", "multiplier": 10,
         "tile_setup": dict(SETUP), "buildup": [dict(b) for b in _BUILDUP]}
    c.update(over)
    return c


def _doc(plan=_PLAN, cond=None):
    doc = {"sheets": [{"sheet_id":"A.pdf#4","units_per_px":1/12}],
           "conditions": [cond or _cond()],
           "shapes": [{"id": "s1", "condition_id": "wt", "sheet_id": "A.pdf#4", "measure_role": "surface_area",
                       "verts_norm": [[0.1, 0.1], [0.1, 0.2], [0.2, 0.2]], "height_ft": 6.025,
                       "computed": {"area_sf": _WALL_SF, "perimeter_lf": 10}}]}
    if plan is not None:
        doc["tile_plans"] = [plan]
    return doc


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Tile plan fixture"}))
    import pdfdoc
    source = tmp_path/'p1/source'
    source.mkdir()
    with pdfdoc.open() as pdf:
        for _ in range(4):
            pdf.new_page(width=300,height=300)
        pdf.save(source/'A.pdf')
    pipeline.save_model("p1", WorksheetModel(project_id="p1", scope_items=[
        ScopeItem(id="SI-wt", finish_tag="WT-1", flooring_type=FlooringType("porcelain"), measure=Measure())]))
    return TestClient(main.app)


def _commit(c, doc):
    assert put_ann(c, doc).status_code == 200
    r = c.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200, r.text
    m = c.get("/api/projects/p1/model").json()
    si = next(s for s in m["scope_items"] if s["finish_tag"] == "WT-1")
    lines = {l["role"]: l for l in m["estimate_lines"] if l["scope_item_ref"] == si["id"]}
    return si, lines


def test_finish_line_prices_the_tile_layout_with_the_net_beside_it(client):
    si, lines = _commit(client, _doc())
    m = si["measure"]
    assert m["tile_plan"] == "figured"
    assert (m["tile_order_sf"], m["tile_order_pieces"], m["tile_net_sf"]) == (700.0, 350, 602.5)
    fin = lines["finish"]
    assert fin["qty"] == 700.0, "the layout's whole tiles, not net × 1.08"
    assert fin["base_qty"] == pytest.approx(602.5), "the net rides beside it"
    assert fin["waste_pct"] == 0.0, "no % on top of the layout"
    assert "tile layout: 350 tiles" in fin["qty_note"] and "140 cut" in fin["qty_note"]
    assert any("waste is not added" in n for n in fin["notes"])
    assert lines["labor"]["qty"] == pytest.approx(602.5), "labor stays on the installed net"


def test_a_carton_row_is_stated_in_sf_until_the_vendor_quote(client):
    """No carton quantities until the vendor / supplier quote gives the carton size —
    a coverage on the row is not a quoted carton size, so the line is the layout's SF."""
    cond = _cond()
    cond["buildup"][0] = dict(cond["buildup"][0], unit="carton", coverage=15.5)
    _, lines = _commit(client, _doc(cond=cond))
    fin = lines["finish"]
    assert (fin["qty"], fin["unit"]) == (700.0, "sf"), "the layout's SF, never 46 cartons off a guessed size"
    assert fin["waste_pct"] == 0.0
    assert "carton count waits on the vendor's quote" in fin["qty_note"]


def test_a_carton_row_without_a_size_is_never_flagged(client):
    cond = _cond()
    cond["buildup"][0] = dict(cond["buildup"][0], unit="carton")
    _, lines = _commit(client, _doc(cond=cond))
    fin = lines["finish"]
    assert (fin["qty"], fin["unit"]) == (700.0, "sf"), "never 350 'boxes' of one tile each"
    assert not any("carton size needed" in n for n in fin["notes"]), "no nagging flag"


def test_a_changed_setup_leaves_the_net_with_a_note(client):
    cond = _cond(tile_setup=dict(SETUP, pattern="grid"))
    si, lines = _commit(client, _doc(cond=cond))
    assert si["measure"]["tile_plan"] == "stale"
    fin = lines["finish"]
    assert fin["qty"] == pytest.approx(602.5 * 1.08), "net + the row's 8% while the layout is stale"
    assert any("tile layout not applied (stale)" in n for n in fin["notes"])


def test_a_changed_area_leaves_the_net_with_a_note(client):
    si, _ = _commit(client, _doc(plan=dict(_PLAN, measured_sf=500.0)))
    assert si["measure"]["tile_plan"] == "stale"
    assert "figured on 500 SF" in si["measure"]["tile_plan_note"]


def test_opted_in_with_no_plan_says_so(client):
    si, lines = _commit(client, _doc(plan=None))
    assert si["measure"]["tile_plan"] == "missing"
    assert any("no layout was sent" in n for n in lines["finish"]["notes"])


def test_a_condition_that_never_opted_in_is_untouched(client):
    cond = _cond()
    cond.pop("tile_setup")
    si, lines = _commit(client, _doc(plan=None, cond=cond))
    assert si["measure"]["tile_plan"] is None
    assert lines["finish"]["qty"] == pytest.approx(602.5 * 1.08), "the 8% company rung when there is no layout"
    assert not any("tile layout" in n for n in lines["finish"]["notes"])


def test_an_errored_layout_prices_the_net_and_names_the_error(client):
    si, lines = _commit(client, _doc(plan=dict(_PLAN, state="error", note="no layout generator for \"chevron\"")))
    assert si["measure"]["tile_plan"] == "error"
    assert "chevron" in si["measure"]["tile_plan_note"]


def test_a_put_without_tile_setup_keeps_the_one_on_disk(client):
    assert put_ann(client, _doc()).status_code == 200
    doc = _doc()
    doc["conditions"][0].pop("tile_setup")
    assert put_ann(client, doc).status_code == 200
    ann = client.get("/api/projects/p1/canvas/annotations").json()
    assert ann["conditions"][0]["tile_setup"] == SETUP, "a session that never saw the setup must not wipe it"
