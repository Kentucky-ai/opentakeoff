"""Siding opening deduction (Pass 2): an opening takes SF out of the siding once, and only where it sits in a sided wall.

Twin of the 'sidingQuantities: an opening outside every sided wall' case in scripts/test_trade_suite_math.mjs.
"""
from suites import trade_math as tm
from test_trade_suites_api import SHEET, _norm, _post, _write, rect, ws  # noqa: F401  (ws is a fixture)


def _r(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def test_an_opening_on_a_field_no_sided_wall_covers_or_inside_another_opening_deducts_nothing_more():
    walls = [{"id": "w", "ring": _r(0, 0, 30, 10), "sheet": "A"}]
    q = tm.siding_quantities(walls, [
        {"id": "in", "ring": _r(5, 2, 8, 6), "sides": 4, "sheet": "A"},
        {"id": "brick", "ring": _r(40, 2, 43, 6), "sides": 4, "sheet": "A"},
        {"id": "tall", "ring": _r(15, 2, 18, 8), "sides": 4, "sheet": "A"},
        {"id": "transom", "ring": _r(15, 2, 18, 4), "sides": 4, "sheet": "A"},
        {"id": "other", "ring": _r(5, 2, 8, 6), "sides": 4, "sheet": "B"},
    ])
    assert (q["openings_sf"], q["net_sf"], q["opening_trim_lf"]) == (30, 270, 32)
    assert q["idle_openings"] == ["brick", "transom", "other"]


def test_the_siding_route_names_openings_that_cut_nothing(ws):
    client, tmp = ws
    conds = [{"id": "w", "finish_tag": "SD-WALL", "trade": "siding"}, {"id": "o", "finish_tag": "SD-OPEN", "trade": "siding"}]
    shapes = [{"id": "wall", "sheet_id": SHEET, "condition_id": "w", "measure_role": "floor_area", "verts_norm": _norm(rect(0, 0, 30, 10))},
              {"id": "in", "sheet_id": SHEET, "condition_id": "o", "measure_role": "floor_area", "verts_norm": _norm(rect(5, 2, 8, 6))},
              {"id": "brick", "sheet_id": SHEET, "condition_id": "o", "measure_role": "floor_area", "verts_norm": _norm(rect(40, 2, 43, 6))}]
    _write(tmp, conds, shapes)
    out = _post(client, "siding-takeoff", {}).json()
    q = out["quantities"]
    assert (q["gross_sf"], q["openings_sf"], q["net_sf"], q["opening_trim_lf"]) == (300, 12, 288, 14)
    note = [n for n in out["needs_you"] if n["what"] == "openings"]
    assert note and note[0]["shape_ids"] == ["brick"]


def _region(rid, bounds, upp):
    return {"schema_version": "opentakeoff.calibration_region.v1", "id": rid, "bounds_norm": bounds, "units_per_px": upp, "confirmed": True}


def test_a_wall_traced_in_a_viewport_measures_at_the_viewport_scale_not_the_sheet_scale(ws):
    """A-202 prints 1/8" and 3/16" views on one sheet. The sheet is 1/8"; a 3/16" viewport box is drawn over the west infill.
    A 30 x 10 ft wall (at 3/16") traced inside it is 300 SF, not the 675 SF the sheet's 1/8" would read; one traced
    across the box edge has no single scale and is left out with a reason."""
    import json
    from test_trade_suites_api import UPP, W_PT, H_PT
    client, tmp = ws
    upp_v = UPP * 2 / 3                       # 3/16" is 1.5x larger than 1/8": each pixel is 2/3 the feet
    conds = [{"id": "w", "finish_tag": "SD-WALL", "trade": "siding"}]
    def ring(x0, y0, x1, y1):                 # feet at the viewport scale -> normalized
        return [[x / (W_PT * 2 * upp_v), y / (H_PT * 2 * upp_v)] for x, y in rect(x0, y0, x1, y1)]
    inside = ring(1, 1, 31, 11)
    cross = [[0.30, 0.5], [0.95, 0.5], [0.95, 0.8], [0.30, 0.8]]
    shapes = [{"id": "in", "sheet_id": SHEET, "condition_id": "w", "measure_role": "floor_area", "verts_norm": inside},
              {"id": "cross", "sheet_id": SHEET, "condition_id": "w", "measure_role": "floor_area", "verts_norm": cross}]
    _write(tmp, conds, shapes)
    p = tmp / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(p.read_text())
    doc["sheets"][0]["calibration_regions"] = [_region("west_infill", [0.0, 0.0, 0.9, 0.9], upp_v)]
    p.write_text(json.dumps(doc))
    out = _post(client, "siding-takeoff", {}).json()
    assert [w["id"] for w in out["quantities"]["walls"]] == ["in"]
    assert out["quantities"]["gross_sf"] == 300
    note = [n for n in out["needs_you"] if n["what"] == "sheet scale"]
    assert note and note[0]["shape_ids"] == ["cross"] and "viewport" in note[0]["why"]


def test_readiness_warns_when_the_same_siding_is_priced_by_area_and_again_by_pieces():
    import readiness
    from modules.estimator_guide.model import EstimateLine, ScopeItem, WorksheetModel
    def model(*lines):
        m = WorksheetModel(project_id="p")
        m.scope_items = [ScopeItem(id="s1", finish_tag="SD-WALL")]
        m.estimate_lines = list(lines)
        m.margin_pct = 30.0
        return m
    sf = EstimateLine(id="1", finish_tag="SD-WALL", role="finish", item="Siding (order SF, waste included)", unit="sf", qty=1303.67)
    pcs = EstimateLine(id="2", finish_tag="SD-WALL", role="material", item="Lap siding pieces", unit="ea", qty=187)
    trim = EstimateLine(id="3", finish_tag="SD-WALL", role="material", item="J-channel / opening trim", unit="lf", qty=94.66)
    ok = readiness.compute(model(sf, trim), {})
    assert not [c for c in ok["checks"] if c["key"] == "same_material_twice"]
    both = readiness.compute(model(sf, pcs, trim), {})
    hit = [c for c in both["checks"] if c["key"] == "same_material_twice"]
    assert hit and hit[0]["status"] == "warn" and "same siding" in hit[0]["detail"] and both["level"] != "block"


def test_sheet_level_measures_do_not_read_the_sheet_scale_under_a_viewport():
    """The coordinator's audit (Pass 2): paths that read only units_per_px measured under a viewport scale box at the
    sheet's scale. A sheet with viewport scales has no ONE scale; a shape is measured at the viewport holding all of it."""
    from agent_runtime.calibration import shape_upp, uniform_upp
    plain = {"sheet_id": "s", "units_per_px": 0.05}
    boxed = {**plain, "calibration_regions": [_region("v", [0, 0, 0.5, 0.5], 0.02)]}
    assert uniform_upp(plain) == 0.05 and uniform_upp(boxed) == 0.05 and uniform_upp({}) == 0.0     # a sheet with viewports keeps its scale
    assert uniform_upp({**plain, "calibration_axes": {"schema_version": "opentakeoff.calibration_axes.v1", "units_per_px_x": .05, "units_per_px_y": .06, "confirmed": True}}) == 0.0
    inside = {"verts_norm": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3]]}
    crossing = {"verts_norm": [[0.1, 0.1], [0.7, 0.1], [0.7, 0.3]]}
    clear = {"verts_norm": [[0.6, 0.6], [0.9, 0.6], [0.9, 0.9]]}
    assert shape_upp(boxed, inside) == 0.02 and shape_upp(boxed, crossing) == 0.0 and shape_upp(plain, crossing) == 0.05
    assert shape_upp(boxed, clear) == 0.05                     # clear of every viewport: the sheet's scale


def test_the_server_side_shape_measures_follow_the_viewport(ws):
    import main
    client, tmp = ws
    from test_trade_suites_api import UPP, W_PT, H_PT
    upp_v = UPP * 2 / 3
    ring = [[x / (W_PT * 2 * upp_v), y / (H_PT * 2 * upp_v)] for x, y in rect(1, 1, 31, 11)]
    ann = {"sheets": [{"sheet_id": SHEET, "units_per_px": UPP, "calibration_regions": [_region("v", [0, 0, 0.9, 0.9], upp_v)]}]}
    shape = {"sheet_id": SHEET, "verts_norm": ring}
    assert main._shape_area_sf("p1", ann, shape) == 300.0           # 30 x 10 ft at the viewport scale, not 675 at the sheet's
    assert main._shape_perimeter_lf("p1", ann, shape) == 80.0
    assert main._shape_area_sf("p1", ann, {**shape, "verts_norm": [[0.3, 0.5], [0.95, 0.5], [0.95, 0.8]]}) == 0.0   # crosses the box edge

