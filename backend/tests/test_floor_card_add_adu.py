"""Live run 2026-12-16 on a fictional practice set ("ADU3": ONE sheet drawing the same small floor plan twice, top and
bottom, with a room finish schedule beside it). The Floors & Rooms model answered 19 rooms, 1,430 SF; the card offered
"Bottom copy" and that was the choice. Then:

1. the rooms took about 55 s to land after the model had finished;
2. they landed as ONE "UNASSIGNED FLOOR" line of 1,417 SF covering BOTH copies;
3. every room was unnamed and none went to the LVT / CPT / CT finish conditions already made from the schedule (those
   still said "Needs a quantity", so the client copy stayed blocked);
4. closing the browser while the card said "Adding rooms" lost the add, and reopening the card ran it again.

The fixture below is that sheet, fictional: two copies of a four-room plan (101 LIVING, 102 BEDROOM, 103 BATH, 104
KITCHEN), each room number and name printed inside its room, and a ROOM FINISH SCHEDULE giving 101/104 LVT, 102 CPT and
103 CT. The account has the floor model and no Plan Indexer (the schedule and the room numbers are the sheet's own text)."""
import json
import sys
import time

import httpx
import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import floor_model
import kentucky_ai
import main
import otp_users
from conftest import TEST_ROSTER, write_annotations_file
from test_floor_model import HDR, env, ws  # noqa: F401 — fixtures

LOCKED = pytest.mark.plan_reading_locked          # the account has the floor model and no Plan Indexer
_real_start, _real_status, _real_click = floor_model.start, floor_model.status, floor_model.click
SHEET = "adu3.pdf"
CV = "/api/projects/p1/floor-model/cv"
W, H = 1224.0, 792.0          # 17 x 11 in, 10 pt to the foot (units_per_px .05 ft/px)
UPP = 0.05
# (number, name, schedule floor code, x0, y0, x1, y1 in points) of the TOP copy; the bottom copy is the same moved down
ROOMS = [("101", "LIVING", "LVT", 60, 60, 260, 200), ("102", "BEDROOM", "CPT", 260, 60, 400, 200),
         ("103", "BATH", "CT", 260, 200, 400, 300), ("104", "KITCHEN", "LVT", 60, 200, 260, 300)]
DROP = 380.0                  # the bottom copy sits this far below the top one
TITLES = ("FLOOR PLAN", "FINISH PLAN")    # each copy's printed title, top then bottom
UNLABELLED: set = set()                   # (copy, number) of rooms printed with no number or name


def _rooms(copy: int):
    return [(n, name, code, x0, y0 + DROP * copy, x1, y1 + DROP * copy) for n, name, code, x0, y0, x1, y1 in ROOMS]


def _adu3_pdf(path):
    doc = fitz.open()
    page = doc.new_page(width=W, height=H)
    for copy in (0, 1):
        for n, name, _code, x0, y0, x1, y1 in _rooms(copy):
            page.draw_rect(fitz.Rect(x0, y0, x1, y1))
            if (copy, n) in UNLABELLED:
                continue
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            page.insert_text((cx - 18, cy - 4), name, fontsize=8)
            page.insert_text((cx - 8, cy + 8), n, fontsize=8)
        page.insert_text((60, 330 + DROP * copy), TITLES[copy], fontsize=10)
    x = 820
    page.insert_text((x, 80), "ROOM FINISH SCHEDULE", fontsize=9)
    for col, head in ((0, "NO."), (60, "NAME"), (160, "FLOOR"), (230, "BASE")):
        page.insert_text((x + col, 100), head, fontsize=8)
    for i, (n, name, code, *_box) in enumerate(ROOMS):
        y = 114 + 12 * i
        for col, text in ((0, n), (60, name), (160, code), (230, "RB")):
            page.insert_text((x + col, y), text, fontsize=8)
    doc.save(path)
    doc.close()


def _feature(i, x0, y0, x1, y1):
    ring = [[x0 / W, y0 / H], [x1 / W, y0 / H], [x1 / W, y1 / H], [x0 / W, y1 / H], [x0 / W, y0 / H]]
    sf = (x1 - x0) * (y1 - y0) * 0.01          # 10 pt / ft
    return {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
            "properties": {"index": i, "area_sf": round(sf, 1), "source": "room"}}


def _inside(feature, x, y):
    ring = feature["geometry"]["coordinates"][0]
    return min(p[0] for p in ring) < x < max(p[0] for p in ring) and min(p[1] for p in ring) < y < max(p[1] for p in ring)


def _model_answer():
    feats = [_feature(i, x0, y0, x1, y1) for i, (_n, _name, _c, x0, y0, x1, y1) in enumerate(_rooms(0) + _rooms(1))]
    return {"type": "FeatureCollection", "features": feats,
            "properties": {"model": "fixture-floor", "frame": "visual_norm", "total_sf": sum(f["properties"]["area_sf"] for f in feats)}}


@pytest.fixture
def adu3(env, monkeypatch):
    """The ADU3 project: the sheet, its scale, the LVT / CPT / CT conditions the schedule made, the model's finished job."""
    yield from _project(env, monkeypatch, _model_answer, with_conditions=True)


def _project(env, monkeypatch, answer, with_conditions, start=True):
    client, root, _calls = env
    (root / "p1" / "source" / "plan.pdf").unlink()
    _adu3_pdf(root / "p1" / "source" / SHEET)
    proj = json.loads((root / "p1" / "project.json").read_text())
    proj["source_files"] = [{"name": SHEET}]
    (root / "p1" / "project.json").write_text(json.dumps(proj))
    ann_path = root / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(ann_path.read_text())
    doc["sheets"] = [{"sheet_id": SHEET, "units_per_px": UPP}]
    doc["conditions"] = [{"id": f"c-{t.lower()}", "finish_tag": t, "flooring_type": k, "measure_kind": "area",
                          "created_via": "schedule"} for t, k in (("LVT", "lvt"), ("CPT", "carpet"), ("CT", "tile"))] \
        if with_conditions else []
    doc["shapes"] = []
    write_annotations_file(ann_path, doc)
    monkeypatch.setattr(otp_users, "roster", lambda: dict(TEST_ROSTER))
    monkeypatch.setattr(floor_model, "start", _real_start)
    monkeypatch.setattr(floor_model, "status", _real_status)
    monkeypatch.setattr(floor_model, "click", _real_click)       # the service's own answer to a click (send below)
    kentucky_ai.clear_refusals()
    svc = {"posts": 0}

    def send(transport, method, path, **kw):
        if method == "POST" and path == "/jobs":
            svc["posts"] += 1
            return httpx.Response(202, json={"id": "sh_adu3", "status": "queued", "position": 0})
        if method == "POST" and path == "/predict":
            # a click: the model's room closed around the point, as the service answers it
            x, y = kw["json"]["x"], kw["json"]["y"]
            hit = next((f for f in answer()["features"] if _inside(f, x, y)), None)
            return httpx.Response(200, json={"feature": hit, "source": "room"} if hit else {})
        if method == "GET" and path == "/jobs/sh_adu3":
            return httpx.Response(200, json={"id": "sh_adu3", "status": "done", "rooms": answer(), "created": 100.0,
                                             "started": 101.0, "finished": 114.4})
        return httpx.Response(404, json={"error": {"message": "no such job"}})

    monkeypatch.setattr(floor_model, "_send", send)
    seen = {"cleanups": 0, "coverage": 0}
    real_cleanup, real_coverage = main._floor_rows_cleanup, main._coverage_view

    async def cleanup(*a, **k):
        seen["cleanups"] += 1
        return await real_cleanup(*a, **k)

    def coverage(*a, **k):
        seen["coverage"] += 1
        return real_coverage(*a, **k)
    monkeypatch.setattr(main, "_floor_rows_cleanup", cleanup)
    monkeypatch.setattr(main, "_coverage_view", coverage)
    person = TestClient(main.app)
    person.seen = seen
    if not start:
        yield person, root
        kentucky_ai.clear_refusals()
        return
    r = person.post(CV + "/start", json={"sheet_id": SHEET})
    assert r.status_code == 200, r.text
    _stored(root, "sh_adu3")
    yield person, root
    kentucky_ai.clear_refusals()


def _stored(root, job_id):
    end = time.time() + 20
    while time.time() < end:
        rec = (json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text()).get(floor_model.JOBS_KEY)
               or {}).get(job_id) or {}
        if rec.get("published"):
            return rec
        time.sleep(0.05)
    raise AssertionError("the finished job was not stored by its watcher")


def _doc(root):
    return json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())


def _bottom_box():
    pad = 0.005
    return [60 / W - pad, (60 + DROP) / H - pad, 400 / W + pad, (300 + DROP) / H + pad]


def _floor_shapes(root):
    return [s for s in _doc(root).get("shapes", []) if (s.get("measure_role") or "floor_area") == "floor_area"]


@LOCKED
def test_the_add_takes_the_cards_finished_rooms_as_stored_without_cleaning_them_up_again(adu3):
    """Part 1 (about 55 s from the model's finish to the rooms landing). The card's run stored its rooms under the card's
    owner, and the add, made with the person's own agent token, was another owner: none of the stored candidates were
    visible to it, so the add published the whole job again — every outline cleanup pass over the sheet's linework
    (25-40 s on a real sheet), the room check and a fresh candidate set — before placing a room. It also drew the chat's
    coverage image, which the card never shows. The add now uses the job as stored."""
    person, root = adu3
    published = _doc(root)[floor_model.JOBS_KEY]["sh_adu3"]["published"]
    assert person.seen["cleanups"] == 1, "the run's own cleanup, once"
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": _bottom_box()})
    assert p.status_code == 200 and p.json()["proposed_count"] == 4, p.text
    assert person.seen["cleanups"] == 1, "the add cleaned the job's outlines up again"
    assert _doc(root)[floor_model.JOBS_KEY]["sh_adu3"]["published"]["analysis_id"] == published["analysis_id"]
    assert person.seen["coverage"] == 0, "the card's add drew the chat's coverage image"



def _top_box():
    pad = 0.005
    return [60 / W - pad, 60 / H - pad, 400 / W + pad, 300 / H + pad]


@LOCKED
def test_the_copy_the_person_kept_is_remembered_with_the_job(adu3):
    """Part 2 (both copies on the sheet, 1,417 SF, though "Bottom copy" was chosen). The choice lived only in the open
    page: after the browser closed, the card opened on its default copy (the one with more rooms, the top one on a tie),
    and the add pressed again put that copy beside the bottom one already there. The copy kept is stored with the job
    when the add starts and the look gives it back, so the card opens on the person's choice."""
    person, root = adu3
    assert "keep_box" not in person.get(CV, params={"sheet_id": SHEET}).json(), "nothing chosen yet"
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": _bottom_box()})
    assert p.status_code == 200 and p.json()["proposed_count"] == 4, p.text
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert look["keep_box"] == pytest.approx(_bottom_box()), look.get("keep_box")
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "both_copies": True})   # "Both copies" pressed afterwards
    assert p.status_code == 200, p.text
    # round 4: "both" is never remembered as the card's default (one press would count the floor twice); the copy kept
    # last stays the default
    assert person.get(CV, params={"sheet_id": SHEET}).json()["keep_box"] == pytest.approx(_bottom_box())


@LOCKED
def test_the_kept_copy_lands_named_from_the_sheet_and_under_its_finish_conditions(adu3):
    """Part 3 (every room unnamed, all of them on one UNASSIGNED FLOOR line, the LVT / CPT / CT conditions the schedule made
    left with "Needs a quantity"). Without the Plan Indexer the room check had no sheet graph and gave up: no room numbers,
    no schedule, every room "Room" under UNASSIGNED FLOOR. And on a sheet showing the plan twice every room number is
    printed twice, so even a read of them took none as a room number. The check now reads the sheet's own text when the
    Plan Indexer does not read the project (the takeoffs' free reader), only inside the copy kept; each room is named
    "number NAME" and goes to the condition its schedule row's floor finish names."""
    person, root = adu3
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert look["state"] == "done" and look["room_count"] == 8, look
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": _bottom_box()})
    assert p.status_code == 200, p.text
    shapes = _floor_shapes(root)
    # 1. only the chosen copy
    assert len(shapes) == 4, [s.get("label") for s in shapes]
    assert all(min(v[1] for v in s["verts_norm"]) >= (60 + DROP) / H - 0.01 for s in shapes)
    # 2. each room named from the sheet
    labels = sorted(str(s.get("label") or "") for s in shapes)
    assert [l.split()[0] for l in labels] == ["101", "102", "103", "104"], labels
    assert all(name in " ".join(labels) for name in ("LIVING", "BEDROOM", "BATH", "KITCHEN")), labels
    # 3. under the finish conditions the schedule gives, none UNASSIGNED
    by_cond = {}
    for s in shapes:
        by_cond.setdefault(s["condition_id"], []).append(s["label"].split()[0])
    assert {k: sorted(v) for k, v in by_cond.items()} == {"c-lvt": ["101", "104"], "c-cpt": ["102"], "c-ct": ["103"]}, by_cond
    tags = {c.get("finish_tag") for c in _doc(root)["conditions"]}
    assert "UNASSIGNED FLOOR" not in tags, tags


def _wait(pred, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


@LOCKED
def test_an_add_runs_on_the_server_and_a_reopened_card_joins_it_instead_of_adding_again(adu3, monkeypatch):
    """Part 4 (closing the browser while the card said "Adding rooms" lost the add; reopening ran it again). The add ran
    inside the browser's request and nothing on the server said it was under way: a reopened card saw no add, asked
    again on its default copy, and a second add ran beside the first. The add now runs on the server on its own, the
    job records it while it runs, the look says so ("adding"), and a press while it runs joins it."""
    import threading
    person, root = adu3
    gate, entered, calls = threading.Event(), threading.Event(), []
    real = main._floor_takeoff_on

    async def slow(project_id, body, request):
        calls.append(body.keep_box)
        entered.set()
        while not gate.is_set():          # the add is under way when the browser goes
            import asyncio
            await asyncio.sleep(0.02)
        return await real(project_id, body, request)
    monkeypatch.setattr(main, "_floor_takeoff_on", slow)
    first: dict = {}
    t = threading.Thread(target=lambda: first.update(r=TestClient(main.app).post(
        CV + "/propose", json={"sheet_id": SHEET, "keep_box": _bottom_box()})))
    t.start()
    second: dict = {}
    t2 = threading.Thread(target=lambda: second.update(r=TestClient(main.app).post(
        CV + "/propose", json={"sheet_id": SHEET, "keep_box": _top_box()})))
    try:
        assert entered.wait(20)
        look = person.get(CV, params={"sheet_id": SHEET}).json()      # the card opened again
        assert look.get("adding") is True, look
        assert look["keep_box"] == pytest.approx(_bottom_box()), "it opens on the copy being added"
        t2.start()                                                      # pressed again, on another copy
        time.sleep(0.3)
    finally:
        gate.set()
        t.join(30)
        if t2.is_alive() or second:
            t2.join(30)
    assert first["r"].status_code == 200 and second["r"].status_code == 200, (first["r"].text, second["r"].text)
    assert calls == [pytest.approx(_bottom_box())], "the second press joined the add under way"
    shapes = _floor_shapes(root)
    assert len(shapes) == 4 and all(min(v[1] for v in s["verts_norm"]) >= (60 + DROP) / H - 0.01 for s in shapes)
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert look["on_sheet"] == 4 and not look.get("adding"), look


@LOCKED
def test_an_add_the_server_lost_carries_on_from_its_record_with_the_copy_kept(adu3):
    """Part 4, the server side: an add under way when the app stopped (the record says so, no add runs) is carried on
    by the next look with the copy the person kept, never left for the card to run again on its default copy."""
    person, root = adu3
    path = root / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(path.read_text())
    doc[floor_model.JOBS_KEY]["sh_adu3"]["adding"] = {"keep_box": _bottom_box(), "at": time.time() - 30}
    doc[floor_model.JOBS_KEY]["sh_adu3"]["keep_box"] = _bottom_box()
    write_annotations_file(path, doc)
    if hasattr(main, "_ANN_CACHE"):
        main._ANN_CACHE.clear()
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert look.get("adding") is True, look
    assert _wait(lambda: person.get(CV, params={"sheet_id": SHEET}).json().get("on_sheet") == 4), "the add was not carried on"
    import floor_model_api
    assert _wait(lambda: floor_model_api._live_add("p1", SHEET) is None), "the add never ended"
    shapes = _floor_shapes(root)
    assert len(shapes) == 4 and all(min(v[1] for v in s["verts_norm"]) >= (60 + DROP) / H - 0.01 for s in shapes)
    assert "adding" not in _doc(root)[floor_model.JOBS_KEY]["sh_adu3"]


# ── Live check 2026-12-16 (coordinator, a fresh account, the set read by the Plan Indexer): Floors & Rooms from AI takeoff
# added BOTH copies by itself about 2 s after it opened (no question), as ONE "UNASSIGNED FLOOR" line of 1,418 SF with no
# LVT / CPT / CT conditions made ("conditions ready (0 created)"), and took ~60 s, 48 of them in "callouts read". The add
# that ran is the card's own, started by itself: the card asks only when it recognises the two copies from the model's
# rooms, and here the copies differ (the top one is the finish plan: the model drew living and kitchen as one room).

CLOSET = ("", "", "", 400, 200, 460, 250)          # an untagged 30 SF closet beside the bath, in each copy


def _finish_plan_answer():
    """The model's rooms on a sheet whose top copy is the finish plan: living and kitchen came back as one room there,
    so the two copies have no room-for-room likeness for the card to see; each copy also has an untagged closet."""
    top = _rooms(0)
    merged = ("101", "", "", 60, 60, 260, 300)
    top = [merged] + [r for r in top if r[0] in ("102", "103")]
    boxes = top + [(CLOSET[:3] + (CLOSET[3], CLOSET[4], CLOSET[5], CLOSET[6]))] + _rooms(1) + \
        [(CLOSET[:3] + (CLOSET[3], CLOSET[4] + DROP, CLOSET[5], CLOSET[6] + DROP))]
    feats = [_feature(i, x0, y0, x1, y1) for i, (_n, _name, _c, x0, y0, x1, y1) in enumerate(boxes)]
    return {"type": "FeatureCollection", "features": feats,
            "properties": {"model": "fixture-floor", "frame": "visual_norm", "total_sf": sum(f["properties"]["area_sf"] for f in feats)}}


def _indexed_graph():
    """What the Plan Indexer reads off the sheet: each copy's room tags (the same numbers in both), and the schedule."""
    rooms = [{"sheet": SHEET, "tag": n, "name": name,
              "bbox": [((x0 + x1) / 2 - 8) / W, ((y0 + y1) / 2 + 1) / H, ((x0 + x1) / 2 + 8) / W, ((y0 + y1) / 2 + 9) / H]}
             for copy in (0, 1) for n, name, _c, x0, y0, x1, y1 in _rooms(copy) if (copy, n) not in UNLABELLED]
    rows = [{"key": n, "cells": {"NO.": {"text": n}, "NAME": {"text": name}, "FLOOR": {"text": code}, "BASE": {"text": "RB"}}}
            for n, name, code, *_b in ROOMS]
    return {"rooms": rooms, "tags": [], "tables": [{"sheet": SHEET, "kind": "room-finish", "title": {"text": "ROOM FINISH SCHEDULE"},
                                                    "region": [810 / W, 70 / H, 1100 / W, 170 / H], "rows": rows}]}


@pytest.fixture
def a3_indexed(env, monkeypatch):
    """The live check's project: the Plan Indexer read the set, a fresh account (no conditions yet), the finish plan on
    top and the floor plan below."""
    import plan_index
    monkeypatch.setattr(plan_index, "graph", lambda d: _indexed_graph())
    yield from _project(env, monkeypatch, _finish_plan_answer, with_conditions=False)


def _below(s):
    return min(v[1] for v in s["verts_norm"]) >= (60 + DROP) / H - 0.01


def test_the_card_knows_the_two_copies_from_the_sheets_room_tags_and_its_add_by_itself_asks(a3_indexed):
    """The two copies are told from the sheet's own room tags (each number printed once in each copy, the copies apart),
    not only from the model's rooms looking alike; an add that names no copy, as the card's add by itself did, places
    nothing and asks which copy."""
    person, root = a3_indexed
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    copies = look.get("copies") or []
    assert len(copies) == 2, look.get("copies")
    assert copies[0]["box"][3] <= copies[1]["box"][1] + 1e-6, "the top copy first, then the bottom one"
    assert [c["count"] for c in copies] == [4, 5], copies
    p = person.post(CV + "/propose", json={"sheet_id": SHEET})
    assert p.status_code == 200, p.text
    assert p.json()["status"] == "choose_copy" and p.json()["proposed_count"] == 0, p.json()
    assert not _floor_shapes(root), "nothing lands before the person chooses a copy"


def test_the_kept_copy_lands_named_and_under_the_conditions_the_schedule_makes(a3_indexed):
    """With the Plan Indexer's graph, both copies print 101-104, so every tag was "printed twice" and no room had a number:
    no floor code was read, no condition made, every room UNASSIGNED FLOOR. The rooms are checked against the tags of
    their own copy."""
    person, root = a3_indexed
    bottom = (person.get(CV, params={"sheet_id": SHEET}).json().get("copies") or [{}, {}])[1].get("box")
    assert bottom, "no copies"
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": bottom})
    assert p.status_code == 200, p.text
    shapes = _floor_shapes(root)
    assert shapes and all(_below(s) for s in shapes), "only the bottom copy"
    tag_of = {c["id"]: c.get("finish_tag") for c in _doc(root)["conditions"]}
    named = sorted((str(s.get("label") or ""), tag_of.get(s["condition_id"])) for s in shapes if s.get("label"))
    assert ("101 LIVING", "LVT") in named and ("102 BEDROOM", "CPT") in named and ("103 BATH", "CT") in named \
        and ("104 KITCHEN", "LVT") in named, named
    assert {"LVT", "CPT", "CT"} <= set(tag_of.values()), tag_of


def test_both_copies_land_only_when_the_person_chose_both_each_room_under_its_finish(a3_indexed):
    person, root = a3_indexed
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "both_copies": True})
    assert p.status_code == 200 and p.json()["status"] != "choose_copy", p.text
    shapes = _floor_shapes(root)
    assert any(_below(s) for s in shapes) and any(not _below(s) for s in shapes)
    tag_of = {c["id"]: c.get("finish_tag") for c in _doc(root)["conditions"]}
    tagged = [tag_of.get(s["condition_id"]) for s in shapes if s.get("label")]
    assert tagged.count("CT") == 2 and tagged.count("CPT") == 2, tagged


@pytest.fixture
def a3_schedule_only(env, monkeypatch):
    """The same sheet where the Plan Indexer's graph gives the room finish schedule but no room tags on this sheet (each
    number is printed in both copies), so the room numbers come from the page's own text, as on the live check, where
    "sheet tags and schedule read" took 8 s and no room had a number."""
    import free_reading
    import plan_index
    import served_reading
    monkeypatch.setattr(plan_index, "graph", lambda d: {**_indexed_graph(), "rooms": []})
    # the page's words as the Plan Indexer serves them: the sheet's own text layer (no recordings are made here)
    monkeypatch.setattr(served_reading, "native_words", free_reading.native_words)
    yield from _project(env, monkeypatch, _finish_plan_answer, with_conditions=False)


def test_with_no_indexed_room_tags_both_copies_still_land_named_and_filed_by_the_schedule(a3_schedule_only):
    """Every number printed in both copies was "printed twice", so the page's text gave no room number at all: no floor
    code was read, "conditions ready (0 created)", every room UNASSIGNED FLOOR. Each copy's rooms are checked against the
    numbers printed in that copy."""
    person, root = a3_schedule_only
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "both_copies": True})
    assert p.status_code == 200, p.text
    shapes = _floor_shapes(root)
    tag_of = {c["id"]: c.get("finish_tag") for c in _doc(root)["conditions"]}
    filed = sorted((str(s.get("label") or ""), tag_of.get(s["condition_id"])) for s in shapes)
    assert {"LVT", "CPT", "CT"} <= set(tag_of.values()), filed
    for want in (("102 BEDROOM", "CPT"), ("103 BATH", "CT")):
        assert filed.count(want) == 2, filed          # in both copies
    assert ("104 KITCHEN", "LVT") in filed, filed


def test_the_callouts_read_never_holds_the_add_up(a3_indexed, monkeypatch):
    """48 of the ~60 s went to "callouts read" (the floor finish callouts drawn on the plan, read for the rooms with no
    tag: here the closets). The card's add gives that read a short budget and goes on without it."""
    import floor_auto
    person, root = a3_indexed
    real = floor_auto.floor_callouts

    def slow(*a, **k):
        time.sleep(20)
        return real(*a, **k)
    monkeypatch.setattr(floor_auto, "floor_callouts", slow)
    bottom = person.get(CV, params={"sheet_id": SHEET}).json()["copies"][1]["box"]
    t = time.monotonic()
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": bottom})
    took = time.monotonic() - t
    assert p.status_code == 200 and p.json()["proposed_count"] >= 4, p.text
    assert took < 12, f"the add waited {took:.0f} s for the callouts"


def _delete_all_floor(root, conditions=True):
    """What the canvas saves when the person selects the rooms and presses Delete (and deletes their conditions): the
    shapes gone, no review tombstone (that is only written by Dismiss on a pending room)."""
    path = root / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(path.read_text())
    gone = {s["condition_id"] for s in doc.get("shapes", []) if (s.get("measure_role") or "floor_area") == "floor_area"}
    doc["shapes"] = [s for s in doc.get("shapes", []) if (s.get("measure_role") or "floor_area") != "floor_area"]
    if conditions:
        doc["conditions"] = [c for c in doc.get("conditions", []) if c.get("id") not in gone]
    write_annotations_file(path, doc)
    if hasattr(main, "_ANN_CACHE"):
        main._ANN_CACHE.clear()


@pytest.mark.parametrize("with_conditions", [False, True])
def test_rooms_deleted_from_the_canvas_can_be_added_again_and_land_filed_by_the_schedule(a3_indexed, with_conditions):
    """Live run 2026-12-16 (A3-101): the first add's rooms were deleted (with their condition), Add rooms pressed again,
    and the add placed nothing: "candidate already submitted", 0 rooms on the canvas, 8 refused. Only rooms dismissed
    through the review (which leaves a tombstone) were offered again. A room whose shape is gone is offered again; one
    still on the sheet is not proposed twice."""
    person, root = a3_indexed
    bottom = person.get(CV, params={"sheet_id": SHEET}).json()["copies"][1]["box"]
    first = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": bottom}).json()
    assert first["proposed_count"] >= 4, first
    n = len(_floor_shapes(root))
    again = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": bottom}).json()
    assert again["proposed_count"] == 0 and len(_floor_shapes(root)) == n, "rooms still on the sheet are never doubled"
    _delete_all_floor(root, conditions=with_conditions)
    assert not _floor_shapes(root)
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": bottom})
    assert p.status_code == 200 and p.json()["proposed_count"] == n, p.json()
    shapes = _floor_shapes(root)
    tag_of = {c["id"]: c.get("finish_tag") for c in _doc(root)["conditions"]}
    filed = sorted((str(s.get("label") or ""), tag_of.get(s["condition_id"])) for s in shapes)
    assert ("102 BEDROOM", "CPT") in filed and ("103 BATH", "CT") in filed and ("104 KITCHEN", "LVT") in filed, filed


def test_the_cards_add_reads_its_finish_aids_within_one_budget_end_to_end(a3_indexed, monkeypatch):
    """Live run 2026-12-16 (A3-101): the 5 s callouts cap did not hold — 12.4 s from "floor codes printed in the rooms
    read" to "callouts read" (the steps between, each reading the page again, were not bounded), and the floor codes
    printed in the rooms took 6.7 s themselves (their read of the page words and OCR of the rooms). Every page-reading aid
    of the card's add shares one budget (FLOOR_CARD_READS_S); each that would run past it is gone on without."""
    import floor_auto
    person, root = a3_indexed
    slow_calls = []

    def slow(name, value):
        def stub(*a, **k):
            slow_calls.append(name)
            time.sleep(15)
            return value
        return stub
    monkeypatch.setattr(main, "_inline_floor_codes", slow("inline", {}))
    monkeypatch.setattr(main, "_not_ours_rooms", slow("not_ours", {}))
    monkeypatch.setattr(main, "_finish_zone_rooms", slow("zones", {}))
    monkeypatch.setattr(floor_auto, "floor_callouts", slow("callouts", []))
    monkeypatch.setattr(main, "_finish_group_rooms", slow("groups", (False, {})))
    monkeypatch.setattr(main, "_printed_floor_codes", slow("printed", {}))
    bottom = person.get(CV, params={"sheet_id": SHEET}).json()["copies"][1]["box"]
    t = time.monotonic()
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": bottom})
    took = time.monotonic() - t
    assert p.status_code == 200 and p.json()["proposed_count"] >= 4, p.text
    assert "inline" in slow_calls, slow_calls
    assert took < main.FLOOR_CARD_READS_S + 5, f"the add took {took:.1f} s with slow page reads ({slow_calls})"


def test_the_cards_room_list_names_each_room_as_the_sheet_does(a3_schedule_only):
    """Live run 2026-12-16 (A3-101): the shapes landed named ("103 BATH") but the card's list of the run's rooms still
    said "Unnamed room" for every one: it read only the run's stored room number, stored before any number was read.
    The list names a room as its shape on the sheet is named, else by its number and the name the sheet gives it."""
    person, root = a3_schedule_only
    names = lambda: sorted(r["name"] for r in person.get(CV, params={"sheet_id": SHEET}).json()["rooms"])  # noqa: E731
    before = names()
    assert "103 BATH" in before and "102 BEDROOM" in before, before
    bottom = person.get(CV, params={"sheet_id": SHEET}).json()["copies"][1]["box"]
    assert person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": bottom}).json()["proposed_count"] >= 4
    after = names()
    assert after.count("103 BATH") == 2 and "104 KITCHEN" in after, after


# ── Fresh run 2026-12-16 (coordinator, a new account, Porterville-like ADU Plan 2, sheet A2-101 "FLOOR PLANS & FINISH
# PLANS"): the floor plan on the left, room NAMES only; the finish plan on the right, the same rooms with their numbers;
# window tags (A01...) printed on both; the room finish schedule below. The model traced the floor plan (and one 13 SF
# scrap of the finish plan). The card asked "Left copy 9 rooms / Right copy 1 rooms / Both"; with the left copy kept,
# 8 rooms landed unnamed (one "A06", a window tag) and no condition was made.

DX = 560.0                    # the finish plan sits this far right of the floor plan
WIN = [("A01", 120, 72), ("A02", 300, 72), ("A03", 330, 280), ("A04", 100, 280), ("A05", 70, 150),
       ("A06", 380, 150)]                                                              # window tags, inside the rooms


def _a2_pdf(path):
    doc = fitz.open()
    page = doc.new_page(width=W, height=H)
    for side in (0, 1):
        dx = DX * side
        for n, name, _code, x0, y0, x1, y1 in ROOMS:
            page.draw_rect(fitz.Rect(x0 + dx, y0, x1 + dx, y1))
            cx, cy = (x0 + x1) / 2 + dx, (y0 + y1) / 2
            page.insert_text((cx - 18, cy - 4), name, fontsize=8)
            if side == 1:
                page.insert_text((cx - 8, cy + 8), n, fontsize=8)
        for tag, x, y in WIN:
            page.insert_text((x + dx, y), tag, fontsize=6)
        page.insert_text((60 + dx, 330), "FLOOR PLAN" if side == 0 else "FINISH PLAN", fontsize=10)
    x = 640
    page.insert_text((x, 500), "ROOM FINISH SCHEDULE", fontsize=9)
    for col, head in ((0, "NO."), (60, "NAME"), (160, "FLOOR"), (230, "BASE")):
        page.insert_text((x + col, 520), head, fontsize=8)
    for i, (n, name, code, *_box) in enumerate(ROOMS):
        y = 534 + 12 * i
        for col, text in ((0, n), (60, name), (160, code), (230, "RB")):
            page.insert_text((x + col, y), text, fontsize=8)
    doc.save(path)
    doc.close()


def _a2_answer():
    boxes = [(x0, y0, x1, y1) for _n, _name, _c, x0, y0, x1, y1 in ROOMS] + [(400 + DX, 200, 413 + DX, 210)]   # + a scrap
    feats = [_feature(i, *b) for i, b in enumerate(boxes)]
    return {"type": "FeatureCollection", "features": feats,
            "properties": {"model": "fixture-floor", "frame": "visual_norm", "total_sf": sum(f["properties"]["area_sf"] for f in feats)}}


@pytest.fixture
def a2(env, monkeypatch):
    """The fresh A2-101 project: no conditions, the account without the Plan Indexer (the sheet's own text answers)."""
    client, root, _calls = env
    monkeypatch.setattr(sys.modules[__name__], "_adu3_pdf", _a2_pdf)
    yield from _project(env, monkeypatch, _a2_answer, with_conditions=False)


@LOCKED
def test_rooms_named_only_on_the_floor_plan_take_their_numbers_from_the_schedule_and_are_filed(a2):
    """2 of 2: the floor plan prints room names, not numbers, and window tags (A01...) that read like room numbers: the
    rooms came back unnamed or "A06" and no condition was made. A room name printed in a room that names one schedule row
    is that room's number; a number-like tag the schedule does not list is no room number."""
    person, root = a2
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": [0, 0, 0.45, 1]})
    assert p.status_code == 200, p.text
    shapes = [s for s in _floor_shapes(root) if max(v[0] for v in s["verts_norm"]) < 0.45]
    tag_of = {c["id"]: c.get("finish_tag") for c in _doc(root)["conditions"]}
    filed = sorted((str(s.get("label") or ""), tag_of.get(s["condition_id"])) for s in shapes)
    assert filed == [("101 LIVING", "LVT"), ("102 BEDROOM", "CPT"), ("103 BATH", "CT"), ("104 KITCHEN", "LVT")], filed
    names = sorted(r["name"] for r in person.get(CV, params={"sheet_id": SHEET}).json()["rooms"])
    assert "103 BATH" in names and not any(n.startswith("A0") for n in names), names


@LOCKED
def test_a_sheet_whose_second_plan_the_model_barely_traced_asks_no_copy_question(a2):
    """1 of 2: "Right copy 1 rooms · 13 SF" was offered. A copy is offered only when each side holds at least
    COPY_MIN_PAIRS of the run's rooms and a fair share of its area; the add then needs no copy."""
    person, root = a2
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert look["state"] == "done" and look["room_count"] == 5, look
    assert not look.get("copies"), look.get("copies")
    p = person.post(CV + "/propose", json={"sheet_id": SHEET})
    assert p.status_code == 200 and p.json()["status"] != "choose_copy", p.text


def _one_copy_traced():
    """The model traced the top copy of the two-copy ADU3 sheet, and a 13 SF scrap of the bottom one."""
    boxes = [(x0, y0, x1, y1) for _n, _name, _c, x0, y0, x1, y1 in _rooms(0)] + [(60, 60 + DROP, 73, 70 + DROP)]
    feats = [_feature(i, *b) for i, b in enumerate(boxes)]
    return {"type": "FeatureCollection", "features": feats,
            "properties": {"model": "fixture-floor", "frame": "visual_norm", "total_sf": sum(f["properties"]["area_sf"] for f in feats)}}


@pytest.fixture
def adu3_one_traced(env, monkeypatch):
    yield from _project(env, monkeypatch, _one_copy_traced, with_conditions=True)


@LOCKED
def test_a_plan_drawn_twice_whose_second_copy_the_model_did_not_trace_asks_nothing(adu3_one_traced):
    """The sheet's numbers do pair up (the plan is drawn twice), but the model traced one copy and a 13 SF scrap of the
    other: offering "Bottom copy 1 rooms · 13 SF" is no real choice. Both sides need COPY_MIN_PAIRS rooms and
    COPY_MIN_SHARE of the area; then the look offers no copy and the add needs none."""
    import floor_model_check
    person, root = adu3_one_traced
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert not look.get("copies"), look.get("copies")
    p = person.post(CV + "/propose", json={"sheet_id": SHEET})
    assert p.status_code == 200 and p.json()["status"] != "choose_copy" and p.json()["proposed_count"] >= 4, p.text
    assert floor_model_check.COPY_MIN_PAIRS == 3



def _gil_hog(*_a, **_k):
    """A read that holds the interpreter lock for ~20 s (one regular-expression match, as a page read's pattern can): no
    other thread of the app, the add's own wait included, runs while it does."""
    import re
    re.match(r"(a+)+$", "a" * 29 + "b")
    return []


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason=(
    "the hard cap is a forked child process, Linux only (main._read_in_child); on macOS and Windows the callouts read "
    "stays on a thread and its 5 s cap is soft: a read holding the interpreter lock still holds the add up"))
def test_a_callouts_read_that_holds_the_interpreter_never_holds_up_the_add(a3_indexed, monkeypatch):
    """Fresh run 2026-12-16 (A2-101): "floor codes printed in the rooms read at 13.5 s" -> "callouts read at 72.8 s": 59 s
    inside a read capped at 5 s. A read on a thread that holds the interpreter lock stops the add's own clock with it, so
    the cap never fires on time (measured: a 1 s wait_for over such a read returns after the read, 5.8 s). The callouts
    are read in a child process, killed at the budget, so the add's wall time is bounded whatever the read does."""
    import floor_auto
    person, root = a3_indexed
    monkeypatch.setattr(floor_auto, "floor_callouts", _gil_hog)
    bottom = person.get(CV, params={"sheet_id": SHEET}).json()["copies"][1]["box"]
    t = time.monotonic()
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": bottom})
    took = time.monotonic() - t
    assert p.status_code == 200 and p.json()["proposed_count"] >= 4, p.text
    assert took < main.FLOOR_CALLOUTS_BUDGET_S + 6, f"the add took {took:.1f} s end to end"


def _a2_both_answer():
    """The model traced both plans of the A2-101-like sheet: the floor plan (names only) and the finish plan (numbered)."""
    boxes = [(x0 + DX * side, y0, x1 + DX * side, y1) for side in (0, 1) for _n, _name, _c, x0, y0, x1, y1 in ROOMS]
    feats = [_feature(i, *b) for i, b in enumerate(boxes)]
    return {"type": "FeatureCollection", "features": feats,
            "properties": {"model": "fixture-floor", "frame": "visual_norm", "total_sf": sum(f["properties"]["area_sf"] for f in feats)}}


@pytest.fixture
def a2_both(env, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "_adu3_pdf", _a2_pdf)
    yield from _project(env, monkeypatch, _a2_both_answer, with_conditions=False)


@LOCKED
def test_each_copy_says_how_many_schedule_room_numbers_it_prints(a2_both):
    """Live run round 4 (A2-101): "Both copies" was the copy pre-selected, and one press put 1,059 SF on a ~530 SF unit.
    The card opens on one copy: the finish plan's, the copy printing the schedule's room numbers (each copy's ``tags``),
    else the one with more rooms. "Both" is never its default."""
    person, root = a2_both
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    copies = look.get("copies") or []
    assert len(copies) == 2, look.get("copies")
    assert [c.get("tags") for c in copies] == [0, 4], copies          # floor plan: names only; finish plan: 101-104



# Round 4 (live, A2-101 with the index ready): every room "Unnamed room", "conditions ready (0 created)", all under one
# UNASSIGNED FLOOR, though the sheet carries its FINISH SCHEDULE. The fixture: a "FINISH SCHEDULE" (not "ROOM FINISH")
# keyed by room NAME as residential sets write it, with the abbreviations and marks the plan does not use.
PLAN_NAMES = ["LIVING ROOM", "BEDROOM 1", "BATH", "KITCHEN"]
SCHED_NAMES = ["LIVING RM.", "BEDROOM #1", "BATH", "KITCHEN"]


def _a2_named_pdf(path):
    doc = fitz.open()
    page = doc.new_page(width=W, height=H)
    for side in (0, 1):
        dx = DX * side
        for (n, _name, _code, x0, y0, x1, y1), label in zip(ROOMS, PLAN_NAMES):
            page.draw_rect(fitz.Rect(x0 + dx, y0, x1 + dx, y1))
            page.insert_text(((x0 + x1) / 2 + dx - 22, (y0 + y1) / 2), label, fontsize=8)
        page.insert_text((60 + dx, 330), "FLOOR PLAN" if side == 0 else "FINISH PLAN", fontsize=10)
    x = 640
    page.insert_text((x, 500), "FINISH SCHEDULE", fontsize=9)
    for col, head in ((0, "ROOM"), (110, "FLOOR"), (180, "BASE"), (240, "WALLS")):
        page.insert_text((x + col, 520), head, fontsize=8)
    for i, ((_n, _name, code, *_box), label) in enumerate(zip(ROOMS, SCHED_NAMES)):
        y = 534 + 12 * i
        for col, text in ((0, label), (110, code), (180, "RB"), (240, "PT-1")):
            page.insert_text((x + col, y), text, fontsize=8)
    doc.save(path)
    doc.close()


@pytest.fixture
def a2_named(env, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "_adu3_pdf", _a2_named_pdf)
    yield from _project(env, monkeypatch, _a2_answer, with_conditions=False)


@LOCKED
def test_a_finish_schedule_keyed_by_room_name_names_and_files_the_rooms(a2_named):
    """The schedule titled FINISH SCHEDULE was read as a finish legend, not a room finish schedule, so no row was a room;
    and its names ("LIVING RM.", "BEDROOM #1") are not the plan's ("LIVING ROOM", "BEDROOM 1"). A table with a room column
    and a FLOOR column is a room finish schedule whatever its title, and names match on their words, abbreviations and
    marks aside."""
    person, root = a2_named
    p = person.post(CV + "/propose", json={"sheet_id": SHEET})
    assert p.status_code == 200 and p.json()["status"] != "choose_copy", p.text
    shapes = [s for s in _floor_shapes(root) if max(v[0] for v in s["verts_norm"]) < 0.45]
    tag_of = {c["id"]: c.get("finish_tag") for c in _doc(root)["conditions"]}
    filed = sorted((str(s.get("label") or ""), tag_of.get(s["condition_id"])) for s in shapes)
    assert [t for _l, t in filed] == ["CT", "CPT", "LVT", "LVT"], filed
    assert all(label for label, _t in filed), filed


@LOCKED
def test_the_sheets_words_are_taken_apart_once_per_add_not_once_per_read(a2_named, monkeypatch):
    """Round 4 (live): "sheet tags and schedule read" took 6.9 s on its own. The room numbers and names were read off the
    page's words again for every look at the sheet (the whole sheet, the copies, each copy, the re-check): on a dense
    sheet each pass is 1.5 s (12,000 words: 0.6 s for the numbers, 1.0 s for the names). The sheet's words are taken
    apart once per file version."""
    import floor_model_check
    person, root = a2_named
    passes = {"segments": 0, "numbers": 0}
    real_seg, real_num = floor_model_check._word_segments, floor_model_check._number_words_uncached

    def seg(*a, **k):
        passes["segments"] += 1
        return real_seg(*a, **k)

    def num(*a, **k):
        passes["numbers"] += 1
        return real_num(*a, **k)
    monkeypatch.setattr(floor_model_check, "_word_segments", seg)
    monkeypatch.setattr(floor_model_check, "_number_words_uncached", num)
    floor_model_check.clear_page_cache()
    assert person.post(CV + "/propose", json={"sheet_id": SHEET}).status_code == 200
    assert passes["numbers"] <= 1 and passes["segments"] <= 1, passes


def test_while_the_drawing_index_is_still_finishing_the_card_adds_nothing(a3_indexed, monkeypatch):
    """Round 4 (live): the app said "Done reading" while the Plan Indexer was still building the set's search index
    (about 1.5 min on the local indexer). Floors & Rooms run then had every page-text read refused (NotIndexed): no room
    numbers, no names, no copies, and the card's add by itself put 9 unnamed rooms on the sheet with no copy question.
    While the index of the set the Plan Indexer reads is not ready, the look says so and an add places nothing; once it
    is ready the add runs as usual."""
    import plan_indexer_client as pic
    person, root = a3_indexed
    state = {"set": {"state": "pending", "uid": "job_fixture", "early": True}}
    monkeypatch.setattr(pic, "ledger", lambda d: {"sets": {"k": state["set"]}, "files": {}})
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert look.get("index_pending") is True, look
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "both_copies": True})
    assert p.status_code == 200 and p.json()["status"] == "index_pending" and p.json()["proposed_count"] == 0, p.text
    assert not _floor_shapes(root)
    state["set"] = {"state": "ready", "uid": "job_fixture"}
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert not look.get("index_pending"), look
    bottom = look["copies"][1]["box"]
    assert person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": bottom}).json()["proposed_count"] >= 4


@pytest.fixture
def a3_first_run(env, monkeypatch):
    """A3-101 before any run: the Plan Indexer's graph read, a fresh account, nothing started yet."""
    import plan_index
    monkeypatch.setattr(plan_index, "graph", lambda d: _indexed_graph())
    yield from _project(env, monkeypatch, _finish_plan_answer, with_conditions=False, start=False)


def test_the_menus_first_run_asks_which_copy_before_any_room_lands(a3_first_run, monkeypatch):
    """Round 4 (live, A3-101 and A2-101, index ready, the sheet's first run): Floors & Rooms from the AI takeoff menu went
    "Rooms ready | Adding rooms…" by itself and put both copies on the sheet (17 rooms, ~1,418 SF for a ~710 SF unit).
    The menu's run starts the job (cv/start), the card looks until it is done, then adds by itself (cv/propose, no copy)
    the moment the look says done. That add came before the job's watcher had stored the rooms: the add's copy guard read
    the stored rooms only, found none, and let it through; the takeoff then took both copies. Every add now asks the same
    question inside the floor takeoff itself, on the rooms it is about to place."""
    person, root = a3_first_run
    monkeypatch.setattr(main, "_floor_job_watch", lambda *a, **k: None)     # the watcher has not stored the job yet
    r = person.post(CV + "/start", json={"sheet_id": SHEET})                 # the menu item's own request
    assert r.status_code == 200, r.text
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert look["state"] == "done", look
    p = person.post(CV + "/propose", json={"sheet_id": SHEET})               # the card's add by itself
    assert p.status_code == 200, p.text
    assert p.json()["status"] == "choose_copy" and p.json()["proposed_count"] == 0, p.json()
    assert not _floor_shapes(root), "no room lands before the person picks a copy"
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert len(look.get("copies") or []) == 2, look.get("copies")
    bottom = look["copies"][1]["box"]
    assert person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": bottom}).json()["proposed_count"] >= 4
    assert _floor_shapes(root) and all(_below(s) for s in _floor_shapes(root))


def test_the_chats_floor_takeoff_asks_for_the_copy_too(a3_indexed):
    """The chat's floor_takeoff on a plan drawn twice places nothing and names the copies; with copy "first"/"second"
    (or "both") it takes that copy."""
    person, root = a3_indexed
    agent = TestClient(main.app)
    agent.cookies.clear()
    out = agent.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    assert out.get("status") == "choose_copy" and not _floor_shapes(root), out
    assert len(out.get("copies") or []) == 2
    out = agent.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET, "copy": "second"}, headers=HDR).json()
    assert out.get("proposed_count", 0) >= 4 and all(_below(s) for s in _floor_shapes(root)), out



def _two_rooms_missed():
    """The model's rooms with the bath missed in both copies: its tag is clicked into the model."""
    boxes = [(x0, y0, x1, y1) for n, _name, _c, x0, y0, x1, y1 in _rooms(0) + _rooms(1)
             if n != "103"]
    feats = [_feature(i, *b) for i, b in enumerate(boxes)]
    return {"type": "FeatureCollection", "features": feats,
            "properties": {"model": "fixture-floor", "frame": "visual_norm", "total_sf": sum(f["properties"]["area_sf"] for f in feats)}}


@pytest.fixture
def a3_missed(env, monkeypatch):
    import plan_index
    monkeypatch.setattr(plan_index, "graph", lambda d: _indexed_graph())
    yield from _project(env, monkeypatch, _two_rooms_missed, with_conditions=False)


def test_the_canvas_floor_read_is_logged_once_per_add(a3_missed, caplog):
    """Round 4 (live): "canvas floor shapes read at 16.9 s" was logged 12 times in a row, once per room tag clicked into
    the model. It is logged once."""
    import logging
    person, root = a3_missed
    caplog.set_level(logging.WARNING, logger="spline")
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "both_copies": True})
    assert p.status_code == 200, p.text
    said = [r.getMessage() for r in caplog.records if "canvas floor shapes read" in r.getMessage()]
    clicked = [r.getMessage() for r in caplog.records if "without floor clicked" in r.getMessage()]
    assert clicked and "(0)" not in clicked[0], clicked          # tags were clicked
    assert len(said) == 1, said


def test_making_the_schedules_conditions_does_not_spend_the_reading_budget(a3_indexed, monkeypatch):
    """Round 4 (live A3-101): conditions took 3 s ("conditions ready (3 created)" at 13.7 s), and every optional read
    after them was then skipped as over budget. The reading budget counts the reads, not the conditions the add makes."""
    person, root = a3_indexed
    real_add, read = main._add_condition_for, []

    def slow_add(*a, **k):
        time.sleep(main.FLOOR_CARD_READS_S + 1)
        return real_add(*a, **k)

    def not_ours(*a, **k):
        read.append("not_ours")
        return {}
    monkeypatch.setattr(main, "_add_condition_for", slow_add)
    monkeypatch.setattr(main, "_not_ours_rooms", not_ours)
    bottom = person.get(CV, params={"sheet_id": SHEET}).json()["copies"][1]["box"]
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": bottom})
    assert p.status_code == 200 and p.json()["proposed_count"] >= 4, p.text
    assert read == ["not_ours"], "the out-of-scope read was skipped as over budget"


@pytest.fixture
def a3_packages(env, monkeypatch):
    """A3-101 in a fresh project whose only work package is General (the trade picker set to Flooring adds Flooring's
    package with the first flooring condition)."""
    import plan_index
    monkeypatch.setattr(plan_index, "graph", lambda d: _indexed_graph())
    client, root, _calls = env
    proj = json.loads((root / "p1" / "project.json").read_text())
    proj.update(work_packages=[{"id": "general", "label": "General", "trade": "general"}],
                active_work_package_id="general", work_package_version=1)
    (root / "p1" / "project.json").write_text(json.dumps(proj))
    yield from _project(env, monkeypatch, _finish_plan_answer, with_conditions=False)


def test_every_floor_code_condition_the_add_makes_is_filed_under_flooring(a3_packages):
    """Round 5 (live, A2-101): LVT went under FLOORING but CPT and CT under GENERAL, though all three are the room finish
    schedule's floor codes. A floor code the floor takeoff makes a condition for is a flooring condition."""
    person, root = a3_packages
    bottom = person.get(CV, params={"sheet_id": SHEET}).json()["copies"][1]["box"]
    assert person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": bottom}).json()["proposed_count"] >= 4
    pkgs = {p["id"]: p.get("trade") for p in json.loads((root / "p1" / "project.json").read_text()).get("work_packages") or []}
    made = {c.get("finish_tag"): pkgs.get(c.get("work_package_id")) for c in _doc(root)["conditions"]}
    assert {"LVT", "CPT", "CT"} <= set(made), made
    assert all(made[t] == "flooring" for t in ("LVT", "CPT", "CT")), (made, pkgs)


SLIVER = (400, 60, 412, 140)          # an untagged 1.2 ft x 8 ft piece beside the bedroom: 9.6 SF, too narrow for a closet


def _with_slivers():
    boxes = [(x0, y0, x1, y1) for _n, _name, _c, x0, y0, x1, y1 in _rooms(0) + _rooms(1)]
    boxes += [(SLIVER[0], SLIVER[1] + DROP * c, SLIVER[2], SLIVER[3] + DROP * c) for c in (0, 1)]
    feats = [_feature(i, *b) for i, b in enumerate(boxes)]
    return {"type": "FeatureCollection", "features": feats,
            "properties": {"model": "fixture-floor", "frame": "visual_norm", "total_sf": sum(f["properties"]["area_sf"] for f in feats)}}


@pytest.fixture
def a3_slivers(env, monkeypatch):
    import plan_index
    monkeypatch.setattr(plan_index, "graph", lambda d: _indexed_graph())
    yield from _project(env, monkeypatch, _with_slivers, with_conditions=False)


def test_the_copy_the_card_offers_counts_the_rooms_that_land(a3_slivers):
    """Round 5 (live): A2-101's top copy said "5 rooms · 524 SF" and 4 landed (514 SF); A3-101's bottom "10 rooms · 727
    SF" and 8 landed. The card counted every piece the model traced, while the add holds back an untagged piece too
    small and narrow to be a room (under 20 SF, under 2 ft wide). The copies count what the add places, and the add says
    what it left out."""
    person, root = a3_slivers
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    copies = look.get("copies") or []
    assert len(copies) == 2, copies
    bottom = copies[1]
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": bottom["box"]}).json()
    shapes = _floor_shapes(root)
    assert p["proposed_count"] == bottom["count"] == len(shapes), (p, bottom)
    landed_sf = round(sum((s.get("computed") or {}).get("area_sf") or 0 for s in shapes))
    assert abs(landed_sf - bottom["sf"]) <= 1, (landed_sf, bottom)
    assert [round(x["sf"]) for x in p.get("left_out") or []] == [10], p.get("left_out")


@pytest.fixture
def a3_finish_on_top(env, monkeypatch):
    """A3-101 as drawn: "1 GROUND FLOOR FINISH PLAN" on top (the model merged its living and kitchen: 3 rooms), "2 GROUND
    FLOOR PLAN" below (4 rooms); both copies print the room numbers."""
    import plan_index
    monkeypatch.setattr(plan_index, "graph", lambda d: _indexed_graph())
    monkeypatch.setattr(sys.modules[__name__], "TITLES", ("1 GROUND FLOOR FINISH PLAN", "2 GROUND FLOOR PLAN"))
    import free_reading
    import served_reading
    monkeypatch.setattr(served_reading, "native_words", free_reading.native_words)   # the page's words, as served
    yield from _project(env, monkeypatch, _finish_plan_answer, with_conditions=False)


def test_the_card_opens_on_the_copy_titled_finish_plan(a3_finish_on_top):
    """Round 5 (live, A3-101): the card pre-selected the bottom "2 GROUND FLOOR PLAN" (more rooms) over the top "1 GROUND
    FLOOR FINISH PLAN": both copies print the room numbers, so the count of them did not tell the copies apart. Each copy
    says whether its printed title names a FINISH PLAN; the card opens on that one."""
    person, root = a3_finish_on_top
    copies = person.get(CV, params={"sheet_id": SHEET}).json().get("copies") or []
    assert len(copies) == 2, copies
    assert [c.get("finish_plan") for c in copies] == [True, False], copies


@pytest.fixture
def a3_bath_unlabelled(env, monkeypatch):
    """A3-101 with the floor plan copy (bottom) printing no number or name in its bath: only the finish plan above names it."""
    import plan_index
    monkeypatch.setattr(sys.modules[__name__], "UNLABELLED", {(1, "103")})
    monkeypatch.setattr(plan_index, "graph", lambda d: _indexed_graph())
    yield from _project(env, monkeypatch, _model_answer, with_conditions=False)


@pytest.mark.parametrize("copy", [0, 1])
def test_the_bath_is_ceramic_tile_whichever_copy_is_kept(a3_bath_unlabelled, copy):
    """Round 5 (live, A3-101): with the floor plan's copy kept the ceramic tile was gone (CPT 505 / LVT 187, no CT; round 3
    had CT 45 SF from the finish plan's copy). A room its own copy does not label takes the number of the room at the same
    place in the other copy, so the floor codes file the same whichever copy is kept."""
    person, root = a3_bath_unlabelled
    copies = person.get(CV, params={"sheet_id": SHEET}).json().get("copies") or []
    assert len(copies) == 2, copies
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": copies[copy]["box"]}).json()
    assert p["proposed_count"] >= 4, p
    tag_of = {c["id"]: c.get("finish_tag") for c in _doc(root)["conditions"]}
    filed = {str(s.get("label") or "").split()[0] if s.get("label") else "": tag_of.get(s["condition_id"]) for s in _floor_shapes(root)}
    assert filed.get("103") == "CT", filed



# ── Tester report 2026-12-18 (A3-101 with controlled room answers): 8 + 8 rooms asked which copy; 8 + 5 saved all 13
# rooms with no choice (1,169.56 SF against 614.33 SF for the top copy), and a retry then added nothing.
CELLS = [(60, 140), (140, 220), (220, 280), (280, 340)]       # x0, x1 of four columns (8, 8, 6, 6 ft)
ROWS = [(60, 160), (160, 260)]                                # two rows (10 ft)
ROOMS8 = [(str(101 + 4 * r + c), f"ROOM {101 + 4 * r + c}", ("LVT", "CPT", "CT", "LVT")[c], x0, y0, x1, y1)
          for r, (y0, y1) in enumerate(ROWS) for c, (x0, x1) in enumerate(CELLS)]


def _eight_pdf(path):
    doc = fitz.open()
    page = doc.new_page(width=W, height=H)
    for copy in (0, 1):
        for n, _name, _code, x0, y0, x1, y1 in ROOMS8:
            page.draw_rect(fitz.Rect(x0, y0 + DROP * copy, x1, y1 + DROP * copy))
            page.insert_text(((x0 + x1) / 2 - 8, (y0 + y1) / 2 + DROP * copy), n, fontsize=8)
        page.insert_text((60, 300 + DROP * copy), ("1 GROUND FLOOR FINISH PLAN", "2 GROUND FLOOR PLAN")[copy], fontsize=10)
    x = 820
    page.insert_text((x, 80), "ROOM FINISH SCHEDULE", fontsize=9)
    for col, head in ((0, "NO."), (60, "NAME"), (160, "FLOOR"), (230, "BASE")):
        page.insert_text((x + col, 100), head, fontsize=8)
    for i, (n, name, code, *_b) in enumerate(ROOMS8):
        for col, text in ((0, n), (60, name), (160, code), (230, "RB")):
            page.insert_text((x + col, 114 + 12 * i), text, fontsize=8)
    doc.save(path)
    doc.close()


def _eight_graph():
    rooms = [{"sheet": SHEET, "tag": n, "name": "",
              "bbox": [((x0 + x1) / 2 - 8) / W, ((y0 + y1) / 2 + DROP * c - 6) / H, ((x0 + x1) / 2 + 8) / W, ((y0 + y1) / 2 + DROP * c) / H]}
             for c in (0, 1) for n, _name, _code, x0, y0, x1, y1 in ROOMS8]
    rows = [{"key": n, "cells": {"NO.": {"text": n}, "NAME": {"text": name}, "FLOOR": {"text": code}, "BASE": {"text": "RB"}}}
            for n, name, code, *_b in ROOMS8]
    return {"rooms": rooms, "tags": [], "tables": [{"sheet": SHEET, "kind": "room-finish", "title": {"text": "ROOM FINISH SCHEDULE"},
                                                    "region": [810 / W, 70 / H, 1100 / W, 220 / H], "rows": rows}]}


def _eight_and_five():
    """The model's answer: the top copy's 8 rooms, and 5 for the bottom copy (its two left columns came back as one
    room per row, its 6 ft column as one room)."""
    top = [(x0, y0, x1, y1) for _n, _nm, _c, x0, y0, x1, y1 in ROOMS8]
    d = DROP
    bottom = [(60, 60 + d, 220, 160 + d), (60, 160 + d, 220, 260 + d), (220, 60 + d, 280, 260 + d),
              (280, 60 + d, 340, 160 + d), (280, 160 + d, 340, 260 + d)]
    feats = [_feature(i, *b) for i, b in enumerate(top + bottom)]
    return {"type": "FeatureCollection", "features": feats,
            "properties": {"model": "fixture-floor", "frame": "visual_norm", "total_sf": sum(f["properties"]["area_sf"] for f in feats)}}


@pytest.fixture
def eight_five(env, monkeypatch):
    import plan_index
    monkeypatch.setattr(sys.modules[__name__], "_adu3_pdf", _eight_pdf)
    monkeypatch.setattr(plan_index, "graph", lambda d: _eight_graph())
    yield from _project(env, monkeypatch, _eight_and_five, with_conditions=False, start=False)


def test_eight_and_five_rooms_asks_which_copy_and_saves_nothing_meanwhile(eight_five):
    person, root = eight_five
    assert person.post(CV + "/start", json={"sheet_id": SHEET}).status_code == 200
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    p = person.post(CV + "/propose", json={"sheet_id": SHEET}).json()         # the card's add by itself
    assert p["status"] == "choose_copy" and not _floor_shapes(root), (p, len(_floor_shapes(root)), look.get("copies"))
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert [c["count"] for c in look.get("copies") or []] == [8, 5], look.get("copies")


def _eight_and_five_per_copy():
    """The same rooms as a controlled answer numbers them: each copy's rooms indexed from 0 (0-7, then 0-4)."""
    out = _eight_and_five()
    for i, f in enumerate(out["features"]):
        f["properties"]["index"] = i if i < 8 else i - 8
    return out


@pytest.fixture
def eight_five_per_copy(env, monkeypatch):
    import plan_index
    monkeypatch.setattr(sys.modules[__name__], "_adu3_pdf", _eight_pdf)
    monkeypatch.setattr(plan_index, "graph", lambda d: _eight_graph())
    yield from _project(env, monkeypatch, _eight_and_five_per_copy, with_conditions=False, start=False)


def test_rooms_numbered_per_copy_still_ask_which_copy(eight_five_per_copy):
    """Tester 2026-12-18 (A3-101, 8 + 5 rooms): all 13 rooms were saved with no copy question. The stored rooms took
    their place (box) and room check by the model's room index; an answer that numbers each copy's rooms from 0 gave
    five rooms of the top copy the bottom copy's boxes, the split looked like 3 + 10 with the top copy under a quarter of
    the area, and no copy was offered. Rooms are told apart by their own outline, whatever their index."""
    person, root = eight_five_per_copy
    assert person.post(CV + "/start", json={"sheet_id": SHEET}).status_code == 200
    _stored(root, "sh_adu3")
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert [c["count"] for c in look.get("copies") or []] == [8, 5], look.get("copies")
    p = person.post(CV + "/propose", json={"sheet_id": SHEET}).json()
    assert p["status"] == "choose_copy" and not _floor_shapes(root), (p, len(_floor_shapes(root)))

