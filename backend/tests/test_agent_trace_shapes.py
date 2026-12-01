"""Agent LINEAR proposals carrying `trace` provenance (MCP trace_line).

- `trace` (length / stop reasons / confidence / seed) lands in origin.trace
  beside the server-stamped pencil fields — allow-listed scalars, linear
  shapes only, unknown keys 422.
- The pencil contract is unchanged: method mcp_agent_v1, reviewed False.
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
TRACE = {"method": "trace_line", "length_px": 412.5, "confidence": 0.5, "segments": 7, "vertices": 2,
         "stop_forward": "dead_end", "stop_backward": "ambiguous", "factors": "ambiguous_stop",
         "seed_x": 0.31, "seed_y": 0.42}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Base"}))
    c = TestClient(main.app)
    c.put("/api/projects/p1/canvas/annotations", json={
        "sheets": [{"sheet_id": "plan.pdf", "units_per_px": 0.0104}],
        "conditions": [{"id": "cnd-rb", "finish_tag": "RB-1", "flooring_type": "base"},
                       {"id": "cnd-cg", "finish_tag": "CG-1", "flooring_type": "accessory"}],
        "shapes": []})
    c.cookies.clear()
    return c


def _run(**extra):
    return {"sheet_id": "plan.pdf", "condition_id": "cnd-rb", "measure_role": "linear",
            "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3]], **extra}


def test_trace_provenance_lands_in_origin(ws):
    r = ws.post(SHAPES, json={"shapes": [_run(trace=TRACE)]}, headers=AGENT)
    assert r.status_code == 200, r.text
    doc = ws.get("/api/projects/p1/canvas/annotations", headers=AGENT).json()
    shape = doc["shapes"][0]
    assert shape["origin"]["trace"] == TRACE
    assert shape["origin"]["method"] == "mcp_agent_v1" and shape["origin"]["reviewed"] is False


@pytest.mark.parametrize("bad", [{"origin": "x"}, {"length_px": "far"}, {"confidence": True}, {"factors": "x" * 301}])
def test_trace_provenance_is_allow_listed(ws, bad):
    r = ws.post(SHAPES, json={"shapes": [_run(trace=bad)]}, headers=AGENT)
    assert r.status_code == 422, r.text


def test_trace_only_on_linear(ws):
    r = ws.post(SHAPES, json={"shapes": [{"sheet_id": "plan.pdf", "condition_id": "cnd-cg", "measure_role": "count",
                                          "verts_norm": [[0.2, 0.2]], "trace": TRACE}]}, headers=AGENT)
    assert r.status_code == 422 and "only on linear" in r.text
