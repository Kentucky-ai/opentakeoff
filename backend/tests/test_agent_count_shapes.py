"""Agent COUNT proposals (MCP propose_symbol_count, 2026-09-27).

- A count is its point: the canvas's own count markers carry ONE vertex, so the
  agent path accepts one for measure_role "count" (and still demands two for a
  path, three for a ring).
- `sweep` provenance (score / transform / seed / seed sheet) lands in
  origin.sweep beside the server-stamped pencil fields — allow-listed scalars,
  count shapes only, unknown keys 422.
- The pencil contract is unchanged: method mcp_agent_v1, reviewed False, and
  the agent can withdraw its own swept counts.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store

TOKEN = "test-agent-token"
AGENT = {"X-Spline-Agent-Token": TOKEN}
SHAPES = "/api/projects/p1/canvas/agent-shapes"


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Guards"}))
    c = TestClient(main.app)
    c.put("/api/projects/p1/canvas/annotations", json={
        "sheets": [{"sheet_id": "plan.pdf", "units_per_px": 0.0104}],
        "conditions": [{"id": "cnd-cg", "finish_tag": "CG-1", "flooring_type": "accessory"}],
        "shapes": []})
    c.cookies.clear()   # seeded by a signed-in human; from here on the agent calls
    return c


def _count(**kw):
    return {"sheet_id": "plan.pdf", "condition_id": "cnd-cg", "measure_role": "count",
            "verts_norm": [[0.41, 0.52]], **kw}


def test_a_count_is_one_point(ws):
    r = ws.post(SHAPES, headers=AGENT, json={"shapes": [_count()]})
    assert r.status_code == 200, r.text
    shp = ws.get("/api/projects/p1/canvas/annotations", headers=AGENT).json()["shapes"][0]
    assert shp["measure_role"] == "count" and shp["verts_norm"] == [[0.41, 0.52]]
    assert shp["computed"] == {"count": 1}
    assert shp["origin"]["method"] == "mcp_agent_v1" and shp["origin"]["reviewed"] is False


@pytest.mark.parametrize("role,n,need", [("linear", 1, 2), ("floor_area", 2, 3), ("count", 0, 1)])
def test_other_roles_keep_their_vertex_floor(ws, role, n, need):
    verts = [[0.1 + 0.1 * i, 0.1] for i in range(n)]
    r = ws.post(SHAPES, headers=AGENT, json={"shapes": [
        {"sheet_id": "plan.pdf", "condition_id": "cnd-cg", "measure_role": role, "verts_norm": verts}]})
    assert r.status_code == 422 and str(need) in r.text


def test_sweep_provenance_lands_in_origin(ws):
    sw = {"method": "symbol_sweep", "score": 0.97, "rotation": 90, "mirrored": False,
          "seed_sheet": "A-101.pdf"}
    r = ws.post(SHAPES, headers=AGENT, json={"shapes": [_count(sweep=sw), _count(sweep={"seed": True, "score": 1}, verts_norm=[[0.61, 0.52]])]})
    assert r.status_code == 200, r.text
    shapes = ws.get("/api/projects/p1/canvas/annotations", headers=AGENT).json()["shapes"]
    assert shapes[0]["origin"]["sweep"] == sw
    assert shapes[1]["origin"]["sweep"] == {"seed": True, "score": 1}
    # the server-stamped fields are still the server's
    assert all(s["origin"]["actor"] == "agent:mcp" for s in shapes)


@pytest.mark.parametrize("bad", [
    {"reviewed": True},                 # not a sweep key — can't forge review state
    {"score": "high"},                  # wrong type
    {"mirrored": 1},                    # int is not a bool
    {"rotation": True},                 # bool is not a number
    {"seed_sheet": "x" * 400},          # bounded
])
def test_sweep_provenance_is_allow_listed(ws, bad):
    r = ws.post(SHAPES, headers=AGENT, json={"shapes": [_count(sweep=bad)]})
    assert r.status_code == 422


def test_sweep_only_on_counts(ws):
    r = ws.post(SHAPES, headers=AGENT, json={"shapes": [
        {"sheet_id": "plan.pdf", "condition_id": "cnd-cg", "measure_role": "linear",
         "verts_norm": [[0.1, 0.1], [0.2, 0.1]], "sweep": {"score": 1}}]})
    assert r.status_code == 422 and "count" in r.text


def test_the_agent_withdraws_its_own_swept_counts(ws):
    ids = ws.post(SHAPES, headers=AGENT, json={"shapes": [_count(sweep={"score": 1}), _count()]}).json()["shape_ids"]
    r = ws.post(SHAPES + "/withdraw", headers=AGENT, json={"shape_ids": ids})
    assert r.status_code == 200, r.text
    assert ws.get("/api/projects/p1/canvas/annotations", headers=AGENT).json()["shapes"] == []
