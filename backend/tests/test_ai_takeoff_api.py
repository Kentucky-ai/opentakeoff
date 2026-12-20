"""The AI takeoff launcher (ai_takeoff_api): the trade procedure started from a button, on exactly the chosen sheets,
with plain progress, a result card from the structured receipt, and kept / suggested per condition. The real
procedures.engine runs; its hands are the FakePlatform stubs of test_procedures (no drawing is read, no model is
called). Fictional fixtures only."""
from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

import ai_takeoff_api
import config
import main
import store
from procedures.record_view import RecordView
from tests.test_procedures import FakePlatform, _floors, item, square


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    return TestClient(main.app)


def _project(client, trades=("flooring",)):
    import settings
    settings.update_settings(trades_in_scope=list(trades))     # the floor fixtures are a flooring company's
    return client.post("/api/projects", json={"name": "Launcher fixture clinic"}).json()["id"]


def _wire(monkeypatch, rec, platform, measure):
    """The record the launcher reads, and the run's hands: the stub platform with the stubbed measure step."""
    record = rec.record()
    monkeypatch.setattr(ai_takeoff_api, "_record", lambda pid: RecordView(record))
    closed = []
    monkeypatch.setattr(ai_takeoff_api, "_hands",
                        lambda pid, user, sheets, base, stop: (platform, {"record": record, "measure": measure},
                                                               lambda: closed.append(True)))
    return closed


def _wait(client, pid, rid, until=("done", "failed", "stopped", "needs_scale", "still_running", "interrupted")):
    for _ in range(200):
        r = client.get(f"/api/projects/{pid}/ai-takeoff/runs/{rid}").json()
        if r["state"] in until:
            return r
        time.sleep(0.02)
    raise AssertionError(f"run never settled: {r}")


def test_scope_lists_the_trades_this_plan_set_has_sheets_for(client, monkeypatch):
    pid = _project(client)
    rec, *_ = _floors()
    _wire(monkeypatch, rec, FakePlatform(), None)
    out = client.get(f"/api/projects/{pid}/ai-takeoff/scope").json()
    assert out["ready"] and out["trades"][0]["trade"] == "floors" and out["trades"][0]["label"] == "Floor finishes"
    floors = out["trades"][0]
    assert [s["label"] for s in floors["sheets"]] == ["A101", "A161"] and floors["needs_scale"]
    assert all(t["sheets"] for t in out["trades"])          # a trade with no sheet in this set is not offered


def test_scope_opens_on_the_projects_own_trades_and_keeps_the_rest_behind_the_filter(client, monkeypatch):
    """Owner 2026-10-31: no other trade's takeoff is offered unasked, but the plans' trades stay one filter away."""
    pid = _project(client, ("roofing", "electrical"))
    rec, *_ = _floors()
    _wire(monkeypatch, rec, FakePlatform(), None)
    out = client.get(f"/api/projects/{pid}/ai-takeoff/scope").json()
    floors = next(t for t in out["trades"] if t["trade"] == "floors")
    assert floors["mine"] is False                          # listed (the filter), never the trade it opens on
    assert [t["mine"] for t in out["trades"]] == sorted((t["mine"] for t in out["trades"]), reverse=True)
    flooring = _project(client)
    assert next(t for t in client.get(f"/api/projects/{flooring}/ai-takeoff/scope").json()["trades"]
                if t["trade"] == "floors")["mine"] is True


def test_scope_says_when_the_plans_are_not_read(client, monkeypatch):
    pid = _project(client)
    monkeypatch.setattr(ai_takeoff_api, "_record", lambda pid: RecordView(None))
    out = client.get(f"/api/projects/{pid}/ai-takeoff/scope").json()
    assert out == {"ready": False, "why": "The plans aren't read yet. AI takeoff starts once reading finishes.", "trades": []}


def test_scope_with_no_plan_sheet_says_why_and_what_to_do(client, monkeypatch):
    """Live test 2026-12-14: "None of these sheets is a plan an AI takeoff reads yet" gave no reason and no next step."""
    pid = _project(client)
    sheet = lambda key, title, stype: {"kind": "sheet", "key": key, "facts": {"number": key, "title": title, "sheet_type": stype,  # noqa: E731
                                                                            "discipline": "architectural"}}
    rec = {"entities": {"sheet:G001": sheet("G001", "COVER SHEET", "cover"), "sheet:G002": sheet("G002", "GENERAL NOTES", "notes"),
                        "sheet:G003": sheet("G003", "CODE NOTES", "notes")}}
    monkeypatch.setattr(ai_takeoff_api, "_record", lambda pid: RecordView(rec))
    out = client.get(f"/api/projects/{pid}/ai-takeoff/scope").json()
    assert out["ready"] and out["trades"] == []
    assert "the 3 sheets are 2 notes, 1 cover" in out["why_none"], out["why_none"]
    assert "Open a plan sheet" in out["why_none"] and "Documents" in out["why_none"]
    blank = {"entities": {"sheet:S1": {"kind": "sheet", "key": "S1", "facts": {"number": "S1"}}}}
    monkeypatch.setattr(ai_takeoff_api, "_record", lambda pid: RecordView(blank))
    assert "no sheet title could be read" in client.get(f"/api/projects/{pid}/ai-takeoff/scope").json()["why_none"]
    rec_ok, *_ = _floors()
    _wire(monkeypatch, rec_ok, FakePlatform(), None)
    assert "why_none" not in client.get(f"/api/projects/{pid}/ai-takeoff/scope").json()


def test_preview_names_the_codes_in_scope_and_writes_nothing(client, monkeypatch):
    pid = _project(client)
    rec, *_ = _floors()
    _wire(monkeypatch, rec, FakePlatform(), None)
    import floor_auto
    monkeypatch.setattr(floor_auto, "scale_missing", lambda pid, sheet: sheet.endswith("#1"))
    out = client.get(f"/api/projects/{pid}/ai-takeoff/preview", params={"trade": "floors", "sheets": "set.pdf#2,set.pdf#1"}).json()
    assert {c["code"] for c in out["codes"]} == {"CPT-1", "PTF-2"}
    assert out["sheets"] == [{"sheet_id": "set.pdf#2", "label": "A161", "scale": "set"},
                             {"sheet_id": "set.pdf#1", "label": "A101", "scale": "missing"}]
    assert not (main._read_annotations(pid).get("conditions") or [])


def test_a_launcher_run_works_on_exactly_the_chosen_sheet_and_ends_with_a_result_card(client, monkeypatch):
    pid = _project(client)
    rec, cpt, _ = _floors()
    rec.room("101", "set.pdf#1", [0.24, 0.24, 0.26, 0.26], codes=[cpt])
    p = FakePlatform()
    seen = []

    def measure(run):
        seen.append(list(run.sheets))
        return [item("area", "set.pdf#1")]
    closed = _wire(monkeypatch, rec, p, measure)
    r = client.post(f"/api/projects/{pid}/ai-takeoff", json={"trade": "floors", "sheets": ["set.pdf#1"]})
    assert r.status_code == 200, r.text
    started = r.json()
    assert started["state"] == "running" and started["sheets"] == [{"sheet_id": "set.pdf#1", "label": "A101"}]
    assert [s["state"] for s in started["stages"]][:2] == ["active", "pending"]
    done = _wait(client, pid, started["id"])
    # the chat would have swapped A101 for its finish-plan twin A161; the launcher keeps the person's choice
    assert seen == [["set.pdf#1"]] and done["state"] == "done" and closed == [True]
    assert all(s["state"] == "done" for s in done["stages"]) and done["sheet_states"] == {"set.pdf#1": "done"}
    card = done["result"]
    assert card["conditions"][0]["code"] == "CPT-1" and card["conditions"][0]["qty"] == 100.0
    assert card["summary"] == "1 suggestion added for your review"
    assert card["next_actions"][-1] == {"action": "review_suggestions", "sheet_id": "set.pdf#1", "button": "Review the suggestions",
                                        "text": "Review the suggestions on the canvas and keep the ones that are right"}
    assert "pencil" not in done["text"] and "1 suggestion added for your review" in done["text"]
    listed = client.get(f"/api/projects/{pid}/ai-takeoff/runs").json()["runs"]
    assert [x["id"] for x in listed] == [started["id"]]


def test_a_sheet_that_is_not_for_the_trade_is_refused_before_anything_runs(client, monkeypatch):
    pid = _project(client)
    rec, *_ = _floors()
    _wire(monkeypatch, rec, FakePlatform(), lambda run: [])
    r = client.post(f"/api/projects/{pid}/ai-takeoff", json={"trade": "floors", "sheets": ["set.pdf#3"]})
    assert r.status_code == 422 and "A201" in r.json()["detail"]
    r = client.post(f"/api/projects/{pid}/ai-takeoff", json={"trade": "underwater basket weaving", "sheets": ["set.pdf#2"]})
    assert r.status_code == 404
    assert client.get(f"/api/projects/{pid}/ai-takeoff/runs").json()["runs"] == []


def test_a_sheet_without_scale_stops_and_offers_the_scale_as_an_action(client, monkeypatch):
    pid = _project(client)
    rec, *_ = _floors()
    p = FakePlatform(scale="missing", offer={"sheet_id": "set.pdf#2", "sheet": "A161", "label": '1/8" = 1\'-0"',
                                             "why": "printed in the title block"})
    _wire(monkeypatch, rec, p, lambda run: [])
    rid = client.post(f"/api/projects/{pid}/ai-takeoff", json={"trade": "floors", "sheets": ["set.pdf#2"]}).json()["id"]
    done = _wait(client, pid, rid)
    assert done["state"] == "needs_scale" and done["sheet_states"] == {"set.pdf#2": "needs scale"}
    states = {s["name"]: s["state"] for s in done["stages"]}
    assert states["sheets"] == "done" and states["scale"] == "waiting" and states["measure"] == "pending"
    act = done["result"]["next_actions"][0]
    assert act["action"] == "confirm_scale" and act["sheet_id"] == "set.pdf#2" and act["button"].startswith("Use 1/8")


def test_stop_ends_the_run_and_unfinished_steps_read_unknown_never_done(client, monkeypatch):
    pid = _project(client)
    rec, *_ = _floors()
    import threading
    entered, gate = threading.Event(), threading.Event()

    def slow(run):
        entered.set()
        gate.wait(5)
        return [item("area", "set.pdf#2")]
    _wire(monkeypatch, rec, FakePlatform(), slow)
    rid = client.post(f"/api/projects/{pid}/ai-takeoff", json={"trade": "floors", "sheets": ["set.pdf#2"]}).json()["id"]
    assert entered.wait(5)
    again = client.post(f"/api/projects/{pid}/ai-takeoff", json={"trade": "floors", "sheets": ["set.pdf#2"]}).json()
    assert again["id"] == rid and again["joined"]           # the same trade on the same sheets joins the running one
    assert client.post(f"/api/projects/{pid}/ai-takeoff/runs/{rid}/stop").json()["stopping"]
    gate.set()
    done = _wait(client, pid, rid)
    assert done["state"] == "stopped" and done["result"]["summary"].startswith("Stopped.")
    # three steps really finished; the one it stopped in and the ones it never reached are unknown, not ticked
    assert [s["state"] for s in done["stages"]] == ["done", "done", "done"] + ["unknown"] * 5
    assert done["sheet_states"] == {"set.pdf#2": "unknown"}


def test_a_run_the_server_lost_reads_interrupted(client, monkeypatch):
    pid = _project(client)
    rec, *_ = _floors()
    record = ai_takeoff_api._new_record(pid, "ait_0123456789ab", __import__("procedures").resolve("floors"), ["set.pdf#2"],
                                        RecordView(rec.record()), {"name": "Dana"})
    ai_takeoff_api._save(record)
    out = client.get(f"/api/projects/{pid}/ai-takeoff/runs/ait_0123456789ab").json()
    assert out["state"] == "interrupted" and out["stages"][0]["state"] == "unknown"
    assert out["sheet_states"] == {"set.pdf#2": "unknown"}


def test_tally_splits_kept_from_suggested_per_condition():
    ann = {"conditions": [{"id": "c1", "finish_tag": "CPT-1"}, {"id": "c2", "finish_tag": "D1"}],
           "shapes": [{"id": "a", "sheet_id": "set.pdf", "condition_id": "c1", "measure_role": "floor_area",
                       "verts_norm": square(.1, .1), "computed": {"area_sf": 120}, "origin": {"reviewed": False}},
                      {"id": "b", "sheet_id": "set.pdf#1", "condition_id": "c1", "measure_role": "floor_area",
                       "verts_norm": square(.4, .4), "computed": {"area_sf": 80}},
                      {"id": "c", "sheet_id": "set.pdf", "condition_id": "c2", "measure_role": "count",
                       "verts_norm": [[.5, .5]], "computed": {"count": 1}, "origin": {"reviewed": False}},
                      {"id": "d", "sheet_id": "other.pdf", "condition_id": "c1", "measure_role": "floor_area",
                       "verts_norm": square(.4, .4), "computed": {"area_sf": 999}}]}
    rows = {r["tag"]: r for r in ai_takeoff_api.tally(ann, ["set.pdf#1"])}
    assert rows["CPT-1"] == {"condition_id": "c1", "tag": "CPT-1", "unit": "SF", "kept": 80.0, "suggested": 120.0,
                             "kept_n": 1, "suggested_n": 1}
    assert rows["D1"]["unit"] == "EA" and rows["D1"]["suggested_n"] == 1


def test_tally_reads_a_runs_length_and_takes_cutouts_off():
    """Real-set check 2026-11-21: a kept edge-form run (195 LF, stored as perimeter_lf like every canvas run) tallied
    "kept 0 LF"; and a cutout (measure_role deduct) would have been added to its slab instead of taken off."""
    ann = {"conditions": [{"id": "e", "finish_tag": "EDGE"}, {"id": "s", "finish_tag": "SOG"}],
           "shapes": [{"id": "r", "sheet_id": "set.pdf", "condition_id": "e", "measure_role": "linear",
                       "verts_norm": [[.1, .1], [.5, .1]], "computed": {"perimeter_lf": 195.09, "area_sf": 0}},
                      {"id": "a", "sheet_id": "set.pdf", "condition_id": "s", "measure_role": "floor_area",
                       "verts_norm": square(.1, .1), "computed": {"area_sf": 1984.3}},
                      {"id": "p", "sheet_id": "set.pdf", "condition_id": "s", "measure_role": "deduct",
                       "verts_norm": square(.2, .2), "computed": {"area_sf": 150}}]}
    rows = {r["tag"]: r for r in ai_takeoff_api.tally(ann, ["set.pdf"])}
    assert (rows["EDGE"]["unit"], rows["EDGE"]["kept"]) == ("LF", 195.09)
    assert rows["SOG"]["kept"] == 1834.3


@pytest.mark.anonymous
def test_the_launcher_refuses_an_anonymous_caller():
    c = TestClient(main.app)
    c.cookies.clear()
    assert c.get("/api/projects/p1/ai-takeoff/scope").status_code in (401, 403, 404)
    assert c.post("/api/projects/p1/ai-takeoff", json={"trade": "floors", "sheets": ["a"]}).status_code in (401, 403, 404)


def test_a_poll_as_the_run_finishes_never_reads_interrupted(tmp_path, monkeypatch):
    """The poll read the run's file ("running"), the run then saved its result and left the live set, and the poll,
    checking liveness after the read, called the finished takeoff "interrupted" (seen under xdist load: the launcher test
    above ended "interrupted" with its sheet measured). Liveness is read before the file; this replays that interleaving."""
    run_id = "ait_0123456789ab"
    path = tmp_path / f"{run_id}.json"
    running = {"id": run_id, "project_id": "p1", "state": "running", "stages": [{"state": "active"}],
               "sheet_states": {"set.pdf#1": "measuring"}}
    path.write_text(json.dumps(running))

    class FinishesAsItIsRead(type(path)):
        def read_text(self, *a, **k):
            text = super().read_text(*a, **k)          # the poll has read "running" ...
            done = {**running, "state": "done", "stages": [{"state": "done"}], "sheet_states": {"set.pdf#1": "done"}}
            path.write_text(json.dumps(done))          # ... then the run saves its result
            ai_takeoff_api._LIVE.pop(run_id, None)     # ... and leaves the live set
            return text

    monkeypatch.setattr(ai_takeoff_api, "_path", lambda pid, rid: FinishesAsItIsRead(path))
    monkeypatch.setitem(ai_takeoff_api._LIVE, run_id, {"project_id": "p1"})
    assert ai_takeoff_api._load("p1", run_id)["state"] == "running"        # the next poll reads "done"
    assert ai_takeoff_api._load("p1", run_id)["state"] == "done"
    # a run that was not live when its file was read and still says running did stop under a restart
    path.write_text(json.dumps(running))
    monkeypatch.setattr(ai_takeoff_api, "_path", lambda pid, rid: path)
    assert ai_takeoff_api._load("p1", run_id)["state"] == "interrupted"


def test_the_launchers_confirm_passes_the_model_ok_and_its_price_cap_to_the_run(client, monkeypatch):
    """Punch list 2026-12-04: the launcher could not run the wall model; StartBody had no way to approve its cost."""
    pid = _project(client)
    rec, cpt, _ = _floors()
    rec.room("101", "set.pdf#1", [0.24, 0.24, 0.26, 0.26], codes=[cpt])
    seen = []

    def measure(run):
        seen.append((run.options.get("models_ok"), run.options.get("approved_usd")))
        return [item("area", "set.pdf#1")]
    _wire(monkeypatch, rec, FakePlatform(), measure)
    r = client.post(f"/api/projects/{pid}/ai-takeoff", json={"trade": "floors", "sheets": ["set.pdf#1"],
                                                             "models_ok": True, "max_usd": 1.0})
    assert r.status_code == 200, r.text
    _wait(client, pid, r.json()["id"])
    r = client.post(f"/api/projects/{pid}/ai-takeoff", json={"trade": "floors", "sheets": ["set.pdf#1"]})
    _wait(client, pid, r.json()["id"])
    assert seen == [(True, 1.0), (None, None)], seen


def test_read_again_reaches_the_run_only_with_the_model_ok(client, monkeypatch):
    pid = _project(client)
    rec, cpt, _ = _floors()
    rec.room("101", "set.pdf#1", [0.24, 0.24, 0.26, 0.26], codes=[cpt])
    seen = []

    def measure(run):
        seen.append(run.options.get("read_again"))
        return [item("area", "set.pdf#1")]
    _wire(monkeypatch, rec, FakePlatform(), measure)
    for body in ({"models_ok": True, "max_usd": 1.0, "read_again": True}, {"read_again": True}):
        r = client.post(f"/api/projects/{pid}/ai-takeoff", json={"trade": "floors", "sheets": ["set.pdf#1"], **body})
        _wait(client, pid, r.json()["id"])
    assert seen == [True, None], seen
