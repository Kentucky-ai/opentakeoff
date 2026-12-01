"""AI-proposal lifecycle rows (capture v4) — every machine proposal the canvas
surfaces becomes an explicit shown / accepted / accepted_with_correction /
rejected record in takeoff_labels.jsonl: room-binder shapes (pending until
Accept), one-click shapes (accepted at Create, later edits graded against the
frozen ring), pre-review deletes/discards (rejection tombstones riding the
payload), and the title-block scale read. Hash-gated in the capture state
(prop:{gid}:{lifecycle} / scale:{sheet}:{shown_ts}:{resolution}) so a
steady-state autosave appends nothing; v3 rows coexist in the same JSONL.
No Claude, no network.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann
import takeoff_capture


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    return TestClient(main.app), tmp_path


_RING = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3]]
_MOVED = [[0.1, 0.1], [0.45, 0.1], [0.45, 0.3], [0.1, 0.3]]   # a dragged corner
_URL = "/api/projects/p1/canvas/annotations"


def _env(session="ses_t_ab12"):
    return {
        "sheets": [{"sheet_id": "A1", "units_per_px": 0.05}],
        "conditions": [
            {"id": "c1", "finish_tag": "CT-1", "flooring_type": "ceramic"},
            {"id": "c2", "finish_tag": "LVT-2", "flooring_type": "lvt"},
        ],
        "shapes": [],
        "session": {"id": session, "started_ts": "2026-07-18T00:00:00.000Z",
                    "client": "spline-canvas/2"},
    }


def _binder(*, reviewed, verts=None, condition_id="c1", correction=None, accepted_ts=None):
    origin = {
        "method": "room_binder_v1", "room_number": "104", "room_id": "r-104",
        "reviewed": reviewed, "proposed_ts": "2026-07-18T00:00:00.000Z",
        "proposed_verts_norm": [list(v) for v in _RING], "proposed_condition_id": "c1",
        "seed_norm": [0.2, 0.2],
    }
    if accepted_ts:
        origin["accepted_ts"] = accepted_ts
    if correction:
        origin["correction"] = correction
    return {"id": "s1", "gid": "g-rb", "condition_id": condition_id, "sheet_id": "A1",
            "measure_role": "floor_area", "verts_norm": [list(v) for v in (verts or _RING)],
            "computed": {"area_sf": 300}, "origin": origin}


def _oneclick(*, verts=None, condition_id="c1"):
    return {"id": "s2", "gid": "g-oc", "condition_id": condition_id, "sheet_id": "A1",
            "measure_role": "floor_area", "verts_norm": [list(v) for v in (verts or _RING)],
            "computed": {"area_sf": 300},
            "origin": {"method": "one_click_v1", "reviewed": True, "seed_norm": [0.2, 0.2],
                       "proposed_verts_norm": [list(v) for v in _RING],
                       "proposed_condition_id": "c1",
                       "proposed_ts": "2026-07-18T00:00:00.000Z",
                       "accepted_ts": "2026-07-18T00:00:02.000Z"}}


def _rows(tmp):
    p = tmp / "p1" / "takeoff_labels.jsonl"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def _prows(tmp, **want):
    out = [r for r in _rows(tmp) if r.get("row_type") == "ai_proposal"]
    for k, v in want.items():
        out = [r for r in out if r.get(k) == v]
    return out


# ── room binder: shown → accept (clean / with correction) ─────────────────────

def test_binder_shown_then_clean_accept(client):
    c, tmp = client
    ann = _env()
    ann["shapes"] = [_binder(reviewed=False)]
    assert put_ann(c, ann).status_code == 200
    shown = _prows(tmp, lifecycle="shown")
    assert len(shown) == 1
    row = shown[0]
    assert row["kind"] == "room_binder" and row["capture_version"] == 4
    assert row["shape_gid"] == "g-rb" and row["session_id"] == "ses_t_ab12"
    assert row["proposed_verts_norm"] == _RING and row["room_number"] == "104"
    assert row["proposed_finish_tag"] == "CT-1"
    # pending shape re-saved → shown banks once
    put_ann(c, ann)
    assert len(_prows(tmp, lifecycle="shown")) == 1
    # clean accept: reviewed flips, accepted_ts stamped, no correction
    ann["shapes"] = [_binder(reviewed=True, accepted_ts="2026-07-18T00:00:05.000Z")]
    put_ann(c, ann)
    acc = _prows(tmp, kind="room_binder", lifecycle="accepted")
    assert len(acc) == 1
    assert acc[0]["latency_ms"] == 5000
    assert acc[0]["accepted_finish_tag"] == "CT-1"
    assert _prows(tmp, lifecycle="accepted_with_correction") == []
    # idempotent: re-save appends nothing new
    n = len(_rows(tmp))
    put_ann(c, ann)
    assert len(_rows(tmp)) == n


def test_binder_shown_correct_accept(client):
    c, tmp = client
    ann = _env()
    ann["shapes"] = [_binder(reviewed=False)]
    put_ann(c, ann)
    corr = {"proposed_verts_norm": _RING, "proposed_condition_id": "c1",
            "geometry_moved": True, "reassigned": True,
            "accepted_ts": "2026-07-18T00:00:07.000Z"}
    ann["shapes"] = [_binder(reviewed=True, verts=_MOVED, condition_id="c2",
                             correction=corr, accepted_ts="2026-07-18T00:00:07.000Z")]
    put_ann(c, ann)
    awc = _prows(tmp, lifecycle="accepted_with_correction")
    assert len(awc) == 1
    row = awc[0]
    assert row["kind"] == "room_binder"
    assert row["proposed_verts_norm"] == _RING and row["accepted_verts_norm"] == _MOVED
    assert row["proposed_finish_tag"] == "CT-1" and row["accepted_finish_tag"] == "LVT-2"
    assert row["geometry_moved"] is True and row["reassigned"] is True
    assert row["latency_ms"] == 7000
    # a corrected accept is NOT also a clean accept
    assert _prows(tmp, kind="room_binder", lifecycle="accepted") == []
    # dual-write for one release: the v3-style binder_correction row still lands
    assert len([r for r in _rows(tmp) if r.get("row_type") == "binder_correction"]) == 1
    # hash-gate: the same correction re-saved banks nothing
    n = len(_rows(tmp))
    put_ann(c, ann)
    assert len(_rows(tmp)) == n


# ── room binder: delete-before-accept = rejection; post-review delete is not ──

def test_binder_delete_before_accept_emits_rejected(client):
    c, tmp = client
    ann = _env()
    shape = _binder(reviewed=False)
    ann["shapes"] = [shape]
    put_ann(c, ann)
    gone = _env()
    gone["rejected_proposals"] = [{
        "gid": "g-rb", "shape_id": "s1", "sheet_id": "A1",
        "origin": shape["origin"], "rejected_ts": "2026-07-18T00:00:09.000Z",
        "reject_mode": "deleted_before_accept",
    }]
    put_ann(c, gone)
    rej = _prows(tmp, lifecycle="rejected")
    assert len(rej) == 1
    assert rej[0]["kind"] == "room_binder" and rej[0]["shape_gid"] == "g-rb"
    assert rej[0]["reject_mode"] == "deleted_before_accept"
    assert rej[0]["proposed_verts_norm"] == _RING
    # the tombstone rides EVERY subsequent autosave — banked once
    put_ann(c, gone)
    assert len(_prows(tmp, lifecycle="rejected")) == 1


def test_deleting_reviewed_shape_is_not_a_rejection(client):
    c, tmp = client
    ann = _env()
    ann["shapes"] = [_binder(reviewed=True, accepted_ts="2026-07-18T00:00:05.000Z")]
    put_ann(c, ann)
    put_ann(c, _env())   # shape gone, NO tombstone (client never mints one post-review)
    assert _prows(tmp, lifecycle="rejected") == []
    dels = [r for r in _rows(tmp) if r.get("origin_event") == "autosave_delete"]
    assert len(dels) == 1
    # the ordinary deletion record still carries the v4 identity fields
    assert dels[0]["shape_gid"] == "g-rb" and dels[0]["origin_method"] == "room_binder_v1"


# ── one-click: freeze at Create, corrections bank once per distinct delta ─────

def test_oneclick_accept_then_corrections_bank_once_per_delta(client):
    c, tmp = client
    ann = _env()
    ann["shapes"] = [_oneclick()]
    put_ann(c, ann)
    acc = _prows(tmp, kind="one_click", lifecycle="accepted")
    assert len(acc) == 1
    assert acc[0]["latency_ms"] == 2000 and acc[0]["shape_gid"] == "g-oc"
    assert _prows(tmp, kind="one_click", lifecycle="accepted_with_correction") == []
    # steady state: nothing new
    put_ann(c, ann)
    assert len(_prows(tmp, kind="one_click")) == 1
    # drag → settle → autosave twice: ONE correction row for the one distinct delta
    ann["shapes"] = [_oneclick(verts=_MOVED)]
    put_ann(c, ann)
    put_ann(c, ann)
    awc = _prows(tmp, kind="one_click", lifecycle="accepted_with_correction")
    assert len(awc) == 1
    assert awc[0]["geometry_moved"] is True and awc[0]["reassigned"] is False
    assert awc[0]["accepted_verts_norm"] == _MOVED
    # a SECOND distinct delta (reassign on top) banks again
    ann["shapes"] = [_oneclick(verts=_MOVED, condition_id="c2")]
    put_ann(c, ann)
    awc = _prows(tmp, kind="one_click", lifecycle="accepted_with_correction")
    assert len(awc) == 2
    assert awc[-1]["reassigned"] is True and awc[-1]["accepted_finish_tag"] == "LVT-2"
    # accepted itself stays single through it all
    assert len(_prows(tmp, kind="one_click", lifecycle="accepted")) == 1


def test_oneclick_discard_before_create(client):
    c, tmp = client
    ann = _env()
    ann["rejected_proposals"] = [{
        "gid": None, "kind": "one_click", "shape_id": None, "sheet_id": "A1",
        "origin": {"method": "one_click_v1", "reviewed": False,
                   "proposed_verts_norm": _RING, "seed_norm": [0.2, 0.2],
                   "proposed_ts": "2026-07-18T00:00:00.000Z", "region_kind": "pos"},
        "rejected_ts": "2026-07-18T00:00:01.000Z", "reject_mode": "discarded_before_create",
    }]
    put_ann(c, ann)
    rej = _prows(tmp, lifecycle="rejected")
    assert len(rej) == 1
    assert rej[0]["kind"] == "one_click" and rej[0]["shape_gid"] is None
    assert rej[0]["reject_mode"] == "discarded_before_create"
    assert rej[0]["proposed_verts_norm"] == _RING
    # gid-less tombstones gate on their own content hash — rides again, banks once
    put_ann(c, ann)
    assert len(_prows(tmp, lifecycle="rejected")) == 1


# ── scale read: shown → accepted / overridden; never-resolved stays pending ───

def test_scale_read_shown_accepted_and_overridden(client):
    c, tmp = client
    ann = _env()
    ann["scale_reads"] = [{"sheet_id": "A1", "proposed_label": "1/8\" = 1'-0\"",
                           "proposed_upp": 0.05, "shown_ts": "2026-07-18T00:00:00.000Z",
                           "resolution": "pending"}]
    put_ann(c, ann)
    got = _prows(tmp, kind="scale_read")
    assert len(got) == 1 and got[0]["lifecycle"] == "shown"
    assert got[0]["proposed_upp"] == 0.05 and got[0]["resolution"] == "pending"
    # still pending on the next autosave → no row beyond "shown"
    put_ann(c, ann)
    assert len(_prows(tmp, kind="scale_read")) == 1
    # accepted via the suggestion chip
    ann["scale_reads"][0].update({"resolution": "accepted",
                                  "resolved_ts": "2026-07-18T00:00:04.000Z",
                                  "chosen_label": "1/8\" = 1'-0\"", "chosen_upp": 0.05})
    put_ann(c, ann)
    got = _prows(tmp, kind="scale_read")
    assert len(got) == 2 and got[-1]["lifecycle"] == "accepted"
    assert got[-1]["chosen_upp"] == 0.05
    # a second sheet's pending suggestion overridden by hand-calibration
    ann["scale_reads"].append({"sheet_id": "B1", "proposed_label": "1/4\" = 1'-0\"",
                               "proposed_upp": 0.025, "shown_ts": "2026-07-18T00:01:00.000Z",
                               "resolution": "overridden",
                               "resolved_ts": "2026-07-18T00:01:30.000Z",
                               "chosen_label": "calibrated", "chosen_upp": 0.043,
                               "chosen_method": "calibrate"})
    put_ann(c, ann)
    ov = [r for r in _prows(tmp, kind="scale_read") if r.get("resolution") == "overridden"]
    assert len(ov) == 1
    assert ov[0]["lifecycle"] == "rejected"          # the proposal lost
    assert ov[0]["chosen_method"] == "calibrate" and ov[0]["chosen_upp"] == 0.043
    # all transitions banked once — a full re-save appends nothing
    n = len(_rows(tmp))
    put_ann(c, ann)
    assert len(_rows(tmp)) == n


# ── gates, identity, coexistence ──────────────────────────────────────────────

def test_second_identical_autosave_appends_nothing(client):
    c, tmp = client
    ann = _env()
    ann["shapes"] = [_binder(reviewed=False), _oneclick()]
    ann["scale_reads"] = [{"sheet_id": "A1", "proposed_label": "1/8\" = 1'-0\"",
                           "proposed_upp": 0.05, "shown_ts": "2026-07-18T00:00:00.000Z",
                           "resolution": "pending"}]
    ann["rejected_proposals"] = [{
        "gid": None, "kind": "one_click", "shape_id": None, "sheet_id": "A1",
        "origin": {"method": "one_click_v1", "reviewed": False,
                   "proposed_verts_norm": _RING, "seed_norm": [0.3, 0.3],
                   "proposed_ts": "2026-07-18T00:00:00.000Z", "region_kind": "pos"},
        "rejected_ts": "2026-07-18T00:00:01.000Z", "reject_mode": "discarded_before_create",
    }]
    assert put_ann(c, ann).status_code == 200
    n = len(_rows(tmp))
    assert n > 0
    r = put_ann(c, ann)
    assert r.json()["captured"] == 0
    assert len(_rows(tmp)) == n


def test_actor_and_session_stamped_on_every_row(client, monkeypatch):
    c, tmp = client
    monkeypatch.setattr(config, "AUTH_TOKEN", "tok")
    ann = _env(session="ses_x1_cd34")
    ann["shapes"] = [_oneclick()]
    c.cookies.clear()   # the service bridge alone: a human session cookie would win
    put_ann(c, ann, headers={"Authorization": "Bearer tok"})
    rows = _rows(tmp)
    assert rows   # label row + ai_proposal accepted row
    assert any(r.get("row_type") == "ai_proposal" for r in rows)
    for r in rows:
        assert r["actor"] == "service"
        assert r["session_id"] == "ses_x1_cd34"
        assert r["capture_version"] == 4


def test_commit_certified_rows_carry_v4_fields(client):
    c, tmp = client
    ann = _env()
    ann["shapes"] = [_oneclick()]
    put_ann(c, ann)
    r = c.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200
    cert = [x for x in _rows(tmp) if x.get("origin_event") == "commit"]
    assert len(cert) == 1
    assert cert[0]["shape_gid"] == "g-oc" and cert[0]["capture_version"] == 4
    assert cert[0]["session_id"] == "ses_t_ab12"   # from the saved payload


def test_v3_rows_coexist_and_summary_tallies_proposals(client):
    c, tmp = client
    p = tmp / "p1" / "takeoff_labels.jsonl"
    v3_label = {"ts": "2026-07-01T00:00:00Z", "project": "p1", "sheet": "A1",
                "shape_id": "old1", "measure_role": "floor_area",
                "verts_norm": _RING, "computed": {"area_sf": 100},
                "capture_version": 3, "reviewed": False,
                "origin_event": "autosave", "commit_seq": None}
    v3_corr = {"ts": "2026-07-01T00:00:01Z", "project": "p1", "sheet": "A1",
               "shape_id": "old2", "row_type": "binder_correction",
               "capture_version": 3, "proposed_verts_norm": _RING,
               "accepted_verts_norm": _MOVED, "geometry_moved": True}
    p.write_text(json.dumps(v3_label) + "\n" + json.dumps(v3_corr) + "\n")
    ann = _env()
    ann["shapes"] = [_binder(reviewed=False)]
    put_ann(c, ann)
    s = takeoff_capture.summary("p1")
    assert s["provisional_rows"] == 2      # old v3 label + the new v4 label row
    assert s["correction_rows"] == 1       # the v3 delta row still parses
    assert s["proposal_rows"] == 1         # the binder "shown" row — own tally
    assert s["regions"] == 2               # ai_proposal rows never pollute regions
    assert s["rows"] == 4
