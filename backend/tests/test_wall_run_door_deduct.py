"""Deduct a door from a pending wall-finish run (live 2026-11-06).

Fictional fixtures. On the hosted app the person said "Deduct the 108 door" on a wall-tile (WT-3) room run; the
assistant answered "The 108 shape carries no opening record and my proposals can't add one", while the 109 run carried
its door from wall_finish_takeoff. revise_proposal now takes `openings`: each mark's size from the door schedule row (or
a stated size with its source), off the run's wall SF, recorded the way wall_finish_takeoff records its openings.
"""
import plan_index
import turn_ledger
from test_agent_shapes import HDR, _read_doc, _seed_annotations, ws  # noqa: F401 - ws is a fixture

SHEET = "plan.pdf#16"
URL = "/api/projects/p1/canvas/agent-shapes/revise"
AGENT = {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False}


def _cells(**cells):
    return {"key": cells.get("NO.", ""), "cells": {k: {"text": v} for k, v in cells.items()}}


GRAPH = {"rooms": [], "tables": [{"sheet": "sched.pdf", "kind": "reference", "title": {"text": "DOOR SCHEDULE"},
                                  "region": [0, 0, 1, 1], "rows": [
    _cells(**{"NO.": "108", "DOOR SIZE W": "3' - 0\"", "DOOR SIZE H": "7' - 0\"", "DOOR MAT.": "WD."}),
    _cells(**{"NO.": "109", "DOOR SIZE W": "3' - 0\"", "DOOR SIZE H": "7' - 0\"", "DOOR MAT.": "WD."})]}]}


def _run(sid, label, computed=None, **extra):
    shape = {"id": sid, "sheet_id": SHEET, "condition_id": "c-wt3", "measure_role": "surface_area", "label": label,
             "height_ft": 8.0, "verts_norm": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2], [0.1, 0.1]],
             "origin": dict(AGENT), **extra}
    if computed:
        shape["computed"] = computed
    return shape


def _seed(root, *shapes):
    doc = _seed_annotations(root, shapes=shapes)
    doc["conditions"].append({"id": "c-wt3", "finish_tag": "WT-3", "trade": "flooring", "labor_class": "wall",
                              "measure_kind": "area"})
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(__import__("json").dumps(doc))


def test_the_108_door_comes_off_its_wall_tile_run_from_the_door_schedule(ws, monkeypatch):  # noqa: F811
    client, root = ws
    monkeypatch.setattr(plan_index, "graph", lambda d: GRAPH)
    _seed(root, _run("shp-108", "108", {"perimeter_lf": 40.0, "wall_sf": 320.0, "openings": [], "openings_sf": 0.0,
                                        "wall_sf_net": 320.0, "area_sf": 320.0}))
    r = client.post(URL, json={"shape_id": "shp-108", "openings": [{"mark": "108"}]}, headers=HDR)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["changed"] == ["openings"]
    assert out["openings"][0] == {"mark": "108", "w_ft": 3.0, "h_ft": 7.0, "sf": 21.0, "source": "door schedule row 108"}
    shape = next(s for s in _read_doc(root)["shapes"] if s["id"] == "shp-108")
    assert shape["computed"]["area_sf"] == 299.0 and shape["computed"]["wall_sf"] == 320.0
    assert shape["origin"]["derived"]["openings_sf"] == 21.0 and shape["origin"]["derived"]["openings"] == ["108"]
    assert shape["origin"]["reviewed"] is False, "it stays pencil for the person's Accept"
    # the same door twice is refused, the run unchanged
    again = client.post(URL, json={"shape_id": "shp-108", "openings": [{"mark": "108"}]}, headers=HDR)
    assert again.status_code == 409 and "already deducted" in again.text
    assert next(s for s in _read_doc(root)["shapes"] if s["id"] == "shp-108")["computed"]["area_sf"] == 299.0


def test_an_unscheduled_opening_needs_its_size_and_source_and_a_floor_shape_is_refused(ws, monkeypatch):  # noqa: F811
    client, root = ws
    monkeypatch.setattr(plan_index, "graph", lambda d: GRAPH)
    floor = {"id": "shp-f", "sheet_id": SHEET, "condition_id": "c1", "measure_role": "floor_area",
             "verts_norm": [[0.5, 0.5], [0.6, 0.5], [0.6, 0.6]], "origin": dict(AGENT)}
    _seed(root, _run("shp-110", "110", {"wall_sf": 200.0, "area_sf": 200.0, "perimeter_lf": 25.0}), floor)
    nope = client.post(URL, json={"shape_id": "shp-110", "openings": [{"mark": "P1"}]}, headers=HDR)
    assert nope.status_code == 422 and "no door or window schedule row sizes P1" in nope.text
    stated = client.post(URL, json={"shape_id": "shp-110", "openings": [
        {"mark": "P1", "w_ft": 4.0, "h_ft": 9.0, "source": "A501 elevation 3: cased opening 4'-0\" x 9'-0\""}]}, headers=HDR)
    assert stated.status_code == 200, stated.text
    shape = next(s for s in _read_doc(root)["shapes"] if s["id"] == "shp-110")
    assert shape["computed"]["openings_sf"] == 32.0 and shape["computed"]["area_sf"] == 168.0   # 4 x min(9, 8 ft run)
    wrong = client.post(URL, json={"shape_id": "shp-110", "openings": [{"mark": "109", "w_ft": 2.5, "h_ft": 7.0}]}, headers=HDR)
    assert wrong.status_code == 422 and "door schedule row 109" in wrong.text
    floor_r = client.post(URL, json={"shape_id": "shp-f", "openings": [{"mark": "108"}]}, headers=HDR)
    assert floor_r.status_code == 422 and "wall-finish run" in floor_r.text


def test_a_run_with_no_computed_yet_is_measured_and_the_ledger_sees_the_deduction(ws, monkeypatch):  # noqa: F811
    client, root = ws
    monkeypatch.setattr(plan_index, "graph", lambda d: GRAPH)
    import sheet_image
    monkeypatch.setattr(sheet_image, "sheet_page_pt", lambda src, sid: (400.0, 400.0, 0))
    _seed(root, _run("shp-108", "108"))
    # 0.4 of the page around = 0.4 x 400 pt x 2 px/pt x 0.05 ft/px = 16 LF, x 8 ft = 128 SF gross
    before = turn_ledger.snapshot_of(_with_measure(root))
    r = client.post(URL, json={"shape_id": "shp-108", "openings": [{"mark": "108"}]}, headers=HDR)
    assert r.status_code == 200, r.text
    shape = next(s for s in _read_doc(root)["shapes"] if s["id"] == "shp-108")
    assert shape["computed"]["wall_sf"] == 128.0 and shape["computed"]["area_sf"] == 107.0
    after = turn_ledger.snapshot_of(_with_measure(root))
    change = [c for c in turn_ledger.diff(before, after) if c["kind"] == "quantity"]
    assert change and change[0]["before"] == 128.0 and change[0]["after"] == 107.0


def _with_measure(root):
    doc = _read_doc(root)
    turn_ledger.measure_from_vertices("p1", doc)
    return doc


def test_the_assistant_tool_carries_openings():
    import agent_tools
    tool = agent_tools.BY_NAME["revise_proposal"]
    assert "openings" in tool["body"] and "openings" in tool["input_schema"]["properties"]
    assert "openings" in tool["input_schema"]["properties"]["revisions"]["items"]["properties"]
    assert "DEDUCT a door" in tool["description"]


# ── an ACCEPTED run: the deduction is a suggested fix the person keeps or dismisses ─────────────────────────────────

CORRECT = "/api/projects/p1/canvas/agent-shapes/correct"
KEPT = {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": True, "accepted_ts": "2026-11-06T00:00:00Z"}


def _grant():
    from test_agent_corrections import human
    r = human().put("/api/projects/p1/canvas/agent-correction-permission", json={"enabled": True})
    assert r.status_code == 200, r.text
    return r.json()["rev"]


def _deduct_kept(client, rev, sid="shp-108", openings=None):
    return client.post(CORRECT, headers=HDR, json={
        "base_rev": rev, "reason": "Deduct the 108 door", "source": "door schedule row 108",
        "changes": [{"shape_id": sid, "openings": openings or [{"mark": "108"}]}]})


def test_the_108_door_comes_off_an_accepted_wall_tile_run_as_a_suggested_fix(ws, monkeypatch):  # noqa: F811
    client, root = ws
    monkeypatch.setattr(plan_index, "graph", lambda d: GRAPH)
    computed = {"perimeter_lf": 40.0, "wall_sf": 320.0, "openings": [], "openings_sf": 0.0, "wall_sf_net": 320.0,
                "area_sf": 320.0}
    _seed(root, _run("shp-108", "108", computed, origin=dict(KEPT)))
    # revise_proposal points an accepted run here
    pending_only = client.post(URL, json={"shape_id": "shp-108", "openings": [{"mark": "108"}]}, headers=HDR)
    assert pending_only.status_code == 409 and "correct_accepted_shapes" in pending_only.text
    # off by default, as every fix to kept takeoff
    off = _deduct_kept(client, _read_doc(root).get("rev") or 0)
    assert off.status_code == 403
    rev = _grant()
    r = _deduct_kept(client, rev)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["pending_review"] is True
    assert out["openings"]["shp-108"][0] == {"mark": "108", "w_ft": 3.0, "h_ft": 7.0, "sf": 21.0,
                                             "source": "door schedule row 108"}
    doc = _read_doc(root)
    kept = next(s for s in doc["shapes"] if s["id"] == "shp-108")
    assert kept["computed"]["area_sf"] == 320.0, "the kept run is unchanged until the person keeps the fix"
    fix = next(s for s in doc["shapes"] if s["id"] == out["suggested"]["shp-108"])
    assert fix["origin"]["reviewed"] is False and fix["origin"]["replaces_shape_id"] == "shp-108"
    assert fix["verts_norm"] == kept["verts_norm"]
    assert fix["computed"]["area_sf"] == 299.0 and fix["computed"]["wall_sf"] == 320.0
    # recorded the way wall_finish_takeoff records openings, so the canvas keeps subtracting it on every recompute
    assert fix["origin"]["derived"]["openings_sf"] == 21.0 and fix["origin"]["derived"]["openings"] == ["108"]
    assert fix["origin"]["agent_correction"]["before"]["computed"]["area_sf"] == 320.0
    assert doc["agent_correction_history"][-1]["event"] == "geometry_correction"
    # a second fix for the same run waits on the first
    again = _deduct_kept(client, doc["rev"])
    assert again.status_code == 409 and "already has a suggested fix" in again.text


def test_an_accepted_floor_cannot_take_an_opening_and_a_deducted_door_is_not_deducted_twice(ws, monkeypatch):  # noqa: F811
    client, root = ws
    monkeypatch.setattr(plan_index, "graph", lambda d: GRAPH)
    floor = {"id": "shp-f", "sheet_id": SHEET, "condition_id": "c1", "measure_role": "floor_area",
             "verts_norm": [[0.5, 0.5], [0.6, 0.5], [0.6, 0.6]], "origin": dict(KEPT)}
    done = _run("shp-109", "109", {"perimeter_lf": 40.0, "wall_sf": 320.0, "area_sf": 299.0, "openings_sf": 21.0,
                                   "openings": [{"mark": "109", "w_ft": 3.0, "h_ft": 7.0, "sf": 21.0, "source": "x"}]},
                origin={**KEPT, "derived": {"openings_sf": 21.0, "openings": ["109"]}})
    _seed(root, floor, done)
    rev = _grant()
    r = _deduct_kept(client, rev, "shp-f")
    assert r.status_code == 422 and "wall-finish run" in r.text
    twice = _deduct_kept(client, rev, "shp-109", [{"mark": "109"}])
    assert twice.status_code == 409 and "already deducted" in twice.text
    assert not any((s.get("origin") or {}).get("replaces_shape_id") for s in _read_doc(root)["shapes"])


def test_the_assistant_correction_tool_carries_openings():
    import agent_tools
    tool = agent_tools.BY_NAME["correct_accepted_shapes"]
    assert "openings" in tool["input_schema"]["properties"]["changes"]["items"]["properties"]
    assert "DEDUCT a door" in tool["description"]
