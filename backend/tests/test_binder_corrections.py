"""First-class binder correction records — when an estimator drags a vertex or
reassigns a room-binder proposal before Accept, the capture corpus banks an
explicit (proposed_geometry → accepted_geometry) binder_correction row instead
of leaving the delta implicit in the decision trail. Hash-gated (one row per
correction), deletion-sweep-safe, and tallied separately in summary().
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


_PROPOSED = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3]]
_ACCEPTED = [[0.1, 0.1], [0.45, 0.1], [0.45, 0.3], [0.1, 0.3]]   # a dragged corner


def _ann(*, corrected=True, condition_id="c2"):
    """A binder shape accepted with a correction: proposed CT-1 on the original
    ring; the estimator dragged a corner and reassigned it to LVT-2."""
    origin = {
        "method": "room_binder_v1", "room_number": "104", "room_id": "r-104",
        "reviewed": True,
        "proposed_verts_norm": _PROPOSED, "proposed_condition_id": "c1",
    }
    if corrected:
        origin["correction"] = {
            "proposed_verts_norm": _PROPOSED, "proposed_condition_id": "c1",
            "geometry_moved": True, "reassigned": True,
            "accepted_ts": "2026-07-12T12:00:00Z",
        }
    return {
        "sheets": [{"sheet_id": "A1", "units_per_px": 0.05}],
        "conditions": [
            {"id": "c1", "finish_tag": "CT-1", "flooring_type": "ceramic"},
            {"id": "c2", "finish_tag": "LVT-2", "flooring_type": "lvt"},
        ],
        "shapes": [{"id": "s1", "gid": "g-s1", "condition_id": condition_id, "sheet_id": "A1",
                    "measure_role": "floor_area", "verts_norm": _ACCEPTED,
                    "computed": {"area_sf": 300}, "origin": origin}],
        "session": {"id": "ses_t_ab12", "started_ts": "2026-07-18T00:00:00.000Z",
                    "client": "spline-canvas/2"},
    }


def _rows(tmp):
    p = tmp / "p1" / "takeoff_labels.jsonl"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def _corr_rows(tmp):
    return [r for r in _rows(tmp) if r.get("row_type") == "binder_correction"]


def test_correction_banks_one_explicit_delta_row(client):
    c, tmp = client
    assert put_ann(c, _ann()).status_code == 200
    corr = _corr_rows(tmp)
    assert len(corr) == 1
    row = corr[0]
    assert row["proposed_verts_norm"] == _PROPOSED
    assert row["accepted_verts_norm"] == _ACCEPTED
    assert row["proposed_finish_tag"] == "CT-1"
    assert row["accepted_finish_tag"] == "LVT-2"
    assert row["geometry_moved"] is True and row["reassigned"] is True
    assert row["room_number"] == "104"
    assert row["accepted_ts"] == "2026-07-12T12:00:00Z"
    # v4 fields ride the dual-written binder_correction row too
    assert row["capture_version"] == 4
    assert row["shape_gid"] == "g-s1"
    assert row["session_id"] == "ses_t_ab12"
    assert row["actor"] == "Pat Manager"


def test_correction_is_hash_gated_and_delete_sweep_safe(client):
    c, tmp = client
    put_ann(c, _ann())
    n = len(_rows(tmp))
    # steady-state resave: no new correction row, no bogus deletion record
    put_ann(c, _ann())
    rows = _rows(tmp)
    assert len(rows) == n
    assert len(_corr_rows(tmp)) == 1
    assert not any(r.get("deleted") and str(r.get("shape_id", "")).startswith("corr:") for r in rows)


def test_uncorrected_accept_banks_no_delta_row(client):
    c, tmp = client
    put_ann(c, _ann(corrected=False))
    assert _corr_rows(tmp) == []


def test_deleted_shape_drops_gate_but_keeps_banked_row(client):
    c, tmp = client
    put_ann(c, _ann())
    ann = _ann()
    ann["shapes"] = []
    put_ann(c, ann)
    assert len(_corr_rows(tmp)) == 1          # the banked record survives
    state = json.loads((tmp / "p1" / "takeoff_capture_state.json").read_text())
    assert "corr:s1" not in state             # the gate follows the shape out


def test_summary_tallies_corrections_separately(client):
    c, tmp = client
    put_ann(c, _ann())
    s = takeoff_capture.summary("p1")
    assert s["correction_rows"] == 1
    assert s["regions"] == 1                   # the delta row never pollutes regions
    assert s["provisional_rows"] == 1          # the label row keeps its own tally
