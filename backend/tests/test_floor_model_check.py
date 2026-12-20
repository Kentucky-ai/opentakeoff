import pytest
"""Room check: floor-model rooms against the sheet's own room tags and schedule tables (live walkthrough 2026-10-17,
Office A801: a 9-room merge, a room drawn on the Room Finish Schedule, and real rooms the chat called 'bubbles')."""
import json

import floor_model_check as C
import plan_index
from test_floor_model import env, ws, _wait_stored  # noqa: F401  (fixtures)
from test_agent_shapes import _read_doc
import floor_model
from conftest import write_annotations_file

SHEET = "set.pdf#37"


def sq(x0, y0, x1, y1, i):
    return {"index": i, "verts_norm": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


def tag(t, name, x, y, sheet=SHEET):
    return {"tag": t, "name": name, "sheet": sheet, "bbox": [x - .004, y - .003, x + .004, y + .003]}


GRAPH = {
    "tables": [{"sheet": SHEET, "kind": "room-finish", "title": {"text": "ROOM FINISH SCHEDULE"}, "region": [.30, .02, .59, .23]},
               {"sheet": "set.pdf#12", "kind": "finish", "title": {"text": "OTHER"}, "region": [0, 0, 1, 1]}],
    "rooms": [tag("101", "OFFICE", .20, .50), tag("102", "LOBBY", .45, .55), tag("103", "CONFERENCE", .52, .55),
              tag("104", "OFFICE", .60, .58), tag("101", "", .35, .10),          # a schedule row inside the table
              tag("105", "CLOSET", .80, .80), tag("101", "OFFICE", .20, .50, sheet="set.pdf#12")],
}


def test_verdicts(monkeypatch, tmp_path):
    monkeypatch.setattr(plan_index, "graph", lambda project_dir: GRAPH)
    rows = [sq(.15, .45, .25, .55, 0),          # one tag -> room
            sq(.40, .50, .65, .62, 1),          # three tags -> merged
            sq(.31, .03, .58, .22, 2),          # on the schedule table -> not_a_room (its schedule-row tag is ignored)
            sq(.70, .30, .72, .32, 3)]          # nothing -> untagged
    out = C.check(tmp_path, SHEET, rows)
    v = {i: c["verdict"] for i, c in out["checks"].items()}
    assert v == {0: "room", 1: "merged", 2: "not_a_room", 3: "untagged"}
    assert [t["tag"] for t in out["checks"][1]["tags"]] == ["102", "103", "104"]
    assert "ROOM FINISH SCHEDULE" in out["checks"][2]["why"]
    assert out["counts"] == {"room": 1, "merged": 1, "not_a_room": 1, "untagged": 1}
    assert out["tags_without_a_room"] == ["105"]                       # a tag no model room covers
    text = C.next_steps(out)
    assert "without asking" in text and "105" in text and "detect_rooms" in text


def test_numbers_printed_at_several_places_never_make_a_room_merged(monkeypatch, tmp_path):
    """Live 2026-10-19, USDA Mt Sterling A1.1: the index read the AREA labels ("OFFICE 120 SF" five times, "RESTROOM
    155 SF" twice) as room tags; the open office area holding "24" and "100" (printed twice) came back merged, withheld."""
    graph = {"tables": [], "rooms": [tag("24", "FILE", .30, .50), tag("100", "ADP", .40, .52), tag("100", "RECEPTION", .70, .20),
                                     tag("120", "OFFICE", .80, .80), tag("120", "OFFICE", .90, .80), tag("120", "MUD", .10, .10)]}
    monkeypatch.setattr(plan_index, "graph", lambda project_dir: graph)
    out = C.check(tmp_path, SHEET, [sq(.25, .45, .45, .55, 0),      # "24" + a repeated "100": one room, 24
                                    sq(.75, .75, .95, .85, 1),      # two repeated "120": no room number at all
                                    sq(.05, .05, .15, .15, 2)])     # one repeated "120" alone: still names its room
    v = {i: (c["verdict"], [t["tag"] for t in c["tags"]]) for i, c in out["checks"].items()}
    assert v == {0: ("room", ["24"]), 1: ("untagged", []), 2: ("room", ["120"])}
    assert "area labels" in out["checks"][1]["why"]


def test_no_index_keeps_old_behaviour(monkeypatch, tmp_path):
    monkeypatch.setattr(plan_index, "graph", lambda project_dir: None)
    assert C.check(tmp_path, SHEET, [sq(0, 0, .1, .1, 0)]) is None


def test_bad_rows_and_boxes_are_skipped(monkeypatch, tmp_path):
    g = {"tables": [{"sheet": SHEET, "region": "junk"}], "rooms": [{"tag": "1", "sheet": SHEET, "bbox": [2, 2, 3, 3]}]}
    monkeypatch.setattr(plan_index, "graph", lambda project_dir: g)
    out = C.check(tmp_path, SHEET, [{"index": 0, "verts_norm": []}, sq(0, 0, .1, .1, 1)])
    assert out["checks"] == {1: {"verdict": "untagged", "why": out["checks"][1]["why"], "tags": []}}


def test_status_route_wiring(env, monkeypatch):
    import main
    from test_floor_model import BASE, SHEET, HDR, fc, SQUARE, HOLED
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    # register() keeps every row field it does not compact away (check, room): the stub does the same
    monkeypatch.setattr(main, "_floor_model_publish_as", lambda project_id, rec, rows, tool, owner:
                        {"analysis_id": "analysis_x", "rooms": [{**{k: r[k] for k in ("check", "room") if k in r},
                                   "index": r["index"], "candidate_id": f"c{r['index']}", "area_sf": 1} for r in rows]})
    seen = {}

    def graph(project_dir):
        seen["dir"] = project_dir
        return {"tables": [], "rooms": [{"tag": "201", "name": "OFFICE", "sheet": SHEET, "bbox": [0.2, 0.15, 0.3, 0.25]}]}
    monkeypatch.setattr(plan_index, "graph", graph)
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE], HOLED)}      # the job's watcher finishes it, stubs in place
    _wait_stored(root, "sh_1")
    out = _read_doc(root)[floor_model.JOBS_KEY]["sh_1"]["published"]            # the stored answer (the stub's rooms are not live candidates)
    assert out["status"] == "done" and out["room_check"]["counts"]["room"] + out["room_check"]["counts"]["untagged"] == 2
    assert all("check" in r for r in out["rooms"]) and "without asking" in out["next"]
    assert str(seen["dir"]).endswith("p1")
    # what the MODEL sees: every row carries its verdict and tags, and a one-tag room its label (live 2026-10-17: the
    # compact view dropped the check, so the chat could not act on the verdicts the doctrine told it to act on)
    import agent_tools
    view = agent_tools._view_floor_model_status(out, {})
    assert view["candidates"]["columns"].split("|")[:8] == ["candidate_id", "sf", "room", "verdict", "tags", "floor", "condition_id", "note"]
    rows = [r.split("|") for r in view["candidates"]["rows"]]
    assert {r[3] for r in rows} <= {"room", "untagged"} and all(r[3] for r in rows)
    tagged = [r for r in rows if r[3] == "room"]
    assert tagged and all(r[2] == "201 OFFICE" and r[4] == "201" for r in tagged)


def test_view_shows_merged_and_not_a_room_verdicts():
    import agent_tools
    out = {"status": "done", "rooms": [
        {"index": 0, "candidate_id": "cA", "area_sf": 697.0, "box": [0.1, 0.1, 0.3, 0.3],
         "check": {"verdict": "merged", "why": "holds 2", "tags": [{"tag": "116"}, {"tag": "117"}]}},
        {"index": 1, "candidate_id": "cB", "area_sf_model": 40.0, "box": [0.6, 0.6, 0.9, 0.9],
         "check": {"verdict": "not_a_room", "why": "on the schedule", "tags": []},
         "warnings": ["outline repaired | check it"]}]}
    rows = [r.split("|") for r in agent_tools._view_floor_model_status(out, {})["candidates"]["rows"]]
    assert rows[0][:5] == ["cA", "697.0", "", "merged", "116+117"]
    assert rows[1][:4] == ["cB", "model:40.0", "", "not_a_room"] and "outline repaired / check it" == rows[1][7]


def test_sheet_status_points_a_hosted_workspace_at_its_job(env, monkeypatch):
    """Live 2026-10-17: floor_model_status by sheet_id answered 'Floor model is not configured' in a hosted workspace
    (gateway mode), so the assistant told the person the model was gone while its job and rooms were there."""
    from test_floor_model import BASE, SHEET, HDR
    client, root, calls = env
    monkeypatch.setattr(__import__("floor_model"), "mode", lambda: "off")
    import floor_model
    monkeypatch.setattr(floor_model, "configured", lambda: True)
    sheet_route = BASE.split("/canvas/")[0] + "/floor-model"
    r = client.get(sheet_route, params={"sheet_id": SHEET}, headers=HDR).json()
    assert r["state"] == "not_started" and "floor_model_start" in r["message"]
    monkeypatch.setattr(__import__("floor_model"), "mode", lambda: "gateway")
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    monkeypatch.setattr(__import__("floor_model"), "mode", lambda: "off")
    r = client.get(sheet_route, params={"sheet_id": SHEET}, headers=HDR).json()
    assert r["state"] == "hosted_job" and r["job_id"] == "sh_1" and "floor_model_status" in r["message"]
    r = client.post(sheet_route, json={"sheet_id": SHEET}, headers=HDR).json()
    assert r["state"] == "hosted_job" and "floor_model_start" in r["message"]


def test_a_tagged_room_carries_its_schedule_floor_code_and_matching_condition(env, monkeypatch):
    """The chat matched boxes -> tags -> schedule rows -> conditions by hand (3+N calls). The room check already knows
    the tag; the indexed schedule gives its FLOOR/BASE codes and a unique existing condition gives the condition_id."""
    import main
    import agent_tools
    from test_floor_model import BASE, SHEET, HDR, fc, SQUARE, HOLED
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"kind": "room-finish", "sheet": "sched.pdf", "region": [0, 0, 0.01, 0.01], "rows": [
            {"key": "201", "cells": {"ROOM": {"text": "201"}, "FLOOR FINISH": {"text": "CPT-01"}, "BASE": {"text": "RB-1"}}}]}],
        "rooms": [{"tag": "201", "name": "OFFICE", "sheet": SHEET, "bbox": [0.2, 0.15, 0.3, 0.25]}]})
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE], HOLED)}
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    room = next(r for r in out["rooms"] if r.get("room") == "201")
    assert room["check"]["schedule"] == {"floor": "CPT-01", "base": "RB-1"} and room["check"]["condition_id"] == "c1"
    row = next(r.split("|") for r in agent_tools._view_floor_model_status(out, {})["candidates"]["rows"] if "201 OFFICE" in r)
    assert row[5:8] == ["CPT-01", "c1", "base RB-1"]


def test_a_room_whose_floor_finish_reads_existing_is_listed_not_proposed(env, monkeypatch):
    """QA 2026-10-29, Coffee Shop Goshen #5: 107 SERVICE AREA and 108 DRIVE THRU print EXISTING / EXISTING as their floor and
    base. The model fills the room (geometry), the takeoff's own pass takes it out: existing floor, not new work."""
    import main
    from test_floor_model import SHEET, HDR, fc, SQUARE
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"kind": "room-finish", "sheet": "sched.pdf", "region": [0, 0, 0.01, 0.01], "rows": [
            {"key": "201", "cells": {"ROOM": {"text": "201"}, "FLOOR FINISH": {"text": "EXISTING"}, "BASE": {"text": "EXISTING"}}}]}],
        "rooms": [{"tag": "201", "name": "SERVICE AREA", "sheet": SHEET, "bbox": [0.2, 0.15, 0.3, 0.25]}]})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE])}
    calls["click"] = {"source": "room", "feature": fc([SQUARE])["features"][0]}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    assert out["proposed_count"] == 0
    assert any("existing floor to remain" in d["why"] for d in out["dropped"]), out.get("dropped")
    for text in ("EXISTING", "EXIST.", "(E)", "EXISTING TO REMAIN", "Existing floor"):
        assert main.EXISTING_FLOOR.match(text), text
    for text in ("E", "EXISTING TO BE REMOVED", "CPT-01", "NEW LVT OVER EXISTING"):
        assert not main.EXISTING_FLOOR.match(text), text


def test_a_browser_canvas_save_keeps_the_floor_model_jobs(env):
    """Live 2026-10-17: an open canvas tab autosaved the annotations without the server's floor-model job list, so the
    next chat turn got 'no floor-model job with that id (404)' and lost the model's rooms."""
    from fastapi.testclient import TestClient
    import main
    import floor_model
    from conftest import put_ann
    from test_floor_model import BASE, SHEET, HDR
    from test_agent_shapes import _read_doc
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    assert "sh_1" in _read_doc(root)[floor_model.JOBS_KEY]
    human = TestClient(main.app)
    url = "/api/projects/p1/canvas/annotations"
    doc = human.get(url).json()
    assert floor_model.JOBS_KEY not in doc                              # never sent to the browser
    doc[floor_model.JOBS_KEY] = {"forged": {"owner": "x"}}              # nor accepted from it
    put_ann(human, doc).raise_for_status()
    assert set(_read_doc(root)[floor_model.JOBS_KEY]) == {"sh_1"}
    calls["status"]["sh_1"] = {"status": "running"}
    assert client.get(BASE + "/sh_1", headers=HDR).json()["status"] == "running"


def test_a_tagged_model_room_is_published_with_its_room_number(env, monkeypatch):
    """Live 2026-10-17: the model's 11 correct rooms were proposed without room labels, so the next pass could not tell
    which rooms were already covered. A room with exactly one tag now carries that tag as its candidate label."""
    import main
    from test_floor_model import BASE, SHEET, HDR, fc, SQUARE, HOLED
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    seen = {}

    def publish(project_id, rec, rows, tool, owner):
        seen["rows"] = [dict(r) for r in rows]
        return {"analysis_id": "analysis_x", "rooms": [{"index": r["index"], "candidate_id": f"c{r['index']}", "area_sf": 1} for r in rows]}
    monkeypatch.setattr(main, "_floor_model_publish_as", publish)
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": [
        {"tag": "201", "name": "OFFICE", "sheet": SHEET, "bbox": [0.24, 0.19, 0.26, 0.21]}]})     # inside SQUARE
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE], HOLED)}      # the job's watcher finishes it, stubs in place
    _wait_stored(root, "sh_1")
    out = _read_doc(root)[floor_model.JOBS_KEY]["sh_1"]["published"]
    labelled = [r["room"] for r in seen["rows"] if r.get("room")]
    tagged = [r for r in out["rooms"] if r["check"]["verdict"] == "room"]
    assert len(labelled) == len(tagged) >= 1 and set(labelled) == {"201"}
    assert "Keep going" in out["next"] and "open_areas" in out["next"]


def test_status_waits_for_a_running_job_so_one_call_returns_the_rooms(env, monkeypatch):
    """Live 2026-10-17: the chat called floor_model_status ten times in one turn while a job ran. The status call now
    waits (bounded) and returns the finished rooms in one call."""
    import main
    from test_floor_model import BASE, SHEET, HDR, fc, SQUARE
    client, root, calls = env
    monkeypatch.setattr(main, "FLOOR_MODEL_STATUS_WAIT_S", 5.0)
    monkeypatch.setattr(main, "FLOOR_MODEL_STATUS_POLL_S", 0.01)
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    import floor_model
    import threading
    finished = threading.Event()
    monkeypatch.setattr(floor_model, "status", lambda job_id, transport=None: {"status": "done", "rooms": fc([SQUARE])}
                        if finished.is_set() else {"status": "running"})
    threading.Timer(0.3, finished.set).start()
    monkeypatch.setattr(main, "_floor_model_publish_as", lambda project_id, rec, rows, tool, owner:
                        {"analysis_id": "analysis_y", "rooms": [{"index": r["index"], "candidate_id": "c", "area_sf": 1} for r in rows]})
    import time
    end = time.time() + 10
    while time.time() < end and not (_read_doc(root)[floor_model.JOBS_KEY]["sh_1"].get("published")):
        time.sleep(0.05)
    out = _read_doc(root)[floor_model.JOBS_KEY]["sh_1"]["published"]     # stored by the job's watcher, not by a poll
    assert out["status"] == "done" and out["rooms_found"] == 1
    # a running job still answers within the bound (test_a_status_poll_never_writes_and_a_finished_job_is_stored_...)


# ── open area: the merged room minus every floor shape on the sheet (live 2026-10-17, Office A801: Haiku proposed the
#    enclosed rooms, then left the lobby, conference and teller line "to draw by hand" instead of cutting the remainder)

BIG = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5], [0.1, 0.1]]       # 8 x 12 ft on the 20 x 30 ft fixture page
CORNER = [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2], [0.1, 0.1]]    # 2 x 3 ft office inside it


def _merged_job(env, monkeypatch):
    from test_floor_model import BASE, SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
            {"key": "401", "cells": {"FLOOR": {"text": "VCT-1"}}}, {"key": "402", "cells": {"FLOOR": {"text": "CPT-01"}}}]}],
        "rooms": [tag("401", "OFFICE", .15, .15, sheet=SHEET), tag("402", "LOBBY", .40, .40, sheet=SHEET)]})
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([BIG])}
    first = client.get(BASE + "/sh_1", headers=HDR).json()
    assert first["rooms"][0]["check"]["verdict"] == "merged" and "open_areas" not in first     # nothing proposed inside yet
    return client, root, calls, first


def _propose_corner(client, root):
    """The chat splits the office out (here: a candidate registered straight from a ring) and proposes it."""
    from test_floor_model import SHEET, HDR
    import main
    from agent_runtime import candidates, receipts
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    owner = next(iter(doc["_floor_model_jobs"].values()))["owner"]
    before = candidates.capture("p1", doc, [SHEET], limit=1)
    out = candidates.register("p1", doc, {"sheet": SHEET, "rooms": [{"verts_norm": CORNER[:-1], "room": "401"}]},
                              "detect_rooms", owner, before, main._candidate_metrics)
    write_annotations_file(root / "p1" / "takeoff_canvas" / "annotations.json", doc)
    p = client.post("/api/projects/p1/canvas/agent-candidates/propose",
                    json={"candidate_ids": [out["rooms"][0]["candidate_id"]], "condition_id": "c1"}, headers=HDR)
    assert p.status_code == 200, p.text


def test_status_returns_the_open_area_once_rooms_inside_the_merged_room_are_proposed(env, monkeypatch):
    from test_floor_model import BASE, HDR
    client, root, calls, first = _merged_job(env, monkeypatch)
    _propose_corner(client, root)
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    [area] = out["open_areas"]
    assert abs(area["area_sf"] - (96 - 6)) < 0.5                     # 8 x 12 ft merged room minus the 2 x 3 ft office
    assert area["tags"] == ["402 LOBBY"] and area["floor"] == ["CPT-01"] and area["condition_id"] == "c1"
    assert out["next"].startswith("OPEN AREA") and area["candidate_id"] in out["next"]
    assert "verts_norm" not in json.dumps(out)
    rec = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())["_agent_candidates"][area["candidate_id"]]
    assert rec["kind"] == "combine_candidates" and rec["evidence"]["engine"] == "open_area"
    # the published answer is unchanged: the open area is recomputed per call, never stored with the job
    job = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())["_floor_model_jobs"]["sh_1"]
    assert "open_areas" not in job["published"]
    p = client.post("/api/projects/p1/canvas/agent-candidates/propose",
                    json={"candidate_ids": [area["candidate_id"]], "condition_id": "c1"}, headers=HDR)
    assert p.status_code == 200, p.text
    # covered now: nothing left to propose, and the completion route says so
    done = client.get("/api/projects/p1/canvas/floor-model-open-areas", headers=HDR).json()
    assert done["unfinished_sf"] == 0 and "next" not in done


def test_open_area_route_reports_unfinished_floor_for_the_completion_check(env, monkeypatch):
    from test_floor_model import HDR
    client, root, calls, first = _merged_job(env, monkeypatch)
    assert client.get("/api/projects/p1/canvas/floor-model-open-areas", headers=HDR).json() == {"open_areas": [], "unfinished_sf": 0}
    _propose_corner(client, root)
    out = client.get("/api/projects/p1/canvas/floor-model-open-areas", headers=HDR).json()
    assert out["unfinished_sf"] == 90.0 and "OPEN AREA" in out["next"] and "402 LOBBY" in out["next"]
    assert client.get("/api/projects/p1/canvas/floor-model-open-areas").status_code in (401, 403)    # agent-only


# ── floor_takeoff: the whole room takeoff of a sheet in ONE call (live 2026-10-17: 4 requests, ~60 tool calls by hand) ──

SMALL = [[0.6, 0.1], [0.9, 0.1], [0.9, 0.3], [0.6, 0.3], [0.6, 0.1]]       # 6 x 6 ft office, tag 401
RING_403 = [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]]                # 4 x 6 ft conference inside BIG


def test_floor_takeoff_proposes_rooms_splits_and_the_open_area_in_one_call(env, monkeypatch):
    import main
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
            {"key": k, "cells": {"FLOOR": {"text": "CPT-01" if k != "403" else "VCT-1"}}} for k in ("401", "402", "403")]}],
        "rooms": [tag("401", "OFFICE", .75, .2, sheet=SHEET), tag("402", "LOBBY", .40, .40, sheet=SHEET),
                  tag("403", "CONFERENCE", .15, .15, sheet=SHEET)]})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SMALL], [BIG])}
    seen = {}

    async def detect(project_id, body, request):          # the vector detector, seeded from the merged room's tags
        seen["body"] = body
        return {"rooms": [{"room": "403", "verts_norm": RING_403}, {"room": "402", "verts_norm": BIG[:-1]}], "engine": "cells"}
    monkeypatch.setattr(main, "agent_detect_rooms", detect)
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["status"] == "done" and seen["body"].engine == "cells" and set(seen["body"].rooms) == {"402", "403"}
    # 401 as a room, 403 split out of the merge, 402's ring (the whole merge: leaked) refused, the lobby as the open area
    # (403 has its own floor code here, so the merge keeps the split path; one shared code books the merge whole, below)
    assert out["proposed_count"] == 3 and out["merged_booked"] == []
    by = {p["finish"]: sorted(p["rooms"]) for p in out["proposed"]}
    assert by == {"CPT-01": ["401", "open area: 402 LOBBY"], "VCT-1": ["403"]}
    assert {(s["room"], s["kept"]) for s in out["split"]} == {("403", True), ("402", False)}
    shapes = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())["shapes"]
    floor = [s for s in shapes if s["sheet_id"] == SHEET and s["measure_role"] == "floor_area"]
    assert len(floor) == 3 and all(s["origin"]["reviewed"] is False for s in floor)
    assert sorted(round(s["computed"]["area_sf"]) for s in floor) == [24, 36, 72]       # 96 SF merge = 24 + 72
    # a second call finds everything on the canvas and proposes nothing twice
    again = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    assert again["proposed_count"] == 0 and sorted(again["already_on_canvas"]) == ["401", "403"]


def test_floor_takeoff_books_a_merged_shape_whole_when_all_its_rooms_share_one_floor_code(env, monkeypatch):
    """Office AE-102 (2026-10-18): Open Office A merged with corridors 200A-200D, Reception, Print: all CPT1. One shape, exact
    SF, base follows its outline; the vector split is not run. Different codes keep the split (test above)."""
    import main
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
            {"key": k, "cells": {"FLOOR": {"text": "CPT-01"}}} for k in ("401", "402", "403")]}],
        "rooms": [tag("401", "OFFICE", .75, .2, sheet=SHEET), tag("402", "LOBBY", .40, .40, sheet=SHEET),
                  tag("403", "CONFERENCE", .15, .15, sheet=SHEET)]})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SMALL], [BIG])}

    async def detect(project_id, body, request):
        raise AssertionError("the vector split must not run for a merge with one floor code")
    monkeypatch.setattr(main, "agent_detect_rooms", detect)
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["proposed_count"] == 2 and out["split"] == []
    assert [p["finish"] for p in out["proposed"]] == ["CPT-01"]
    assert sorted(out["proposed"][0]["rooms"]) == ["401", "402 LOBBY + 403"]
    [m] = out["merged_booked"]
    assert m["code"] == "CPT-01" and m["tags"] == ["402", "403"] and m["room"] == "402 LOBBY + 403" and round(m["sf"]) == 96
    shapes = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())["shapes"]
    assert sorted(round(s["computed"]["area_sf"]) for s in shapes if s["measure_role"] == "floor_area") == [36, 96]


def test_floor_takeoff_splits_inside_its_own_deadline_and_skips_a_split_that_will_not_fit(env, monkeypatch):
    """Live 2026-10-19, Coffee Shop Georgetown A-1.0: each merged room got the detector's own 45 s, the call ran 70-90 s past
    the chat's 75 s cutoff and nothing was proposed. A split gets what the route has left; with too little, none starts
    and the merged room goes in whole under one of its codes (here two codes: the most-used one, a Decision raised)."""
    import main
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
            {"key": k, "cells": {"FLOOR": {"text": "CPT-01" if k != "403" else "VCT-1"}}} for k in ("401", "402", "403")]}],
        "rooms": [tag("401", "OFFICE", .75, .2, sheet=SHEET), tag("402", "LOBBY", .40, .40, sheet=SHEET),
                  tag("403", "CONFERENCE", .15, .15, sheet=SHEET)]})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SMALL], [BIG])}
    seen = []

    async def detect(project_id, body, request):
        seen.append(body._timeout_s)
        return {"rooms": [{"room": "403", "verts_norm": RING_403}], "engine": "cells"}
    monkeypatch.setattr(main, "agent_detect_rooms", detect)
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET, "wait_s": 20}, headers=HDR).json()
    assert out["status"] == "done" and len(seen) == 1 and main.SPLIT_MIN_S <= seen[0] <= 20 + main.FLOOR_ROUTE_AFTER_S
    # no time left: the split is not started, the merge still lands
    seen.clear()
    monkeypatch.setattr(main, "FLOOR_ROUTE_AFTER_S", 0.0)
    write_annotations_file(root / "p1" / "takeoff_canvas" / "annotations.json",
                           {**json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text()), "shapes": []})
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET, "wait_s": 0}, headers=HDR).json()
    assert out["status"] == "done" and seen == []
    assert any("out of time" in s.get("why", "") for s in out["split"])
    assert "402/403" in [r for p in out["proposed"] for r in p["rooms"]]


def test_a_merged_room_with_no_floor_codes_goes_in_as_unassigned_floor(env, monkeypatch):
    """Live 2026-10-19, Coffee Shop Georgetown A-1.0: no finish schedule or legend, so the merged dining room / kitchen had no
    codes and was only listed; 5 small rooms (460 SF of a 2,216 SF floor) went on the canvas."""
    import main
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": [
        tag("401", "OFFICE", .75, .2, sheet=SHEET), tag("402", "DINING", .40, .40, sheet=SHEET), tag("403", "KITCHEN", .15, .15, sheet=SHEET)]})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SMALL], [BIG])}
    monkeypatch.setattr(main, "FLOOR_ROUTE_AFTER_S", 0.0)            # no time for a split

    async def detect(project_id, body, request):
        raise AssertionError("no split is started without time for it")
    monkeypatch.setattr(main, "agent_detect_rooms", detect)
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET, "wait_s": 0}, headers=HDR).json()
    assert out["status"] == "done", out
    rooms = {r for p in out["proposed"] for r in p["rooms"]}
    assert any("402" in r and "403" in r for r in rooms), out["proposed"]
    assert {p["finish"] for p in out["proposed"]} == {main.UNASSIGNED_TAG}


def test_floor_takeoff_answers_running_while_the_model_works(env, monkeypatch):
    from test_floor_model import SHEET, HDR
    client, root, calls = env
    calls["status"]["sh_1"] = {"status": "running", "created": 0}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET, "wait_s": 0}, headers=HDR).json()
    assert out["status"] == "running" and out["job_id"] == "sh_1" and "again" in out["next"]
    assert client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}).status_code in (401, 403)


def test_a_reference_callout_cluster_is_not_a_schedule(monkeypatch, tmp_path):
    """Live 2026-10-17, Office A100: the reader's catch-all 'reference' tables ('OPEN POSITION-', 'BIKE RACKS-') spanned
    most of the plan, so real rooms became not_a_room and their tags were dropped as schedule rows. A reference table
    counts only when its title names a schedule-like panel."""
    g = {"tables": [{"sheet": SHEET, "kind": "reference", "title": {"text": "OPEN POSITION-"}, "region": [.1, .1, .9, .9]},
                    {"sheet": SHEET, "kind": "reference", "title": {"text": "PAINT SHEEN LEGEND"}, "region": [.80, .80, .95, .95]}],
         "rooms": [tag("115", "BREAK ROOM", .30, .30)]}
    monkeypatch.setattr(plan_index, "graph", lambda project_dir: g)
    out = C.check(tmp_path, SHEET, [sq(.25, .25, .35, .35, 0), sq(.81, .81, .94, .94, 1)])
    assert out["checks"][0]["verdict"] == "room" and out["checks"][0]["tags"][0]["tag"] == "115"
    assert out["checks"][1]["verdict"] == "not_a_room" and "PAINT SHEEN LEGEND" in out["checks"][1]["why"]


def test_floor_takeoff_creates_missing_floor_conditions_from_the_schedule(env, monkeypatch):
    """A new job has no conditions: floor_takeoff adds one per schedule floor code its rooms use (the chat's idempotent
    add-condition, built from the documents), then proposes under it. A code naming two finishes stays a decision."""
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
            {"key": "401", "cells": {"FLOOR": {"text": "VCT-1"}}}, {"key": "402", "cells": {"FLOOR": {"text": "CPT-01/CPT-02"}}}]}],
        "rooms": [tag("401", "OFFICE", .75, .2, sheet=SHEET), tag("402", "TELLER", .3, .3, sheet=SHEET)]})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SMALL], [[[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5], [0.1, 0.1]]])}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    assert sorted(out["conditions_created"]) == ["CPT-02", "VCT-1"]          # CPT-01 exists (c1)
    by = {p["finish"]: p["rooms"] for p in out["proposed"]}
    assert by["VCT-1"] == ["401"] and by["CPT-01"] == ["402"]                   # the teller carries option A, CPT-01
    assert out["decisions_raised"] == ["Floor finish for 402 (96 SF): the schedule lists CPT-01/CPT-02"]
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    assert sum((c.get("finish_tag") or "") == "VCT-1" for c in doc["conditions"]) == 1
    q = _raised(client, out["decisions_raised"][0])
    assert [o["label"] for o in q["options"]] == ["CPT-01 for the whole room", "CPT-02 for the whole room"] and q["carried"] == "A"


def test_a_condition_the_server_could_not_create_is_reported_refused_and_nothing_proposed_is_not_done(env, monkeypatch):
    """Live 2026-10-27, Office Building A161A: the run's writes were refused (its token revoked), each refused add_condition was only
    logged, the rooms read "no single condition with that tag" in needs_you and the result said status "done" with 0
    proposed. A refused add is an error, its rooms are refused (never needs_you), and nothing proposed is never done."""
    import main
    from fastapi import HTTPException
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
            {"key": "401", "cells": {"FLOOR": {"text": "VCT-1"}}}, {"key": "402", "cells": {"FLOOR": {"text": "VCT-1"}}}]}],
        "rooms": [tag("401", "OFFICE", .75, .2, sheet=SHEET), tag("402", "TELLER", .3, .3, sheet=SHEET)]})

    def refuse(*a, **k):
        raise HTTPException(401, "invalid agent token")
    monkeypatch.setattr(main, "_add_condition_for", refuse)
    calls["click"] = {"feature": None}           # the tags left without a floor find no other room
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SMALL], [[[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5], [0.1, 0.1]]])}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["proposed_count"] == 0 and out["status"] == "none_proposed" and out["next"].startswith("NOTHING WAS PROPOSED")
    assert {"step": "add_condition", "code": "VCT-1", "why": "invalid agent token (401)"} in out["errors"]
    assert out["refused"] and all("could not be created" in r["why"] for r in out["refused"] if r.get("room") in ("401", "402"))
    assert not any("no single condition" in n.get("why", "") for n in out["needs_you"])
    assert sorted(r["room"] for r in out["refused"]) == ["401", "402"]


def test_floor_takeoff_proposes_an_untagged_model_room_under_unassigned_floor(env, monkeypatch):
    """Live 2026-10-17, Restaurant A1.0: the floor model's dining room had no tag; Haiku called it 'exterior strips' and
    dropped 551 SF. A real-size untagged model room is proposed under UNASSIGNED FLOOR and listed for the chat to finish."""
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": []})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SMALL], [[[0.1, 0.1], [0.12, 0.1], [0.12, 0.12], [0.1, 0.12], [0.1, 0.1]]])}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    assert "UNASSIGNED FLOOR" in out["conditions_created"]
    assert out["proposed"][0]["finish"] == "UNASSIGNED FLOOR" and out["proposed"][0]["rooms"] == ["untagged"]   # the 36 SF room
    assert out["decisions_raised"] == ["Floor finish for untagged (36 SF): not given on the plans"]
    assert any("small untagged" in n["why"] for n in out["needs_you"])                                          # the 0.24 SF piece


def test_a_room_nothing_else_answers_takes_the_finish_read_off_the_sheet(env, monkeypatch):
    """owner 2026-10-20: one general fallback instead of a rule per drafting convention. A room no schedule row, printed
    code, callout or hatch answers gets the floor code a vision read finds printed on the sheet; the rest stay UNASSIGNED."""
    import main
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": []})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SMALL], [BIG])}
    asked = []

    def read(project_id, sheet_id, rooms):
        asked.append([r[0] for r in rooms])
        big = max(rooms, key=lambda r: r[0])                         # one of the two rooms is read, the other is not
        return {big[0]: {"code": "CPT-7", "seen": "the CPT-7 bubble in the room"}}
    monkeypatch.setattr(main, "_vision_finishes", read)
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    assert out["status"] == "done" and len(asked) == 1 and len(asked[0]) == 2
    by = {p["finish"]: p["rooms"] for p in out["proposed"]}
    assert "CPT-7" in by and "CPT-7" in out["conditions_created"]
    assert [v["code"] for v in out["finish_read_off_the_sheet"]] == ["CPT-7"]
    assert "UNASSIGNED FLOOR" in by                                 # the room the read could not answer


def test_the_chat_cannot_withdraw_a_floor_model_room_but_can_withdraw_its_own_traces(env, monkeypatch):
    """Live 2026-10-17, Restaurant A1.0: Haiku withdrew the floor model's 561 SF storefront band twice ('outside the
    building'); the answer key has it as a 551.6 SF room. Model rooms stay for the person to decide."""
    from test_floor_model import BASE, SHEET, HDR, fc, SQUARE
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE])}
    room = client.get(BASE + "/sh_1", headers=HDR).json()["rooms"][0]["candidate_id"]
    p = client.post("/api/projects/p1/canvas/agent-candidates/propose", json={"candidate_ids": [room], "condition_id": "c1"}, headers=HDR).json()
    sid = p["shape_ids"][0]
    w = client.post("/api/projects/p1/canvas/agent-shapes/withdraw", json={"shape_ids": [sid]}, headers=HDR).json()
    assert w["results"][sid] == "refused_model_floor" and w["withdrawn"] == 0 and "reason" in w["note"]
    _propose_corner(client, root)                                   # a detector trace the chat made itself
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    own = next(s["id"] for s in doc["shapes"] if s["id"] != sid)
    assert client.post("/api/projects/p1/canvas/agent-shapes/withdraw", json={"shape_ids": [own]}, headers=HDR).json()["withdrawn"] == 1


def test_the_chat_withdraws_a_floor_model_room_with_a_reason_and_the_room_is_kept_to_put_back(env, monkeypatch):
    """owner 2026-10-19 ("withdraw floor-model rooms we need this as a feature"): AU Associates #9 draws the same floor
    twice and the chat could not remove the 28 duplicate rooms. With a reason it can; the tombstone keeps the room."""
    from test_floor_model import BASE, SHEET, HDR, fc, SQUARE
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE])}
    room = client.get(BASE + "/sh_1", headers=HDR).json()["rooms"][0]["candidate_id"]
    sid = client.post("/api/projects/p1/canvas/agent-candidates/propose", json={"candidate_ids": [room], "condition_id": "c1"},
                      headers=HDR).json()["shape_ids"][0]
    short = client.post("/api/projects/p1/canvas/agent-shapes/withdraw", json={"shape_ids": [sid], "reason": "dup"}, headers=HDR).json()
    assert short["results"][sid] == "refused_model_floor"
    why = "the floor pattern plan on the right repeats the finish plan on the left"
    # A reason the server's own floor review does not back is not enough (open-model eval 2026-10-20: DeepSeek withdrew
    # all of Coffee Shop I105's rooms as a "duplicate set" and Set R's 434.7 SF room as "exterior walk").
    import main
    monkeypatch.setattr(main, "_floor_review", lambda pid, sheet: {"flags": [], "actionable": 0, "totals": {}})
    kept = client.post("/api/projects/p1/canvas/agent-shapes/withdraw", json={"shape_ids": [sid], "reason": why}, headers=HDR).json()
    assert kept["results"][sid] == "refused_model_floor_unconfirmed" and kept["withdrawn"] == 0
    assert kept["unconfirmed"][0]["shape_id"] == sid and "say so in your reply" in kept["note"]
    # The review sees the same floor drawn twice and drops this copy: now it goes.
    monkeypatch.setattr(main, "_floor_review", lambda pid, sheet: {"flags": [
        {"kind": "duplicate_drawing", "shape_ids": [sid], "keep_shape_ids": ["other"], "sf": 100.0}], "actionable": 1})
    w = client.post("/api/projects/p1/canvas/agent-shapes/withdraw", json={"shape_ids": [sid], "reason": why}, headers=HDR).json()
    assert w["results"][sid] == "withdrawn" and w["withdrawn"] == 1 and w["model_rooms_withdrawn"][0]["shape_id"] == sid
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    assert sid not in {s["id"] for s in doc["shapes"]}
    tomb = next(t for t in doc["rejected_proposals"] if t["shape_id"] == sid)
    assert tomb["reason"] == why and tomb["shape"]["id"] == sid and tomb["shape"]["verts_norm"]


def test_the_withdraw_line_says_what_was_actually_withdrawn():
    """Live 2026-10-17: the step read 'withdrew 3' while the server kept all three floor-model rooms."""
    import agent_tools
    res = {"json": {"withdrawn": 0, "results": {"a": "refused_model_floor", "b": "refused_model_floor", "c": "withdrawn"}}}
    res["json"]["withdrawn"] = 1
    line = agent_tools.summarize("withdraw_proposal", {"shape_ids": ["a", "b", "c"]}, res)
    assert line == "withdraw_proposal — withdrew 1 pending proposal(s); 2 floor-model room(s) kept for you to decide"


def test_floor_takeoff_carries_one_open_area_of_mixed_finishes_and_raises_a_decision(env, monkeypatch):
    """Live 2026-10-17, Set G A130: one model room held the gym floor (RF-1), lobby (CT-1), studios and break
    room (VCT-1) with no walls between them; the detector could not split it, so it was left out of the takeoff."""
    import main
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
            {"key": "401", "cells": {"FLOOR": {"text": "VCT-1"}}}, {"key": "402", "cells": {"FLOOR": {"text": "CPT-01"}}},
            {"key": "403", "cells": {"FLOOR": {"text": "CPT-01"}}}]}],
        "rooms": [tag("401", "BREAK", .15, .15, sheet=SHEET), tag("402", "GYM", .40, .40, sheet=SHEET),
                  tag("403", "STUDIO", .40, .15, sheet=SHEET)]})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([BIG])}

    async def detect(project_id, body, request):          # nothing closes: no walls between them
        return {"rooms": [], "engine": "cells"}
    monkeypatch.setattr(main, "agent_detect_rooms", detect)
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    [row] = out["proposed"]
    assert row["finish"] == "CPT-01" and len(row["rooms"]) == 1 and set(row["rooms"][0].split("/")) == {"401", "402", "403"}
    [title] = out["decisions_raised"]
    assert title.startswith("Floor finish for open area") and "CPT-01, VCT-1" in title
    q = _raised(client, out["decisions_raised"][0])
    assert q["carried"] == "A" and q["options"][0]["label"].startswith("CPT-01") and "VCT-1 for 401" in q["options"][1]["label"]
    assert any("different floor codes" in n["why"] for n in out["needs_you"])
    floor = [s for s in json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())["shapes"]
             if s["measure_role"] == "floor_area"]
    assert len(floor) == 1 and round(floor[0]["computed"]["area_sf"]) == 96


def test_floor_takeoff_carries_the_open_area_left_after_a_split_when_its_rooms_mix_finishes(env, monkeypatch):
    """Live 2026-10-17, Set G A130: when the detector splits an enclosed room out of the gym, what is left holds
    rooms of several floor codes; it went to the chat instead of the canvas. It now carries the most-used finish."""
    import main
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
            {"key": "402", "cells": {"FLOOR": {"text": "VCT-1"}}}, {"key": "403", "cells": {"FLOOR": {"text": "CPT-01"}}},
            {"key": "404", "cells": {"FLOOR": {"text": "RF-1"}}}, {"key": "405", "cells": {"FLOOR": {"text": "RF-1"}}}]}],
        "rooms": [tag("402", "LOBBY", .45, .45, sheet=SHEET), tag("403", "CONFERENCE", .15, .15, sheet=SHEET),
                  tag("404", "GYM", .40, .20, sheet=SHEET), tag("405", "STRETCH", .20, .40, sheet=SHEET)]})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([BIG])}

    async def detect(project_id, body, request):          # only the conference room closes
        return {"rooms": [{"room": "403", "verts_norm": RING_403}], "engine": "cells"}
    monkeypatch.setattr(main, "agent_detect_rooms", detect)
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    by_finish = {r["finish"]: r["rooms"] for r in out["proposed"]}
    assert by_finish["CPT-01"] == ["403"]
    [open_label] = by_finish["RF-1"]
    assert open_label.startswith("open area:") and "404" in open_label and "402" in open_label
    [title] = out["decisions_raised"]
    assert title.startswith("Floor finish for open area") and "RF-1" in title and "VCT-1" in title
    floor = [s for s in json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())["shapes"]
             if s["measure_role"] == "floor_area"]
    assert sorted(round(s["computed"]["area_sf"]) for s in floor) == [24, 72]       # the whole 96 SF merge is on the canvas


def test_a_split_never_takes_floor_out_of_the_takeoff_when_the_sheet_gives_no_floor_codes(env, monkeypatch):
    """Live 2026-10-21, Hotel A1.2 (no floor codes on the sheet): unsplit, the 1,342 SF merged area went in whole as
    UNASSIGNED FLOOR; once a faster call had time to split it, rooms 336 and 300 (107 SF) went in and the 1,234 SF left
    between them was only listed. The open area left by a split goes in too: the merged area's SF is all on the canvas."""
    import main
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {          # room tags, no finish schedule: no floor codes at all
        "tables": [], "rooms": [tag("402", "CORRIDOR", .45, .45, sheet=SHEET), tag("403", "LINEN", .15, .15, sheet=SHEET)]})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([BIG])}

    async def detect(project_id, body, request):          # only the linen room closes
        return {"rooms": [{"room": "403", "verts_norm": RING_403}], "engine": "cells"}
    monkeypatch.setattr(main, "agent_detect_rooms", detect)
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    assert {(s["room"], s["kept"]) for s in out["split"]} == {("403", True)}
    rooms = [r for p in out["proposed"] for r in p["rooms"]]
    assert "403" in rooms and any(r.startswith("open area:") and "402" in r for r in rooms)
    floor = [s for s in json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())["shapes"]
             if s["measure_role"] == "floor_area"]
    assert sorted(round(s["computed"]["area_sf"]) for s in floor) == [24, 72]       # 96 SF merged area = 24 + 72, all on
    assert abs(sum(s["computed"]["area_sf"] for s in floor) - 96) < 0.5          # the canvas: the remainder is its own shape
    assert any(n["room"].startswith("open area:") and "UNASSIGNED FLOOR" in n["why"] for n in out["needs_you"])
    assert any("402" in t and "not given on the plans" in t for t in out["decisions_raised"])


def test_floor_takeoff_reports_a_model_room_it_had_to_withhold(env, monkeypatch):
    """A room the model found but the candidate contract refused is named in needs_you, never dropped silently."""
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
            {"key": "401", "cells": {"FLOOR": {"text": "CPT-01"}}}, {"key": "402", "cells": {"FLOOR": {"text": "CPT-01"}}}]}],
        "rooms": [tag("401", "OFFICE", .75, .2, sheet=SHEET), tag("402", "GYM", .65, .65, sheet=SHEET)]})
    bowtie = [[0.6, 0.6], [0.8, 0.8], [0.8, 0.6], [0.6, 0.8], [0.6, 0.6]]          # crossing: no lossless repair
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SMALL], [bowtie])}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    assert out["proposed_count"] == 1
    [held] = [n for n in out["needs_you"] if "withheld" in n["why"]]
    assert "floor_model_click" in held["why"] and "say so in the reply" in held["why"]


def test_floor_takeoff_carries_the_neighbor_finish_for_an_untagged_room_and_raises_a_decision(env, monkeypatch):
    """owner 2026-10-17: open finish choices go to the Decisions module, carry option A, and never stop the takeoff."""
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
            {"key": "401", "cells": {"FLOOR": {"text": "CPT-01"}}}]}],
        "rooms": [tag("401", "OFFICE", .75, .2, sheet=SHEET)]})
    beside = [[0.3, 0.1], [0.6, 0.1], [0.6, 0.3], [0.3, 0.3], [0.3, 0.1]]       # untagged 6 x 6 ft, shares SMALL's west wall
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SMALL], [beside])}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    assert out["proposed"] == [{"condition_id": "c1", "finish": "CPT-01", "rooms": ["401", "untagged"]}]
    assert out["decisions_raised"] == ["Floor finish for untagged (36 SF): not given on the plans"]
    q = _raised(client, out["decisions_raised"][0])
    assert q["carried"] == "A" and q["options"][0]["label"].startswith("CPT-01") and q["options"][-1]["label"].startswith("No floor")
    assert "UNASSIGNED FLOOR" not in out["conditions_created"]


def test_floor_takeoff_refuses_a_sheet_whose_rooms_are_floored_on_another_sheet(env, monkeypatch):
    """Live 2026-10-17, Office: the A100 floor plan and the A801 finish plan both got the same rooms (double count)."""
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    other = "plan.pdf#2"
    g = {"tables": [], "rooms": [tag(t, "", x, .2, sheet=s) for s in (SHEET, other) for t, x in (("401", .15), ("402", .25), ("403", .35))]}
    monkeypatch.setattr(plan_index, "graph", lambda d: g)
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    doc["shapes"].append({"id": "shp-x", "sheet_id": other, "condition_id": "c1", "measure_role": "floor_area",
                          "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3]]})
    write_annotations_file(root / "p1" / "takeoff_canvas" / "annotations.json", doc)
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE_ROOMS])}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    assert out["status"] == "already_taken_off" and out["other_sheet"] == other and out["rooms_on_both"] == ["401", "402", "403"]
    assert out["proposed_count"] == 0


SQUARE_ROOMS = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3], [0.1, 0.1]]


def test_one_workspace_can_run_a_stronger_assistant_model(monkeypatch):
    import claude
    monkeypatch.setattr(claude, "hosted_enabled", lambda: True)
    monkeypatch.setenv("OTP_ASSISTANT_MODEL", "claude-sonnet-5-5")
    assert claude.assistant_model() == "claude-sonnet-5-5"
    monkeypatch.setenv("OTP_ASSISTANT_MODEL", "gpt-unknown")                      # not a choice: the default
    assert claude.assistant_model() == "claude-haiku-5-5"


def test_open_area_check_republishes_a_job_whose_candidates_expired(env, monkeypatch):
    """Walkthrough #73: candidates live an hour; the completion check must still find the open area afterwards."""
    from test_floor_model import HDR
    from agent_runtime import candidates
    client, root, calls, first = _merged_job(env, monkeypatch)
    _propose_corner(client, root)
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    for rec in doc[candidates.KEY].values():
        if not rec["submitted"]:
            rec["expires_at"] = "2000-01-01T00:00:00+00:00"            # every unsubmitted candidate has expired
    write_annotations_file(root / "p1" / "takeoff_canvas" / "annotations.json", doc)
    out = client.get("/api/projects/p1/canvas/floor-model-open-areas", headers=HDR).json()
    assert out["unfinished_sf"] == 90.0 and "402 LOBBY" in out["next"]


def test_floor_takeoff_fills_an_enclosed_gap_from_the_model_and_raises_a_decision(env, monkeypatch):
    """Walkthrough #57: closet 118 (tag drawn outside it with a leader) had no shape and nothing flagged it. Four rooms
    around a 4 x 4 ft closet with no tag inside: floor_takeoff clicks the model at the gap and proposes it."""
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    sq4 = lambda x0, y0, x1, y1: [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
    left, right = sq4(0.1, 0.1, 0.3, 0.5), sq4(0.5, 0.1, 0.7, 0.5)
    top, bottom, gap = sq4(0.3, 0.1, 0.5, 0.2333), sq4(0.3, 0.3667, 0.5, 0.5), sq4(0.3, 0.2333, 0.5, 0.3667)
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
            {"key": k, "cells": {"FLOOR": {"text": "CPT-01"}}} for k in ("401", "402", "403", "404")]}],
        "rooms": [tag("401", "", .2, .3, sheet=SHEET), tag("402", "", .6, .3, sheet=SHEET),
                  tag("403", "", .4, .15, sheet=SHEET), tag("404", "", .4, .45, sheet=SHEET)]})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([left], [right], [top], [bottom])}
    calls["click"] = {"feature": fc([gap])["features"][0], "source": "room"}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    rooms = out["proposed"][0]["rooms"]
    assert sorted(rooms) == ["401", "402", "403", "404", "enclosed space"]
    assert any("enclosed space" in t for t in out["decisions_raised"])


def test_floor_takeoff_takes_an_untagged_rooms_finish_from_the_callout_inside_it(env, monkeypatch):
    """Live 2026-10-18, Multi-Trade A1.1 fresh upload: no room numbers, finishes given by "T-M1 / B-M1" callout stacks. Every
    model room landed as UNASSIGNED FLOOR, so the schedule check, base and transitions found nothing. The callout inside
    a room gives its finish; a room with no callout stays UNASSIGNED (never carried from its neighbour) and is listed."""
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    t = lambda text, x, y: {"sheet": SHEET, "text": text, "bbox": [x - .004, y - .003, x + .004, y + .003]}  # noqa: E731
    legend = [{"key": k, "cells": {"DESCRIPTION": {"text": d}}} for k, d in (
        ("T-M1", "PORCELAIN TILE"), ("T-M2", "PORCELAIN TILE 6X24"), ("B-M1", "TILE COVE BASE"), ("B-M2", "VINYL COVE BASE"))]
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"sheet": SHEET, "kind": "finish", "title": {"text": "FINISH LEGEND"}, "rows": legend,
                    "region": [.0, .9, .05, .99]}],
        "rooms": [], "tags": [t("T-M1", .75, .2), t("B-M1", .75, .21), t("T-M2", .3, .3), t("B-M2", .3, .29),
                              t("T-M1", .02, .95)]})        # the legend's own row: not a plan callout
    near = [[0.6, 0.31], [0.9, 0.31], [0.9, 0.5], [0.6, 0.5], [0.6, 0.31]]       # touches the T-M1 room, no callout
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SMALL], [BIG], [near])}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    by = {p["finish"]: p["rooms"] for p in out["proposed"]}
    assert by == {"T-M1": ["T-M1 (callout)"], "T-M2": ["T-M2 (callout)"], "UNASSIGNED FLOOR": ["untagged"]}
    assert {"T-M1", "T-M2", "UNASSIGNED FLOOR"} <= set(out["conditions_created"])
    assert any("no floor finish callout" in n["why"] for n in out["needs_you"])
    [title] = out["decisions_raised"]
    assert "not given on the plans" in title
    q = _raised(client, out["decisions_raised"][0])
    assert q["options"][0]["label"] == "UNASSIGNED FLOOR"                 # not the neighbour's T-M1


def test_floor_takeoff_waits_for_the_index_instead_of_taking_off_blind(env, monkeypatch):
    """Live 2026-10-19, finaltrial: floor_takeoff ran at 6 of 36 pages read; with no room finish schedule indexed yet the
    rooms came back without finishes and nothing said why. While the set is still being read it proposes nothing."""
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": []})
    monkeypatch.setattr(plan_index, "summary", lambda pid, sheets=True: {"state": "indexing", "pages_read": 6, "pages_total": 36})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SMALL])}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    assert out["status"] == "index_reading" and out["proposed_count"] == 0 and "6 of 36" in out["next"]


def test_a_room_without_a_schedule_row_takes_the_floor_code_printed_inside_it():
    """Live 2026-10-19, Restaurant A120: no room schedule; each room's floor code is a boxed label inside it,
    defined in the sheet's finish legend. Every room came back UNASSIGNED FLOOR."""
    from shapely.geometry import Point, box
    rooms = {"kitchen": box(0.6, 0.1, 0.8, 0.4), "dining": box(0.6, 0.4, 0.8, 0.9)}
    tags = [{"tag": "103", "x": 0.7, "y": 0.2}, {"tag": "109", "x": 0.65, "y": 0.3},
            {"tag": "101", "x": 0.7, "y": 0.8}, {"tag": "102", "x": 0.7, "y": 0.5}, {"tag": "200", "x": 0.1, "y": 0.1}]
    words = [{"text": "F-F3", "bbox": [0.70, 0.25, 0.72, 0.26]},          # inside the kitchen
             {"text": "F-F1", "bbox": [0.70, 0.70, 0.72, 0.71]},          # inside the dining room
             {"text": "F-F1", "bbox": [0.20, 0.30, 0.22, 0.31]},          # the legend
             {"text": "F-F3", "bbox": [0.20, 0.33, 0.22, 0.34]},
             {"text": "F-X9", "bbox": [0.75, 0.15, 0.77, 0.16]}]          # inside the kitchen, but no legend entry
    out = C.inline_floor_codes(words, tags, rooms, {"102": {"floor": "CPT-01"}})
    assert out == {"103": {"floor": "F-F3", "from": "inline"}, "109": {"floor": "F-F3", "from": "inline"},
                   "101": {"floor": "F-F1", "from": "inline"}}            # 102 keeps its schedule row; 200 is in no room
    # OCR-read labels (the index skips small boxed text) count under the same legend test
    read = [("F-F3", Point(0.7, 0.6))]
    two = C.inline_floor_codes(words, tags, rooms, {}, read)
    assert two["101"]["floor"] == "F-F1" and two["102"]["floor"] == "F-F3"   # each tag takes the nearest code
    assert C.inline_floor_codes([w for w in words if w["bbox"][0] > 0.5], tags, rooms, {}) == {}   # no legend: nothing


def test_floor_code_pattern_takes_floor_codes_not_wall_or_base_codes():
    for code in ("F-F1", "F-T2", "CPT-01", "LVT1", "VCT-2", "SC-1", "RF-1", "FL-3"):
        assert C.FLOOR_CODE.match(code), code
    for code in ("B-M1", "WF-F1", "P-4", "A111", "104", "B-T3", "WF-T1", "FTS-4", "TS-1", "TR-2"):
        assert not C.FLOOR_CODE.match(code), code


def test_a_stacked_room_tag_gives_its_floor_line_in_the_order_the_sheet_key_gives():
    """Live 2026-10-19, Bank A-121: each room tag is "106 / PT-500 / CPT-420 / WB-402" (number / wall / floor / base)
    and the floor plan key says so. A stack missing a line is not read (every code under it would shift)."""
    def w(text, x, y, h=0.004):
        return {"text": text, "bbox": [x - 0.006, y - h / 2, x + 0.006, y + h / 2]}
    key = [w("000", 0.8, 0.70), w("ROOM", 0.82, 0.70), w("NUMBER", 0.835, 0.70),
           w("XX-000", 0.8, 0.706), w("WALL", 0.82, 0.706), w("FINISH", 0.835, 0.706),
           w("XX-000", 0.8, 0.712), w("FLOOR", 0.82, 0.712), w("FINISH", 0.835, 0.712),
           w("WB-000", 0.8, 0.718), w("BASE", 0.82, 0.718), w("FINISH", 0.835, 0.718)]
    rooms = [w("106", 0.3, 0.4), w("PT-500", 0.3, 0.406), w("CPT-420", 0.3, 0.412), w("WB-402", 0.3, 0.418),
             w("119", 0.5, 0.4), w("PT-500", 0.5, 0.406), w("SC", 0.5, 0.412), w("WB-402", 0.5, 0.418),
             w("118", 0.6, 0.4), w("PT-500", 0.6, 0.406), w("WB-402", 0.6, 0.412)]                  # no floor line
    tags = [{"tag": t, "x": x, "y": 0.4} for t, x in (("106", 0.3), ("119", 0.5), ("118", 0.6))]
    out = C.stacked_tag_codes(key + rooms, tags, {})
    assert {k: v["floor"] for k, v in out.items()} == {"106": "CPT-420", "119": "SC"}
    assert {k: v.get("base") for k, v in out.items()} == {"106": "WB-402", "119": "WB-402"}
    assert C.stacked_tag_codes(rooms, tags, {}) == {}                    # no key on the sheet: nothing is guessed


def test_a_stack_without_a_base_line_never_takes_a_callout_printed_below_it_as_base():
    """Live 2026-10-19, Bank A-121: restrooms 113/114 are tagged "113 / PT-501* / T-402" with no base line, and an FTS-4
    transition callout is printed further down: the base line is only read at the stack's own line pitch."""
    def w(text, x, y, h=0.004):
        return {"text": text, "bbox": [x - 0.006, y - h / 2, x + 0.006, y + h / 2]}
    key = [w("000", 0.8, 0.70), w("ROOM", 0.82, 0.70), w("NUMBER", 0.835, 0.70),
           w("XX-000", 0.8, 0.706), w("WALL", 0.82, 0.706), w("FINISH", 0.835, 0.706),
           w("XX-000", 0.8, 0.712), w("FLOOR", 0.82, 0.712), w("FINISH", 0.835, 0.712),
           w("WB-000", 0.8, 0.718), w("BASE", 0.82, 0.718), w("FINISH", 0.835, 0.718)]
    page = [w("113", 0.3, 0.4), w("PT-501*", 0.3, 0.406), w("T-402", 0.3, 0.412), w("FTS-4", 0.299, 0.424)]
    out = C.stacked_tag_codes(key + page, [], {})
    assert out["113"]["floor"] == "T-402" and "base" not in out["113"]


def test_a_table_titled_with_a_cross_reference_sentence_is_not_a_schedule(env):
    """Live 2026-10-19, Bank A-121: the index read a "finish" table titled "REFER TO FINISH SCHEDULE." over the plan's
    lower half; every room under it was dropped as on a schedule and its room tags hidden."""
    client, root, calls = env
    graph = {"tables": [{"sheet": SHEET, "kind": "finish", "title": {"text": "REFER TO FINISH SCHEDULE."}, "region": [0.1, 0.5, 0.9, 0.8]},
                        {"sheet": SHEET, "kind": "room-finish", "title": {"text": "ROOM FINISH SCHEDULE"}, "region": [0.0, 0.0, 0.1, 0.1]}],
             "rooms": [{"sheet": SHEET, "tag": "101", "name": "LOBBY", "bbox": [0.4, 0.6, 0.42, 0.62]}]}
    tags, tables, _ = C.sheet_index(root, SHEET, graph)
    assert [t["tag"] for t in tags] == ["101"] and [n for n, _ in tables] == ["ROOM FINISH SCHEDULE"]


def test_an_open_area_takes_the_floor_codes_read_off_its_room_tags(env, monkeypatch):
    """Live 2026-10-19, Bank A-121: no schedule row for the tags in the open area; each tag's stack gives its code.
    The open area left after the enclosed rooms was labelled from the index's schedule only and went unproposed."""
    import main
    from test_floor_model import SHEET
    client, root, calls, first = _merged_job(env, monkeypatch)
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": [tag("401", "OFFICE", .15, .15, sheet=SHEET),
                                                                                tag("402", "LOBBY", .40, .40, sheet=SHEET)]})
    _propose_corner(client, root)
    owner = next(iter(json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())["_floor_model_jobs"].values()))["owner"]
    [bare] = main._floor_open_areas("p1", owner, SHEET)
    assert bare["floor"] == []                                            # nothing to carry from the index alone
    [read] = main._floor_open_areas("p1", owner, SHEET, {"402": {"floor": "CPT-01", "from": "tag"}})
    assert read["floor"] == ["CPT-01"] and read["condition_id"] == "c1"


def test_a_space_dropped_as_no_floor_never_comes_back_inside_the_open_area(env, monkeypatch):
    """Live 2026-10-19, Bank v2: the room check dropped the elevator cars and the chase, then the open area
    (merged rooms minus the floor shapes) proposed them again. The dropped spaces count as taken."""
    import main
    from shapely.geometry import box
    from test_floor_model import SHEET
    client, root, calls, first = _merged_job(env, monkeypatch)
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": [tag("401", "OFFICE", .15, .15, sheet=SHEET),
                                                                                tag("402", "LOBBY", .40, .40, sheet=SHEET)]})
    _propose_corner(client, root)
    owner = next(iter(json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())["_floor_model_jobs"].values()))["owner"]
    [whole] = main._floor_open_areas("p1", owner, SHEET)
    [cut] = main._floor_open_areas("p1", owner, SHEET, None, [box(0.35, 0.35, 0.45, 0.45)])     # an elevator in the open area
    assert cut["area_sf"] < whole["area_sf"]

def test_a_room_tag_the_index_missed_is_found_on_the_page_by_its_full_stack():
    """Live 2026-10-19, Bank A-121: the index listed 13 of 20 room tags (none of 101-107); a number on the page with a
    full stack under it, in the sheet key's order, is a room tag too, and carries its position."""
    def w(text, x, y, h=0.004):
        return {"text": text, "bbox": [x - 0.006, y - h / 2, x + 0.006, y + h / 2]}
    key = [w("000", 0.8, 0.70), w("ROOM", 0.82, 0.70), w("NUMBER", 0.835, 0.70),
           w("XX-000", 0.8, 0.706), w("WALL", 0.82, 0.706), w("FINISH", 0.835, 0.706),
           w("XX-000", 0.8, 0.712), w("FLOOR", 0.82, 0.712), w("FINISH", 0.835, 0.712),
           w("WB-000", 0.8, 0.718), w("BASE", 0.82, 0.718), w("FINISH", 0.835, 0.718)]
    page = [w("103", 0.3, 0.4), w("PT-500", 0.3, 0.406), w("T-501", 0.3, 0.412), w("WB-402", 0.3, 0.418),
            w("50", 0.5, 0.4), w("A", 0.5, 0.406), w("B", 0.5, 0.412), w("C", 0.5, 0.418)]     # not a finish stack
    out = C.stacked_tag_codes(key + page, [], {})
    assert set(out) == {"103"} and out["103"]["floor"] == "T-501" and abs(out["103"]["x"] - 0.3) < 1e-6


def test_a_matrix_schedule_gives_the_finish_number_not_its_check_marks(monkeypatch, tmp_path):
    """Live 2026-10-19, Sierra A8.1: a matrix schedule checks a column per material ("■" under VCT/LVT) and gives the code
    under FINISH NO. ("131 / 132"); every room read "■" as its floor code and all 20 rooms went to UNASSIGNED FLOOR."""
    import floor_auto
    import main
    cell = lambda t: {"text": t}  # noqa: E731
    graph = {"rooms": [tag("102", "SALES", .20, .50)],
             "tables": [{"sheet": SHEET, "kind": "room-finish", "region": [.40, .22, .61, .40], "rows": [
                 {"key": "102", "cells": {"NO.": cell("102"), "FLOOR 3": cell("■"), "FLOOR 6": cell("131 / 132"),
                                          "BASE": cell("■"), "BASE 3": cell("276")}},
                 {"key": "110", "cells": {"NO.": cell("110"), "FLOOR 2": cell("■"), "FLOOR 3": cell("■"),
                                          "FLOOR 6": cell("112"), "BASE": cell("■ ■"), "BASE 3": cell("276")}},
                 {"key": "117", "cells": {"NO.": cell("117"), "FLOOR 4": cell("✓")}}]}]}
    monkeypatch.setattr(plan_index, "graph", lambda project_dir: graph)
    _tags, _tables, schedule = C.sheet_index(tmp_path, SHEET)
    assert schedule == {"102": {"floor": "131 / 132", "base": "276"}, "110": {"floor": "112", "base": "276"}}
    assert main._finish_codes("131 / 132") == ["131", "132"] and main._finish_codes("12' - 2\"") == []
    rows = floor_auto.schedule_rows(graph)
    assert rows["110"]["floor_codes"] == ["112"] and rows["102"]["base_codes"] == ["276"] and "117" not in rows


def test_inline_codes_skip_what_the_legend_line_names_as_a_wall_or_ceiling_finish():
    """Live 2026-10-19, Ice Cream Shop Fishers A115: rooms print their floor tile (T-02, T-03) beside paint and FRP callouts; the
    kitchen went in as 276 SF of floor under FRP-01 and the tile codes never matched. The legend line beside each code
    ("T-02 QUARRY TILE", "PT-02 PAINT", "FRP-01 FRP") says which are floors."""
    from shapely.geometry import box
    w = lambda t, x, y: {"text": t, "bbox": [x, y, x + .03, y + .01]}  # noqa: E731
    words = [w("T-02", .05, .80), w("QUARRY", .09, .80), w("TILE", .13, .80),
             w("PT-02", .05, .82), w("PAINT", .09, .82), w("SHERWIN", .13, .82),
             w("FRP-01", .05, .84), w("FRP", .09, .84), w("CRANE", .13, .84),
             w("T-03", .05, .86), w("HEX", .09, .86), w("TILE", .13, .86),
             w("PT-02", .42, .20), w("T-02", .45, .30),                      # inside room 101: paint callout, floor code
             w("FRP-01", .62, .25), w("T-03", .70, .32)]                     # inside room 102
    rooms = {"a": box(.4, .1, .6, .4), "b": box(.6, .1, .8, .4)}
    tags = [{"tag": "101", "x": .5, "y": .35}, {"tag": "102", "x": .7, "y": .2}]
    assert C.inline_floor_codes(words, tags, rooms, {}) == {"101": {"floor": "T-02", "from": "inline"},
                                                            "102": {"floor": "T-03", "from": "inline"}}


def test_a_plan_numbered_differently_from_its_schedule_never_takes_the_schedules_finishes():
    """Live 2026-10-19, Sierra Trading Post A8.1 (a revision): the plan's 108 ASM, 110 L.P. OFFICE, 111 MEN'S are the
    schedule's 108 MEN'S TOILET, 110 JANITOR'S CLOSET, 111 L.P. OFFICE; by number the sales floor took the toilets' tile.
    One misread name on an otherwise matching plan changes nothing."""
    sched = {"108": {"floor": "242", "name": "MEN'S TOILET"}, "110": {"floor": "112", "name": "JANITOR'S CLOSET"},
             "111": {"floor": "132", "name": "L.P. OFFICE"}, "112": {"floor": "132", "name": "HALL AT CASH"},
             "105": {"floor": "131", "name": "ADA #2"}}
    plan = [{"tag": "108", "name": "ASM"}, {"tag": "110", "name": "L.P. OFFICE"}, {"tag": "111", "name": "MEN'S"},
            {"tag": "112", "name": "WOMEN'S"}, {"tag": "105", "name": "LOUNGE"}]
    assert set(C.schedule_name_conflicts(plan, sched)) == {"108", "110", "111", "112", "105"}
    same = [{"tag": "108", "name": "MENS"}, {"tag": "110", "name": "JANITOR"}, {"tag": "111", "name": "LP OFFICE"},
            {"tag": "112", "name": "HALL @ CASH"}, {"tag": "105", "name": "STORAGE"}]       # one misread name
    assert C.schedule_name_conflicts(same, sched) == {}
    assert C.names_agree("CONF.", "CONFERENCE ROOM") and C.names_agree("", "ANYTHING") and not C.names_agree("ASM", "MEN'S TOILET")


def test_the_schedule_row_keeps_its_room_name(monkeypatch, tmp_path):
    cell = lambda t: {"text": t}  # noqa: E731
    graph = {"rooms": [], "tables": [{"sheet": SHEET, "kind": "room-finish", "region": [.4, .2, .6, .4], "rows": [
        {"key": "108", "cells": {"NO.": cell("108"), "ROOM": cell("MEN'S TOILET"), "FLOOR 4": cell("■"), "FLOOR 6": cell("242")}}]}]}
    monkeypatch.setattr(plan_index, "graph", lambda project_dir: graph)
    assert C.sheet_index(tmp_path, SHEET)[2] == {"108": {"floor": "242", "name": "MEN'S TOILET"}}


def test_a_finish_read_off_the_sheet_counts_only_when_the_code_is_printed_there(monkeypatch, tmp_path):
    import io
    from types import SimpleNamespace
    from PIL import Image
    from shapely.geometry import box
    import claude
    import main
    import sheet_image
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(buf, format="PNG")
    monkeypatch.setattr(sheet_image, "render_sheet_image", lambda *a, **k: (buf.getvalue(), {}))
    monkeypatch.setattr(main, "_floor_takeoff_geometry", lambda pid, ids: {"a": box(0.1, 0.1, 0.3, 0.3), "b": box(0.4, 0.1, 0.6, 0.3)})
    monkeypatch.setattr(C, "native_words", lambda src, sid: [{"text": "CPT-7"}, {"text": "LVT-2"}])
    monkeypatch.setattr(main, "_index_lines", lambda pid, sid: [])
    monkeypatch.setattr(claude, "is_configured", lambda: True)
    reply = '{"R1": {"code": "CPT-7", "seen": "bubble"}, "R2": {"code": "CPT-9", "seen": "made up"}}'

    class Client:
        class messages:
            @staticmethod
            def create(**kw):
                return SimpleNamespace(content=[SimpleNamespace(type="text", text=reply)])
    monkeypatch.setattr(claude, "get_client", lambda: Client())
    out = main._vision_finishes("p1", "set.pdf", [("a", "101", "101"), ("b", "102", "102")])
    assert out == {"a": {"code": "CPT-7", "seen": "bubble"}}           # CPT-9 is printed nowhere on the sheet


def test_a_code_read_by_eye_counts_when_its_parts_are_printed():
    """Live 2026-10-20, Hampton Inn A-124: "T 10", "CP 13" are a letter and a number printed apart (two words)."""
    import main
    printed = {"T", "10", "CP", "13", "CPT4"}
    assert main._code_printed("T 10", printed) and main._code_printed("T10", printed) and main._code_printed("CP-13", printed)
    assert main._code_printed("CPT-4", printed)
    assert not main._code_printed("CP 99", printed) and not main._code_printed("X 10", printed)


def test_floor_takeoff_leaves_an_enlarged_plan_beside_the_main_plan(env, monkeypatch):
    """owner 2026-10-20: "i dont want us doing the detail or enlarged plans that are supplmental to the main sheet were
    doing a takeoff on". The floor model outlines the main plan and the enlarged restroom plan drawn beside it; only the
    main plan is taken off, and the enlarged view's rooms are listed as dropped with why."""
    import pdf_fixtures
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    pdf = root / "p1" / "source" / "plan.pdf"
    doc = pdf_fixtures.open(pdf)
    doc[15].insert_text((124, 222), "ENLARGED RESTROOM PLAN", fontsize=5)
    doc[15].insert_text((20, 120), "FLOOR PLAN", fontsize=5)
    doc.save(pdf)
    doc.close()
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": []})
    main_plan = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3], [0.1, 0.1]]
    enlarged = [[0.6, 0.6], [0.8, 0.6], [0.8, 0.7], [0.6, 0.7], [0.6, 0.6]]
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([main_plan], [enlarged])}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    assert out["proposed_count"] == 1
    assert any("ENLARGED RESTROOM PLAN" in d["why"] for d in out["dropped"])


@pytest.mark.parametrize("labels,why", [
    ([((124, 222), "ENLARGED RR"), ((20, 120), "FLOOR PLAN")], "ENLARGED RR"),                       # QA 2026-10-27, BRI
    ([((124, 216), "2 RESTROOM PLAN"), ((124, 222), 'SCALE: 1/2" = 1\'-0"'), ((20, 98), "1 FINISH FLOOR PLAN"),
      ((20, 104), 'SCALE: 1/4" = 1\'-0"')], "RESTROOM PLAN"),                         # QA 2026-10-27/29, Coffee Shop A2.0 / #5
    ([((124, 216), "2 VESTIBULE"), ((124, 222), 'SCALE: 1/2" = 1\'-0"'), ((20, 98), "1 FINISH FLOOR PLAN"),
      ((20, 104), 'SCALE: 1/4" = 1\'-0"')], "a drawing at"),               # no room-type title: the printed scale says it
])
def test_an_inset_named_only_enlarged_or_drawn_at_another_scale_is_left(env, monkeypatch, labels, why):
    """BRI ID101's "ENLARGED RR" inset (no word PLAN) came back as 257 SF at the main plan's scale; Coffee Shop A2.0's
    "2 RESTROOM PLAN" at 1/2" beside the 1/4" floor plan was counted again."""
    import pdf_fixtures
    from test_floor_model import SHEET, HDR, fc
    client, root, calls = env
    pdf = root / "p1" / "source" / "plan.pdf"
    doc = pdf_fixtures.open(pdf)
    for at, text in labels:
        doc[15].insert_text(at, text, fontsize=5)
    doc.save(pdf)
    doc.close()
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": []})
    main_plan = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3], [0.1, 0.1]]
    enlarged = [[0.6, 0.6], [0.8, 0.6], [0.8, 0.7], [0.6, 0.7], [0.6, 0.6]]
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([main_plan], [enlarged])}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    assert out["proposed_count"] == 1
    assert any(why in d["why"] for d in out["dropped"]), {k: out.get(k) for k in ("dropped", "needs_you", "proposed_count")}


def test_the_finish_read_goes_to_the_assistants_deepseek_never_to_claude(env, monkeypatch):
    # live 2026-10-20: the finish read sent the DeepSeek id down the Claude route and got model_not_allowed.
    # It reads with the assistant's own client (DeepSeek through the gateway's OpenRouter route); Claude is never called.
    import io
    import types
    import claude
    import floor_model_check
    import llm
    import main
    import sheet_image
    from PIL import Image
    from shapely.geometry import box
    png = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(png, format="PNG")
    monkeypatch.setattr(main, "_floor_takeoff_geometry", lambda pid, ids: {i: box(0.2, 0.2, 0.4, 0.4) for i in ids})
    monkeypatch.setattr(sheet_image, "render_sheet_image", lambda *a, **k: (png.getvalue(), None))
    monkeypatch.setattr(floor_model_check, "native_words", lambda *a, **k: [{"text": "CPT-1"}])
    monkeypatch.setattr(main, "_index_lines", lambda *a, **k: [])
    monkeypatch.setattr(claude, "is_configured", lambda: True)
    monkeypatch.setattr(claude, "hosted_enabled", lambda: True)
    monkeypatch.setattr(claude, "assistant_model", lambda: "deepseek/deepseek-v4.1-flash")
    monkeypatch.setattr(claude, "get_client", lambda: (_ for _ in ()).throw(AssertionError("Claude was called")))
    asked = []

    class Messages:
        def create(self, **kw):
            asked.append(kw)
            return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text='{"R1": {"code": "CPT-1", "seen": "tag"}}')],
                                         usage=types.SimpleNamespace(input_tokens=10, output_tokens=5,
                                                                     cache_read_input_tokens=0, cache_creation_input_tokens=0))
    monkeypatch.setattr(llm, "assistant_client", lambda: types.SimpleNamespace(messages=Messages()))
    out = main._vision_finishes("p1", "plan.pdf#1", [("cand-1", "Room 105", None)])
    assert [k["model"] for k in asked] == ["deepseek/deepseek-v4.1-flash"]
    assert "extra_body" not in asked[0]                                  # Claude's thinking switch is not sent to DeepSeek
    assert sum(1 for b in asked[0]["messages"][0]["content"] if b["type"] == "image") == 2   # the plan crop and the sheet
    assert out.get("cand-1", {}).get("code") in ("CPT-1", "CPT1")


def _raised(client, title):
    """The question floor_takeoff raised, by its title: other decisions (a flooring condition's adhesive, booked since
    agent-added conditions book to flooring) can sort ahead of it."""
    from test_floor_model import HDR
    qs = client.get("/api/projects/p1/questions", headers=HDR).json()["questions"]
    [q] = [x for x in qs if x.get("title") == title]
    return q


def test_room_name_distinguishes_same_finish_aliases_and_conflicts(tmp_path, monkeypatch):
    words = [{"text": "AFI", "bbox": [.10, .20, .103, .206]},
             {"text": "W.I.C.", "bbox": [.107, .201, .12, .207]},
             {"text": "WIC", "bbox": [.21, .35, .23, .356]}]
    monkeypatch.setattr(C, "native_words", lambda *args: words)
    rows = {"WIC": {"name": "W.I.C.", "floor": "CPT"}, "W.I.C.": {"name": "W.I.C.", "floor": "CPT"}}
    hits = C.name_tags(tmp_path, SHEET, [], rows, [])
    assert [(t["tag"], t["x"]) for t in hits] == [("WIC", .1135), ("WIC", .22)]
    assert C.room_label("WIC", hits, rows) == "W.I.C."
    rows["W.I.C."]["floor"] = "CT"
    assert C.name_tags(tmp_path, SHEET, [], rows, []) == []
    numbered = {n: {"name": "W.I.C.", "floor": "CPT"} for n in ("101", "202")}
    assert C.name_tags(tmp_path, SHEET, [], numbered, []) == []


def test_overlaid_watermark_and_electrical_text_leave_room_names_intact(tmp_path, monkeypatch):
    words = [{"text": "IN", "bbox": [.21, .1, .31, .23]},
             {"text": "BATH", "bbox": [.22, .16, .24, .166]},
             {"text": "BEDROOM", "bbox": [.29, .16, .31, .166]},
             {"text": "2", "bbox": [.311, .16, .314, .166]},
             {"text": "J", "bbox": [.15, .25, .151, .254]},
             {"text": "LIVING", "bbox": [.14, .25, .16, .256]}]
    monkeypatch.setattr(C, "native_words", lambda *args: words)
    schedule = {n: {"name": n, "floor": "A"} for n in ("BATH", "BEDROOM 2", "LIVING")}
    tags = C.name_tags(tmp_path, SHEET, [], schedule, [])
    assert [t["tag"] for t in tags] == list(schedule)
    assert C.room_label("BEDROOM2", [], {"BEDROOM2": {"name": "BEDROOM 2"}}) == "BEDROOM 2"
