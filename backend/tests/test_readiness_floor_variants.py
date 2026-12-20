"""A General condition duplicated per floor and sent is in the bid (coordinator's live check of 87dbe7050). G-1 was
sent, then duplicated per floor ("G-1 — 1st Floor", "G-1 — 2nd Floor"); the next send summed both onto the G-1 scope
item (the commit's level-split base tag), and the proposal priced G-1 at their total, while readiness and the
proposal's internal note said "2 condition(s) traced but not sent to scope (G-1 — 1st Floor, G-1 — 2nd Floor) — their
quantities are not in the bid." Fictional data."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann

PACKAGES = [{"id": "paint", "label": "Paint", "trade": "paint"},
            {"id": "flooring", "label": "Flooring", "trade": "flooring", "suite_id": "flooring"}]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    project = tmp_path / "projects/p1"
    project.mkdir(parents=True)
    (project / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional trades project"}))
    c = TestClient(main.app)
    c.put("/api/projects/p1/work-packages", json={"base_version": 0, "active_work_package_id": "paint",
                                                  "work_packages": PACKAGES}).raise_for_status()
    return c


def _shape(sid, cid, sf):
    return {"id": sid, "condition_id": cid, "measure_role": "floor_area", "computed": {"area_sf": sf, "perimeter_lf": 90}}


def _send(client):
    """Send to Scope as the canvas does: with each condition's fingerprint, which the server stamps (committed_fp)."""
    from canvas_fingerprint import condition_fingerprint
    ann = client.get("/api/projects/p1/canvas/annotations").json()
    fps = {c["id"]: condition_fingerprint(c, ann["shapes"]) for c in ann["conditions"]}
    r = client.post("/api/projects/p1/canvas/commit", json={"fingerprints": fps})
    assert r.status_code == 200, r.text


def _check(client):
    return next(c for c in client.get("/api/projects/p1/readiness").json()["checks"] if c["key"] == "takeoff_committed")


def _per_floor(client):
    """G-1 (General: the project gains the package on save) traced and sent, then duplicated per floor."""
    g1 = {"id": "c1", "finish_tag": "G-1", "trade": "general", "work_package_id": "general", "measure_kind": "area",
          "color": "#123456", "params": {}, "buildup": []}
    put_ann(client, {"conditions": [g1], "shapes": [_shape("s0", "c1", 600.0)]}).raise_for_status()
    _send(client)
    r = client.post("/api/projects/p1/canvas/duplicate-condition",
                    json={"condition_id": "c1", "variant_label": "2nd Floor", "label_original": "1st Floor"})
    assert r.status_code == 200, r.text
    twin = r.json()["condition_id"]
    ann = client.get("/api/projects/p1/canvas/annotations").json()
    put_ann(client, {**ann, "shapes": [_shape("s0", "c1", 600.0), _shape("s1", twin, 475.39)]}).raise_for_status()
    return twin


def test_floor_copies_summed_onto_their_base_tag_are_in_the_bid(client):
    _per_floor(client)
    _send(client)
    items = {si["finish_tag"]: si for si in client.get("/api/projects/p1/model").json()["scope_items"]}
    assert set(items) == {"G-1"} and round(items["G-1"]["measure"]["area_sf"], 2) == 1075.39
    check = _check(client)
    assert check["status"] == "ok", check
    assert "not sent to scope" not in check["detail"]


def test_a_floor_copy_never_sent_is_still_reported(client):
    """The note stays for a condition whose quantity really is not in the bid: the 2nd floor drawn, not sent."""
    _per_floor(client)
    check = _check(client)
    assert check["status"] == "warn", check
    # the 1st floor's 600 SF is in G-1 from the first send; only the 2nd floor is owed
    assert "1 condition(s) traced but not sent to scope (G-1 — 2nd Floor)" in check["detail"], check
