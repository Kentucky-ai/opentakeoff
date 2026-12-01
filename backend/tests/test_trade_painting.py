"""Regressions from the painting-contractor trade check (2026-11-21), each one something a painter saw in the app."""
import costbook


def test_a_labor_dollar_column_alone_is_the_labor_price():
    # a painter's labor sheet: Task | Labor $ | Per — the price column was dropped as a "bare Labor" name column
    data = b"Task,Labor $,Per\nPaint walls 2 coats,0.55,SF\nPaint door and frame,48.00,EA\n"
    first = costbook.preview("items", data, "paint_labor.csv")
    assert first["suggested_mapping"].get("labor_cost") == "Labor $"
    staged = costbook.preview("items", data, "paint_labor.csv", mapping=first["suggested_mapping"])
    got = {c["after"]["name"]: c["after"] for c in staged["diff"]}
    assert (got["Paint walls 2 coats"]["category"], got["Paint walls 2 coats"]["unit"], got["Paint walls 2 coats"]["unit_cost"]) == ("labor", "sf", 0.55)
    assert got["Paint door and frame"]["unit_cost"] == 48.0


def test_a_bare_labor_column_alone_is_still_not_a_price():
    data = b"Item,Labor,Unit,Price\nWall paint,Painter,SF,0.28\n"
    first = costbook.preview("items", data, "paint.csv")
    assert "labor_cost" not in first["suggested_mapping"]


def test_an_open_double_count_is_not_named_as_if_there_were_none():
    # the proposal's internal-draft banner prints "Open items: <label>"; it said "Open items: No possible double
    # counts." while the canvas showed 3 of them
    from types import SimpleNamespace
    import proposal_export
    import readiness
    result = readiness.compute(SimpleNamespace(estimate_lines=[], scope_items=[]), {},
                               {"double_counts": {"open": 3, "by_unit": {"SF": 343.0}, "examples": ["BC-WL-EG on p.1"]}})
    check = next(c for c in result["checks"] if c["key"] == "double_counts")
    assert check["status"] == "warn" and not check["label"].lower().startswith("no ")
    banner = proposal_export._internal_banner({"gate_blockers": [{**check, "severity": "block"}]}).text
    assert "No possible double counts" not in banner and "double counts" in banner


def test_the_estimate_export_prints_a_sell_unit_price_to_four_places():
    # the Estimate CSV/XLSX printed "0.3360007639419404" for a $0.28 eggshell at a 20 % markup
    import takeoff_export
    rows = takeoff_export.estimate_rows({"prices": "bid", "currency": "USD", "totals": {}, "lines": [
        {"finish_tag": "PT-2", "trade": "paint", "item": "Interior latex eggshell", "cost_category": "material", "qty": 2094.4,
         "unit": "sf", "waste_pct": 0.1, "unit_price": 0.3360007639419404, "extended": 703.72}]})
    assert rows[1][7] == 0.336 and rows[1][8] == 703.72


def _wall(sid, cid, verts, h=9.0, ppf=13.5, w=1224.0, ht=792.0):
    """A wall-surface run in page points (top-left origin) on a 1224 × 792 sheet at 13.5 pt per foot."""
    import math
    lf = sum(math.dist(verts[i], verts[i + 1]) for i in range(len(verts) - 1)) / ppf
    return {"id": sid, "sheet_id": "A.pdf", "condition_id": cid, "measure_role": "surface_area",
            "verts_norm": [[x / w, y / ht] for x, y in verts], "computed": {"area_sf": lf * h, "perimeter_lf": lf}}


def test_two_rooms_sharing_a_wall_overlap_by_exactly_that_wall():
    # restroom 106 and sterilization 107 traced as closed loops of one epoxy condition share the 184-pt wall at x=560:
    # 13.63 LF × 9 ft = 122.67 SF. The guard said 132 SF (each perpendicular wall poked into the tolerance band).
    import overlap_guard
    cond = {"id": "ep", "finish_tag": "BC-WL-EP", "trade": "paint"}
    a = _wall("s106", "ep", [(360, 336), (360, 520), (560, 520), (560, 336), (360, 336)])
    b = _wall("s107", "ep", [(560, 336), (560, 520), (760, 520), (760, 336), (560, 336)])
    pairs = overlap_guard.find_overlaps([a, b], [cond], {"A.pdf": {"aspect": 1224 / 792}})
    assert len(pairs) == 1
    assert pairs[0]["quantities"] == {"s106": 122.67, "s107": 122.67} and pairs[0]["quantity"] == 122.67


def test_two_wall_finish_conditions_on_one_wall_line_are_two_faces_not_a_double_count():
    import overlap_guard
    eg = {"id": "eg", "finish_tag": "PT-1", "trade": "paint", "assembly_id": "list:eggshell"}
    p2 = {"id": "p2", "finish_tag": "PT-2", "trade": "paint", "assembly_id": "list:eggshell"}
    a = _wall("w1", "eg", [(360, 336), (560, 336)])
    b = _wall("w2", "p2", [(360, 336), (560, 336)])
    assert overlap_guard.find_overlaps([a, b], [eg, p2], {"A.pdf": {"aspect": 1224 / 792}}) == []
    c = _wall("w3", "eg", [(360, 336), (560, 336)])
    assert len(overlap_guard.find_overlaps([a, c], [eg], {"A.pdf": {"aspect": 1224 / 792}})) == 1, "the same condition twice still is"


def test_the_basis_markups_were_typed_in_is_kept():
    # a 20 % markup was saved as a 16.666667 % margin and the Markups sheet reopened saying "16.67 % margin"
    import settings
    settings.update_settings(markup_basis="markup", default_material_margin_pct=16.666667)
    got = settings.get_settings()
    assert got["markup_basis"] == "markup" and got["default_material_margin_pct"] == 16.666667
    settings.update_settings(markup_basis="on cost")            # not a basis: not saved
    assert settings.get_settings()["markup_basis"] == "markup"


def test_lookup_mark_sees_the_canvas_conditions_for_its_tag(tmp_path, monkeypatch):
    # live 2026-11-21: the canvas held PT-1 with two runs on A105; the assistant's lookup_mark said "PT-1 has no takeoff
    # conditions" and could not file a proposal under it
    import json as _json
    from project_record import answers
    pdir = tmp_path / "p1"
    (pdir / "takeoff_canvas").mkdir(parents=True)
    (pdir / "takeoff_canvas" / "annotations.json").write_text(_json.dumps({
        "conditions": [{"id": "c1", "finish_tag": "PT-1", "trade": "paint", "multiplier": 1},
                       {"id": "c2", "finish_tag": "PT-2", "trade": "paint"}],
        "shapes": [{"condition_id": "c1", "measure_role": "surface_area", "computed": {"area_sf": 500.0}},
                   {"condition_id": "c1", "measure_role": "surface_area", "computed": {"area_sf": 496.71}},
                   {"condition_id": "c2", "measure_role": "surface_area", "computed": {"area_sf": 10.0}}]}))
    got = answers.canvas_conditions("p1", pdir, ["PT 1"])
    assert [(c["condition"], c["condition_id"], c["shapes"]) for c in got] == [("PT-1", "c1", 2)]
    assert got[0]["quantities"] == [{"value": 996.71, "unit": "SF wall", "status": "measured"}]
    assert answers.canvas_conditions("p1", pdir, ["EP-1"]) == []
    import inspect
    assert "canvas_conditions(project_id, project_dir" in inspect.getsource(answers.lookup_mark)


def test_no_rooms_without_a_floor_model_points_at_tools_that_exist(monkeypatch):
    # live 2026-11-21: "run floor_takeoff first" while floor_takeoff was not offered (no floor model on the stack)
    import floor_model
    import main
    monkeypatch.setattr(main, "_elevation_sheets", lambda pid: [])
    monkeypatch.setattr(floor_model, "available", lambda *a, **k: False)
    got = main._wall_finish_no_rooms("p1", "set.pdf#12")["next"]
    assert "run floor_takeoff first" not in got and "trace_room" in got and "propose_candidates" in got
    monkeypatch.setattr(floor_model, "available", lambda *a, **k: True)
    assert "run floor_takeoff first" in main._wall_finish_no_rooms("p1", "set.pdf#12")["next"]


def test_a_missing_package_is_named_not_called_a_server_fault():
    from types import SimpleNamespace
    import main
    gone = SimpleNamespace(stderr="Error [ERR_MODULE_NOT_FOUND]: Cannot find package '@turf/helpers'")
    assert "npm ci" in main._quantity_failure_reason(gone) and "JavaScript packages" in main._quantity_failure_reason(gone)
    assert main._quantity_failure_reason(SimpleNamespace(stderr="boom")) == "quantity verification failed; nothing proposed"
    assert main._quantity_failure_reason(None) == "quantity verification failed; nothing proposed"
