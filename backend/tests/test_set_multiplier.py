"""The ×N unit-count knob (apartments/hotels) — measure one typical unit, count it N times.

Contract pinned here:
- agent-only (403 without the agent token) — the estimator's own input lives on the rail;
- the count is bounded sanity (integer 1..500) — the DOCUMENTS-not-guesses doctrine rides
  the tool description and the binder plan, not this endpoint;
- condition_id beats tag; a tag resolves case/space-insensitively and only when it names
  exactly ONE condition — two same-tag conditions (plain + unit-scoped ×N) are precisely
  when placement matters, so ambiguity 409s naming the candidates rather than guessing;
- unit_type: string sets the rail label, "" clears it, omitted leaves it untouched;
- the write persists (config, not a proposal — no pending/409 machinery on rewrite);
- add_condition can mint born-counted (multiplier + unit_type in the body), validates the
  same bounds, and an already:true hit leaves the existing condition untouched.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}


def _seed(tmp):
    doc = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": "plan.pdf#1", "units_per_px": 0.05}],
        "conditions": [
            {"id": "c1", "finish_tag": "CPT-01", "flooring_type": "carpet_tile", "multiplier": 1},
            {"id": "c2", "finish_tag": "LVT-01", "flooring_type": "lvt", "multiplier": 1},
        ],
        "shapes": [],
    }
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))


def _read_doc(tmp):
    return json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Flats"}))
    _seed(tmp_path)
    c = TestClient(main.app)
    c.cookies.clear()   # the agent calls: agent header only, no human session
    return c, tmp_path


def _post(client, body, headers=HDR):
    return client.post("/api/projects/p1/canvas/set-multiplier", json=body, headers=headers)


def test_agent_only(ws):
    human = TestClient(main.app)   # a signed-in manager, no agent token
    r = human.post("/api/projects/p1/canvas/set-multiplier", json={"condition_id": "c1", "multiplier": 4})
    assert r.status_code == 403


def test_bounds(ws):
    c, _ = ws
    assert _post(c, {"condition_id": "c1", "multiplier": 0}).status_code == 422
    assert _post(c, {"condition_id": "c1", "multiplier": 501}).status_code == 422
    assert _post(c, {"condition_id": "c1", "multiplier": 2.5}).status_code == 422


def test_set_by_id_and_persist(ws):
    c, tmp = ws
    r = _post(c, {"condition_id": "c1", "multiplier": 10, "unit_type": "ONE BED UNIT"})
    assert r.status_code == 200
    j = r.json()
    assert j["multiplier"] == 10 and j["unit_type"] == "ONE BED UNIT" and j["finish_tag"] == "CPT-01"
    saved = next(x for x in _read_doc(tmp)["conditions"] if x["id"] == "c1")
    assert saved["multiplier"] == 10 and saved["unit_type"] == "ONE BED UNIT"


def test_tag_resolution_case_space_insensitive(ws):
    c, _ = ws
    r = _post(c, {"tag": "cpt - 01", "multiplier": 6})
    assert r.status_code == 200 and r.json()["condition_id"] == "c1"


def test_ambiguous_tag_409s_with_candidates(ws):
    c, tmp = ws
    doc = _read_doc(tmp)
    doc["conditions"].append({"id": "c3", "finish_tag": "CPT-01", "flooring_type": "carpet_tile",
                              "multiplier": 10, "unit_type": "ONE BED UNIT"})
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = _post(c, {"tag": "CPT-01", "multiplier": 5})
    assert r.status_code == 409
    assert "c1" in r.json()["detail"] and "c3" in r.json()["detail"]
    # id still lands
    assert _post(c, {"condition_id": "c3", "multiplier": 5}).status_code == 200


def test_unknowns(ws):
    c, _ = ws
    assert _post(c, {"condition_id": "nope", "multiplier": 2}).status_code == 404
    assert _post(c, {"tag": "ZZ-9", "multiplier": 2}).status_code == 404
    assert _post(c, {"multiplier": 2}).status_code == 422


def test_unit_type_set_clear_untouched(ws):
    c, tmp = ws
    _post(c, {"condition_id": "c2", "multiplier": 8, "unit_type": "STUDIO"})
    r = _post(c, {"condition_id": "c2", "multiplier": 9})          # omitted → untouched
    assert r.json()["unit_type"] == "STUDIO"
    r = _post(c, {"condition_id": "c2", "multiplier": 1, "unit_type": ""})   # "" → cleared
    assert r.json()["unit_type"] == ""
    saved = next(x for x in _read_doc(tmp)["conditions"] if x["id"] == "c2")
    assert saved["multiplier"] == 1 and "unit_type" not in saved


def test_add_condition_born_counted(ws):
    c, tmp = ws
    r = c.post("/api/projects/p1/canvas/add-condition",
               json={"tag": "SV-7", "flooring_type": "sheet_vinyl", "multiplier": 24, "unit_type": "KING SUITE"},
               headers=HDR)
    assert r.status_code == 200
    cid = r.json()["condition_id"]
    saved = next(x for x in _read_doc(tmp)["conditions"] if x["id"] == cid)
    assert saved["multiplier"] == 24 and saved["unit_type"] == "KING SUITE"
    # idempotent hit keeps the existing condition untouched
    r2 = c.post("/api/projects/p1/canvas/add-condition",
                json={"tag": "SV-7", "multiplier": 99}, headers=HDR)
    assert r2.json()["already"] is True
    saved2 = next(x for x in _read_doc(tmp)["conditions"] if x["id"] == cid)
    assert saved2["multiplier"] == 24
    # bounds hold on the mint path too
    r3 = c.post("/api/projects/p1/canvas/add-condition",
                json={"tag": "SV-8", "multiplier": 0}, headers=HDR)
    assert r3.status_code == 422
