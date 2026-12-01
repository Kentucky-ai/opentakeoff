"""Capture-on-autosave — provisional (geometry → label) rows ride the debounced
annotations PUT, so a drawn takeoff is banked even if the estimator never
commits. Hash-gated (an unchanged save appends nothing); deletions leave a
record; the commit path still writes the certified, assembly-enriched rows.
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
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (
    FlooringType, Measure, ScopeItem, ScopeStatus, WorksheetModel,
)


def _fixture_model() -> WorksheetModel:
    m = WorksheetModel(project_id="p1", project_name="Maple")
    m.scope_items = [
        ScopeItem(id="SI-lvt", finish_tag="LVT-1", flooring_type=FlooringType.lvt,
                  status=ScopeStatus.present, measure=Measure(area_sf=10)),
    ]
    takeoff_engine.run_takeoff(m)
    return m


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    (tmp_path / "p1" / "model.json").write_text(json.dumps(_fixture_model().model_dump(by_alias=True)))
    return TestClient(main.app), tmp_path


def _ann(verts=((0.1, 0.1), (0.4, 0.1), (0.4, 0.3), (0.1, 0.3)), tag="LVT-1", shapes=True):
    return {
        "sheets": [{"sheet_id": "A1", "units_per_px": 0.05}],
        "conditions": [{"id": "c1", "finish_tag": tag, "flooring_type": "lvt",
                        "substrate": "concrete"}],
        "shapes": ([{"id": "s1", "gid": "g-s1", "condition_id": "c1", "sheet_id": "A1",
                     "measure_role": "floor_area",
                     "verts_norm": [list(v) for v in verts],
                     "computed": {"area_sf": 300}}] if shapes else []),
        "session": {"id": "ses_t_ab12", "started_ts": "2026-07-18T00:00:00.000Z",
                    "client": "spline-canvas/2"},
    }


def _rows(tmp):
    p = tmp / "p1" / "takeoff_labels.jsonl"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def test_autosave_captures_provisional_row(client):
    c, tmp = client
    r = put_ann(c, _ann())
    assert r.status_code == 200 and r.json()["captured"] == 1
    rows = _rows(tmp)
    assert len(rows) == 1
    row = rows[0]
    assert row["origin_event"] == "autosave"
    assert row["reviewed"] is False and row["commit_seq"] is None
    assert row["capture_version"] == 4 and row["assembly"] == []
    assert row["finish_tag"] == "LVT-1" and row["scale_upp"] == 0.05
    assert row["bbox_norm"] == [0.1, 0.1, 0.4, 0.3]
    # v4 identity fields: durable gid + session + the signed-in actor
    assert row["shape_gid"] == "g-s1"
    assert row["session_id"] == "ses_t_ab12"
    assert row["actor"] == "Pat Manager"


def test_unchanged_autosave_appends_nothing(client):
    c, tmp = client
    put_ann(c, _ann())
    r = put_ann(c, _ann())
    assert r.json()["captured"] == 0
    assert len(_rows(tmp)) == 1


def test_geometry_edit_appends_new_row(client):
    c, tmp = client
    put_ann(c, _ann())
    moved = _ann(verts=((0.1, 0.1), (0.5, 0.1), (0.5, 0.3), (0.1, 0.3)))
    r = put_ann(c, moved)
    assert r.json()["captured"] == 1
    rows = _rows(tmp)
    assert len(rows) == 2 and all(r["shape_id"] == "s1" for r in rows)


def test_condition_relabel_recaptures(client):
    c, tmp = client
    put_ann(c, _ann())
    r = put_ann(c, _ann(tag="VCT-2"))
    assert r.json()["captured"] == 1
    assert _rows(tmp)[-1]["finish_tag"] == "VCT-2"


def test_deletion_recorded(client):
    c, tmp = client
    put_ann(c, _ann())
    r = put_ann(c, _ann(shapes=False))
    assert r.json()["captured"] == 1
    rows = _rows(tmp)
    assert rows[-1]["origin_event"] == "autosave_delete" and rows[-1]["deleted"] is True
    # the deletion record remembers the vanished shape's gid (v4, via state meta)
    assert rows[-1]["shape_gid"] == "g-s1"
    assert rows[-1]["session_id"] == "ses_t_ab12"
    assert takeoff_capture.summary("p1")["regions"] == 0


def test_orphan_shape_not_captured(client):
    c, tmp = client
    ann = _ann()
    ann["shapes"][0]["condition_id"] = "missing"
    r = put_ann(c, ann)
    assert r.status_code == 200 and r.json()["captured"] == 0
    assert _rows(tmp) == []


def test_commit_certifies_and_state_folds(client):
    c, tmp = client
    put_ann(c, _ann())
    r = c.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200 and r.json()["labels_captured"] == 1
    rows = _rows(tmp)
    assert len(rows) == 2
    cert = rows[-1]
    assert cert["origin_event"] == "commit" and cert["reviewed"] is True
    assert cert["commit_seq"] == 1 and cert["capture_version"] == 4
    assert cert["shape_gid"] == "g-s1" and cert["session_id"] == "ses_t_ab12"
    s = takeoff_capture.summary("p1")
    assert s["certified_rows"] == 1 and s["provisional_rows"] == 1
    assert s["commits"] == 1 and s["regions"] == 1
    # a post-commit autosave of the same doc banks nothing new
    r = put_ann(c, _ann())
    assert r.json()["captured"] == 0
    assert len(_rows(tmp)) == 2


def test_capture_failure_never_blocks_autosave(client, monkeypatch):
    c, tmp = client
    def boom(*a, **k):
        raise RuntimeError("corpus disk full")
    monkeypatch.setattr(takeoff_capture, "capture_autosave", boom)
    r = put_ann(c, _ann())
    assert r.status_code == 200 and r.json()["ok"] is True
    assert r.json()["captured"] == 0


def test_mirror_copies_labels_to_share(client, tmp_path, monkeypatch):
    c, tmp = client
    mirror = tmp_path / "onedrive-share"
    mirror.mkdir()
    monkeypatch.setenv("SPLINE_CAPTURE_MIRROR_DIR", str(mirror))
    put_ann(c, _ann())
    dst = mirror / "p1" / "takeoff_labels.jsonl"
    assert dst.exists()
    assert dst.read_bytes() == (tmp / "p1" / "takeoff_labels.jsonl").read_bytes()
    meta = json.loads((mirror / "p1" / "project.json").read_text())
    assert meta["id"] == "p1" and meta["name"] == "Maple"
    # commit certifies → mirror reflects the appended certified row too
    c.post("/api/projects/p1/canvas/commit")
    assert len(dst.read_text().splitlines()) == 2


def test_mirror_unset_or_missing_dir_is_noop(client, monkeypatch):
    c, tmp = client
    monkeypatch.setenv("SPLINE_CAPTURE_MIRROR_DIR", "/nonexistent/share")
    r = put_ann(c, _ann())
    assert r.status_code == 200 and r.json()["captured"] == 1
    assert (tmp / "p1" / "takeoff_labels.jsonl").exists()


def test_deixis_origin_via_rides_capture_rows(client):
    """A voice-deixis one-click shape (origin one_click_v1 + via:"voice_deixis"
    INSIDE the origin object, reviewed at the Create gate) banks its provenance
    rider on BOTH row families — the (geometry → label) corpus row and the
    ai_proposal accepted row. Additive: a via-less shape reads ""; kind
    derivation still keys on origin_method alone."""
    c, tmp = client
    ann = _ann()
    ann["shapes"][0]["origin"] = {
        "method": "one_click_v1", "seed_norm": [0.2, 0.2], "reviewed": True,
        "proposed_verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3]],
        "proposed_condition_id": "c1",
        "proposed_ts": "2026-07-21T00:00:00.000Z",
        "accepted_ts": "2026-07-21T00:00:00.500Z",
        "via": "voice_deixis",
    }
    ann["shapes"].append({"id": "s2", "gid": "g-s2", "condition_id": "c1", "sheet_id": "A1",
                          "measure_role": "floor_area",
                          "verts_norm": [[0.5, 0.5], [0.7, 0.5], [0.7, 0.7], [0.5, 0.7]],
                          "computed": {"area_sf": 80}})
    r = put_ann(c, ann)
    assert r.status_code == 200
    rows = _rows(tmp)
    label = {x["shape_id"]: x for x in rows if "row_type" not in x}
    assert label["s1"]["origin_method"] == "one_click_v1"
    assert label["s1"]["origin_via"] == "voice_deixis"
    assert label["s2"]["origin_via"] == ""          # additive default — human draw untouched
    props = [x for x in rows if x.get("row_type") == "ai_proposal"]
    assert len(props) == 1
    assert props[0]["kind"] == "one_click" and props[0]["lifecycle"] == "accepted"
    assert props[0]["origin_via"] == "voice_deixis"
    assert props[0]["latency_ms"] == 500
