"""Bug 2026-12-15 (QA, a new account's 2nd and last free model sheet): the Floors card said "Rooms ready, 32 rooms", and
"Add rooms to sheet" then put 0 rooms on the sheet. Each press answered status "fallback" with "The floor model could
not run (Your 2 free AI takeoff runs are used ...)": cv_propose -> floor_takeoff -> floor_model_start POSTed a NEW
/jobs for the sheet the card had just run, and the platform's payment check refused the repeat (402) before the service
could dedupe it. A paying account was charged a second job the same way.

The finished job for the same sheet and scale is used (only its status is read); a new job starts only when there is
none, or the scale, source or page changed, or the service no longer has the old one."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

import floor_model
import kentucky_ai
import main
import otp_users
import plan_index
from conftest import TEST_ROSTER, write_annotations_file
from test_floor_model import HDR, SHEET, SQUARE, env, fc, ws  # noqa: F401 — env and ws are fixtures

_real_start, _real_status = floor_model.start, floor_model.status     # the client itself (env stands in for both)
CV = "/api/projects/p1/floor-model/cv"
SQ2 = [[0.5, 0.1], [0.7, 0.1], [0.7, 0.3], [0.5, 0.3], [0.5, 0.1]]
FREE_USED = "Your 2 free AI takeoff runs are used. Add a card to keep running models."


@pytest.fixture
def service(env, monkeypatch):
    """The model's route with the platform's payment check in front of it: the first POST /jobs is the account's last
    free sheet; with ``paying`` False every further POST /jobs is refused 402 before the service sees it."""
    client, root, calls = env
    monkeypatch.setattr(otp_users, "roster", lambda: dict(TEST_ROSTER))     # propose acts through the person's agent token
    monkeypatch.setattr(floor_model, "start", _real_start)
    monkeypatch.setattr(floor_model, "status", _real_status)
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": []})
    kentucky_ai.clear_refusals()
    svc = {"posts": [], "paying": False, "jobs": {}}

    def send(transport, method, path, **kw):
        if method == "POST" and path == "/jobs":
            svc["posts"].append(kw.get("params", {}).get("ppf"))
            if len(svc["posts"]) > 1 and not svc["paying"]:
                return httpx.Response(402, json={"error": {"code": "payment_required", "message": FREE_USED}})
            jid = f"sh_{len(svc['posts'])}"
            svc["jobs"][jid] = {"id": jid, "status": "done", "rooms": fc([SQUARE], [SQ2]), "created": 100.0,
                                "started": 101.0, "finished": 520.0, **({"charged_usd": 0.5} if svc["paying"] else {})}
            return httpx.Response(202, json={"id": jid, "status": "queued", "position": 0})
        if method == "GET" and path.startswith("/jobs/"):
            st = svc["jobs"].get(path.removeprefix("/jobs/"))
            return httpx.Response(200, json=st) if st else httpx.Response(404, json={"error": {"message": "no such job"}})
        return httpx.Response(404)

    monkeypatch.setattr(floor_model, "_send", send)
    person = TestClient(main.app)          # a signed-in person: the card's own routes
    yield person, root, svc
    kentucky_ai.clear_refusals()


def _stored(root, job_id):
    import time
    end = time.time() + 15
    while time.time() < end:
        rec = (json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text()).get(floor_model.JOBS_KEY)
               or {}).get(job_id) or {}
        if rec.get("published"):
            return rec
        time.sleep(0.05)
    raise AssertionError("the finished job was not stored by its watcher")


def _floor_shapes(root):
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    return [s for s in doc.get("shapes", []) if (s.get("measure_role") or "floor_area") == "floor_area"]


def test_add_rooms_after_the_cards_run_uses_that_job_even_when_another_run_is_refused(service):
    person, root, svc = service
    r = person.post(CV + "/start", json={"sheet_id": SHEET})
    assert r.status_code == 200, r.text
    assert svc["posts"] == ["10.000000"]                   # the account's last free sheet
    _stored(root, "sh_1")
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert look["state"] == "done" and look["room_count"] == 2
    for _ in range(2):                                     # each press of Add rooms to sheet
        p = person.post(CV + "/propose", json={"sheet_id": SHEET})
        assert p.status_code == 200, p.text
        out = p.json()
        assert out["status"] != "fallback" and "could not run" not in out["message"], out
        assert svc["posts"] == ["10.000000"], "no second POST /jobs for the sheet just run"
    assert len(_floor_shapes(root)) == 2                   # the finished job's rooms landed, once


def test_a_scale_change_starts_a_new_job(service):
    person, root, svc = service
    svc["paying"] = True
    assert person.post(CV + "/start", json={"sheet_id": SHEET}).status_code == 200
    _stored(root, "sh_1")
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    doc["sheets"][0]["units_per_px"] = 0.1                 # the scale was set again
    write_annotations_file(root / "p1" / "takeoff_canvas" / "annotations.json", doc)
    r = person.post(CV + "/start", json={"sheet_id": SHEET})
    assert r.status_code == 200, r.text
    assert r.json()["job_id"] == "sh_2" and svc["posts"] == ["10.000000", "5.000000"]


def test_a_paying_account_is_never_sent_a_second_job_for_the_same_sheet(service, monkeypatch):
    person, root, svc = service
    svc["paying"] = True
    logged = []
    monkeypatch.setattr(floor_model, "_log", lambda usd, ms, pid: logged.append(usd))
    assert person.post(CV + "/start", json={"sheet_id": SHEET}).status_code == 200
    _stored(root, "sh_1")
    again = person.post(CV + "/start", json={"sheet_id": SHEET})        # Find rooms pressed again
    assert again.status_code == 200 and again.json()["job_id"] == "sh_1" and again.json()["state"] == "done"
    p = person.post(CV + "/propose", json={"sheet_id": SHEET})
    assert p.status_code == 200 and p.json()["proposed_count"] == 2, p.text
    assert svc["posts"] == ["10.000000"] and logged == [0.5]           # one job, charged once


def test_a_job_the_service_no_longer_has_is_started_again(service):
    person, root, svc = service
    svc["paying"] = True
    assert person.post(CV + "/start", json={"sheet_id": SHEET}).status_code == 200
    _stored(root, "sh_1")
    svc["jobs"].pop("sh_1")                                # expired on the service
    r = person.post(CV + "/start", json={"sheet_id": SHEET})
    assert r.status_code == 200 and r.json()["job_id"] == "sh_2" and len(svc["posts"]) == 2


def test_the_agent_floor_takeoff_reuses_the_finished_job_too(service):
    person, root, svc = service
    assert person.post(CV + "/start", json={"sheet_id": SHEET}).status_code == 200
    _stored(root, "sh_1")
    agent = TestClient(main.app)
    agent.cookies.clear()
    out = agent.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    assert out.get("status") != "fallback" and out.get("job_id") == "sh_1", out
    assert svc["posts"] == ["10.000000"]
    s = agent.post("/api/projects/p1/canvas/floor-model/start", json={"sheet_id": SHEET}, headers=HDR).json()
    assert s["job_id"] == "sh_1" and s.get("reused") is True and svc["posts"] == ["10.000000"]


def test_the_cards_look_at_a_finished_run_lists_its_rooms_and_stops_the_clock(service, monkeypatch):
    """Bug 2026-12-15, the same card: "Rooms ready" showed only the count, and its counter kept running after the finish
    (839 s shown for a run that finished in about 7 min). The look lists each room with its name and SF, the total SF,
    and the run time stopped at the finish (the service's own clock: created 100, finished 520)."""
    import time
    person, root, svc = service
    assert person.post(CV + "/start", json={"sheet_id": SHEET}).status_code == 200
    _stored(root, "sh_1")
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert look["state"] == "done" and look["elapsed_seconds"] == 420
    again = person.post(CV + "/start", json={"sheet_id": SHEET}).json()   # Find rooms again: the same run, shown the same
    assert {k: again[k] for k in ("state", "job_id", "rooms", "total_sf", "elapsed_seconds")} == \
        {k: look[k] for k in ("state", "job_id", "rooms", "total_sf", "elapsed_seconds")}
    # 200 x 300 pt page at .05 ft/px (.1 ft/pt): 6 x 6 ft and 4 x 6 ft, measured at the sheet's scale, largest first
    assert [r["sf"] for r in look["rooms"]] == [36.0, 24.0] and look["total_sf"] == 60.0
    assert all(set(r) == {"name", "sf", "box"} for r in look["rooms"])
    monkeypatch.setattr(time, "time", lambda: 10_000.0)                   # much later: the count stays at the finish
    assert person.get(CV, params={"sheet_id": SHEET}).json()["elapsed_seconds"] == 420
    svc["jobs"]["sh_1"].pop("finished")                                   # a service that gives no finish time
    svc["jobs"]["sh_1"].pop("started")
    rec = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())[floor_model.JOBS_KEY]["sh_1"]
    assert person.get(CV, params={"sheet_id": SHEET}).json()["elapsed_seconds"] == int(rec["finished_at"] - 100.0)


def test_the_cards_look_says_the_rooms_are_on_the_sheet_after_an_add(service):
    """Bug 2026-12-15: after a reload the card re-POSTed the add and sat on "Adding rooms…" for 14-23 s, then closed with
    a toast: the done state lived only in the page. The add is remembered on the job; the look says how many landed."""
    person, root, svc = service
    assert person.post(CV + "/start", json={"sheet_id": SHEET}).status_code == 200
    _stored(root, "sh_1")
    assert "on_sheet" not in person.get(CV, params={"sheet_id": SHEET}).json(), "nothing added yet"
    p = person.post(CV + "/propose", json={"sheet_id": SHEET}).json()
    assert p["proposed_count"] == 2, p
    assert person.get(CV, params={"sheet_id": SHEET}).json()["on_sheet"] == 2     # a reload reads it: no add again


def test_a_plan_drawn_twice_adds_only_the_copy_the_person_kept(service):
    """QA 2026-12-15: a sheet showing the plan twice came out at about 2x the area. The look gives each room's box, so the
    card can offer one copy; the add takes only the rooms centred in the kept box and reports the rest."""
    person, root, svc = service
    assert person.post(CV + "/start", json={"sheet_id": SHEET}).status_code == 200
    _stored(root, "sh_1")
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert sorted(r["box"] for r in look["rooms"]) == [[0.1, 0.1, 0.4, 0.3], [0.5, 0.1, 0.7, 0.3]]
    assert person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": [0, 0, 1]}).status_code == 422
    p = person.post(CV + "/propose", json={"sheet_id": SHEET, "keep_box": [0.05, 0.05, 0.45, 0.35]}).json()
    assert p["proposed_count"] == 1, p
    assert len(_floor_shapes(root)) == 1                   # the left copy only
    assert person.get(CV, params={"sheet_id": SHEET}).json()["on_sheet"] == 1


def test_outside_keep_box_keeps_rooms_without_a_box():
    rooms = [{"candidate_id": "a", "box": [0.1, 0.1, 0.2, 0.2]}, {"candidate_id": "b", "box": [0.6, 0.1, 0.7, 0.2]},
             {"candidate_id": "c"}]
    assert set(main._outside_keep_box(rooms, [0, 0, 0.5, 1])) == {"b"}
    assert main._outside_keep_box(rooms, None) == {}


def _dismiss_all(root):
    """What the canvas's "Dismiss all" saves: the pending rooms gone, a tombstone for each."""
    path = root / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(path.read_text())
    gone = [s for s in doc.get("shapes", []) if (s.get("origin") or {}).get("reviewed") is False]
    doc["shapes"] = [s for s in doc.get("shapes", []) if s not in gone]
    doc["rejected_proposals"] = list(doc.get("rejected_proposals") or []) + [
        {"gid": s.get("gid"), "shape_id": s["id"], "sheet_id": s["sheet_id"], "origin": s.get("origin"),
         "rejected_ts": "2026-12-16T10:00:00+00:00", "reject_mode": "deleted_before_accept"} for s in gone]
    write_annotations_file(path, doc)
    import main as _m
    if hasattr(_m, "_ANN_CACHE"):
        _m._ANN_CACHE.clear()
    return len(gone)


def test_dismissed_rooms_are_not_counted_on_the_sheet_and_the_cards_add_puts_them_back(service):
    """Retest 2026-12-16 (B2): after "Dismiss all 17" the card still said "17 rooms on the sheet", and pressing Add did not
    bring the rooms back (the add answered from its earlier receipt, the candidates marked used). The look counts the
    job's rooms still on the sheet and says how many were dismissed; the card's own Add puts the dismissed rooms back. The
    conditions the card's add made are the floor model's, not "conditions the Assistant made"."""
    person, root, svc = service
    assert person.post(CV + "/start", json={"sheet_id": SHEET}).status_code == 200
    _stored(root, "sh_1")
    assert person.post(CV + "/propose", json={"sheet_id": SHEET}).json()["proposed_count"] == 2
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    made = [c.get("created_via") for c in doc.get("conditions", [])]
    assert "floor_model" in made and "assistant" not in made, made   # made by the card, not the Assistant
    assert _dismiss_all(root) == 2
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert look["on_sheet"] == 0 and look["dismissed"] == 2
    again = person.post(CV + "/propose", json={"sheet_id": SHEET}).json()
    assert again["proposed_count"] == 2, again
    assert len(_floor_shapes(root)) == 2
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert look["on_sheet"] == 2 and "dismissed" not in look


def _add_shapes(root, shapes):
    path = root / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(path.read_text())
    doc["shapes"] = list(doc.get("shapes") or []) + shapes
    write_annotations_file(path, doc)


def test_the_look_before_the_add_says_what_would_count_the_floor_twice(service):
    """Retest 2026-12-16 (B1): an ADU's rooms were added on both its finish plan and its floor plan (1,418 SF for ~700),
    with no step to stop it. Before the add the look says what is already there: floor areas on this sheet, and other
    sheets' model rooms with their run's SF. The card compares and asks (lib/floorResult.floorOverlap)."""
    person, root, svc = service
    assert person.post(CV + "/start", json={"sheet_id": SHEET}).status_code == 200
    _stored(root, "sh_1")
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert "rooms_here" not in look and "rooms_elsewhere" not in look, "nothing there yet: nothing to ask"
    far = [[0.8, 0.8], [0.9, 0.8], [0.9, 0.9], [0.8, 0.9], [0.8, 0.8]]
    room = lambda sid, i, cand: {"id": f"s{i}", "sheet_id": sid, "condition_id": "c1", "measure_role": "floor_area",
                                 "verts_norm": SQUARE if cand else far, "origin": {"candidate_id": cand} if cand else {}}
    _add_shapes(root, [room("finish.pdf#2", 1, "cand_a"), room("finish.pdf#2", 2, "cand_b"), room(SHEET, 3, None)])
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert look["rooms_here"] == 1, "a floor area already on this sheet"
    assert look["rooms_elsewhere"] == [{"sheet_id": "finish.pdf#2", "label": look["rooms_elsewhere"][0]["label"], "count": 2}]
    assert person.post(CV + "/propose", json={"sheet_id": SHEET}).json()["proposed_count"] == 2   # the person chose to add
    look = person.get(CV, params={"sheet_id": SHEET}).json()
    assert look["on_sheet"] == 2 and "rooms_here" not in look, "after the add: not asked again"


def test_card_waits_for_checked_rooms_and_rereads_after_publish(monkeypatch):
    import floor_model_api as api
    job = {"sheet_id": SHEET}
    key = ("p1", "active")
    monkeypatch.setattr(main, "_FLOOR_WATCHERS", {key})
    monkeypatch.setattr(api, "_owner", lambda *args: "qa")
    monkeypatch.setattr(api, "_cv_latest_job", lambda *args: ("active", job))
    monkeypatch.setattr(floor_model, "configured", lambda: True)
    monkeypatch.setattr(floor_model, "status", lambda jid: {"status": "done", "rooms": fc([SQUARE], [SQ2])})
    monkeypatch.setattr(api, "_index_pending", lambda project: False)
    monkeypatch.setattr(api, "_copies_with_rooms", lambda *args: [])
    monkeypatch.setattr(api, "_adding_now", lambda *args: False)
    monkeypatch.setattr(api, "_already_taken_off", lambda *args: {})
    monkeypatch.setattr(api, "_room_names", lambda *args: {})
    monkeypatch.setattr(api, "_held_back", lambda *args: {"b"})
    stored = {"published": {"rooms": [{"room": "BATH", "area_sf": 42, "candidate_id": "a"},
                                      {"room": "", "area_sf": 6, "candidate_id": "b"}]}}
    monkeypatch.setattr(api, "annotations", lambda project: {floor_model.JOBS_KEY: {"active": stored}})
    checking = api.cv_status("p1", sheet_id=SHEET)
    assert checking["state"] == "running" and "rooms" not in checking
    main._FLOOR_WATCHERS.remove(key)
    done = api.cv_status("p1", sheet_id=SHEET)
    assert done["state"] == "done" and done["rooms"][0]["name"] == "BATH"
    assert done["room_count"] == 2 and done["rooms"][1]["held"] is True
