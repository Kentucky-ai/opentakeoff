"""Canvas revisions — named takeoff snapshots for bid-revision compare.

Save/list/get/delete round-trip, newest-first ordering, saved_by stamping,
size cap, and the guards (auth gate, unsafe ids, unknown projects, foreign
rev ids). The compare diff itself is client-side (frontend/src/lib/revisions.js,
tested in scripts/test_revisions.mjs) — the server only stores snapshots.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    return TestClient(main.app), tmp_path


_PAYLOAD = {
    "units": "imperial",
    "conditions": [{"id": "c1", "finish_tag": "CT-1", "color": "#c96442",
                    "buildup": [{"key": "b0", "role": "finish", "waste_pct": 0.1}]}],
    "shapes": [{"id": "s1", "sheet_id": "plan.pdf", "condition_id": "c1",
                "measure_role": "floor_area", "computed": {"area_sf": 500}}],
    "markups": [],
}


def test_save_list_get_delete_roundtrip(client):
    c, _ = client
    r = c.post("/api/projects/p1/canvas/revisions",
               json={"name": "Addendum 2", "payload": _PAYLOAD})
    assert r.status_code == 200
    rid = r.json()["id"]
    assert r.json()["name"] == "Addendum 2"

    listed = c.get("/api/projects/p1/canvas/revisions").json()["revisions"]
    assert len(listed) == 1
    assert listed[0]["id"] == rid
    assert listed[0]["conditions"] == 1 and listed[0]["shapes"] == 1
    assert listed[0]["created_at"]

    rec = c.get(f"/api/projects/p1/canvas/revisions/{rid}").json()
    assert rec["payload"] == _PAYLOAD
    assert rec["name"] == "Addendum 2"

    assert c.delete(f"/api/projects/p1/canvas/revisions/{rid}").json() == {"ok": True}
    assert c.get("/api/projects/p1/canvas/revisions").json()["revisions"] == []
    assert c.get(f"/api/projects/p1/canvas/revisions/{rid}").status_code == 404


def test_list_is_newest_first(client):
    c, _ = client
    ids = []
    for n in ["Base bid", "Addendum 1", "Addendum 2"]:
        ids.append(c.post("/api/projects/p1/canvas/revisions",
                          json={"name": n, "payload": _PAYLOAD}).json()["id"])
    listed = c.get("/api/projects/p1/canvas/revisions").json()["revisions"]
    assert [r["name"] for r in listed] == ["Addendum 2", "Addendum 1", "Base bid"]


def test_default_name_and_saved_by_stamp(client):
    c, _ = client
    r = c.post("/api/projects/p1/canvas/revisions", json={"payload": _PAYLOAD})
    assert r.json()["name"] == "Revision"
    listed = c.get("/api/projects/p1/canvas/revisions").json()["revisions"]
    # the stamp records the signed-in person who saved it
    assert listed[0]["saved_by"] == "Pat Manager"


def test_payload_must_be_object(client):
    c, _ = client
    assert c.post("/api/projects/p1/canvas/revisions",
                  json={"name": "x"}).status_code == 400
    assert c.post("/api/projects/p1/canvas/revisions",
                  json={"name": "x", "payload": [1, 2]}).status_code == 400
    r = c.post("/api/projects/p1/canvas/revisions",
               content=b"not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 400


def test_size_cap(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(main, "_MAX_ANN_BYTES", 200)
    big = {"name": "x", "payload": {"shapes": [{"id": "s" * 500}]}}
    assert c.post("/api/projects/p1/canvas/revisions", json=big).status_code == 413


def test_hand_saved_revisions_are_capped_but_server_baselines_never_are(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(main, "_MAX_SAVED_REVISIONS", 2)
    for n in ("one", "two"):
        assert c.post("/api/projects/p1/canvas/revisions", json={"name": n, "payload": _PAYLOAD}).status_code == 200
    refused = c.post("/api/projects/p1/canvas/revisions", json={"name": "three", "payload": _PAYLOAD})
    assert refused.status_code == 409 and "delete an older one" in refused.json()["detail"]
    main._write_revision("p1", "As submitted", _PAYLOAD, saved_by="server", auto="as_submitted")   # audit trail
    assert len(c.get("/api/projects/p1/canvas/revisions").json()["revisions"]) == 3
    rid = c.get("/api/projects/p1/canvas/revisions").json()["revisions"][-1]["id"]
    assert c.delete(f"/api/projects/p1/canvas/revisions/{rid}").status_code == 200
    assert c.post("/api/projects/p1/canvas/revisions", json={"name": "three", "payload": _PAYLOAD}).status_code == 200


def test_unknown_project_and_unsafe_ids_404(client):
    c, _ = client
    assert c.get("/api/projects/nope/canvas/revisions").status_code == 404
    # encoded traversal reaches the route as a literal "../.." id → is_safe_id rejects
    assert c.get("/api/projects/..%2F..%2Fetc/canvas/revisions").status_code == 404
    # foreign / path-shaped revision ids never touch the filesystem
    assert c.get("/api/projects/p1/canvas/revisions/evil..id").status_code == 404
    assert c.delete("/api/projects/p1/canvas/revisions/rev_zz_zz").status_code == 404


def test_revisions_survive_annotation_overwrites(client):
    """A revision is a snapshot — later autosaves must not mutate it."""
    c, tmp = client
    rid = c.post("/api/projects/p1/canvas/revisions",
                 json={"name": "Base", "payload": _PAYLOAD}).json()["id"]
    new_ann = dict(_PAYLOAD, shapes=[])
    assert c.put("/api/projects/p1/canvas/annotations", json=new_ann).status_code == 200
    rec = c.get(f"/api/projects/p1/canvas/revisions/{rid}").json()
    assert len(rec["payload"]["shapes"]) == 1


@pytest.mark.anonymous
def test_auth_gate_applies(client, monkeypatch):
    c, _ = client
    assert c.get("/api/projects/p1/canvas/revisions").status_code == 401
    assert c.post("/api/projects/p1/canvas/revisions",
                  json={"name": "x", "payload": {}}).status_code == 401


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_non_finite_numbers_are_refused_not_stored(client, number):
    # Python's json reads these, the response encoder refuses them: one stored NaN
    # made every later GET of the takeoff (or the revision) a 500.
    c, _ = client
    shape = '{"shapes": [{"id": "s1", "sheet_id": "plan.pdf", "vertices": [[%s, 0], [1, 1]]}]}' % number
    headers = {"content-type": "application/json"}
    assert c.put("/api/projects/p1/canvas/annotations", content=shape, headers=headers).status_code == 400
    assert c.get("/api/projects/p1/canvas/annotations").status_code == 200
    revision = '{"name": "x", "payload": %s}' % shape
    assert c.post("/api/projects/p1/canvas/revisions", content=revision, headers=headers).status_code == 400
    assert c.get("/api/projects/p1/canvas/revisions").json()["revisions"] == []


@pytest.mark.parametrize("scale", [-0.02, -1, "0.02", True])
def test_a_new_sheet_scale_must_be_a_positive_number(client, scale):
    c, _ = client
    body = {"sheets": [{"sheet_id": "plan.pdf", "units_per_px": scale}]}
    assert c.put("/api/projects/p1/canvas/annotations", json=body).status_code == 400
    ok = c.put("/api/projects/p1/canvas/annotations", json={"sheets": [{"sheet_id": "plan.pdf", "units_per_px": 0.02}]})
    assert ok.status_code == 200, ok.text
    assert c.get("/api/projects/p1/canvas/annotations").json()["sheets"][0]["units_per_px"] == 0.02
