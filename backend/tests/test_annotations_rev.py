"""The live canvas's poll target (#201) — GET .../canvas/annotations/rev.

A canvas open on the sheet an agent is working asks this every couple of
seconds, per tab, and pulls the whole document only when the answer moves.
Contract pinned here:

- it reports the SAME rev the full document does, always;
- every write path bumps it — the client PUT and the agent's own routes, since
  a proposal landing under an open canvas is the entire point of the poll;
- a project with no annotations document yet reads 0 rather than 404ing, so a
  canvas can poll from the moment it opens;
- the memo is keyed on the FILE's identity, so a write that never goes through
  ``_write_annotations`` (an import, an rsync, a second worker) still
  invalidates it — a stale rev here is a canvas that never learns.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store

TOKEN = "test-agent-token"
AGENT = {"X-Spline-Agent-Token": TOKEN}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    main._REV_CACHE.clear()   # module state: one test's project must not answer for the next
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    return TestClient(main.app)


ANN = "/api/projects/p1/canvas/annotations"


def _agent():
    """The MCP agent: token header and no human session (a cookie would win)."""
    c = TestClient(main.app)
    c.cookies.clear()
    c.headers.update(AGENT)
    return c

REV = "/api/projects/p1/canvas/annotations/rev"


def _seed(ws, **extra):
    body = {"sheets": [{"sheet_id": "plan.pdf#1", "units_per_px": 0.25}],
            "conditions": [{"id": "cnd-1", "finish_tag": "CPT-1"}], "shapes": []}
    body.update(extra)
    r = ws.put(ANN, json=body)
    assert r.status_code == 200, r.text
    return r.json()["rev"]


def _shape(sid, cond="cnd-1"):
    return {"id": sid, "sheet_id": "plan.pdf#1", "condition_id": cond,
            "measure_role": "floor_area", "verts_norm": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]]}


def test_no_document_yet_reads_zero(ws):
    # the canvas polls from the moment it opens, before anything is drawn
    r = ws.get(REV)
    assert r.status_code == 200
    assert r.json() == {"rev": 0}


def test_reports_the_same_rev_as_the_full_document(ws):
    rev = _seed(ws)
    assert ws.get(REV).json()["rev"] == rev == ws.get(ANN).json()["rev"]


def test_every_client_write_moves_it(ws):
    rev = _seed(ws)
    for i in range(3):
        ws.put(ANN, json={"shapes": [_shape(f"shp-{i}")], "base_rev": rev + i})
        assert ws.get(REV).json()["rev"] == rev + i + 1


def test_an_agent_proposal_moves_it(ws):
    # the case the whole feature exists for: the estimator is sitting on the
    # sheet, the agent proposes, and the poll is what tells the canvas
    rev = _seed(ws)
    r = _agent().post("/api/projects/p1/canvas/agent-shapes",
                      json={"shapes": [_shape("shp-agent")]})
    assert r.status_code == 200, r.text
    assert ws.get(REV).json()["rev"] > rev


def test_repeated_polls_of_an_unchanged_doc_report_the_same_rev(ws):
    rev = _seed(ws)
    assert [ws.get(REV).json()["rev"] for _ in range(5)] == [rev] * 5


def test_a_write_behind_the_memo_still_invalidates_it(ws):
    # an import, an rsync, or a second uvicorn worker writes the file without
    # going through _write_annotations. The memo is keyed on the file's
    # identity, not on our own bookkeeping, so the next poll must see it.
    rev = _seed(ws)
    assert ws.get(REV).json()["rev"] == rev          # prime the memo
    p = store.PROJECTS_DIR / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(p.read_text())
    doc["rev"] = rev + 41
    doc["shapes"] = [_shape("shp-imported")]
    p.write_text(json.dumps(doc))
    assert ws.get(REV).json()["rev"] == rev + 41


def test_unknown_project_404s(ws):
    assert ws.get("/api/projects/nope/canvas/annotations/rev").status_code == 404


def test_unsafe_project_id_404s(ws):
    assert ws.get("/api/projects/..%2F..%2Fetc/canvas/annotations/rev").status_code == 404


def test_a_shape_role_the_canvas_never_draws_is_refused_not_counted_as_nothing(ws):
    # pass 2 insulation: an API client saved "area" shapes; the app read them as no quantity (RI-1 showed -25 SF)
    rev = _seed(ws)
    shape = {"id": "s1", "sheet_id": "plan.pdf#1", "condition_id": "cnd-1", "measure_role": "area",
             "verts_norm": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]]}
    r = ws.put(ANN, json={"sheets": [{"sheet_id": "plan.pdf#1", "units_per_px": 0.25}], "conditions": [{"id": "cnd-1", "finish_tag": "CPT-1"}],
                          "shapes": [shape], "base_rev": rev})
    assert r.status_code == 400 and "floor_area" in r.json()["detail"], r.text
    ok = ws.put(ANN, json={"sheets": [{"sheet_id": "plan.pdf#1", "units_per_px": 0.25}], "conditions": [{"id": "cnd-1", "finish_tag": "CPT-1"}],
                           "shapes": [{**shape, "measure_role": "floor_area"}], "base_rev": rev})
    assert ok.status_code == 200, ok.text
