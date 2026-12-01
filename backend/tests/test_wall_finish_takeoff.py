"""wall_finish_takeoff: wall finishes per room from the schedule, on the rooms already taken off."""
import pytest

import plan_index
from test_agent_shapes import HDR, _read_doc, _seed_annotations, ws  # noqa: F401 — ws is a fixture

SHEET = "plan.pdf#16"
URL = "/api/projects/p1/canvas/wall-finish-takeoff"
ROOM = {"id": "shp-r1", "sheet_id": SHEET, "condition_id": "c1", "measure_role": "floor_area", "label": "101",
        "verts_norm": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]], "computed": {"area_sf": 100.0, "perimeter_lf": 40.0}}
LOBBY = {**ROOM, "id": "shp-r2", "label": "102", "verts_norm": [[0.5, 0.1], [0.7, 0.1], [0.7, 0.3], [0.5, 0.3]],
         "computed": {"area_sf": 100.0, "perimeter_lf": 40.0}}
GRAPH = {"rooms": [], "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
    {"key": "101", "cells": {"ROOM NAME": {"text": "OFFICE"}, "WALLS": {"text": "GWB-01 / P-01"},
                             "CLG. HT. A.F.F.": {"text": "10' - 0\""}}},
    {"key": "102", "cells": {"ROOM NAME": {"text": "LOBBY"}, "WALLS": {"text": "SEE INT. ELEVATIONS"},
                             "CLG. HT. A.F.F.": {"text": "14' - 0\""}}}]}]}


@pytest.fixture
def rooms(ws, monkeypatch):  # noqa: F811
    client, root = ws
    _seed_annotations(root, shapes=[ROOM, LOBBY])
    monkeypatch.setattr(plan_index, "graph", lambda d: GRAPH)
    return client, root


def test_each_schedule_wall_code_gets_a_wall_surface_run_around_its_room(rooms):
    client, root = rooms
    out = client.post(URL, json={"sheet_id": SHEET}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["proposed_count"] == 2 and out["wall_sf_by_finish"] == {"GWB-01": 400.0, "P-01": 400.0}
    assert any("SEE INT. ELEVATIONS" in n["why"] for n in out["needs_you"])
    doc = _read_doc(root)
    trades = {c["finish_tag"]: c.get("trade") for c in doc["conditions"]}
    assert trades["GWB-01"] == "drywall" and trades["P-01"] == "paint"
    runs = [s for s in doc["shapes"] if s["measure_role"] == "surface_area"]
    assert len(runs) == 2 and all(s["height_ft"] == 10.0 and s["label"] == "101" and s["origin"]["reviewed"] is False
                                  and s["computed"] == {"perimeter_lf": 40.0, "wall_sf": 400.0, "openings": [], "openings_sf": 0.0,
                                                        "wall_sf_net": 400.0, "area_sf": 400.0} for s in runs)
    assert any("openings could not be read" in n["why"] for n in out["needs_you"]), "no source sheet: runs stay gross, said"
    assert runs[0]["verts_norm"][0] == runs[0]["verts_norm"][-1], "the run closes around the room"
    again = client.post(URL, json={"sheet_id": SHEET}, headers=HDR).json()
    assert again["proposed_count"] == 0, "a re-run adds nothing"


def test_a_sheet_without_rooms_says_run_floor_takeoff_first(ws, monkeypatch):  # noqa: F811
    client, _ = ws
    monkeypatch.setattr(plan_index, "graph", lambda d: GRAPH)
    out = client.post(URL, json={"sheet_id": SHEET}, headers=HDR).json()
    assert out["status"] == "no_rooms" and "floor_takeoff" in out["next"]


# ── wall finishes the schedule does not list (open-model eval v4, Multifamily WT5) ──────────────────────────────────────────

def _restroom(i, x):
    return {"id": f"shp-f10{i}", "sheet_id": SHEET, "condition_id": "c1", "measure_role": "floor_area", "label": f"F10{i}",
            "verts_norm": [[x, 0.5], [x + 0.05, 0.5], [x + 0.05, 0.56], [x, 0.56]],
            "computed": {"area_sf": 60.0, "perimeter_lf": 30.0 + i}}


def _tag(tag, name, x, y):
    return {"sheet": SHEET, "tag": tag, "name": name, "bbox": [x - 0.005, y - 0.004, x + 0.005, y + 0.004]}


RESTROOMS = [_restroom(i, 0.1 + 0.1 * (i - 4)) for i in range(4, 9)]
NO_WALLS = {"rooms": [_tag(f"F10{i}", "RESTROOM" if i != 8 else "UNISEX TOILET", 0.125 + 0.1 * (i - 4), 0.53)
                      for i in range(4, 9)] + [_tag("F110", "CLUBROOM", 0.85, 0.2)],
            "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
                {"key": "F104", "cells": {"ROOM NAME": {"text": "RESTROOM"}, "FLOOR": {"text": "TL2"}}}]}]}
CLUB = {"id": "shp-club", "sheet_id": SHEET, "condition_id": "c1", "measure_role": "floor_area", "label": "F110",
        "verts_norm": [[0.8, 0.1], [0.9, 0.1], [0.9, 0.3], [0.8, 0.3]], "computed": {"area_sf": 400.0, "perimeter_lf": 80.0}}
WT5 = {"code": "WT5", "height_ft": 6.667, "citation": "ID206 detail 09: 6'-8\" OR TO NEAREST COURSE, ALL 4 WALLS"}


def test_wall_tile_the_schedule_does_not_list_lands_as_wall_surface_from_its_codes(ws, monkeypatch):  # noqa: F811
    """Multifamily: WT5 comes from enlarged plan ID181 and elevation ID206/09, not the schedule; the call answered
    nothing_to_place and the model then drew 141 LF under WT5 and claimed ~940 SF."""
    client, root = ws
    _seed_annotations(root, shapes=[*RESTROOMS, CLUB])
    monkeypatch.setattr(plan_index, "graph", lambda d: NO_WALLS)
    none = client.post(URL, json={"sheet_id": SHEET}, headers=HDR).json()
    assert none["status"] == "nothing_to_place" and "codes" in none["next"]
    out = client.post(URL, json={"sheet_id": SHEET, "codes": [{**WT5, "rooms": ["F104", "F105", "F106", "F107", "F108"]}]},
                      headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    expected = round(sum(30.0 + i for i in range(4, 9)) * 6.667, 1)          # Σ perimeter × 6'-8", no openings readable
    assert out["proposed_count"] == 5 and out["wall_sf_by_finish"]["WT5"] == pytest.approx(expected, abs=0.25)
    assert out["from_codes"]["WT5"]["citation"].startswith("ID206 detail 09")
    doc = _read_doc(root)
    wt5 = next(c for c in doc["conditions"] if c["finish_tag"] == "WT5")
    runs = [s for s in doc["shapes"] if s["condition_id"] == wt5["id"]]
    assert len(runs) == 5 and all(s["measure_role"] == "surface_area" and s["height_ft"] == 6.667 for s in runs)
    assert all(s["origin"]["source_citation"] == WT5["citation"] for s in runs)
    assert {s["label"] for s in runs} == {"F104", "F105", "F106", "F107", "F108"}


def test_wet_rooms_are_the_restrooms_and_a_name_that_matches_nothing_is_said(ws, monkeypatch):  # noqa: F811
    client, root = ws
    _seed_annotations(root, shapes=[*RESTROOMS, CLUB])
    monkeypatch.setattr(plan_index, "graph", lambda d: NO_WALLS)
    out = client.post(URL, json={"sheet_id": SHEET, "codes": [{**WT5, "rooms": "wet"},
                                                               {"code": "WT1", "height_ft": 4, "rooms": ["F199"]}]},
                      headers=HDR).json()
    assert out["proposed_count"] == 5, "the five restrooms, not the clubroom"
    assert any("F199" in n["room"] for n in out["needs_you"]) and "WT1" not in out["wall_sf_by_finish"]


def test_a_room_the_schedule_already_gives_the_code_keeps_the_schedule_run(rooms):
    client, root = rooms
    client.post(URL, json={"sheet_id": SHEET, "codes": [{"code": "P-01", "height_ft": 3.0, "rooms": "all"}]}, headers=HDR)
    doc = _read_doc(root)
    p01 = next(c["id"] for c in doc["conditions"] if c["finish_tag"] == "P-01")
    runs = {(s["label"], s["height_ft"]) for s in doc["shapes"] if s["condition_id"] == p01}
    assert runs == {("101", 10.0), ("102", 3.0)}, "101's schedule P-01 at its ceiling; the code covers only 102"


def test_linear_runs_under_a_wall_surface_condition_are_refused(ws, monkeypatch):  # noqa: F811
    """Multifamily: derive_base under WT5 (area, height 6'-8") made 9 linear shapes; LF is not the wall SF it prices."""
    import json
    client, root = ws
    doc = _seed_annotations(root, shapes=[{**RESTROOMS[0], "origin": {"reviewed": True}}])
    doc["conditions"].append({"id": "c-wt5", "finish_tag": "WT5", "trade": "tile", "measure_kind": "area",
                              "params": {"height_ft": 6.6667}})
    doc["conditions"].append({"id": "c-rb", "finish_tag": "RB-1", "flooring_type": "base"})
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = client.post("/api/projects/p1/canvas/derive-base", json={"source_condition": "c1", "condition": "WT5"}, headers=HDR)
    assert r.status_code == 422 and "wall_finish_takeoff" in r.json()["detail"] and "codes" in r.json()["detail"]
    line = {"sheet_id": SHEET, "condition_id": "c-wt5", "measure_role": "linear", "verts_norm": [[0.1, 0.5], [0.15, 0.5]]}
    r = client.post("/api/projects/p1/canvas/agent-shapes", json={"shapes": [line]}, headers=HDR)
    assert r.status_code == 422 and "wall_finish_takeoff" in r.text
    ok = client.post("/api/projects/p1/canvas/agent-shapes", json={"shapes": [{**line, "condition_id": "c-rb"}]}, headers=HDR)
    assert ok.status_code == 200, "base runs under a base condition still land"


def test_drywall_and_paint_wall_runs_priced_lf_times_height_are_never_refused(ws, monkeypatch):  # noqa: F811
    """The Drywall suite's authored runs are linear shapes under an area condition with a height (suites/drywall/
    walls.py); paint wall runs price LF x height the same way. Only a wall FINISH condition refuses LF."""
    import json
    import main
    client, root = ws
    drywall = {"id": "c-gwb", "finish_tag": "W1", "trade": "drywall", "measure_kind": "area", "height_ft": 10.0,
               "params": {"height_ft": 10.0}, "drywall": {"wall_type": "W1", "sides": 2, "layers": 1}}
    paint = {"id": "c-pt", "finish_tag": "P-1", "trade": "paint", "measure_kind": "area", "params": {"height_ft": 9.0}}
    assert not main._wall_surface_condition(drywall) and not main._wall_surface_condition(paint)
    assert not main._wall_surface_condition({**paint, "trade": None, "drywall": {"wall_type": "W2"}})
    for wall_finish in ({"finish_tag": "WT5", "trade": "tile", "params": {"height_ft": 6.6667}},
                        {"finish_tag": "WC-1", "trade": None}, {"finish_tag": "X-9", "trade": "wall finishes"}):
        assert main._wall_surface_condition({"id": "c-x", "measure_kind": "area", **wall_finish}), wall_finish
    assert not main._wall_surface_condition({"id": "c-floor", "finish_tag": "CPT-01", "flooring_type": "carpet"})
    doc = _seed_annotations(root)
    doc["conditions"] += [drywall, paint]
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    for cid in ("c-gwb", "c-pt"):
        line = {"sheet_id": SHEET, "condition_id": cid, "measure_role": "linear", "verts_norm": [[0.1, 0.5], [0.15, 0.5]]}
        r = client.post("/api/projects/p1/canvas/agent-shapes", json={"shapes": [line]}, headers=HDR)
        # this fixture has the Drywall suite off (its own 409); the wall-finish LF refusal must never be the answer
        assert "wall_finish_takeoff" not in r.text and r.status_code != 422, (cid, r.text)


# ── a call that places nothing never reads as done (open-model eval 2026-10-21, Retail Store wall tile 0 SF) ──────────────

def test_page_one_spelled_with_or_without_its_number_is_the_same_sheet(ws, monkeypatch):  # noqa: F811
    """Retail Store: the rooms sat on "ref-marshalls.pdf" and every call sent "ref-marshalls.pdf#1" (the same page); the
    exact compare answered no_rooms and the wall tile stayed at 0 SF."""
    import json
    client, root = ws
    doc = _seed_annotations(root, shapes=[{**r, "sheet_id": "plan.pdf"} for r in RESTROOMS])
    doc["sheets"] = [{"sheet_id": "plan.pdf", "units_per_px": 0.05}]
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    monkeypatch.setattr(plan_index, "graph", lambda d: NO_WALLS)
    out = client.post(URL, json={"sheet_id": "plan.pdf#1", "codes": [{**WT5, "rooms": "all"}]}, headers=HDR).json()
    assert out.get("status") == "done" and out["proposed_count"] == 5 and out["sheet_id"] == "plan.pdf", out


MARSHALLS = {"rooms": [_tag("7", "MEN'S TOILET", 0.125, 0.53), _tag("8", "WOMEN'S TOILET", 0.225, 0.53)], "tables": []}


def test_a_room_name_matches_without_case_or_punctuation(ws, monkeypatch):  # noqa: F811
    client, root = ws
    _seed_annotations(root, shapes=RESTROOMS[:2])
    monkeypatch.setattr(plan_index, "graph", lambda d: MARSHALLS)
    out = client.post(URL, json={"sheet_id": SHEET, "codes": [{**WT5, "rooms": ["Mens toilet", "womens-toilet"]}]},
                      headers=HDR).json()
    assert out["status"] == "done" and out["proposed_count"] == 2


def test_codes_that_match_no_room_list_the_sheets_rooms_and_a_retry_by_shape_id_lands(ws, monkeypatch):  # noqa: F811
    """No plan room tags on the sheet (only the schedule's): the codes[] names match nothing. The answer says so, lists
    the floor shapes, and the retry with their ids places the runs."""
    client, root = ws
    _seed_annotations(root, shapes=RESTROOMS[:2])
    monkeypatch.setattr(plan_index, "graph", lambda d: {"rooms": [], "tables": []})
    out = client.post(URL, json={"sheet_id": SHEET, "codes": [{**WT5, "rooms": ["MEN'S TOILET", "WOMEN'S TOILET"]}]},
                      headers=HDR).json()
    assert out["status"] == "codes_unmatched" and out["proposed_count"] == 0
    assert out["unmatched_codes"][0]["code"] == "WT5" and "shape_id" in out["next"]
    listed = {r["shape_id"]: r for r in out["sheet_rooms"]}
    assert set(listed) == {"shp-f104", "shp-f105"} and listed["shp-f104"]["sf"] == 60.0
    assert listed["shp-f104"]["centre"] == [0.125, 0.53]
    wet = client.post(URL, json={"sheet_id": SHEET, "codes": [{**WT5, "rooms": "wet"}]}, headers=HDR).json()
    assert wet["status"] == "codes_unmatched", "no room names at all: 'wet' matches nothing, said, not done"
    again = client.post(URL, json={"sheet_id": SHEET, "codes": [{**WT5, "rooms": list(listed)}]}, headers=HDR).json()
    assert again["status"] == "done" and again["proposed_count"] == 2


def test_a_rerun_that_adds_nothing_says_already_placed(rooms):
    client, _ = rooms
    first = client.post(URL, json={"sheet_id": SHEET}, headers=HDR).json()
    assert first["status"] == "done" and first["proposed_count"] == 2
    again = client.post(URL, json={"sheet_id": SHEET}, headers=HDR).json()
    assert again["status"] == "already_placed" and again["proposed_count"] == 0


def test_a_schedule_with_no_heights_takes_the_ceiling_height_the_rcp_prints(ws, monkeypatch):  # noqa: F811
    # Set E: A631's schedule has wall codes and no height column; A111's tags all read 10'-0" A.F.F.
    import main
    import sheet_image
    client, root = ws
    _seed_annotations(root, shapes=[ROOM])
    rows = [{**r, "cells": {k: v for k, v in r["cells"].items() if not k.startswith("CLG")}}
            for r in GRAPH["tables"][0]["rows"]]
    monkeypatch.setattr(plan_index, "graph", lambda d: {**GRAPH, "tables": [{**GRAPH["tables"][0], "rows": rows}]})
    monkeypatch.setattr(plan_index, "summary", lambda pid, sheets=True: {"sheets": [
        {"sheet_id": "plan.pdf#17", "sheet_no": "A111", "title": "REFLECTED CEILING PLAN"},
        {"sheet_id": SHEET, "sheet_no": "A101", "title": "FLOOR PLAN"}]})
    tags = ["10'-0\" A.F.F.", "10' - 0\" A.F.F.", "1'-0\" A.F.F.", "10'-0\" AFF"]
    monkeypatch.setattr(sheet_image, "extract_sheet_text",
                        lambda src, key, **kw: {"lines": [{"text": t} for t in (tags if key == "plan.pdf#17" else [])]})
    assert main._rcp_ceiling_height("p1") == (10.0, 'A111: 3 of 3 ceiling tags read 10\'-0" A.F.F.')
    out = client.post(URL, json={"sheet_id": SHEET}, headers=HDR).json()
    assert out["proposed_count"] == 2 and out["wall_sf_by_finish"] == {"GWB-01": 400.0, "P-01": 400.0}
    assert any("ceiling height 10 ft from the RCP (A111" in n["why"] for n in out["needs_you"])


def test_without_a_room_finish_schedule_the_rooms_tag_box_gives_its_wall_paint(ws, monkeypatch):  # noqa: F811
    """Office Building A161A (2026-10-27): no room finish schedule; each office's tag box reads PTL-1 / RB-1 / CPT-2 and the
    PAINT SCHEDULE says PTL-1 TYPICAL WALLS, PTL-2 ACCENT WALLS. The assistant answered that nothing tied paint to rooms."""
    import main
    client, root = ws
    _seed_annotations(root, shapes=[ROOM])
    cell = lambda t: {"text": t}   # noqa: E731
    tag = lambda t, x, y: {"sheet": SHEET, "role": "plan", "text": t, "bbox": [x, y, x + 0.01, y + 0.005]}   # noqa: E731
    graph = {"rooms": [], "tags": [tag("PTL-9", 0.15, 0.15), tag("RB-9", 0.15, 0.16), tag("CPT-9", 0.15, 0.17),
                                   tag("PTL-8", 0.25, 0.25)],
             "tables": [{"sheet": SHEET, "kind": "equipment", "title": {"text": "PAINT SCHEDULE"}, "region": [0.8, 0.8, 1, 1],
                         "rows": [{"key": "PTL-9", "cells": {"COLOR": cell("CHALK"), "REMARKS": cell("TYPICAL WALLS U.N.O")}},
                                  {"key": "PTL-8", "cells": {"COLOR": cell("SAGE"), "REMARKS": cell("ACCENT WALLS")}}]},
                        {"sheet": SHEET, "kind": "finish", "title": {"text": "RUBBER BASE SCHEDULE"}, "region": [0.8, 0.8, 1, 1],
                         "rows": [{"key": "RB-9", "cells": {"TYPE": cell("VINYL")}}]}]}
    monkeypatch.setattr(plan_index, "graph", lambda d: graph)
    monkeypatch.setattr(main, "_rcp_ceiling_height", lambda project_id: (9.0, "A041A ceiling tags"))
    out = client.post(URL, json={"sheet_id": SHEET}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["wall_sf_by_finish"] == {"PTL-9": 360.0}            # 40 LF x 9 ft, the accent paint never round the room
    assert any("PTL-8" in n["why"] and "accent" in n["why"] for n in out["needs_you"])
    assert any("tag box" in n["why"] for n in out["needs_you"])


def test_with_no_height_in_the_documents_the_walls_carry_the_labelled_allowance(ws, monkeypatch):  # noqa: F811
    """QA 2026-10-27 (BRI, Coffee Shop): no schedule, RCP or elevation height was read, so paint and wall tile placed nothing
    and the assistant asked for a number. Carry the labelled allowance instead, and say so."""
    import main
    client, root = ws
    _seed_annotations(root, shapes=[ROOM])
    cell = lambda t: {"text": t}   # noqa: E731
    tag = lambda t, x, y: {"sheet": SHEET, "role": "plan", "text": t, "bbox": [x, y, x + 0.01, y + 0.005]}   # noqa: E731
    graph = {"rooms": [], "tags": [tag("PTL-9", 0.15, 0.15), tag("RB-9", 0.15, 0.16), tag("CPT-9", 0.15, 0.17),
                                   tag("PTL-8", 0.25, 0.25)],
             "tables": [{"sheet": SHEET, "kind": "equipment", "title": {"text": "PAINT SCHEDULE"}, "region": [0.8, 0.8, 1, 1],
                         "rows": [{"key": "PTL-9", "cells": {"COLOR": cell("CHALK"), "REMARKS": cell("TYPICAL WALLS U.N.O")}},
                                  {"key": "PTL-8", "cells": {"COLOR": cell("SAGE"), "REMARKS": cell("ACCENT WALLS")}}]},
                        {"sheet": SHEET, "kind": "finish", "title": {"text": "RUBBER BASE SCHEDULE"}, "region": [0.8, 0.8, 1, 1],
                         "rows": [{"key": "RB-9", "cells": {"TYPE": cell("VINYL")}}]}]}
    monkeypatch.setattr(plan_index, "graph", lambda d: graph)
    monkeypatch.setattr(main, "_rcp_ceiling_height", lambda project_id: None)
    out = client.post(URL, json={"sheet_id": SHEET}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["wall_sf_by_finish"] == {"PTL-9": 40.0 * main.WALL_HEIGHT_ALLOWANCE_FT}
    assert any(n.get("allowance_ft") == main.WALL_HEIGHT_ALLOWANCE_FT and "allowance" in n["why"] for n in out["needs_you"])


def test_each_room_takes_its_own_ceiling_height_from_the_rcp(ws, monkeypatch):  # noqa: F811
    """Office Building A161A (2026-10-27): no room finish schedule; each office's tag box reads PTL-1 / RB-1 / CPT-2 and the
    PAINT SCHEDULE says PTL-1 TYPICAL WALLS, PTL-2 ACCENT WALLS. The assistant answered that nothing tied paint to rooms."""
    import main
    client, root = ws
    _seed_annotations(root, shapes=[ROOM])
    cell = lambda t: {"text": t}   # noqa: E731
    tag = lambda t, x, y: {"sheet": SHEET, "role": "plan", "text": t, "bbox": [x, y, x + 0.01, y + 0.005]}   # noqa: E731
    graph = {"rooms": [], "tags": [tag("PTL-9", 0.15, 0.15), tag("RB-9", 0.15, 0.16), tag("CPT-9", 0.15, 0.17),
                                   tag("PTL-8", 0.25, 0.25)],
             "tables": [{"sheet": SHEET, "kind": "equipment", "title": {"text": "PAINT SCHEDULE"}, "region": [0.8, 0.8, 1, 1],
                         "rows": [{"key": "PTL-9", "cells": {"COLOR": cell("CHALK"), "REMARKS": cell("TYPICAL WALLS U.N.O")}},
                                  {"key": "PTL-8", "cells": {"COLOR": cell("SAGE"), "REMARKS": cell("ACCENT WALLS")}}]},
                        {"sheet": SHEET, "kind": "finish", "title": {"text": "RUBBER BASE SCHEDULE"}, "region": [0.8, 0.8, 1, 1],
                         "rows": [{"key": "RB-9", "cells": {"TYPE": cell("VINYL")}}]}]}
    monkeypatch.setattr(plan_index, "graph", lambda d: graph)
    monkeypatch.setattr(main, "_rcp_ceiling_height", lambda project_id: (9.0, "A141A ceiling tags"))
    monkeypatch.setattr(main, "_rcp_room_heights", lambda project_id: {"101": (8.0, "A141A: ceiling 8'-0\" at room 101")})
    out = client.post(URL, json={"sheet_id": SHEET}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["wall_sf_by_finish"] == {"PTL-9": 320.0}            # 40 LF x the room's own 8 ft, not the sheet's 9 ft
    assert any("from the RCP" in n["why"] for n in out["needs_you"])
    assert any("PTL-8" in n["why"] and "accent" in n["why"] for n in out["needs_you"])
    assert any("tag box" in n["why"] for n in out["needs_you"])


def test_rcp_ceiling_tags_read_with_or_without_aff():
    import main
    assert main._rcp_heights_on('C19\'-0"') == [9.0] and main._rcp_heights_on('A18\'-8"') == [8.667]
    assert main._rcp_heights_on('10\'-0" A.F.F.') == [10.0] and main._rcp_heights_on('1\' - 6"') == []


def test_paint_above_the_wall_tile_starts_at_the_tile_top(ws, monkeypatch):  # noqa: F811
    """Office Building A161A (2026-10-27): A261A shows PWT-1 to 4'-0" on all four restroom walls with PTL-2 above. The PTL-2
    run carried 4 ft of height but no start, so the 3D view drew it from the floor over the tile band."""
    import main
    client, root = ws
    _seed_annotations(root, shapes=[ROOM])
    monkeypatch.setattr(plan_index, "graph", lambda d: {"rooms": [], "tags": [], "tables": []})
    monkeypatch.setattr(main, "_rcp_ceiling_height", lambda project_id: None)
    monkeypatch.setattr(main, "_rcp_room_heights", lambda project_id: {"101": (8.0, "A141A: ceiling 8'-0\" at room 101")})
    walls = {"N", "E", "S", "W"}
    monkeypatch.setattr(main, "_elevation_rooms", lambda project_id, legend: {"101": {
        "walls": walls, "tile": {"PWT-9": {"height": 4.0, "walls": walls}}, "paint": {"PTL-9"}, "trim": set(),
        "sheet": "A261A"}})
    monkeypatch.setattr(main.floor_auto if hasattr(main, "floor_auto") else __import__("floor_auto"), "finish_legend",
                        lambda graph: {"PWT-9": {"role": "wall_tile"}, "PTL-9": {"role": "paint"}})
    out = client.post(URL, json={"sheet_id": SHEET}, headers=HDR)
    assert out.status_code == 200, out.text
    assert out.json()["wall_sf_by_finish"] == {"PWT-9": 160.0, "PTL-9": 160.0}     # 40 LF x 4 ft each
    doc = _read_doc(root)
    tag = {c["id"]: c["finish_tag"] for c in doc["conditions"]}
    runs = {tag[s["condition_id"]]: s for s in doc["shapes"] if s["measure_role"] == "surface_area"}
    assert runs["PTL-9"]["height_ft"] == 4.0 and runs["PTL-9"]["wall"]["base_aff_ft"] == 4.0
    assert not (runs["PWT-9"].get("wall") or {}).get("base_aff_ft")


def test_wall_tile_books_to_the_flooring_bid_and_its_door_comes_off_from_the_swing(ws, monkeypatch):  # noqa: F811
    """Live 2026-11-05: restroom wainscot tile landed in a 'Wall Finishes' package the flooring estimate never priced,
    and its door stayed in the gross (no door schedule row placed it). Fictional restroom, TL-9 to 4 ft."""
    import main
    import sheet_image
    client, root = ws
    _seed_annotations(root, shapes=[ROOM])
    monkeypatch.setattr(plan_index, "graph", lambda d: {"rooms": [], "tables": []})
    monkeypatch.setattr(sheet_image, "sheet_page_pt", lambda src, sid: (1000.0, 1000.0, 0))      # 100 ft per page width
    monkeypatch.setattr(main, "_sheet_doorways", lambda pid, sid, upp, cache: [((15.0, 10.0), (18.0, 10.0))])
    out = client.post(URL, json={"sheet_id": SHEET, "codes": [{"code": "TL-9", "height_ft": 4.0, "rooms": ["101"]}]},
                      headers=HDR).json()
    assert out["proposed_count"] == 1, out
    assert out["wall_sf_gross_by_finish"]["TL-9"] == 160.0 and out["wall_sf_by_finish"]["TL-9"] == 148.0   # 3 ft x 4 ft off
    assert any("door swings" in n["why"] for n in out["needs_you"])
    doc = _read_doc(root)
    tl = next(c for c in doc["conditions"] if c["finish_tag"] == "TL-9")
    assert tl.get("trade", "") in ("", "flooring") and tl.get("labor_class") == "wall"
    assert main._wall_trade("P-1") == "paint" and main._wall_trade("WT-2") == "flooring"
    assert main._wall_trade("PT1", {"PT1": {"code": "PT1", "text": "PAINT EGGSHELL", "role": "paint", "type": ""}}) == "paint"
    assert main._wall_trade("WC-1") == "wall finishes"


def test_a_wall_covering_code_the_set_describes_as_tile_is_tile():
    """A finish list printed as prose (no legend table): "WALL COVERINGS WC-1 FRP WALL PANEL ... WC-3 SUBWAY TILE"."""
    import main
    pages = ["WALL COVERINGS WC-1 FRP WALL PANEL MFGR: ACME WC-2 VINYL WALL COVERING WC-3 SUBWAY TILE MFGR: ACME "
             "PAINT PT-1 INTERIOR GRADE LATEX WALL PAINT SALES FLOOR WALL WC-2/ WC-3/ PT-1"]
    assert main._wall_trade("WC-3", {}, pages) == "flooring"
    assert main._wall_trade("WC-1", {}, pages) == "wall finishes" and main._wall_trade("WC-2", {}, pages) == "wall finishes"
    assert main._wall_trade("PT-1", {}, pages) == "paint"


def test_a_one_wall_tile_is_named_with_its_plan_side_and_never_run_round_the_room(ws, monkeypatch):  # noqa: F811
    """Proof 2, 2026-11-07: PWT-2 is a strip behind the lavatory mirror on one elevation. It is never a plan run at a
    guessed width; the result names its wall and the side of the room the plan's elevation callout gives it."""
    import main
    client, root = ws
    _seed_annotations(root, shapes=[ROOM])
    monkeypatch.setattr(plan_index, "graph", lambda d: {"rooms": [], "tags": [], "tables": []})
    monkeypatch.setattr(main, "_rcp_ceiling_height", lambda project_id: None)
    monkeypatch.setattr(main, "_rcp_room_heights", lambda project_id: {"101": (8.0, "A141A: ceiling 8'-0\" at room 101")})
    walls = {"N", "E", "S", "W"}
    monkeypatch.setattr(main, "_elevation_rooms", lambda project_id, legend: {"101": {
        "walls": walls, "tile": {"PWT-9": {"height": 4.0, "walls": walls}, "PWT-8": {"height": 3.5, "walls": {"S"}}},
        "paint": set(), "trim": set(), "sheet": "A261A", "refs": {"S": "Q9"}}})
    monkeypatch.setattr(main, "_elevation_sides", lambda project_id, sheet, elev: {"101": {"S": (1, 0)}})
    monkeypatch.setattr(__import__("floor_auto"), "finish_legend",
                        lambda graph: {"PWT-9": {"role": "wall_tile"}, "PWT-8": {"role": "wall_tile"}})
    out = client.post(URL, json={"sheet_id": SHEET, "only_codes": ["PWT-9", "PWT-8"]}, headers=HDR).json()
    assert out["wall_sf_by_finish"] == {"PWT-9": 160.0}, out          # the field tile round the room at 4 ft
    one = [n for n in out["needs_you"] if n.get("one_wall")]
    assert len(one) == 1 and one[0]["code"] == "PWT-8" and one[0]["elevation_sheet"] == "A261A"
    assert "S wall (the right side of the room on this plan)" in one[0]["why"] and "elevation_wall_area" in one[0]["why"]
    doc = _read_doc(root)
    tags = {c["id"]: c["finish_tag"] for c in doc["conditions"]}
    assert not [s for s in doc["shapes"] if s["measure_role"] == "surface_area" and tags.get(s["condition_id"]) == "PWT-8"]


def test_an_elevation_whose_faces_cannot_close_points_at_the_plan_fallback():
    import main
    text = main._elevation_find_next("PWT-1", {"tags": []})
    assert "do not stop" in text and "wall_finish_takeoff" in text and "only_codes: ['PWT-1']" in text


def test_a_schedule_ceiling_height_counts_its_fractional_inches():
    """9'-6 1/2" is 9.542 ft, not 9.5: on 160 LF of wall that is 6.7 SF of board and paint the takeoff dropped."""
    import main
    assert [main._feet(t) for t in ("10' - 0\"", "9'-6\"", "12'", "9' 6\"", "9'-6 1/2\"", "8'-3 3/4\"", "8'-1/2\"", "9'-6.5\"")] == \
        [10.0, 9.5, 12.0, 9.5, 9.542, 8.312, 8.083, 9.542]
    assert main._feet("no height") is None and main._feet("") is None


def test_a_call_that_placed_nothing_new_never_says_already_placed(ws, monkeypatch):  # noqa: F811
    # Pass 2 assistant (painting, C104 / PT-2): every room skipped for lack of a measured perimeter read "already_placed",
    # and the Assistant told the person the run was "already kept" when no PT-2 run existed. already_placed is for runs
    # that really are on the sheet; a skipped room is needs_you, with its own status.
    client, root = ws
    bare = {**ROOM, "computed": {"area_sf": 100.0}}
    _seed_annotations(root, shapes=[bare])
    monkeypatch.setattr(plan_index, "graph", lambda d: GRAPH)
    out = client.post(URL, json={"sheet_id": SHEET}, headers=HDR).json()
    assert out["proposed_count"] == 0 and "already_on_canvas" not in out
    assert out["status"] != "already_placed", out
    assert out["status"] == "none_placed" and any("no measured perimeter" in n["why"] for n in out["needs_you"])
