"""The trade suites' Assistant routes (trade_suites_api.py): roof accessories, siding, soffit & fascia, glazing, the
acoustical grid and the MEP rollups.

Pinned here: agent-only; report-only by default; every figure comes from shapes already on the canvas (or a stated input)
and matches suites/trade_math.py; a missing document input (pitch, soffit depth, module) is a needs_you, never a guess;
propose:true writes PENDING manual-quantity build-up rows on the condition; a re-run updates its own rows (pending in
place, accepted by a pending patch) and never duplicates them or touches anyone else's; an accepted row reaches the
estimate at the figured quantity; and the shared MCP manifest equals the chat contracts.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
import trade_suites_tools
from suites import trade_math as tm

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
SHEET = "elev.pdf"
W_PT, H_PT, UPP = 600.0, 400.0, 0.05      # 60 ft across, 40 ft down per normalized unit


def _norm(pts):
    """Feet (y down) -> the sheet's normalized frame."""
    return [[x / (W_PT * 2 * UPP), y / (H_PT * 2 * UPP)] for x, y in pts]


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _write(tmp, conditions, shapes):
    doc = {"schema": "spline.takeoff_canvas.v1", "project_id": "p1",
           "sheets": [{"sheet_id": SHEET, "units_per_px": UPP}], "conditions": conditions, "shapes": shapes}
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))


def _ann(tmp):
    return json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())


def _cond(tmp, cid):
    return next(c for c in _ann(tmp)["conditions"] if c["id"] == cid)


@pytest.fixture
def ws(tmp_path, monkeypatch):
    import pdf_fixtures as pymupdf
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1" / "source").mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional Cedar Duplex"}))
    doc = pymupdf.open()
    doc.new_page(width=W_PT, height=H_PT)
    doc.save(tmp_path / "p1" / "source" / SHEET)
    c = TestClient(main.app)
    c.cookies.clear()
    return c, tmp_path


ROOF_CONDS = [{"id": "rf", "finish_tag": "RF-FIELD", "trade": "roofing"},
              {"id": "ea", "finish_tag": "RF-EAVE", "trade": "roofing"},
              {"id": "rk", "finish_tag": "RF-RAKE", "trade": "roofing"},
              {"id": "rg", "finish_tag": "RF-RIDGE", "trade": "roofing"},
              {"id": "hp", "finish_tag": "RF-HIP", "trade": "roofing"},
              {"id": "vl", "finish_tag": "RF-VALLEY", "trade": "roofing"}]
ROOF_SHAPES = [
    {"id": "f1", "condition_id": "rf", "measure_role": "floor_area", "computed": {"area_sf": 600, "perimeter_lf": 100}},
    {"id": "f2", "condition_id": "rf", "measure_role": "floor_area", "computed": {"area_sf": 400, "perimeter_lf": 80},
     "origin": {"reviewed": False, "method": "mcp_agent_v1"}},
    {"id": "e1", "condition_id": "ea", "measure_role": "linear", "computed": {"perimeter_lf": 100}},
    {"id": "k1", "condition_id": "rk", "measure_role": "linear", "computed": {"perimeter_lf": 40}},
    {"id": "r1", "condition_id": "rg", "measure_role": "linear", "computed": {"perimeter_lf": 30}},
    {"id": "h1", "condition_id": "hp", "measure_role": "linear", "computed": {"perimeter_lf": 20}},
    # a valley drawn on a pitched condition: its PLAN length is what the math takes
    {"id": "v1", "condition_id": "vl", "measure_role": "linear", "computed": {"perimeter_lf": 11.18, "plan_lf": 10}},
]


def _post(client, path, body, headers=HDR):
    return client.post(f"/api/projects/p1/canvas/{path}", json=body, headers=headers)


# ── auth ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path", ["roof-accessories", "siding-takeoff", "soffit-fascia-takeoff", "glazing-takeoff",
                                  "ceiling-grid", "electrical-rollup", "plumbing-rollup"])
def test_routes_are_agent_only(ws, path):
    client, tmp = ws
    _write(tmp, ROOF_CONDS, ROOF_SHAPES)
    assert _post(client, path, {"condition": "RF-FIELD"}, headers={}).status_code == 401
    assert _post(TestClient(main.app), path, {"condition": "RF-FIELD"}, headers={}).status_code == 403


# ── roofing ────────────────────────────────────────────────────────────────

def test_roof_accessories_reports_from_the_traced_roof_and_writes_nothing_by_default(ws):
    client, tmp = ws
    _write(tmp, ROOF_CONDS, ROOF_SHAPES)
    r = _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": "6/12", "ice_water": {"eave_ft": 3}})
    assert r.status_code == 200, r.text
    out = r.json()
    want = tm.roof_quantities(6, 1000, {"eave": 100, "rake": 40, "ridge": 30, "hip": 20, "valley": 10}, ice_water={"eave_ft": 3})
    assert out["quantities"] == json.loads(json.dumps(want))
    assert out["quantities"]["drip_edge_lf"] == 144.72 and out["quantities"]["ridge_cap_lf"] == 51.21
    assert out["sources"]["plan_sf"] == {"condition": "RF-FIELD", "shapes": 2, "pending_shapes": 1, "value": 1000}
    assert out["status"] == "report_only" and out["proposed_count"] == 0
    assert "buildup" not in _cond(tmp, "rf")


def test_roof_accessories_without_a_pitch_asks_instead_of_guessing(ws):
    client, tmp = ws
    _write(tmp, ROOF_CONDS, ROOF_SHAPES)
    out = _post(client, "roof-accessories", {"condition": "RF-FIELD", "propose": True}).json()
    assert out["status"] == "needs_pitch" and out["proposed_count"] == 0 and "RFI" in out["next"]
    assert _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": "steep"}).json()["status"] == "needs_pitch"
    assert "buildup" not in _cond(tmp, "rf")


def test_roof_pitch_falls_back_to_the_field_conditions_own_pitch_and_pencil_can_be_left_out(ws):
    client, tmp = ws
    conds = [dict(ROOF_CONDS[0], pitch_rise=4), *ROOF_CONDS[1:]]
    _write(tmp, conds, ROOF_SHAPES)
    out = _post(client, "roof-accessories", {"condition": "rf", "include_pencil": False, "edges": {"valley": 0}}).json()
    assert out["quantities"]["pitch"] == "4/12" and out["quantities"]["plan_sf"] == 600
    assert out["sources"]["valley"] == {"stated": True, "value": 0}


def test_roof_accessories_propose_writes_pending_rows_and_a_rerun_updates_them(ws):
    client, tmp = ws
    _write(tmp, ROOF_CONDS, ROOF_SHAPES)
    out = _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": 6, "ice_water": {"eave_ft": 3},
                                             "propose": True}).json()
    assert out["status"] == "done" and out["proposed_count"] == 7
    rows = {r["source"]["row"]: r for r in _cond(tmp, "rf")["buildup"]}
    assert set(rows) == {"covering", "underlayment", "drip_edge", "starter", "ridge_cap", "valley", "ice_water"}
    assert rows["drip_edge"]["manual_qty"] == 144.72 and rows["drip_edge"]["basis"] == "manual"
    assert rows["covering"]["unit"] == "sq" and rows["covering"]["manual_qty"] == 12.86
    assert all(r["origin"]["reviewed"] is False and r["origin"]["op"] == "add" for r in rows.values())
    # the card under the condition figures from trade_inputs: the pitch used is saved there, so the rows aren't "stale"
    assert _cond(tmp, "rf")["trade_inputs"]["pitch"] == "6/12"
    # same inputs again: the pending rows are updated in place, never duplicated
    out = _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": 6, "ice_water": {"eave_ft": 3},
                                             "propose": True}).json()
    assert len(_cond(tmp, "rf")["buildup"]) == 7 and len(out["proposed"][0]["updated"]) == 7
    # the contractor accepts the rows (the canvas clears origin); someone adds a row of their own
    doc = _ann(tmp)
    cond = next(c for c in doc["conditions"] if c["id"] == "rf")
    for row in cond["buildup"]:
        row.pop("origin")
    cond["buildup"].append({"key": "mine", "item": "Roofing nails", "role": "sundry", "unit": "box", "basis": "manual", "manual_qty": 3})
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    # a different waste: changed rows become pending patches, unchanged rows stay, the person's own row is untouched
    out = _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": 6, "ice_water": {"eave_ft": 3},
                                             "waste_pct": 12, "propose": True}).json()
    w = out["proposed"][0]
    assert [p["item"] for p in w["patched"]] == ["Roof covering (squares, waste included)"]
    assert w["patched"][0]["to"] == tm.r2(1118.03 * 1.12 / 100) and len(w["unchanged"]) == 6
    rows = {r.get("source", {}).get("row", r["key"]): r for r in _cond(tmp, "rf")["buildup"]}
    assert rows["covering"]["origin"]["op"] == "patch" and rows["covering"]["manual_qty"] == 12.86
    assert rows["mine"] == {"key": "mine", "item": "Roofing nails", "role": "sundry", "unit": "box", "basis": "manual", "manual_qty": 3}
    # a pending patch is the person's to settle first
    out = _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": 6, "waste_pct": 20, "propose": True}).json()
    assert [h["item"] for h in out["proposed"][0]["held"]] == ["Roof covering (squares, waste included)"]
    assert [s["item"] for s in out["proposed"][0]["no_longer_figured"]] == ["Ice & water shield"]


def test_a_pending_row_that_is_no_longer_figured_is_withdrawn_not_left_to_be_accepted(ws):
    """Ice & water was proposed at 3 ft, then the spec says none: the pending 216 SF row must not stay to be accepted."""
    client, tmp = ws
    _write(tmp, ROOF_CONDS, ROOF_SHAPES)
    _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": 6, "ice_water": {"eave_ft": 3}, "propose": True})
    assert "ice_water" in {r["source"]["row"] for r in _cond(tmp, "rf")["buildup"]}
    out = _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": 6, "propose": True}).json()
    w = out["proposed"][0]
    assert [x["item"] for x in w["withdrawn"]] == ["Ice & water shield"] and w["no_longer_figured"] == []
    assert "ice_water" not in {r["source"]["row"] for r in _cond(tmp, "rf")["buildup"]}
    # nothing else moved, and a withdrawn row comes back when the input does
    again = _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": 6, "ice_water": {"eave_ft": 3}, "propose": True}).json()
    assert [a["item"] for a in again["proposed"][0]["added"]] == ["Ice & water shield"]


def test_accepted_roof_rows_reach_the_estimate_at_the_figured_quantity(ws):
    client, tmp = ws
    _write(tmp, ROOF_CONDS, ROOF_SHAPES)
    _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": 6, "propose": True})
    doc = _ann(tmp)
    for c in doc["conditions"]:
        for row in c.get("buildup") or []:
            row.pop("origin", None)          # Accept
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    human = TestClient(main.app)
    assert human.post("/api/projects/p1/canvas/commit").status_code == 200, "commit"
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    lines = {l["item"]: l for l in saved["estimate_lines"] if l.get("finish_tag") == "RF-FIELD"}
    assert lines["Drip edge"]["qty"] == 144.72 and not lines["Drip edge"].get("needs_qty")
    assert lines["Starter strip"]["qty"] == 100 and lines["Ridge / hip cap"]["qty"] == 51.21
    assert lines["Roof covering (squares, waste included)"]["qty"] == 12.86


def test_a_condition_with_its_own_finish_row_never_gets_a_second_covering_line(ws):
    """RF-FIELD already prices 'Architectural shingle' off its area: a suite covering row beside it would put the roof
    covering in the estimate twice (6.6 sq + 12.86 sq). The covering row is held with the reason; the accessories land."""
    client, tmp = ws
    own = {"key": "fin", "role": "finish", "item": "Architectural shingle", "unit": "sq", "basis": "area_sf", "waste_pct": 0.1}
    _write(tmp, [dict(ROOF_CONDS[0], buildup=[own]), *ROOF_CONDS[1:]], ROOF_SHAPES)
    out = _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": 6, "propose": True}).json()
    w = out["proposed"][0]
    assert [h["item"] for h in w["held"]] == ["Roof covering (squares, waste included)"]
    assert "Architectural shingle" in w["held"][0]["why"] and "12.86 SQ" in w["held"][0]["why"]
    rows = {r["source"]["row"]: r for r in _cond(tmp, "rf")["buildup"] if r.get("source")}
    assert "covering" not in rows and {"drip_edge", "starter", "ridge_cap", "underlayment"} <= set(rows)
    # a re-run, and a condition whose finish row WAS written by the suite, keep updating it in place
    again = _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": 6, "propose": True}).json()["proposed"][0]
    assert len(again["held"]) == 1 and again["added"] == []
    _write(tmp, ROOF_CONDS, ROOF_SHAPES)
    first = _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": 6, "propose": True}).json()["proposed"][0]
    second = _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": 4, "propose": True}).json()["proposed"][0]
    assert first["held"] == [] and second["held"] == [] and any(u["item"].startswith("Roof covering") for u in second["updated"])


def test_a_row_the_condition_already_carries_by_name_is_held_not_added_twice(ws):
    client, tmp = ws
    own = {"key": "de", "role": "material", "item": "Drip Edge", "unit": "lf", "basis": "perimeter_lf", "waste_pct": 0}
    _write(tmp, [dict(ROOF_CONDS[0], buildup=[own]), *ROOF_CONDS[1:]], ROOF_SHAPES)
    w = _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": 6, "propose": True}).json()["proposed"][0]
    assert [h["item"] for h in w["held"]] == ["Drip edge"] and "already has a row named 'Drip Edge'" in w["held"][0]["why"]
    assert {r["source"]["row"] for r in _cond(tmp, "rf")["buildup"] if r.get("source")} >= {"covering", "starter", "ridge_cap"}
    assert sum(1 for r in _cond(tmp, "rf")["buildup"] if str(r.get("item")).lower() == "drip edge") == 1


# ── siding ─────────────────────────────────────────────────────────────────

def test_siding_from_elevation_rings_on_the_sheet_scale(ws):
    client, tmp = ws
    conds = [{"id": "w", "finish_tag": "SD-WALL", "trade": "siding"}, {"id": "o", "finish_tag": "SD-OPEN", "trade": "siding"},
             {"id": "osc", "finish_tag": "SD-OSC", "trade": "siding"}]
    shapes = [{"id": "wall", "sheet_id": SHEET, "condition_id": "w", "measure_role": "floor_area", "verts_norm": _norm(rect(0, 0, 30, 10))},
              {"id": "win", "sheet_id": SHEET, "condition_id": "o", "measure_role": "floor_area", "verts_norm": _norm(rect(20, 3, 23, 7))},
              {"id": "door", "sheet_id": SHEET, "condition_id": "o", "measure_role": "floor_area", "verts_norm": _norm(rect(10, 3, 13, 10))},
              {"id": "c1", "sheet_id": SHEET, "condition_id": "osc", "measure_role": "linear", "computed": {"perimeter_lf": 20}}]
    _write(tmp, conds, shapes)
    out = _post(client, "siding-takeoff", {"door_openings": ["door"], "exposure_in": 8, "piece_length_ft": 12, "propose": True}).json()
    q = out["quantities"]
    assert (q["gross_sf"], q["openings_sf"], q["net_sf"], q["starter_lf"], q["opening_trim_lf"], q["pieces"]) == (300, 33, 267, 27, 31, 37)
    assert q["outside_corner_lf"] == 20 and out["status"] == "done"
    rows = {r["source"]["row"]: r["manual_qty"] for r in _cond(tmp, "w")["buildup"]}
    assert rows == {"siding": 293.7, "starter": 27, "opening_trim": 31, "outside_corner": 20}   # pieces ride the siding row's spec
    assert "37 lap pieces" in next(r for r in _cond(tmp, "w")["buildup"] if r["source"]["row"] == "siding")["spec"]
    assert out["quantities"]["pieces"] == 37


def test_siding_asks_about_an_opening_standing_on_the_wall_bottom_instead_of_treating_it_as_a_window(ws):
    """A 3 x 7 opening drawn on the bottom line, not named a door, got 4 trim sides and starter across it (+3 LF, +3 LF
    trim) with nothing said. It is a question; a raised window and a named door are not."""
    client, tmp = ws
    conds = [{"id": "w", "finish_tag": "SD-WALL", "trade": "siding"}, {"id": "o", "finish_tag": "SD-OPEN", "trade": "siding"}]
    shapes = [{"id": "wall", "sheet_id": SHEET, "condition_id": "w", "measure_role": "floor_area", "verts_norm": _norm(rect(0, 0, 30, 10))},
              {"id": "win", "sheet_id": SHEET, "condition_id": "o", "measure_role": "floor_area", "verts_norm": _norm(rect(20, 3, 23, 7))},
              {"id": "door", "sheet_id": SHEET, "condition_id": "o", "measure_role": "floor_area", "verts_norm": _norm(rect(10, 3, 13, 10))}]
    _write(tmp, conds, shapes)
    ask = [n for n in _post(client, "siding-takeoff", {}).json()["needs_you"] if n["what"] == "door_openings"]
    assert len(ask) == 1 and ask[0]["shape_ids"] == ["door"]
    named = _post(client, "siding-takeoff", {"door_openings": ["door"]}).json()
    assert not [n for n in named["needs_you"] if n["what"] == "door_openings"] and named["quantities"]["starter_lf"] == 27


def test_siding_names_a_door_id_that_is_not_an_opening(ws):
    client, tmp = ws
    _write(tmp, [{"id": "w", "finish_tag": "SD-WALL"}],
           [{"id": "wall", "sheet_id": SHEET, "condition_id": "w", "measure_role": "floor_area", "verts_norm": _norm(rect(0, 0, 30, 10))}])
    out = _post(client, "siding-takeoff", {"door_openings": ["nope"]}).json()
    assert any(n["what"] == "door_openings" and n["shape_ids"] == ["nope"] for n in out["needs_you"])
    assert any(n["what"] == "lap pieces" for n in out["needs_you"])


# ── soffit & fascia ────────────────────────────────────────────────────────

def test_soffit_needs_the_depth_and_reuses_the_roofing_edges(ws):
    client, tmp = ws
    _write(tmp, [*ROOF_CONDS, {"id": "sf", "finish_tag": "SF-SOFFIT", "trade": "siding"}], ROOF_SHAPES)
    assert _post(client, "soffit-fascia-takeoff", {"propose": True}).json()["status"] == "needs_overhang"
    out = _post(client, "soffit-fascia-takeoff", {"overhang_in": 12, "rake_overhang_in": 6, "pitch": "6/12", "outside_corners": 4,
                                                  "vent": {"attic_sf": 1500, "ratio": 150, "nfa_in2_per_lf": 9},
                                                  "propose": True}).json()
    q = out["quantities"]
    assert (q["soffit_sf"], q["fascia_lf"], q["vent"]["vented_soffit_lf"]) == (126.36, 144.72, 80)
    rows = {r["source"]["row"]: r["manual_qty"] for r in _cond(tmp, "sf")["buildup"]}
    assert rows["fascia"] == 144.72 and rows["vented_soffit"] == 80 and rows["soffit"] == tm.r2(126.36 * 1.1)


# ── glazing ────────────────────────────────────────────────────────────────

def test_glazing_figures_each_frame_with_its_grid_and_names_defaults(ws):
    client, tmp = ws
    _write(tmp, [{"id": "g", "finish_tag": "GL-SF1", "trade": "glazing"}],
           [{"id": "f1", "sheet_id": SHEET, "condition_id": "g", "measure_role": "floor_area", "verts_norm": _norm(rect(0, 0, 12, 8))},
            {"id": "f2", "sheet_id": SHEET, "condition_id": "g", "measure_role": "floor_area", "verts_norm": _norm(rect(20, 0, 26, 8))}])
    out = _post(client, "glazing-takeoff", {"condition": "GL-SF1", "grid": [{"shape_id": "f1", "bays": 3, "rows": 2}],
                                            "sightline_in": 2, "propose": True}).json()
    f1 = next(f for f in out["frames"] if f["id"] == "f1")
    assert (f1["lites"], f1["glass_sf"], f1["vertical_mullion_lf"], f1["horizontal_mullion_lf"], f1["sealant_lf"]) == (6, 85, 16, 12, 80)
    assert out["totals"]["lites"] == 7 and any(n["what"] == "frame grid" and n["shape_ids"] == ["f2"] for n in out["needs_you"])
    rows = {r["source"]["row"]: r["manual_qty"] for r in _cond(tmp, "g")["buildup"]}
    assert rows["mullion"] == 28 and rows["lites"] == 7


# ── acoustical ceiling grid ────────────────────────────────────────────────

def test_ceiling_grid_from_the_act_areas_and_the_module(ws):
    client, tmp = ws
    _write(tmp, [{"id": "a", "finish_tag": "ACT-1", "trade": "ceiling"}],
           [{"id": "r1", "condition_id": "a", "measure_role": "floor_area", "computed": {"area_sf": 400, "perimeter_lf": 80}},
            {"id": "r2", "condition_id": "a", "measure_role": "floor_area", "computed": {"area_sf": 200, "perimeter_lf": 60}},
            {"id": "d1", "condition_id": "a", "measure_role": "deduct", "computed": {"area_sf": 100}}])
    assert _post(client, "ceiling-grid", {"condition": "ACT-1"}).json()["status"] == "needs_module"
    assert _post(client, "ceiling-grid", {"condition": "ACT-1", "module": "2x3"}).status_code == 422
    out = _post(client, "ceiling-grid", {"condition": "ACT-1", "module": "2x2", "hanger_spacing_ft": 4, "propose": True}).json()
    assert out["quantities"] == json.loads(json.dumps(tm.ceiling_quantities(500, 140, 2, 2, hanger_spacing_ft=4)))
    rows = {r["source"]["row"]: r["manual_qty"] for r in _cond(tmp, "a")["buildup"]}
    assert rows == {"tiles": 138, "main_runners": 11, "cross_tees_long": 63, "cross_tees_short": 63, "wall_angle": 140, "hangers": 32}


# ── the condition's x N multiplier (measure one typical unit, count it N) ───────────────────────────────────────────

def test_condition_multiplier_reaches_roof_soffit_ceiling_siding_and_glazing_figures(ws):
    """totals.js conditionTotals applies a condition's multiplier to every quantity; a trade figure derived from the
    condition must carry it too (4 identical cabins: four roofs' squares, drip edge, wall siding, frames, ceilings)."""
    client, tmp = ws
    four = lambda c: dict(c, multiplier=4)                                     # noqa: E731
    conds = [four(c) for c in ROOF_CONDS] + [{"id": "sf", "finish_tag": "SF-SOFFIT", "trade": "siding"}]
    _write(tmp, conds, ROOF_SHAPES)
    one = tm.roof_quantities(6, 1000, {"eave": 100, "rake": 40, "ridge": 30, "hip": 20, "valley": 10})
    four_roofs = tm.roof_quantities(6, 4000, {"eave": 400, "rake": 160, "ridge": 120, "hip": 80, "valley": 40})
    out = _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": "6/12"}).json()
    assert out["quantities"] == json.loads(json.dumps(four_roofs)) and out["quantities"] != json.loads(json.dumps(one))
    assert out["sources"]["plan_sf"]["value"] == 4000 and "x4" in out["sources"]["plan_sf"]["note"]
    sof = _post(client, "soffit-fascia-takeoff", {"overhang_in": 12, "pitch": "6/12"}).json()["quantities"]
    assert sof["fascia_lf"] == tm.r2(400 + 160 * tm.slope_factor(6)) and sof["eave_soffit_sf"] == 400

    _write(tmp, [{"id": "a", "finish_tag": "ACT-1", "trade": "ceiling", "multiplier": 3}],
           [{"id": "r1", "condition_id": "a", "measure_role": "floor_area", "computed": {"area_sf": 400, "perimeter_lf": 80}}])
    q = _post(client, "ceiling-grid", {"condition": "ACT-1", "module": "2x2"}).json()["quantities"]
    assert q == json.loads(json.dumps(tm.ceiling_quantities(1200, 240, 2, 2)))

    conds = [{"id": "w", "finish_tag": "SD-WALL", "trade": "siding", "multiplier": 2},
             {"id": "o", "finish_tag": "SD-OPEN", "trade": "siding"}]
    shapes = [{"id": "wall", "sheet_id": SHEET, "condition_id": "w", "measure_role": "floor_area", "verts_norm": _norm(rect(0, 0, 30, 10))},
              {"id": "win", "sheet_id": SHEET, "condition_id": "o", "measure_role": "floor_area", "verts_norm": _norm(rect(20, 3, 23, 7))}]
    _write(tmp, conds, shapes)
    q = _post(client, "siding-takeoff", {}).json()["quantities"]
    # two identical walls (600 SF, 60 LF starter), the window drawn once on its own (x1) condition: 12 SF out
    assert (q["gross_sf"], q["openings_sf"], q["net_sf"], q["starter_lf"]) == (600, 12, 588, 60)

    _write(tmp, [{"id": "g", "finish_tag": "GL-SF1", "trade": "glazing", "multiplier": 5}],
           [{"id": "f1", "sheet_id": SHEET, "condition_id": "g", "measure_role": "floor_area", "verts_norm": _norm(rect(0, 0, 12, 8))}])
    t = _post(client, "glazing-takeoff", {"condition": "GL-SF1", "grid": [{"shape_id": "f1", "bays": 3, "rows": 2}],
                                          "sightline_in": 2}).json()["totals"]
    assert (t["frames"], t["lites"], t["glass_sf"], t["sealant_lf"]) == (5, 30, 425, 400)


def test_ceiling_grid_asks_for_a_unit_instead_of_figuring_a_600_ft_tile(ws):
    client, tmp = ws
    _write(tmp, [{"id": "a", "finish_tag": "ACT-1", "trade": "ceiling"}],
           [{"id": "r1", "condition_id": "a", "measure_role": "floor_area", "computed": {"area_sf": 600, "perimeter_lf": 100}}])
    for bare in ("600x600", "24x48", "2x2 mm"):
        out = _post(client, "ceiling-grid", {"condition": "ACT-1", "module": bare, "propose": True}).json()
        assert out["status"] == "needs_module" and out["proposed_count"] == 0 and "unit" in out["next"], bare
    assert "did you mean 600x600mm" in _post(client, "ceiling-grid", {"condition": "ACT-1", "module": "600x600"}).json()["needs_you"][0]["why"]
    assert "did you mean 24in x 48in" in _post(client, "ceiling-grid", {"condition": "ACT-1", "module": "24x48"}).json()["needs_you"][0]["why"]
    assert "buildup" not in _cond(tmp, "a")
    mm = _post(client, "ceiling-grid", {"condition": "ACT-1", "module": "600x600mm"}).json()["quantities"]
    flag = _post(client, "ceiling-grid", {"condition": "ACT-1", "module": "600x600", "metric": True}).json()["quantities"]
    assert mm == flag and mm["tiles"] == 155
    inch = _post(client, "ceiling-grid", {"condition": "ACT-1", "module": "24in x 48in"}).json()["quantities"]
    assert inch["tile_sf"] == 8 and inch["tiles"] == 75


# ── MEP rollups ────────────────────────────────────────────────────────────

def test_electrical_rollup_with_stated_and_carried_allowances(ws):
    client, tmp = ws
    _write(tmp, [{"id": "br", "finish_tag": "E-BR", "trade": "electrical"}, {"id": "dup", "finish_tag": "E-DUP", "trade": "electrical"},
                 {"id": "fx", "finish_tag": "E-FIX-A", "trade": "electrical"}],
           # 90 LF across the plan + a 10 ft drop: the conduit travels 100
           [{"id": "l1", "condition_id": "br", "measure_role": "linear", "computed": {"perimeter_lf": 100, "plan_lf": 90, "vertical_lf": 10}},
            *[{"id": f"d{i}", "condition_id": "dup", "measure_role": "count", "computed": {"count": 1}} for i in range(12)],
            *[{"id": f"x{i}", "condition_id": "fx", "measure_role": "count", "computed": {"count": 1}} for i in range(8)]])
    out = _post(client, "electrical-rollup", {"runs": [{"condition": "E-BR"}], "devices": ["E-DUP"], "fixtures": [{"condition": "E-FIX-A"}],
                                              "strap_every_ft": 8, "propose": True}).json()
    q = out["quantities"]
    assert q["runs"][0]["wire_lf"] == 330 and q["runs"][0]["straps"] == 13 and q["totals"]["boxes"] == 12 and q["totals"]["whip_lf"] == 48
    assert any("coupling_every_ft" in a for a in out["allowances"]) and any("whip_ft 6" in a for a in out["allowances"])
    assert {r["source"]["row"] for r in _cond(tmp, "br")["buildup"]} == {"wire", "couplings", "straps"}
    assert {r["source"]["row"] for r in _cond(tmp, "dup")["buildup"]} == {"boxes", "plates"}


def test_plumbing_rollup_checks_the_schedule_and_never_assumes_hangers(ws):
    client, tmp = ws
    _write(tmp, [{"id": "cw", "finish_tag": "P-CW-3/4", "trade": "plumbing"}, {"id": "san", "finish_tag": "P-SAN-4", "trade": "plumbing"},
                 {"id": "lav", "finish_tag": "P-LAV1", "trade": "plumbing"}],
           [{"id": "p1", "condition_id": "cw", "measure_role": "linear", "computed": {"perimeter_lf": 95}},
            {"id": "p2", "condition_id": "san", "measure_role": "linear", "computed": {"perimeter_lf": 40}},
            *[{"id": f"l{i}", "condition_id": "lav", "measure_role": "count", "computed": {"count": 1}} for i in range(3)]])
    out = _post(client, "plumbing-rollup", {"pipes": [{"condition": "P-CW-3/4", "hanger_every_ft": 8, "fittings_per_100_lf": 5, "insulate": True},
                                                      {"condition": "P-SAN-4"}],
                                            "fixtures": [{"condition": "P-LAV1", "schedule_qty": 4}], "propose": True}).json()
    q = out["quantities"]
    assert q["pipes"][0]["hangers"] == 12 and q["fixtures"][0]["status"] == "mismatch" and len(out["needs_you"]) == 1
    assert any(s.startswith("P-SAN-4") for s in q["not_figured"])
    assert {r["source"]["row"] for r in _cond(tmp, "cw")["buildup"]} == {"hangers", "fittings", "insulation"}
    assert "buildup" not in _cond(tmp, "san")


# ── contracts ──────────────────────────────────────────────────────────────

def test_the_mcp_manifest_is_the_chat_contracts():
    stored = json.loads(trade_suites_tools.CONTRACTS.read_text())
    assert stored == trade_suites_tools.contracts()


def test_every_route_named_by_a_contract_exists(ws):
    client, tmp = ws
    _write(tmp, ROOF_CONDS, ROOF_SHAPES)
    for tool in trade_suites_tools.TOOLS:
        r = client.post(tool["path"].replace("{project_id}", "p1"), json={"condition": "RF-FIELD"}, headers=HDR)
        assert r.status_code not in (404, 405), (tool["name"], r.status_code)


# ── concrete card (concrete trade check 2026-11-21) ────────────────────────

SLAB_CONDS = [{"id": "sog", "finish_tag": "SOG-4", "trade": "concrete", "measure_kind": "volume", "params": {"depth_ft": 4 / 12}},
              {"id": "f1", "finish_tag": "F1", "trade": "concrete", "measure_kind": "count"}]
SLAB_SHAPES = [
    {"id": "s1", "condition_id": "sog", "measure_role": "floor_area", "computed": {"area_sf": 2400, "perimeter_lf": 200}},
    {"id": "pit", "condition_id": "sog", "measure_role": "deduct", "computed": {"area_sf": 48, "perimeter_lf": 28}},
    *[{"id": f"p{k}", "condition_id": "f1", "measure_role": "count", "computed": {"count": 1}} for k in range(4)]]


def test_concrete_card_figures_the_pour_as_the_canvas_card_does_and_proposes_pending_rows(ws):
    """The Assistant's route gives the canvas card's numbers (scripts/test_concrete_card.mjs, the same fictional slab) and
    writes the same rows (suite concrete, tool concrete_card, same row ids), pending until the person keeps them."""
    client, tmp = ws
    _write(tmp, SLAB_CONDS, SLAB_SHAPES)
    body = {"condition": "SOG-4", "waste_pct": 5, "bar_size": "#4", "spacing_x_in": 12, "spacing_y_in": 12, "lap_pct": 10}
    out = _post(client, "concrete-card", body).json()
    q = out["quantities"]
    assert out["kind"] == "slab" and q["area_sf"] == 2352 and q["net_cy"] == 29.037 and q["order_cy"] == 30.49
    assert q["rebar"]["lf"] == 5284.4 and q["rebar"]["lb"] == 3529.98 and q["edge_forms_lf"] == 200
    assert out["status"] == "report_only" and "buildup" not in _cond(tmp, "sog")
    out = _post(client, "concrete-card", {**body, "propose": True}).json()
    rows = {r["source"]["row"]: r for r in _cond(tmp, "sog")["buildup"]}
    assert set(rows) == {"concrete", "rebar", "edge_forms", "vapor_retarder", "finish"}
    assert {r["source"]["suite"] for r in rows.values()} == {"concrete"} and {r["source"]["tool"] for r in rows.values()} == {"concrete_card"}
    assert rows["concrete"]["manual_qty"] == 30.49 and rows["concrete"]["unit"] == "cy"
    assert rows["rebar"]["item"] == "Rebar #4 (lap included)" and rows["vapor_retarder"]["manual_qty"] == 2352
    assert all(r["origin"]["reviewed"] is False for r in rows.values())          # Keep / Dismiss on the canvas
    _post(client, "concrete-card", {**body, "propose": True})
    assert len(_cond(tmp, "sog")["buildup"]) == 5                                  # a re-run never duplicates


def test_concrete_card_names_a_missing_thickness_or_pad_size_instead_of_guessing(ws):
    client, tmp = ws
    _write(tmp, [dict(SLAB_CONDS[0], params={}), SLAB_CONDS[1]], SLAB_SHAPES)
    out = _post(client, "concrete-card", {"condition": "SOG-4", "propose": True}).json()
    assert out["status"] == "needs_input" and out["proposed_count"] == 0 and out["needs_you"][0]["what"] == "thickness"
    pads = _post(client, "concrete-card", {"condition": "F1"}).json()
    assert pads["kind"] == "pad" and pads["status"] == "needs_input"
    pads = _post(client, "concrete-card", {"condition": "F1", "length_ft": 4, "width_ft": 4, "depth_ft": 1.5, "waste_pct": 0}).json()
    assert pads["quantities"]["net_cy"] == 3.556 and pads["quantities"]["forms_sfca"] == 96
    assert "buildup" not in _cond(tmp, "sog")


STRIP_CONDS = [{"id": "ftg", "finish_tag": "FTG-STRIP", "trade": "concrete", "measure_kind": "volume", "params": {"depth_ft": 2}}]
STRIP_SHAPES = [   # a 100 x 50 ft ring with a 98 x 48 ft hole: a 1 ft strip, 2 ft deep
    {"id": "r", "condition_id": "ftg", "measure_role": "floor_area", "computed": {"area_sf": 5000, "perimeter_lf": 300}},
    {"id": "h", "condition_id": "ftg", "measure_role": "deduct", "computed": {"area_sf": 4704, "perimeter_lf": 292}}]


def test_a_footing_strip_gets_its_ready_mix_and_is_formed_on_both_faces(ws):
    """Pass 2 sitework (ATCT S100): the strip's concrete row was dropped (a placement kind figured 0 CY) and its forms counted the outer
    face only (390 SFCA instead of 764). Coordinator 2026-11-21: strips and walls are formed on both faces, pads on four sides."""
    client, tmp = ws
    _write(tmp, STRIP_CONDS, STRIP_SHAPES)
    out = _post(client, "concrete-card", {"condition": "FTG-STRIP", "waste_pct": 5, "propose": True}).json()
    q = out["quantities"]
    assert out["kind"] == "placement" and q["net_cy"] == 21.926 and q["order_cy"] == 23.02
    assert q["forms_sfca"] == 1184 and "both faces" in q["forms_rule"]                 # (300 + 292) x 2 ft
    rows = {r["source"]["row"]: r for r in _cond(tmp, "ftg")["buildup"]}
    assert set(rows) == {"concrete", "forms"} and rows["concrete"]["manual_qty"] == 23.02
    assert "both faces" in rows["forms"]["spec"]


def test_the_ready_mix_row_is_held_only_by_a_priced_concrete_item_and_says_so(ws):
    client, tmp = ws
    placeholder = dict(STRIP_CONDS[0], buildup=[{"key": "x", "item": "Concrete", "role": "finish", "unit": "cy", "basis": "manual", "manual_qty": 1}])
    _write(tmp, [placeholder], STRIP_SHAPES)
    out = _post(client, "concrete-card", {"condition": "FTG-STRIP", "waste_pct": 5, "propose": True}).json()
    assert not [h for w in out["proposed"] for h in w["held"]] and any(r["source"]["row"] == "concrete" for r in _cond(tmp, "ftg")["buildup"] if r.get("source"))
    priced = dict(STRIP_CONDS[0], buildup=[{"key": "x", "item": "Ready-mix 3000 psi", "role": "finish", "unit": "cy", "basis": "manual",
                                            "manual_qty": 1, "cost_item_ref": "itm-1"}])
    _write(tmp, [priced], STRIP_SHAPES)
    out = _post(client, "concrete-card", {"condition": "FTG-STRIP", "waste_pct": 5, "propose": True}).json()
    held = [h for w in out["proposed"] for h in w["held"] if h["item"].startswith("Concrete")]
    assert held and held[0]["why"].startswith("Priced by Ready-mix 3000 psi")


def test_a_rerun_does_not_put_back_rows_an_answered_decision_left_out(ws):
    # Trade round 2026-11-21: answering "leave out underlayment and starter" removed them; rerunning roof_accessories
    # put them straight back.
    client, tmp = ws
    conds = [dict(c) for c in ROOF_CONDS]
    for c in conds:
        if c.get("id") == "rf":
            c["declined_rows"] = [{"suite": "roofing", "tool": "roof_accessories", "row": "underlayment", "by": "Q-1"},
                                  {"suite": "roofing", "tool": "roof_accessories", "row": "starter", "by": "Q-1"}]
    _write(tmp, conds, ROOF_SHAPES)
    out = _post(client, "roof-accessories", {"condition": "RF-FIELD", "pitch": 6, "propose": True}).json()
    rows = {r["source"]["row"] for r in _cond(tmp, "rf")["buildup"]}
    assert "underlayment" not in rows and "starter" not in rows and "covering" in rows
    held = out["proposed"][0]["held"]
    assert {h["row"] for h in held if h.get("row")} == {"underlayment", "starter"} and "Q-1" in held[0]["why"]


# ── masonry card (OpenTakeoff #663 masonry_takeoff, Asish Kumar) ────────────────────────────────────────────────────
# The #612 finish line: a 30 x 10 ft wall (a surface run), one 3 x 4 ft opening under M-OPEN, 16 x 8 in units.

MAS_CONDS = [{"id": "mw", "finish_tag": "M-WALL-1", "trade": "masonry", "measure_kind": "area"},
             {"id": "mo", "finish_tag": "M-OPEN", "trade": "masonry", "measure_kind": "area"},
             {"id": "ml", "finish_tag": "M-LINTEL-1", "trade": "masonry", "measure_kind": "count"},
             {"id": "bb", "finish_tag": "M-BB", "trade": "masonry", "measure_kind": "linear"},
             {"id": "cj", "finish_tag": "M-CJ", "trade": "masonry", "measure_kind": "linear"}]
MAS_SHAPES = [
    {"id": "run", "condition_id": "mw", "sheet_id": SHEET, "measure_role": "surface_area", "height_ft": 10,
     "computed": {"area_sf": 300, "perimeter_lf": 30}},
    {"id": "op", "condition_id": "mo", "sheet_id": SHEET, "measure_role": "floor_area", "verts_norm": _norm(rect(5, 3, 8, 7))},
    {"id": "bb1", "condition_id": "bb", "measure_role": "linear", "computed": {"perimeter_lf": 20}},
    {"id": "cj1", "condition_id": "cj", "measure_role": "linear", "computed": {"perimeter_lf": 5}},
    *[{"id": f"l{k}", "condition_id": "ml", "measure_role": "count", "computed": {"count": 1}} for k in range(2)]]
MAS_BODY = {"condition": "M-WALL-1", "unit": "16x8", "mortar_cf_per_100_units": 8, "joint_reinf_spacing_in": 16,
            "vertical_bar_spacing_in": 32, "grout_spacing_in": 32, "grout_cell_area_in2": 24, "lintel_bearing_in": 8}


def test_masonry_card_the_612_finish_line_and_pending_rows(ws):
    client, tmp = ws
    _write(tmp, MAS_CONDS, MAS_SHAPES)
    out = _post(client, "masonry-card", MAS_BODY).json()
    q = out["quantities"]
    assert q["gross_sf"] == 300 and q["net_sf"] == 288                       # 300 - 12
    assert q["units_per_sf"] == 1.125 and q["unit_count"] == 324              # 144 / 128; 288 x 1.125
    assert q["unit_count_order"] == 341 and "allowance" in q["waste_source"]   # 324 x 1.05 = 340.2
    assert q["mortar_cf"] == 25.92                                            # 324 / 100 x 8
    assert q["joint_reinforcement_lf"] == 210                                 # joints at 16 ... 112 in of 120: 7 x 30 LF
    assert q["vertical_bar_lf"] == 112.5 and q["grout_cf"] == 18.75           # 300 / (32/12); 300 x 12/32 x 24 / 144
    assert q["lintels"]["lengths_ft"] == [4.33]                               # 3 ft + 2 x 8 in
    assert out["bond_beam_lf"] == 20 and out["control_joint_lf"] == 5
    assert out["status"] == "report_only" and "buildup" not in _cond(tmp, "mw")
    assert any(n["what"] == "unit waste" for n in out["needs_you"])
    out = _post(client, "masonry-card", {**MAS_BODY, "propose": True}).json()
    rows = {r["source"]["row"]: r for r in _cond(tmp, "mw")["buildup"]}
    assert set(rows) == {"units", "mortar", "joint_reinforcement", "vertical_bars", "grout"}
    assert rows["units"]["manual_qty"] == 341 and rows["units"]["unit"] == "ea" and rows["units"]["role"] == "finish"
    assert rows["units"]["item"] == "Masonry units 16x8 (order count, waste included)"
    assert all(r["origin"]["reviewed"] is False for r in rows.values())
    assert _cond(tmp, "mw")["trade_inputs"]["unit"] == "16x8"                 # the canvas card reads what this call used
    _post(client, "masonry-card", {**MAS_BODY, "propose": True})
    assert len(_cond(tmp, "mw")["buildup"]) == 5                               # a re-run never duplicates
    bigger = _post(client, "masonry-card", {**MAS_BODY, "unit": "12x8"}).json()["quantities"]
    assert bigger["unit_count"] == 432 and bigger["mortar_cf"] == 34.56        # every number follows the unit


def test_masonry_card_needs_you_instead_of_a_guess(ws):
    client, tmp = ws
    _write(tmp, MAS_CONDS, MAS_SHAPES)
    none = _post(client, "masonry-card", {"condition": "M-WALL-1", "propose": True}).json()
    assert none["status"] == "needs_input" and none["needs_you"][0]["what"] == "unit" and none["proposed_count"] == 0
    odd = _post(client, "masonry-card", {"condition": "M-WALL-1", "unit": "big"}).json()
    assert odd["status"] == "needs_input" and "cannot read unit" in odd["needs_you"][0]["why"]
    mm = _post(client, "masonry-card", {"condition": "M-WALL-1", "unit": "400x200"}).json()
    assert mm["status"] == "needs_input" and "mm" in mm["needs_you"][0]["why"]   # 400 in long: never taken as inches
    half = _post(client, "masonry-card", {"condition": "M-WALL-1", "unit": "16x8", "grout_spacing_in": 32}).json()
    assert half["status"] == "needs_input" and half["needs_you"][-1]["what"] == "grout"
    checked = _post(client, "masonry-card", {"condition": "M-WALL-1", "unit": "16x8", "lintel_bearing_in": 8, "lintels": ["M-LINTEL-1"]}).json()
    assert checked["lintels_counted"] == 2 and checked["openings_taking_lintels"] == 1
    assert any("2 lintels counted against 1" in n["why"] for n in checked["needs_you"])
    assert "buildup" not in _cond(tmp, "mw")
    assert client.post("/api/projects/p1/canvas/masonry-card", json={"condition": "M-WALL-1", "unit": "16x8", "waste_pct": -1},
                       headers=HDR).status_code == 422


def test_masonry_card_metric_and_an_elevation_face(ws):
    client, tmp = ws
    _write(tmp, MAS_CONDS, MAS_SHAPES)
    out = _post(client, "masonry-card", {"condition": "M-WALL-1", "unit": "400x200", "metric": True, "mortar_cf_per_100_units": 8,
                                          "lintel_bearing_mm": 203.2}).json()
    assert out["quantities"]["unit_count"] == 335                            # 288 x 144 / (15.748 x 7.874) = 334.4
    m = out["metric"]
    assert m["net_m2"] == 26.76 and m["mortar_m3"] == 0.76 and m["lintel_lengths_m"] == [1.32] and m["unit_length_mm"] == 400
    # a face traced on an elevation (30 x 10 ft) with a door to its top and a window under brick: one lintel
    conds = [dict(MAS_CONDS[0], id="mf", finish_tag="M-WALL-2"), MAS_CONDS[1]]
    shapes = [{"id": "f", "condition_id": "mf", "sheet_id": SHEET, "measure_role": "floor_area", "verts_norm": _norm(rect(10, 10, 40, 20))},
              {"id": "d", "condition_id": "mo", "sheet_id": SHEET, "measure_role": "floor_area", "verts_norm": _norm(rect(15, 10, 18, 20))},
              {"id": "w", "condition_id": "mo", "sheet_id": SHEET, "measure_role": "floor_area", "verts_norm": _norm(rect(25, 13, 28, 17))}]
    _write(tmp, conds, shapes)
    need = _post(client, "masonry-card", {"condition": "M-WALL-2", "unit": "16x8", "joint_reinf_spacing_in": 16}).json()
    assert need["status"] == "needs_input" and need["needs_you"][0]["what"] == "height"
    out = _post(client, "masonry-card", {"condition": "M-WALL-2", "unit": "16x8", "height_ft": 10, "joint_reinf_spacing_in": 16,
                                          "lintel_bearing_in": 8}).json()
    q = out["quantities"]
    assert abs(q["gross_sf"] - 300) < 0.01 and abs(q["net_sf"] - 258) < 0.01  # 300 - 30 (door) - 12 (window)
    assert q["joint_reinforcement_lf"] == 210 and q["lintels"]["count"] == 1 and q["full_height_openings"]["count"] == 1
    # the joint is added to an actual size: 15-5/8 x 7-5/8 + 3/8 = 16 x 8
    actual = _post(client, "masonry-card", {"condition": "M-WALL-2", "unit": "15-5/8 x 7-5/8", "joint_in": 0.375}).json()
    assert actual["quantities"]["units_per_sf"] == 1.125


# ── concrete card: what OpenTakeoff #662 (concrete_takeoff, Asish Kumar) adds ─────────────────────────────────────

def test_concrete_card_cast_wall_and_the_662_slab_extras(ws):
    client, tmp = ws
    conds = [{"id": "cw", "finish_tag": "C-WALL-1", "trade": "concrete", "measure_kind": "volume"},
             {"id": "cr", "finish_tag": "C-WALL-2", "trade": "concrete", "measure_kind": "volume"},
             {"id": "sg", "finish_tag": "C-SOG-1", "trade": "concrete", "measure_kind": "volume", "params": {"depth_ft": 5 / 12}}]
    shapes = [{"id": "s", "condition_id": "cw", "measure_role": "surface_area", "height_ft": 8, "computed": {"area_sf": 160, "perimeter_lf": 20}},
              {"id": "r", "condition_id": "cr", "measure_role": "linear", "computed": {"perimeter_lf": 20}},
              {"id": "a", "condition_id": "sg", "measure_role": "floor_area", "computed": {"area_sf": 1000, "perimeter_lf": 130}}]
    _write(tmp, conds, shapes)
    out = _post(client, "concrete-card", {"condition": "C-WALL-1", "thickness_in": 8, "waste_pct": 0, "bar_size": "#5",
                                           "spacing_x_in": 18, "spacing_y_in": 18, "lap_pct": 0}).json()
    q = out["quantities"]
    assert out["kind"] == "wall" and q["net_cy"] == 3.951 and q["forms_sfca"] == 320          # 160 x 8/12 / 27; both faces
    assert q["rebar"]["lf"] == 241.33                    # 160 / 1.5 x 2 = 213.33 (#662) + one edge bar per side: 2 x (20 + 8) / 2
    runs = _post(client, "concrete-card", {"condition": "C-WALL-2", "thickness_in": 8}).json()
    assert runs["status"] == "needs_input" and runs["needs_you"][0]["what"] == "wall height"
    runs = _post(client, "concrete-card", {"condition": "C-WALL-2", "thickness_in": 8, "height_ft": 8, "waste_pct": 0, "metric": True}).json()
    assert runs["quantities"]["net_cy"] == 3.951 and runs["metric"]["net_m3"] == 3.02                    # 3.951 x 0.7646
    nothick = _post(client, "concrete-card", {"condition": "C-WALL-1", "propose": True}).json()
    assert nothick["status"] == "needs_input" and nothick["needs_you"][0]["what"] == "thickness"
    slab = _post(client, "concrete-card", {"condition": "C-SOG-1", "waste_pct": 5, "bar_size": "#4", "spacing_x_in": 12, "spacing_y_in": 12,
                                            "lap_in": 24, "mesh_roll_width_ft": 5, "mesh_lap_in": 6, "base_depth_in": 4, "metric": True,
                                            "propose": True}).json()
    q = slab["quantities"]
    assert q["net_cy"] == 15.432 and q["order_cy"] == 16.2                                  # 1000 x 5/12 / 27; x 1.05
    assert q["rebar"]["lap_pct"] == 11.11 and q["rebar"]["lf"] == 2294.44                   # (2000 + 65 edge) x 20 / 18
    assert q["rebar"]["pieces"] == 115 and q["mesh_sf"] == 1111.11 and q["base_cy"] == 12.35 and q["edge_form_sfca"] == 54.17
    assert any(n["what"] == "bar stock" for n in slab["needs_you"]) and slab["metric"]["order_m3"] == 12.39
    rows = {r["source"]["row"]: r for r in _cond(tmp, "sg")["buildup"]}
    assert rows["mesh"]["manual_qty"] == 1111.11 and rows["base"]["unit"] == "cy" and "24 in splices on 20 ft bars" in rows["rebar"]["spec"]
    assert client.post("/api/projects/p1/canvas/concrete-card", json={"condition": "C-SOG-1", "lap_in": 240, "spacing_x_in": 12,
                                                                     "spacing_y_in": 12, "stock_ft": 20}, headers=HDR).status_code == 422


def test_a_c_wall_drawn_as_a_plan_footprint_keeps_its_placement(ws):
    client, tmp = ws
    conds = [{"id": "cf", "finish_tag": "C-WALL-9", "trade": "concrete", "measure_kind": "volume", "params": {"depth_ft": 8}}]
    shapes = [{"id": "p", "condition_id": "cf", "measure_role": "floor_area", "computed": {"area_sf": 20 * 8 / 12, "perimeter_lf": 2 * (20 + 8 / 12)}}]
    _write(tmp, conds, shapes)
    out = _post(client, "concrete-card", {"condition": "C-WALL-9", "waste_pct": 0}).json()
    assert out["kind"] == "placement" and out["quantities"]["net_cy"] == 3.951 and out["quantities"]["forms_sfca"] == 330.67


# ── MCP audit 2026-12-02 ───────────────────────────────────────────────────

def test_a_stated_ceiling_area_without_a_perimeter_leaves_wall_angle_unfigured(ws):
    """2,456 LF of wall angle came back for a stated 673 SF: the perimeter was the condition's own shapes x its
    multiplier, a different area from the one stated."""
    client, tmp = ws
    _write(tmp, [{"id": "a", "finish_tag": "ACT-1", "trade": "ceiling", "multiplier": 8}],
           [{"id": "r1", "condition_id": "a", "measure_role": "floor_area", "computed": {"area_sf": 4000, "perimeter_lf": 307}}])
    out = _post(client, "ceiling-grid", {"condition": "ACT-1", "module": "2x2", "area_sf": 673, "propose": True}).json()
    assert out["quantities"]["wall_angle_lf"] is None and out["sources"]["perimeter_lf"] == {"not_figured": True}
    assert any(n["what"] == "ceiling perimeter" for n in out["needs_you"])
    assert "wall_angle" not in {r["source"]["row"] for r in _cond(tmp, "a")["buildup"]}
    stated = _post(client, "ceiling-grid", {"condition": "ACT-1", "module": "2x2", "area_sf": 673, "perimeter_lf": 110}).json()
    assert stated["quantities"]["wall_angle_lf"] == 110


@pytest.mark.parametrize("path,body", [("electrical-rollup", {"runs": [{"condition": "W-1"}]}),
                                       ("electrical-rollup", {"devices": ["W-1"]}),
                                       ("plumbing-rollup", {"pipes": [{"condition": "W-1"}]})])
def test_the_rollups_refuse_a_condition_of_another_trade(ws, path, body):
    client, tmp = ws
    _write(tmp, [{"id": "w", "finish_tag": "W-1", "trade": "drywall"}],
           [{"id": "l1", "condition_id": "w", "measure_role": "linear", "computed": {"perimeter_lf": 40}}])
    r = _post(client, path, body)
    assert r.status_code == 422 and "drywall condition" in r.text


def test_the_rollups_take_a_condition_with_no_trade_of_its_own(ws):
    client, tmp = ws
    _write(tmp, [{"id": "br", "finish_tag": "E-BR"}],
           [{"id": "l1", "condition_id": "br", "measure_role": "linear", "computed": {"perimeter_lf": 40}}])
    assert _post(client, "electrical-rollup", {"runs": [{"condition": "E-BR"}]}).status_code == 200


@pytest.mark.parametrize("tag", ["undefined", "null", " "])
def test_add_condition_refuses_a_stringified_missing_tag(ws, tag):
    client, tmp = ws
    _write(tmp, [], [])
    r = _post(client, "add-condition", {"tag": tag})
    assert r.status_code == 422, r.text
    assert not _ann(tmp)["conditions"]


def test_a_bad_sheet_id_names_the_sheet_ids_that_work(ws):
    client, tmp = ws
    _write(tmp, [], [])
    r = _post(client, "room-finish-schedule", {"sheet_id": "nope.pdf#3"})
    assert r.status_code == 404 and f"sheet ids: {SHEET}" in r.text and f"{SHEET}#1" not in r.text, r.text


def test_roof_accessories_with_no_field_condition_says_what_it_needs(ws):
    # review 2026-12-03: roof_takeoff with no sheet reached this tool and answered a bare 422 "no condition 'RF-FIELD'"
    client, tmp = ws
    _write(tmp, [], [])
    r = _post(client, "roof-accessories", {"pitch": "6/12", "plan_sf": 1000, "edges": {"eave": 100}})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["quantities"]["plan_sf"] == 1000 and out["proposed_count"] == 0
    why = " ".join(n["why"] for n in out["needs_you"])
    assert "RF-FIELD" in why and "plan_sf" in why and "RF-EAVE" in why
    assert _ann(tmp)["conditions"] == []                                   # nothing made for a report
    r = _post(client, "roof-accessories", {"pitch": "6/12", "propose": True})
    assert r.status_code == 422 and "measure_polygon" in r.text


def test_ceiling_grid_with_no_area_never_sends_back_to_ceiling_takeoff(ws):
    # review 2026-12-03: ceiling_takeoff with a module runs this grid, whose reply said "run ceiling_takeoff first"
    client, tmp = ws
    _write(tmp, [{"id": "a", "finish_tag": "ACT-1", "trade": "ceiling"}], [])
    out = _post(client, "ceiling-grid", {"condition": "ACT-1", "module": "2x2"}).json()
    why = out["needs_you"][0]["why"]
    assert "ceiling_takeoff first" not in why and "measure_polygon" in why and "area_sf" in why
