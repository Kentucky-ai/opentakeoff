"""The Sitework card (open-source PR #671 ported): suites/sitework math and the earthwork_takeoff route.

Pinned here: the PR's own worked example (Indiana DNR Ferdinand culvert, 37 printed stations: 34 match the printed CY
within 1 CY, the 3 that do not are the sheet's own adjustments) and its trench / paving / footing numbers; cut and fill
never netted; a station that does not read, one given twice, a negative area or an impossible trench is refused, never
clamped; a gap longer than max_gap_ft is reported; traced EW-EG / EW-FG lines labelled with their station are measured
on the section's two scales (vertical exaggeration); propose:true writes pending rows the card writes too.
"""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from suites import sitework as sw

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
SHEET = "xs.pdf"
W_PT, H_PT = 600.0, 400.0
FERDINAND = json.loads((Path(__file__).parent / "fixtures" / "earthwork_ferdinand_stations.json").read_text())


# ── math ───────────────────────────────────────────────────────────────────

def test_stations_read_as_printed_and_nothing_else():
    assert sw.parse_station("14+50.00") == 1450 and sw.parse_station("14+50") == 1450 and sw.parse_station("STA 0+00") == 0
    assert sw.parse_station("28+58.50") == 2858.5 and sw.parse_station(1450) == 1450 and sw.parse_station("1450") == 1450
    for bad in ("invalid", "14+150", "", None, -10, "14-50"):
        assert sw.parse_station(bad) is None, bad
    assert sw.format_station(1450) == "14+50.00" and sw.format_station(0) == "0+00.00" and sw.format_station(2858.5) == "28+58.50"
    assert sw.format_station(1499.999) == "15+00.00" and sw.format_station(99.996) == "1+00.00"


def test_ferdinand_culvert_37_stations_34_match_the_printed_cy():
    res = sw.average_end_area(FERDINAND["stations"], FERDINAND["max_gap_ft"])
    assert res["checks"]["total_stations"] == 37 and res["checks"]["matching_stations"] == 34
    assert [r["station"] for r in res["stations"] if r.get("differs")] == ["14+68.50", "15+12.00", "31+50.00"]
    seg = next(s for s in res["segments"] if s["to_station"] == "14+50.00")
    assert seg["cut_cy"] == 9.92 and seg["fill_cy"] == 11.63          # (2.4 + 20.9) / 2 x 23 / 27; (1.5 + 25.8) / 2 x 23 / 27
    t = res["totals"]
    assert t["cut_bcy"] == 397.53 and t["fill_ccy"] == 421.91           # gross, kept apart
    assert t["import_bcy"] == 24.38 or t["import_bcy"] == 24.39         # the balance is a separate line, never the cut or fill
    assert res["checks"]["printed_cut_total_cy"] == 391 and res["checks"]["printed_fill_total_cy"] == 414
    assert [(s["from_station"], s["to_station"]) for s in res["skipped_segments"]] == [("15+25.00", "19+90.00"), ("21+60.00", "28+50.00")]
    rows = {r["row"]: r for r in sw.rows("sections", res)}
    assert rows["cut"]["qty"] == 397.53 and rows["fill"]["qty"] == 421.91 and "export" not in rows and rows["import"]["qty"] > 0


def test_swell_and_shrink_apply_to_their_own_side():
    st = [{"station": "0+00", "cut_sf": 100, "fill_sf": 20}, {"station": "0+54", "cut_sf": 100, "fill_sf": 20}]
    t = sw.average_end_area(st, swell_pct=25, shrink_pct=10)["totals"]
    assert t["cut_bcy"] == 200 and t["fill_ccy"] == 40 and t["fill_bank_bcy"] == 44     # 100 x 54 / 27; fill x 1.10
    assert t["export_bcy"] == 156 and t["export_lcy"] == 195 and t["import_bcy"] == 0   # (200 - 44) x 1.25
    row = {r["row"]: r for r in sw.rows("sections", {"totals": t})}["export"]
    assert row["item"] == "Export excess cut, loose CY" and row["qty"] == 195


def test_bad_stations_are_refused_and_a_gap_is_reported():
    assert sw.average_end_area([{"station": "abc", "cut_sf": 1, "fill_sf": 0}])["errors"]
    assert "twice" in sw.average_end_area([{"station": "1+00", "cut_sf": 1, "fill_sf": 0}, {"station": "100", "cut_sf": 2, "fill_sf": 0}])["errors"][0]
    assert sw.average_end_area([{"station": "1+00", "cut_sf": -1, "fill_sf": 0}])["errors"]
    res = sw.average_end_area([{"station": "10+00.00", "cut_sf": 10, "fill_sf": 5}, {"station": "10+50.00", "cut_sf": 10, "fill_sf": 5},
                               {"station": "20+00.00", "cut_sf": 20, "fill_sf": 10}], max_gap_ft=100)
    assert len(res["segments"]) == 1 and res["skipped_segments"][0]["distance_ft"] == 950
    assert res["skipped_segments"][0]["from_station"] == "10+50.00"


def test_section_area_between_ground_lines_is_exact_at_a_crossing():
    assert sw.section_areas([(0, 10), (20, 10)], [(0, 8), (20, 8)]) == {"cut_sf": 40, "fill_sf": 0, "width_ft": 20, "unpaired_ft": 0}
    # existing flat at 10, proposed rising 8 -> 12: crosses at x = 10, two triangles of 10 SF
    got = sw.section_areas([(0, 10), (20, 10)], [(20, 12), (0, 8)])          # drawn right to left: read left to right
    assert got["cut_sf"] == 10 and got["fill_sf"] == 10
    # only where both lines are drawn; the rest is reported, not extrapolated
    got = sw.section_areas([(-5, 10), (25, 10)], [(0, 8), (20, 8)])
    assert got["cut_sf"] == 40 and got["unpaired_ft"] == 10
    # a vertical step (a headwall) is a step, not a slope
    got = sw.section_areas([(0, 10), (10, 10), (10, 6), (20, 6)], [(0, 8), (20, 8)])
    assert got["cut_sf"] == 20 and got["fill_sf"] == 20
    assert "doubles back" in sw.section_areas([(0, 10), (10, 10), (5, 9)], [(0, 8), (20, 8)])["error"]
    assert "do not overlap" in sw.section_areas([(0, 10), (5, 10)], [(6, 8), (20, 8)])["error"]


def test_printed_scales_read():
    assert sw.parse_scale_ft_per_in("1\"=10'") == 10 and sw.parse_scale_ft_per_in("1 in = 5 ft") == 5
    assert sw.parse_scale_ft_per_in("1/4\" = 1'-0\"") == 4 and sw.parse_scale_ft_per_in("1:120") == 10
    for bad in ("", "abc", "1\"=0'", "0\"=10'", "1:0"):
        assert sw.parse_scale_ft_per_in(bad) is None, bad


def test_trench_slab_and_footing_reproduce_the_pr():
    q = sw.trench_quantities(100, 2, 4, 6, 12, 20)
    assert (q["trench_cy"], q["bedding_cy"], q["pipe_displacement_cy"], q["backfill_cy"], q["spoil_bcy"], q["spoil_lcy"]) == (29.63, 3.7, 2.91, 23.02, 6.61, 7.94)
    assert "wider" in sw.trench_quantities(100, 1, 4, 0, 24)["error"]
    assert "deeper" in sw.trench_quantities(100, 3, 1, 6, 12)["error"]
    p = sw.slab_paving_quantities(2000, 180, 4, 6, 1.4)
    assert (p["surface_sy"], p["paving_cy"], p["subbase_cy"], p["subbase_tons"], p["edge_forms_sfca"]) == (222.22, 24.69, 37.04, 51.85, 60)
    assert "subbase_tons" not in sw.slab_paving_quantities(2000, 180, 4, 6, None)          # no tons/CY: never assumed
    f = sw.footing_quantities(150, 1.5, 3)
    assert f["forms_sfca"] == 900 and f["concrete_cy"] == 25 and f["excavation_cy"] == 25 and f["backfill_cy"] == 0
    f = sw.footing_quantities(150, 1.5, 3, working_space_ft=1, excavation_depth_ft=4)
    assert f["excavation_cy"] == 77.78 and f["backfill_cy"] == 52.78               # 150 x 3.5 x 4 / 27
    assert "shallower" in sw.footing_quantities(150, 1.5, 3, excavation_depth_ft=2)["error"]


def test_feeders_are_the_section_lines_only():
    assert sw.is_feeder({"finish_tag": "EW-EG"}) and sw.is_feeder({"finish_tag": "ew-fg", "trade": "sitework"})
    assert not sw.is_feeder({"finish_tag": "EW-CUT"}) and not sw.is_feeder({"finish_tag": "EW-EG", "trade": "electrical"})


# ── the route ──────────────────────────────────────────────────────────────

def _write(tmp, conditions, shapes, sheet=None):
    doc = {"schema": "spline.takeoff_canvas.v1", "project_id": "p1", "sheets": [sheet or {"sheet_id": SHEET, "units_per_px": 0.05}],
           "conditions": conditions, "shapes": shapes}
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))


def _cond(tmp, cid):
    return next(c for c in json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())["conditions"] if c["id"] == cid)


@pytest.fixture
def ws(tmp_path, monkeypatch):
    import pdf_fixtures as pymupdf
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1" / "source").mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional Mill Creek Culvert"}))
    doc = pymupdf.open()
    doc.new_page(width=W_PT, height=H_PT)
    doc.save(tmp_path / "p1" / "source" / SHEET)
    c = TestClient(main.app)
    c.cookies.clear()
    return c, tmp_path


def _post(client, body):
    return client.post("/api/projects/p1/canvas/earthwork-takeoff", json=body, headers=HDR)


CONDS = [{"id": "cut", "finish_tag": "EW-CUT", "trade": "sitework", "measure_kind": "volume", "unit": "cy"},
         {"id": "eg", "finish_tag": "EW-EG", "trade": "sitework", "measure_kind": "linear"},
         {"id": "fg", "finish_tag": "EW-FG", "trade": "sitework", "measure_kind": "linear"},
         {"id": "tr", "finish_tag": "TR-SEWER", "trade": "sitework", "measure_kind": "linear"},
         {"id": "pv", "finish_tag": "PV-ASPHALT", "trade": "sitework", "measure_kind": "area"}]
H_FT_PER_IN, V_FT_PER_IN = 10.0, 5.0      # a cross-section sheet printed 1" = 10' across, 1" = 5' up (2x exaggeration)


def _line(pts_ft):
    """(x_ft, elevation_ft) on the section's scales -> the sheet's normalized frame (y down, 144 baseline px per inch)."""
    return [[0.1 + x / H_FT_PER_IN * 144 / (W_PT * 2), 0.9 - (e - 90) / V_FT_PER_IN * 144 / (H_PT * 2)] for x, e in pts_ft]


def _traced(station, eg, fg):
    return [{"id": f"eg{station}", "condition_id": "eg", "measure_role": "linear", "sheet_id": SHEET, "label": station, "verts_norm": _line(eg)},
            {"id": f"fg{station}", "condition_id": "fg", "measure_role": "linear", "sheet_id": SHEET, "label": station, "verts_norm": _line(fg)}]


def test_typed_stations_figure_and_propose_pending_rows_the_card_writes(ws):
    client, tmp = ws
    _write(tmp, CONDS, [])
    st = FERDINAND["stations"]
    out = _post(client, {"condition": "EW-CUT", "stations": st, "max_gap_ft": 60}).json()
    assert out["mode"] == "sections" and out["quantities"]["totals"]["cut_bcy"] == 397.53 and out["status"] == "report_only"
    assert out["quantities"]["checks"]["matching_stations"] == 34
    assert any(n["what"] == "station gap" for n in out["needs_you"])        # the two long gaps are said, not hidden
    out = _post(client, {"condition": "EW-CUT", "stations": st, "max_gap_ft": 60, "shrink_pct": 10, "propose": True}).json()
    rows = {r["source"]["row"]: r for r in _cond(tmp, "cut")["buildup"]}
    assert set(rows) == {"cut", "fill", "import"} and rows["cut"]["manual_qty"] == 397.53 and rows["fill"]["manual_qty"] == 421.91
    assert {r["source"]["suite"] for r in rows.values()} == {"sitework"} and {r["source"]["tool"] for r in rows.values()} == {"earthwork_takeoff"}
    assert all(r["origin"]["reviewed"] is False for r in rows.values())
    _post(client, {"condition": "EW-CUT", "stations": st, "max_gap_ft": 60, "shrink_pct": 10, "propose": True})
    assert len(_cond(tmp, "cut")["buildup"]) == 3                             # a re-run never duplicates


def test_the_cards_station_table_is_read_when_the_call_names_none(ws):
    client, tmp = ws
    cut = dict(CONDS[0], trade_inputs={"stations": [{"station": "0+00", "cut_sf": "100", "fill_sf": "20"}, {"station": "0+54", "cut_sf": "100", "fill_sf": "20"},
                                                      {"station": "", "cut_sf": "", "fill_sf": ""}], "swell_pct": "25", "shrink_pct": "10"})
    _write(tmp, [cut, *CONDS[1:]], [])
    t = _post(client, {"condition": "EW-CUT"}).json()["quantities"]["totals"]
    assert (t["cut_bcy"], t["fill_ccy"], t["export_lcy"]) == (200, 40, 195)
    bad = dict(CONDS[0], trade_inputs={"stations": [{"station": "0+00", "cut_sf": "100", "fill_sf": ""}, {"station": "0+54", "cut_sf": "1", "fill_sf": "0"}]})
    _write(tmp, [bad, *CONDS[1:]], [])
    out = _post(client, {"condition": "EW-CUT", "propose": True}).json()
    assert out["status"] == "needs_input" and out["needs_you"][0]["what"] == "end areas" and "buildup" not in _cond(tmp, "cut")


def test_traced_ground_lines_are_measured_on_the_sections_two_scales(ws):
    client, tmp = ws
    shapes = (_traced("0+00", [(0, 100), (20, 100)], [(0, 98), (20, 98)])              # 40 SF cut
              + _traced("0+50", [(0, 100), (20, 100)], [(0, 98), (20, 102)]))           # 10 SF cut, 10 SF fill
    _write(tmp, CONDS, shapes)
    out = _post(client, {"condition": "EW-CUT", "h_scale": "1\"=10'", "v_scale": "1\"=5'"}).json()
    traced = {s["station"]: s for s in out["sources"]["traced_stations"]}
    assert traced["0+00"]["cut_sf"] == 40 and traced["0+00"]["fill_sf"] == 0 and traced["0+50"]["cut_sf"] == 10 and traced["0+50"]["fill_sf"] == 10
    t = out["quantities"]["totals"]
    assert t["cut_bcy"] == 46.3 and t["fill_ccy"] == 9.26                    # (40 + 10) / 2 x 50 / 27; (0 + 10) / 2 x 50 / 27
    # the same lines read at ONE scale (the vertical taken as the horizontal) are a different, wrong number: the scales matter
    same = _post(client, {"condition": "EW-CUT", "h_scale": "1\"=10'", "v_scale": "1\"=10'"}).json()["quantities"]["totals"]
    assert same["cut_bcy"] == 92.59
    # a bad scale, one scale only, a missing line, an unlabelled line: nothing figured, each named
    out = _post(client, {"condition": "EW-CUT", "h_scale": "1\"=10'", "v_scale": "five"}).json()
    assert out["status"] == "needs_input" and out["needs_you"][0]["what"] == "section scales"
    assert _post(client, {"condition": "EW-CUT", "h_scale": "1\"=10'", "v_scale": ""}).json()["status"] == "needs_input"
    _write(tmp, CONDS, shapes[:3])
    out = _post(client, {"condition": "EW-CUT", "h_scale": "1\"=10'", "v_scale": "1\"=5'"}).json()
    assert out["status"] == "needs_input" and "0+50" in out["needs_you"][0]["why"]
    _write(tmp, CONDS, [dict(shapes[0], label=None), *shapes[1:]])
    assert _post(client, {"condition": "EW-CUT", "h_scale": "1\"=10'", "v_scale": "1\"=5'"}).json()["needs_you"][0]["what"] == "station label"
    # a typed station that is also traced is given twice: refused
    _write(tmp, CONDS, shapes)
    out = _post(client, {"condition": "EW-CUT", "h_scale": "1\"=10'", "v_scale": "1\"=5'", "stations": [{"station": "0+50", "cut_sf": 1, "fill_sf": 1}]}).json()
    assert out["status"] == "needs_input" and "twice" in out["needs_you"][0]["why"]


def test_traced_lines_without_typed_scales_use_the_sheets_axis_scales_or_say_there_is_none(ws):
    client, tmp = ws
    shapes = _traced("0+00", [(0, 100), (20, 100)], [(0, 98), (20, 98)]) + _traced("0+50", [(0, 100), (20, 100)], [(0, 98), (20, 98)])
    axes = {"schema_version": "opentakeoff.calibration_axes.v1", "units_per_px_x": H_FT_PER_IN / 144, "units_per_px_y": V_FT_PER_IN / 144, "confirmed": True}
    _write(tmp, CONDS, shapes, {"sheet_id": SHEET, "units_per_px": H_FT_PER_IN / 144, "calibration_axes": axes})
    out = _post(client, {"condition": "EW-CUT"}).json()
    assert out["quantities"]["totals"]["cut_bcy"] == 74.07 and {s["scale"] for s in out["sources"]["traced_stations"]} == {"axes"}
    _write(tmp, CONDS, shapes, {"sheet_id": SHEET})
    out = _post(client, {"condition": "EW-CUT"}).json()
    assert out["status"] == "needs_input" and "no scale" in out["needs_you"][0]["why"]


def test_trench_and_paving_modes_read_the_conditions_runs_and_areas(ws):
    client, tmp = ws
    shapes = [{"id": "t1", "condition_id": "tr", "measure_role": "linear", "computed": {"perimeter_lf": 100}},
              {"id": "p1", "condition_id": "pv", "measure_role": "floor_area", "computed": {"area_sf": 2000, "perimeter_lf": 180}}]
    _write(tmp, CONDS, shapes)
    out = _post(client, {"condition": "TR-SEWER", "width_ft": 2, "depth_ft": 4, "bedding_in": 6, "pipe_od_in": 12, "swell_pct": 20, "propose": True}).json()
    assert out["mode"] == "trench" and out["quantities"]["backfill_cy"] == 23.02
    rows = {r["source"]["row"]: r for r in _cond(tmp, "tr")["buildup"]}
    assert rows["spoil"]["item"] == "Excess spoil, loose CY" and rows["spoil"]["manual_qty"] == 7.94
    assert _cond(tmp, "tr")["trade_inputs"]["tr_width_ft"] == 2                # the card reads back what the tool used
    assert _post(client, {"condition": "TR-SEWER", "width_ft": 1, "depth_ft": 4, "pipe_od_in": 24}).json()["status"] == "needs_input"
    out = _post(client, {"condition": "PV-ASPHALT", "thickness_in": 4, "base_thickness_in": 6}).json()
    assert out["mode"] == "slab_paving" and out["quantities"]["paving_cy"] == 24.69 and "subbase_tons" not in out["quantities"]
    assert any(n["what"] == "tons per CY" for n in out["needs_you"])


def test_a_card_station_that_does_not_read_is_named_not_dropped(ws):
    client, tmp = ws
    rows = [{"station": "0+00", "cut_sf": "x", "fill_sf": "0"}, {"station": "0+50", "cut_sf": "1", "fill_sf": "0"},
            {"station": "1+00", "cut_sf": "1", "fill_sf": "0"}]
    _write(tmp, [dict(CONDS[0], trade_inputs={"stations": rows}), *CONDS[1:]], [])
    out = _post(client, {"condition": "EW-CUT", "propose": True}).json()
    assert out["status"] == "needs_input" and "'x' is not a number" in out["needs_you"][0]["why"]
    assert "buildup" not in _cond(tmp, "cut")
    rows[0]["printed_cut_cy"] = "-3"
    rows[0]["cut_sf"] = "1"
    _write(tmp, [dict(CONDS[0], trade_inputs={"stations": rows}), *CONDS[1:]], [])
    assert "below 0" in _post(client, {"condition": "EW-CUT"}).json()["needs_you"][0]["why"]
