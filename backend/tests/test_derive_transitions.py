"""POST /canvas/derive-transitions — the JS shared-runs engine, wrapped not
rewritten: Python does all the I/O, node runs frontend/src/lib/transitions.js
via mcp/scripts/engine_cli.mjs (zero dependencies), so the canvas Transitions
button, the MCP tool and this endpoint can never disagree about the geometry.

Contract pinned here:
- agent-only; conditions resolve by id then tag; a==b and target∈{a,b} refuse;
- butt joints (gap ≤ 1") come back in `runs` and propose as pencil linear with
  origin.derived {between_shape_ids, length_lf, gap_in}; wall-separated
  adjacency comes back in `withheld` as QUESTIONS and never proposes;
- uncalibrated sheets are named in `skipped`, never silent;
- propose:false writes NOTHING.

Skipped wholesale when node is missing (the endpoint 503s then — a clean
"unavailable on this install", which mcp/server.js answers by falling back to
its own in-process engine).
"""
import json
import shutil

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import config
import main
import store

pytestmark = pytest.mark.skipif(
    not (shutil.which("node") or __import__("os").path.exists("/opt/homebrew/bin/node")),
    reason="node not on this host — the endpoint 503s by design")

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
# 200x100 pt page, upp 0.05 → ft_per_pt 0.1 → the page is 20 ft × 10 ft
PAGE_W, PAGE_H = 200, 100
SHEET = "plan.pdf"

ROOM_A = [[0.1, 0.2], [0.5, 0.2], [0.5, 0.8], [0.1, 0.8]]        # x 2→10 ft
ROOM_B = [[0.502, 0.2], [0.9, 0.2], [0.9, 0.8], [0.502, 0.8]]    # 0.04 ft gap → butt
ROOM_C = [[0.1, 0.85], [0.5, 0.85], [0.5, 0.95], [0.1, 0.95]]    # 0.5 ft below A → wall


def _seed(tmp, sheets=None):
    doc = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": sheets if sheets is not None else [{"sheet_id": SHEET, "units_per_px": 0.05}],
        "conditions": [{"id": "ca", "finish_tag": "CPT-1"}, {"id": "cb", "finish_tag": "PT-1"},
                       {"id": "ct", "finish_tag": "T-1"}],
        "shapes": [
            {"id": "sa", "sheet_id": SHEET, "condition_id": "ca",
             "measure_role": "floor_area", "verts_norm": ROOM_A},
            {"id": "sb", "sheet_id": SHEET, "condition_id": "cb",
             "measure_role": "floor_area", "verts_norm": ROOM_B},
        ],
    }
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))
    return doc


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    doc = fitz.open()
    doc.new_page(width=PAGE_W, height=PAGE_H)
    doc.save(src / SHEET)
    doc.close()
    _seed(tmp_path)
    c = TestClient(main.app)
    c.cookies.clear()   # the agent calls: agent header only, no human session
    return c, tmp_path


def _derive(client, body, headers=HDR):
    return client.post("/api/projects/p1/canvas/derive-transitions", json=body, headers=headers)


def test_agent_only(ws):
    client = TestClient(main.app)   # a signed-in manager, no agent token
    r = _derive(client, {"condition_a": "CPT-1", "condition_b": "PT-1", "condition_id": "ct"},
                headers={})
    assert r.status_code == 403


def test_measure_only_finds_the_butt_joint_and_writes_nothing(ws):
    client, tmp = ws
    r = _derive(client, {"condition_a": "CPT-1", "condition_b": "PT-1", "condition_id": "ct"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["between"] == ["CPT-1", "PT-1"] and out["condition"] == "T-1"
    assert out["proposed"] == 0 and out["shape_ids"] == []
    assert len(out["runs"]) == 1
    run = out["runs"][0]
    assert run["gap_in"] < 1.0                       # 0.04 ft = 0.48"
    assert 4.0 < run["length_lf"] <= 6.0             # a ~6 ft shared extent, end-trimmed
    assert run["between_shape_ids"] == ["sa", "sb"]
    assert out["total_lf"] == run["length_lf"]
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    assert len(doc["shapes"]) == 2                   # measure-only wrote NOTHING


def test_propose_lands_pencil_with_the_derivation_citation(ws):
    client, tmp = ws
    r = _derive(client, {"condition_a": "ca", "condition_b": "cb", "condition_id": "ct",
                         "propose": True})
    out = r.json()
    assert out["proposed"] == 1 and len(out["shape_ids"]) == 1
    assert out["pending_review"] is True and out["rev"] >= 1
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    new = next(s for s in doc["shapes"] if s["id"] == out["shape_ids"][0])
    assert new["condition_id"] == "ct" and new["measure_role"] == "linear"
    assert new["label"] == "CPT-1/PT-1"
    o = new["origin"]
    assert o["method"] == "mcp_agent_v1" and o["actor"] == "agent:mcp" and o["reviewed"] is False
    assert o["derived"]["between_shape_ids"] == ["sa", "sb"]
    assert o["derived"]["length_lf"] == out["runs"][0]["length_lf"]


def test_wall_separated_adjacency_is_withheld_never_proposed(ws):
    client, tmp = ws
    doc = _seed(tmp)
    doc["shapes"].append({"id": "sc", "sheet_id": SHEET, "condition_id": "cb",
                          "measure_role": "floor_area", "verts_norm": ROOM_C})
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = _derive(client, {"condition_a": "CPT-1", "condition_b": "PT-1", "condition_id": "ct",
                         "propose": True})
    out = r.json()
    held = [w for w in out["withheld"] if w["between_shape_ids"] == ["sa", "sc"]]
    assert held and held[0]["reason"] == "wall_separated"
    assert held[0]["gap_in"] > 1.0                   # 0.5 ft = 6" of wall
    assert "threshold" in held[0]["detail"]
    saved = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    labels = [s.get("label") for s in saved["shapes"] if s.get("label")]
    assert labels.count("CPT-1/PT-1") == out["proposed"] == 1   # only the butt joint landed


def test_gates_and_skips(ws):
    client, tmp = ws
    r = _derive(client, {"condition_a": "CPT-1", "condition_b": "CPT-1", "condition_id": "ct"})
    assert r.status_code == 422 and "different finishes" in r.json()["detail"]
    r = _derive(client, {"condition_a": "CPT-1", "condition_b": "PT-1", "condition_id": "ca"})
    assert r.status_code == 422 and "OWN condition" in r.json()["detail"]
    r = _derive(client, {"condition_a": "GONE-1", "condition_b": "PT-1", "condition_id": "ct"})
    assert r.status_code == 422 and "tags:" in r.json()["detail"]
    # uncalibrated sheet → named in skipped, nothing measured, nothing silent
    _seed(tmp, sheets=[{"sheet_id": SHEET}])
    r = _derive(client, {"condition_a": "CPT-1", "condition_b": "PT-1", "condition_id": "ct"})
    out = r.json()
    assert out["runs"] == [] and out["skipped"][0]["reason"] == "no_scale"


def test_the_transition_condition_is_named_by_tag_and_a_missing_one_is_never_needed_to_measure(ws):
    # review 2026-12-03: derive_transitions said "no condition 'AUDIT-T1'" while add_condition / takeoff_summary listed it
    client, tmp = ws
    r = _derive(client, {"condition_a": "CPT-1", "condition_b": "PT-1", "condition_id": "t-1", "propose": True})
    assert r.status_code == 200, r.text
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    assert [s["condition_id"] for s in doc["shapes"] if s["id"] in r.json()["shape_ids"]] == ["ct"]
    _seed(tmp)
    # measuring needs no condition yet; nothing is created and the note says to add it before proposing
    r = _derive(client, {"condition_a": "CPT-1", "condition_b": "PT-1", "condition_id": "TR-NEW"})
    assert r.status_code == 200 and "TR-NEW" in r.json()["note"] and r.json()["proposed"] == 0
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    assert [c["finish_tag"] for c in doc["conditions"]] == ["CPT-1", "PT-1", "T-1"] and len(doc["shapes"]) == 2
    r = _derive(client, {"condition_a": "CPT-1", "condition_b": "PT-1", "condition_id": "TR-NEW", "propose": True})
    assert r.status_code == 422 and "tags: CPT-1, PT-1, T-1" in r.json()["detail"]


@pytest.mark.parametrize("packages,company,status", [
    (["general", "flooring", "drywall"], None, 200),          # live 2026-10-18 Multi-Trade: General active, Flooring enabled
    (["general", "drywall"], ["flooring", "drywall"], 200),   # owner 2026-10-21: General reaches the company's suites
    (["general", "drywall"], ["drywall"], 409),               # owner 2026-10-31: no flooring unless flooring was picked
])
def test_an_enabled_flooring_package_derives_transitions_while_general_is_active(ws, packages, company, status):
    """owner 2026-10-18: suite tools follow the ENABLED work packages, not only the active one."""
    client, tmp = ws
    if company is not None:
        import settings
        settings.update_settings(trades_in_scope=company)
    rows = {"general": {"id": "general", "label": "General takeoff", "trade": "general"},
            "flooring": {"id": "flooring", "label": "Flooring", "trade": "flooring", "suite_id": "flooring"},
            "drywall": {"id": "drywall", "label": "Drywall", "trade": "drywall", "suite_id": "drywall"}}
    store.update_project("p1", work_packages=[rows[p] for p in packages], active_work_package_id="general")
    r = _derive(client, {"condition_a": "ca", "condition_b": "cb", "condition_id": "ct", "propose": True})
    assert r.status_code == status, r.text
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    if status == 200:
        assert r.json()["proposed"] == 1 and len(doc["shapes"]) == 3
    else:
        assert r.json()["detail"]["code"] == "suite_not_selected" and len(doc["shapes"]) == 2
    assert store.get_project("p1")["active_work_package_id"] == "general"
