"""Save safety (2026-09-27) — docs/design/SAVE_SAFETY.md.

A bid already in a GC's hands is a record: changes go forward from a snapshot, never
back over the estimate that was sent.

1. A SUBMITTED / WON / LOST / awarded bid (or one carrying submitted_at) never has its estimate
   written by a commit that did not say so on purpose: the canvas auto-send, the Estimate tab's
   send on the way in and a stale bundle all get 423 and leave project.json / model.json /
   annotations byte-identical. `dry_run` previews; `locked_ok` saves after banking a snapshot of
   the takeoff AND the estimate. Reading a submitted bid never writes project.json either.
2. An OPEN project whose conditions were never canvas-committed banks the estimate once, before
   the first save that moves its priced total.
3. The roll spec's baseline (`committed_roll_setup`) is stamped on its first change by the roll
   endpoint, by the commit's server-side stamp, and survives a stale tab's PUT.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import FlooringType, Measure, ScopeItem, ScopeStatus, WorksheetModel
from conftest import put_ann

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
RS = {"roll_width_ft": 12, "roll_length_ft": 0, "seam_allowance_in": 2, "wall_overage_in": 3,
      "doorway_overage_in": 1, "direction": "auto", "price_unit": "sy"}


def _model() -> WorksheetModel:
    m = WorksheetModel(project_id="p1", project_name="Maple Clinic")
    m.scope_items = [ScopeItem(id="SI-lvt", finish_tag="LVT-1", flooring_type=FlooringType.lvt,
                               status=ScopeStatus.present, measure=Measure(area_sf=4000))]
    takeoff_engine.run_takeoff(m)
    return m


# conditions drawn on the canvas but NEVER committed from it (no committed_fp): the common
# shape — the estimate came from the parse, the canvas holds a smaller traced area.
_ANN = {
    "conditions": [{"id": "c1", "finish_tag": "LVT-1", "flooring_type": "lvt"},
                   {"id": "c2", "finish_tag": "CPT-1", "flooring_type": "carpet", "roll_setup": dict(RS)}],
    "shapes": [{"id": "s1", "condition_id": "c1", "measure_role": "floor_area", "computed": {"area_sf": 900, "perimeter_lf": 120}},
               {"id": "s2", "condition_id": "c2", "measure_role": "floor_area", "computed": {"area_sf": 300, "perimeter_lf": 70}}],
}


def _seed(tmp, record: dict, ann: dict | None = None):
    (tmp / "p1").mkdir(exist_ok=True)
    (tmp / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic", **record}, indent=2))
    (tmp / "p1" / "model.json").write_text(json.dumps(_model().model_dump(by_alias=True), indent=2))
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps({"schema": "spline.takeoff_canvas.v1", "project_id": "p1",
                                                    **json.loads(json.dumps(ann or _ANN))}))


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    return TestClient(main.app), tmp_path


def _agent():
    """The MCP agent: token header and no human session (a cookie would win)."""
    c = TestClient(main.app)
    c.cookies.clear()
    c.headers.update(HDR)
    return c


def _bytes(tmp):
    p = tmp / "p1"
    return {n: (p / n).read_bytes() for n in ("project.json", "model.json", "takeoff_canvas/annotations.json")}


def _revs(tmp):
    d = tmp / "p1" / "takeoff_canvas" / "revisions"
    return sorted(json.loads(f.read_text())["auto"] for f in d.glob("rev_*.json")) if d.is_dir() else []


# ── 1. submitted bid — estimate locked ────────────────────────────────────────

@pytest.mark.parametrize("record", [
    {"status": "submitted", "submitted_at": "2026-09-14"},
    {"status": "won"}, {"status": "lost"}, {"status": "awarded"},
    {"status": "in_review", "submitted_at": "2026-09-14"},      # status edited after submission
])
def test_an_unconfirmed_commit_on_a_locked_bid_is_refused_and_writes_nothing(ws, record):
    c, tmp = ws
    _seed(tmp, record)
    before = _bytes(tmp)
    # what the canvas auto-send, the Estimate tab and a stale bundle all send
    for body in (None, {}, {"fingerprints": {"c1": "FP"}}):
        r = c.post("/api/projects/p1/canvas/commit", **({"json": body} if body is not None else {}))
        assert r.status_code == 423, r.text
        assert r.json()["detail"]["code"] == "bid_locked"
    assert _bytes(tmp) == before
    assert _revs(tmp) == []


def test_reading_a_submitted_bid_never_writes_its_record(ws):
    """Opening the canvas / Estimate tab loads the model; #365's container-rounding stamp used to
    write project.json on that first read. A locked record already answers per_line by itself."""
    c, tmp = ws
    _seed(tmp, {"status": "submitted", "submitted_at": "2026-09-14"})
    before = _bytes(tmp)
    assert c.get("/api/projects/p1/model").status_code == 200
    assert c.post("/api/projects/p1/priced-estimate").status_code == 200
    assert pipeline.container_rounding_mode("p1") == "per_line"
    assert _bytes(tmp) == before


def test_a_status_edit_off_submitted_keeps_per_line(ws):
    c, tmp = ws
    _seed(tmp, {"status": "submitted"})
    assert pipeline.container_rounding_mode("p1") == "per_line"
    assert c.post("/api/projects/p1/status", json={"status": "in_review"}).status_code == 200
    rec = json.loads((tmp / "p1" / "project.json").read_text())
    assert rec["container_rounding"] == "per_line"
    assert pipeline.container_rounding_mode("p1") == "per_line"


def test_an_open_existing_bid_reads_per_line_and_the_read_writes_nothing(ws):
    """Container rounding is forward only (2026-09-27): an existing OPEN bid reads per_line too,
    and no read writes its record — the startup migration stamps it, not the first read."""
    c, tmp = ws
    _seed(tmp, {"status": "in_review"})
    before = _bytes(tmp)
    assert pipeline.container_rounding_mode("p1") == "per_line"
    assert c.get("/api/projects/p1/model").status_code == 200
    assert "container_rounding" not in json.loads((tmp / "p1" / "project.json").read_text())
    assert _bytes(tmp) == before


def test_dry_run_says_what_would_move_and_writes_nothing(ws):
    c, tmp = ws
    import settings
    settings.update_settings(stub_mode="flat")   # the dollars move at the $1.00 placeholder the company chose
    _seed(tmp, {"status": "submitted", "submitted_at": "2026-09-14"})
    before = _bytes(tmp)
    r = c.post("/api/projects/p1/canvas/commit", json={"dry_run": True})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["dry_run"] is True and j["locked"] is True and j["snapshot"] is None
    ch = j["change"]
    assert ch["moved"] is True
    assert ch["bid_total_after"] != ch["bid_total_before"]
    assert any(f["finish"] == "LVT-1" for f in ch["finishes"])
    assert _bytes(tmp) == before and _revs(tmp) == []


def test_a_confirmed_save_on_a_locked_bid_snapshots_the_takeoff_and_estimate_first(ws):
    c, tmp = ws
    _seed(tmp, {"status": "submitted", "submitted_at": "2026-09-14"})
    before = _bytes(tmp)
    dry = c.post("/api/projects/p1/canvas/commit", json={"dry_run": True}).json()["change"]
    r = c.post("/api/projects/p1/canvas/commit", json={"locked_ok": True})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["estimate_change"]["bid_total_before"] == dry["bid_total_before"]
    assert j["estimate_change"]["bid_total_after"] == dry["bid_total_after"]
    snap = j["snapshot"]
    assert snap["auto"] == "before_locked_estimate_save"
    rid = snap["id"]
    rev = json.loads((tmp / "p1" / "takeoff_canvas" / "revisions" / f"{rid}.json").read_text())
    assert rev["estimate_file"] == f"estimates/{rid}.model.json"
    assert rev["payload"]["conditions"] == json.loads(before["takeoff_canvas/annotations.json"])["conditions"]
    banked = (tmp / "p1" / "takeoff_canvas" / "revisions" / "estimates" / f"{rid}.model.json").read_bytes()
    assert banked == before["model.json"]                       # the estimate exactly as it was
    assert (tmp / "p1" / "model.json").read_bytes() != before["model.json"]   # and the save happened
    listed = c.get("/api/projects/p1/canvas/revisions").json()["revisions"]
    assert [x for x in listed if x["id"] == rid][0]["estimate"] is True
    # the record is never stamped by the save either
    assert (tmp / "p1" / "project.json").read_bytes() == before["project.json"]


def test_the_banked_estimate_restores_and_the_restore_is_itself_undoable(ws):
    c, tmp = ws
    _seed(tmp, {"status": "submitted"})
    orig = (tmp / "p1" / "model.json").read_bytes()
    rid = c.post("/api/projects/p1/canvas/commit", json={"locked_ok": True}).json()["snapshot"]["id"]
    saved = (tmp / "p1" / "model.json").read_bytes()
    assert c.post(f"/api/projects/p1/canvas/revisions/{rid}/restore-estimate").status_code == 423
    assert (tmp / "p1" / "model.json").read_bytes() == saved
    r = c.post(f"/api/projects/p1/canvas/revisions/{rid}/restore-estimate", json={"locked_ok": True})
    assert r.status_code == 200, r.text
    restored = json.loads((tmp / "p1" / "model.json").read_bytes())
    assert restored.pop("rev") == json.loads(saved)["rev"] + 1
    assert restored.pop("updated_by") == "Pat Manager"
    assert restored.pop("updated_at")
    original = json.loads(orig)
    for key in ("rev", "updated_by", "updated_at"):
        original.pop(key, None)
    assert restored == original
    back = r.json()["snapshot"]["id"]
    assert (tmp / "p1" / "takeoff_canvas" / "revisions" / "estimates" / f"{back}.model.json").read_bytes() == saved
    assert c.post("/api/projects/p1/canvas/revisions/rev_0_000000/restore-estimate", json={"locked_ok": True}).status_code == 404


# ── 2. open project, never canvas-committed ───────────────────────────────────

def test_the_first_save_that_moves_a_never_committed_estimate_banks_it_once(ws):
    c, tmp = ws
    _seed(tmp, {"status": "in_review"})
    orig = (tmp / "p1" / "model.json").read_bytes()
    r = c.post("/api/projects/p1/canvas/commit")        # the canvas auto-send's call
    assert r.status_code == 200, r.text
    snap = r.json()["snapshot"]
    assert snap["auto"] == "before_first_estimate_save"
    assert (tmp / "p1" / "takeoff_canvas" / "revisions" / "estimates" / f"{snap['id']}.model.json").read_bytes() == orig
    # not a second time
    r2 = c.post("/api/projects/p1/canvas/commit")
    assert r2.status_code == 200 and "snapshot" not in r2.json()
    assert _revs(tmp) == ["before_first_estimate_save"]


def test_a_project_already_committed_from_the_canvas_takes_no_snapshot(ws):
    c, tmp = ws
    ann = json.loads(json.dumps(_ANN))
    for x in ann["conditions"]:
        x["committed_fp"], x["committed_at"] = "fp", "2026-09-20T00:00:00Z"
    _seed(tmp, {"status": "in_review"}, ann)
    r = c.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200 and "snapshot" not in r.json()
    assert _revs(tmp) == []


# ── 3. the roll spec's baseline ───────────────────────────────────────────────

def test_the_roll_endpoint_stamps_the_baseline_on_the_first_change_only(ws):
    c, tmp = ws
    _seed(tmp, {"status": "in_review"})
    r = _agent().post("/api/projects/p1/canvas/roll-setup",
                      json={"condition_id": "c2", "roll_setup": {**RS, "one_piece_to_roll_width": True}})
    assert r.status_code == 200, r.text
    cond = {x["id"]: x for x in c.get("/api/projects/p1/canvas/annotations").json()["conditions"]}["c2"]
    assert cond["committed_roll_setup"] == RS                    # the spec the estimate had
    assert cond["roll_setup"]["one_piece_to_roll_width"] is True
    _agent().post("/api/projects/p1/canvas/roll-setup",
                  json={"condition_id": "c2", "roll_setup": {**RS, "direction": "ns"}})
    cond = {x["id"]: x for x in c.get("/api/projects/p1/canvas/annotations").json()["conditions"]}["c2"]
    assert cond["committed_roll_setup"] == RS                    # not moved by the second change


def test_the_commit_stamp_carries_the_spec_it_committed(ws):
    c, tmp = ws
    ann = json.loads(json.dumps(_ANN))
    ann["conditions"][1]["committed_roll_setup"] = dict(RS)
    ann["conditions"][1]["roll_setup"] = {**RS, "one_piece_to_roll_width": True}
    _seed(tmp, {"status": "in_review"}, ann)
    r = c.post("/api/projects/p1/canvas/commit", json={"fingerprints": {"c1": "FP1", "c2": "FP2"}})
    assert r.status_code == 200, r.text
    by = {x["id"]: x for x in c.get("/api/projects/p1/canvas/annotations").json()["conditions"]}
    assert by["c2"]["committed_roll_setup"] == {**RS, "one_piece_to_roll_width": True}
    assert "committed_roll_setup" not in by["c1"]               # no spec, no baseline


def test_a_stale_tab_put_keeps_the_baseline_with_the_spec(ws):
    c, tmp = ws
    _seed(tmp, {"status": "in_review"})
    stale = c.get("/api/projects/p1/canvas/annotations").json()
    r = _agent().post("/api/projects/p1/canvas/roll-setup",
                      json={"condition_id": "c2", "roll_setup": {**RS, "one_piece_to_roll_width": True}})
    assert r.status_code == 200, r.text
    # the stale copy PUTs back its old condition (no revision, no baseline)
    body = {k: stale[k] for k in ("conditions", "shapes")}
    assert put_ann(c, body).status_code == 200
    cond = {x["id"]: x for x in c.get("/api/projects/p1/canvas/annotations").json()["conditions"]}["c2"]
    assert cond["roll_setup"]["one_piece_to_roll_width"] is True
    assert cond["committed_roll_setup"] == RS


def test_the_commit_stamp_says_which_rev_it_wrote_so_the_next_canvas_save_does_not_409(ws):
    """The fingerprint stamp bumps the annotations rev. The canvas used to learn that only from a
    409 on its next autosave (and an unmount flush racing that 409 could drop the last edits)."""
    c, tmp = ws
    _seed(tmp, {"status": "in_review"})
    before = c.get("/api/projects/p1/canvas/annotations").json()
    r = c.post("/api/projects/p1/canvas/commit", json={"fingerprints": {"c1": "FP1"}})
    assert r.status_code == 200, r.text
    body = r.json()
    after = c.get("/api/projects/p1/canvas/annotations").json()
    assert body["ann_rev_from"] == int(before.get("rev") or 0)
    assert body["ann_rev"] == after["rev"] > body["ann_rev_from"]
    # a save built on the announced rev lands
    doc = {k: after[k] for k in ("conditions", "shapes")}
    assert c.put("/api/projects/p1/canvas/annotations", json={**doc, "base_rev": body["ann_rev"]}).status_code == 200
    # nothing new stamped: nothing written, nothing announced
    r2 = c.post("/api/projects/p1/canvas/commit", json={"fingerprints": {"c1": "FP1"}})
    assert r2.status_code == 200 and "ann_rev" not in r2.json()
