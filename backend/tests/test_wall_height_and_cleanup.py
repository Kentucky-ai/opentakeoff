"""Live new-user run 2026-11-06 (DeepSeek), fictional fixtures: a stated wall height ignored, a wall-finish pass that
re-ran every finish when one was asked, rooms the assistant could not remove, a 0-perimeter run, and a finish already
measured on the elevations run round the room again."""
import json

import plan_index
import turn_ledger
from test_agent_shapes import HDR, _read_doc, _seed_annotations, ws  # noqa: F401 - ws is a fixture

SHEET = "plan.pdf#16"
WALLS = "/api/projects/p1/canvas/wall-finish-takeoff"
REVISE = "/api/projects/p1/canvas/agent-shapes/revise"
WITHDRAW = "/api/projects/p1/canvas/agent-shapes/withdraw"
AGENT = {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False}


def _room(sid, label, x, perim=40.0):
    return {"id": sid, "sheet_id": SHEET, "condition_id": "c1", "measure_role": "floor_area", "label": label,
            "verts_norm": [[x, 0.1], [x + 0.1, 0.1], [x + 0.1, 0.2], [x, 0.2]],
            "computed": {"area_sf": 100.0, "perimeter_lf": perim}}


def _row(key, name, walls, height="REFER TO RCP", **more):
    return {"key": key, "cells": {"ROOM NAME": {"text": name}, "WALLS": {"text": walls},
                                  "CLG. HT. A.F.F.": {"text": height}, **{k: {"text": v} for k, v in more.items()}}}


# A601-like schedule: restrooms 108/109 WT-3 + PT-1, kitchen 110 FRP-1 + WC-1; no heights ("REFER TO RCP")
GRAPH = {"rooms": [], "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
    _row("108", "MEN", "WT-3 / PT-1"), _row("109", "WOMEN", "WT-3 / PT-1"), _row("110", "KITCHEN", "FRP-1 / WC-1"),
    _row("104", "WALK-IN COOLER", "BY OTHERS", FLOOR="BY OTHERS"), _row("105", "FREEZER", "N.I.C.", FLOOR="N.I.C.")]}]}
ROOMS = [_room("shp-108", "108", 0.1), _room("shp-109", "109", 0.3), _room("shp-110", "110", 0.5)]


def _seed(root, monkeypatch, shapes=ROOMS):
    _seed_annotations(root, shapes=list(shapes))
    monkeypatch.setattr(plan_index, "graph", lambda d: GRAPH)


def _runs(root, tag=None):
    doc = _read_doc(root)
    tags = {c["id"]: c.get("finish_tag") for c in doc["conditions"]}
    return [dict(s, _tag=tags.get(s["condition_id"])) for s in doc["shapes"] if s["measure_role"] == "surface_area"
            and (tag is None or tags.get(s["condition_id"]) == tag)]


# ── 1. a stated height ─────────────────────────────────────────────────────────────────────────────────────────────

def test_a_height_the_person_states_is_used_over_the_default_and_recorded(ws, monkeypatch):  # noqa: F811
    client, root = ws
    _seed(root, monkeypatch)
    out = client.post(WALLS, headers=HDR, json={"sheet_id": SHEET, "only_codes": ["WT-3"], "stated_heights": [
        {"height_ft": 7.5, "codes": ["WT-3"], "rooms": ["108", "109"], "quote": "all walls 7'-6\" high"}]}).json()
    assert out["proposed_count"] == 2 and out["wall_sf_by_finish"] == {"WT-3": 600.0}, out    # 2 x 40 LF x 7.5
    runs = _runs(root)
    assert {r["_tag"] for r in runs} == {"WT-3"}, "only the asked finish"
    assert all(r["height_ft"] == 7.5 and r["origin"]["height_source"].startswith("stated by the person") for r in runs)
    assert any(n.get("stated_by_person") for n in out["needs_you"])
    assert not any(c["finish_tag"] in ("PT-1", "FRP-1", "WC-1") for c in _read_doc(root)["conditions"]), \
        "no conditions for finishes nobody asked about"


def test_a_pending_runs_height_is_revised_in_place_and_the_ledger_sees_it(ws, monkeypatch):  # noqa: F811
    client, root = ws
    _seed(root, monkeypatch)
    client.post(WALLS, headers=HDR, json={"sheet_id": SHEET, "only_codes": ["WT-3"]}).raise_for_status()
    run = _runs(root, "WT-3")[0]
    assert run["height_ft"] == 9.0, "the allowance where the schedule says REFER TO RCP"
    before = turn_ledger.snapshot_of(_read_doc(root))
    r = client.post(REVISE, headers=HDR, json={"shape_id": run["id"], "height_ft": 7.5,
                                               "height_source": "stated by the person: all walls 7'-6\""})
    assert r.status_code == 200, r.text
    assert r.json()["height_ft"]["after"] == 7.5 and r.json()["height_ft"]["before"] == 9.0
    shape = next(s for s in _read_doc(root)["shapes"] if s["id"] == run["id"])
    assert shape["height_ft"] == 7.5 and shape["computed"]["area_sf"] == 300.0 and shape["computed"]["wall_sf"] == 300.0
    assert shape["origin"]["height_history"][-1]["from_ft"] == 9.0 and shape["origin"]["reviewed"] is False
    change = [c for c in turn_ledger.diff(before, turn_ledger.snapshot_of(_read_doc(root))) if c["kind"] == "quantity"]
    assert change and change[0]["before"] == 720.0 and change[0]["after"] == 660.0   # one of the two runs
    # a floor shape has no wall height
    bad = client.post(REVISE, headers=HDR, json={"shape_id": "shp-108", "height_ft": 7.5})
    assert bad.status_code in (403, 422)


def test_a_door_in_the_run_is_deducted_at_the_new_height(ws, monkeypatch):  # noqa: F811
    client, root = ws
    shape = {"id": "shp-run", "sheet_id": SHEET, "condition_id": "c1", "measure_role": "surface_area", "label": "108",
             "height_ft": 9.0, "verts_norm": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2], [0.1, 0.1]],
             "origin": {**AGENT, "derived": {"openings_sf": 30.0, "openings": ["108"]}},
             "computed": {"perimeter_lf": 40.0, "wall_sf": 360.0, "openings_sf": 30.0, "wall_sf_net": 330.0,
                          "area_sf": 330.0, "openings": [{"mark": "108", "kind": "door", "w_ft": 3.0, "h_ft": 10.0,
                                                          "sf": 30.0, "source": "door schedule row 108"}]}}
    _seed_annotations(root, shapes=[shape])
    r = client.post(REVISE, headers=HDR, json={"revisions": [{"shape_id": "shp-run", "height_ft": 7.5}]})
    assert r.status_code == 200, r.text
    s = _read_doc(root)["shapes"][0]
    # the 10 ft door stops at the new 7.5 ft run: 3 x 7.5 off 300
    assert s["computed"]["wall_sf"] == 300.0 and s["computed"]["openings_sf"] == 22.5 and s["computed"]["area_sf"] == 277.5
    assert s["origin"]["derived"]["openings_sf"] == 22.5


def test_an_accepted_run_gets_its_new_height_as_a_suggested_fix(ws, monkeypatch):  # noqa: F811
    from test_wall_run_door_deduct import _grant
    client, root = ws
    kept = {"id": "shp-kept", "sheet_id": SHEET, "condition_id": "c1", "measure_role": "surface_area", "label": "109",
            "height_ft": 9.0, "verts_norm": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2], [0.1, 0.1]],
            "origin": {**AGENT, "reviewed": True},
            "computed": {"perimeter_lf": 40.0, "wall_sf": 360.0, "openings": [], "openings_sf": 0.0, "wall_sf_net": 360.0,
                         "area_sf": 360.0}}
    _seed_annotations(root, shapes=[kept])
    rev = _grant()
    r = client.post("/api/projects/p1/canvas/agent-shapes/correct", headers=HDR, json={
        "base_rev": rev, "reason": "the person said all walls 7'-6\"", "source": "stated by the person",
        "changes": [{"shape_id": "shp-kept", "height_ft": 7.5}]})
    assert r.status_code == 200, r.text
    doc = _read_doc(root)
    fix = next(s for s in doc["shapes"] if s["id"] == r.json()["suggested"]["shp-kept"])
    assert fix["height_ft"] == 7.5 and fix["computed"]["area_sf"] == 300.0 and fix["origin"]["replaces_shape_id"] == "shp-kept"
    assert fix["origin"]["height_source"] == "stated by the person"
    assert next(s for s in doc["shapes"] if s["id"] == "shp-kept")["computed"]["area_sf"] == 360.0


# ── 2. scoped to the ask, never twice ──────────────────────────────────────────────────────────────────────────────

def test_a_rerun_never_doubles_a_room_and_finish_even_after_a_retrace(ws, monkeypatch):  # noqa: F811
    client, root = ws
    _seed(root, monkeypatch)
    first = client.post(WALLS, headers=HDR, json={"sheet_id": SHEET}).json()
    assert first["proposed_count"] == 6       # WT-3, PT-1 x 108/109; FRP-1, WC-1 x 110
    # the kitchen re-traced (a new floor shape, another label) and the whole pass asked again
    doc = _read_doc(root)
    doc["shapes"] = [s for s in doc["shapes"] if s["id"] != "shp-110"] + [
        {**_room("shp-110b", "110 KITCHEN", 0.5), "verts_norm": [[0.5, 0.1], [0.61, 0.1], [0.61, 0.2], [0.5, 0.2]]}]
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    again = client.post(WALLS, headers=HDR, json={"sheet_id": SHEET}).json()
    assert again["proposed_count"] == 0 and again["status"] == "already_placed", again
    assert {r["code"] for r in again["already_on_canvas"]} == {"WT-3", "PT-1", "FRP-1", "WC-1"}
    assert len(_runs(root)) == 6
    # a stated height for a run already pending revises it in place, never a second run
    st = client.post(WALLS, headers=HDR, json={"sheet_id": SHEET, "stated_heights": [
        {"height_ft": 7.5, "codes": ["WT-3"], "rooms": ["108", "109"]}]}).json()
    assert st["status"] == "revised" and len(st["revised_in_place"]) == 2 and st["proposed_count"] == 0
    wt3 = _runs(root, "WT-3")
    assert len(wt3) == 2 and all(r["height_ft"] == 7.5 and r["computed"]["area_sf"] == 300.0 for r in wt3)
    assert len(_runs(root)) == 6


def test_a_room_with_no_stored_perimeter_is_measured_from_its_ring_never_0_sf(ws, monkeypatch):  # noqa: F811
    import sheet_image
    client, root = ws
    room = {**_room("shp-108", "108", 0.1)}
    room.pop("computed")
    _seed(root, monkeypatch, [room])
    monkeypatch.setattr(sheet_image, "sheet_page_pt", lambda src, sid: (400.0, 400.0, 0))
    # 0.4 of the page around = 0.4 x 400 pt x 2 px/pt x 0.05 ft/px = 16 LF
    out = client.post(WALLS, headers=HDR, json={"sheet_id": SHEET, "only_codes": ["WT-3"]}).json()
    run = _runs(root, "WT-3")[0]
    assert run["computed"]["perimeter_lf"] == 16.0 and run["computed"]["area_sf"] == 144.0, out
    # no scale: nothing is written at 0 SF, said
    monkeypatch.setattr(sheet_image, "sheet_page_pt", lambda src, sid: (_ for _ in ()).throw(FileNotFoundError()))
    _seed(root, monkeypatch, [room])
    none = client.post(WALLS, headers=HDR, json={"sheet_id": SHEET, "only_codes": ["WT-3"]}).json()
    assert none["proposed_count"] == 0 and not _runs(root)
    assert any("no measured perimeter" in n["why"] for n in none["needs_you"])


def test_a_finish_measured_on_the_elevations_is_not_run_round_the_room_again(ws, monkeypatch):  # noqa: F811
    client, root = ws
    _seed(root, monkeypatch)
    doc = _read_doc(root)
    doc["conditions"].append({"id": "c-wt3", "finish_tag": "WT-3", "measure_kind": "area"})
    doc["shapes"].append({"id": "shp-elev", "sheet_id": "elev.pdf#1", "condition_id": "c-wt3",
                          "measure_role": "surface_area", "label": "108 MEN - north", "height_ft": 4.0,
                          "verts_norm": [[0.1, 0.5], [0.3, 0.5]], "origin": {**AGENT, "elevation": {"sf": 48.0,
                                                                                                       "view": "MEN 108"}}})
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    out = client.post(WALLS, headers=HDR, json={"sheet_id": SHEET, "only_codes": ["WT-3"]}).json()
    rooms = {r["label"] for r in _runs(root, "WT-3") if r["id"] != "shp-elev"}
    assert rooms == set(), "faces naming no other room: the code is left to the elevations in every room unless named"
    assert {r["room"] for r in out["measured_on_elevations"]} == {"108", "109"}
    assert next(r for r in out["measured_on_elevations"] if r["room"] == "108")["tied_to_room"] is True
    # named rooms: 109 is run (no face names it), 108 is not (its face is on the elevation)
    named = client.post(WALLS, headers=HDR, json={"sheet_id": SHEET, "stated_heights": [
        {"height_ft": 7.5, "codes": ["WT-3"], "rooms": ["108", "109"]}]}).json()
    assert {r["label"] for r in _runs(root, "WT-3") if r["id"] != "shp-elev"} == {"109"}, named


# ── 3. rooms the assistant can remove, with a reason the server checks ─────────────────────────────────────────────

def _model_room(sid, label, verts, sf):
    return {"id": sid, "sheet_id": SHEET, "condition_id": "c1", "measure_role": "floor_area", "label": label,
            "verts_norm": verts, "computed": {"area_sf": sf}, "origin": {**AGENT, "candidate_id": f"cand-{sid}"}}


def _seed_model(root, monkeypatch, shapes, graph=None):
    import main
    doc = _seed_annotations(root, shapes=shapes)
    doc["_agent_candidates"] = {f"cand-{s['id']}": {"kind": "floor_model"} for s in shapes
                                if s["origin"].get("candidate_id")}
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    monkeypatch.setattr(plan_index, "graph", lambda d: graph or {"rooms": [], "tables": []})
    monkeypatch.setattr(main, "_floor_review", lambda pid, sheet: {"flags": [], "actionable": 0, "totals": {}})


def test_a_sliver_the_assistant_retraced_bigger_can_be_withdrawn(ws, monkeypatch):  # noqa: F811
    client, root = ws
    # two thirds inside the re-trace: not the 90% that lets a covered room go without a reason
    sliver = _model_room("shp-sliver", "102 DRIVE THRU", [[0.36, 0.40], [0.42, 0.40], [0.42, 0.45], [0.36, 0.45]], 57.71)
    retrace = {**_model_room("shp-new", "102 DRIVE THRU", [[0.38, 0.38], [0.55, 0.38], [0.55, 0.55], [0.38, 0.55]], 511.0)}
    retrace["origin"] = dict(AGENT)                                  # the agent's own trace, not a model room
    other = _model_room("shp-103", "103 OFFICE", [[0.7, 0.7], [0.8, 0.7], [0.8, 0.8], [0.7, 0.8]], 100.0)
    _seed_model(root, monkeypatch, [sliver, retrace, other])
    w = client.post(WITHDRAW, headers=HDR, json={"shape_ids": ["shp-sliver", "shp-103"],
                                                 "reason": "re-traced the drive thru bigger; 103 is a duplicate"}).json()
    assert w["results"]["shp-sliver"] == "withdrawn", w
    assert "re-traced as shp-new" in w["model_rooms_withdrawn"][0]["confirmed_by"]
    assert w["results"]["shp-103"] == "refused_model_floor_unconfirmed", "a good room the agent merely calls a duplicate stays"


def test_same_room_label_retrace_beside_it_confirms_but_a_smaller_one_does_not(ws, monkeypatch):  # noqa: F811
    client, root = ws
    a = _model_room("shp-a", "102 DRIVE THRU", [[0.40, 0.40], [0.43, 0.40], [0.43, 0.45], [0.40, 0.45]], 57.0)
    b = {**_model_room("shp-b", "102", [[0.43, 0.40], [0.60, 0.40], [0.60, 0.55], [0.43, 0.55]], 400.0), "origin": dict(AGENT)}
    _seed_model(root, monkeypatch, [a, b])
    w = client.post(WITHDRAW, headers=HDR, json={"shape_ids": ["shp-a"], "reason": "re-traced as one room"}).json()
    assert w["results"]["shp-a"] == "withdrawn" and "same room label" in w["model_rooms_withdrawn"][0]["confirmed_by"]


def test_rooms_the_schedule_marks_by_others_or_nic_can_be_withdrawn(ws, monkeypatch):  # noqa: F811
    client, root = ws
    cooler = _model_room("shp-104", "104 WALK-IN COOLER", [[0.1, 0.6], [0.2, 0.6], [0.2, 0.7], [0.1, 0.7]], 80.0)
    freezer = _model_room("shp-105", "105", [[0.3, 0.6], [0.4, 0.6], [0.4, 0.7], [0.3, 0.7]], 60.0)
    kitchen = _model_room("shp-110", "110 KITCHEN", [[0.5, 0.6], [0.6, 0.6], [0.6, 0.7], [0.5, 0.7]], 300.0)
    _seed_model(root, monkeypatch, [cooler, freezer, kitchen], GRAPH)
    w = client.post(WITHDRAW, headers=HDR, json={"shape_ids": ["shp-104", "shp-105", "shp-110"],
                                                 "reason": "the person said leave out the cooler and freezer"}).json()
    assert w["results"] == {"shp-104": "withdrawn", "shp-105": "withdrawn", "shp-110": "refused_model_floor_unconfirmed"}, w
    why = {r["shape_id"]: r["confirmed_by"] for r in w["model_rooms_withdrawn"]}
    assert "BY OTHERS" in why["shp-104"] and "N.I.C." in why["shp-105"]
    # without a reason nothing goes
    _seed_model(root, monkeypatch, [cooler], GRAPH)
    assert client.post(WITHDRAW, headers=HDR, json={"shape_ids": ["shp-104"]}).json()["results"]["shp-104"] == "refused_model_floor"
