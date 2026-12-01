"""The assistant opens a sheet for the person (owner 2026-10-17: "i need the assistant to be able to open sheets as
well"; live, it answered "I can't open a sheet on the canvas myself")."""
import json

import agent_tokens
import agent_tools
from test_floor_model import env, ws  # noqa: F401  (fixtures)
from test_agent_shapes import HDR


def test_open_sheet_registers_the_page_without_a_scale_and_links_the_canvas(env):
    client, root, calls = env
    r = client.post("/api/projects/p1/canvas/agent-open-sheet", json={"sheet_id": "plan.pdf#3"}, headers=HDR)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["opened"] is True and out["scale_set"] is False and "scale" in out["next"]
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    assert {"sheet_id": "plan.pdf#3"} in doc["sheets"]
    assert agent_tools.ui_link("open_sheet", {"sheet_id": "plan.pdf#3"}, {"json": out}, "p1") == \
        {"kind": "open_sheet", "project_id": "p1", "sheet_id": "plan.pdf#3"}
    assert client.post("/api/projects/p1/canvas/agent-open-sheet", json={"sheet_id": "plan.pdf#99"}, headers=HDR).status_code == 404
    assert client.post("/api/projects/p1/canvas/agent-open-sheet", json={"sheet_id": "plan.pdf#3"}).status_code in (401, 403)


def test_an_opened_sheet_joins_the_runs_picked_sheets(monkeypatch):
    import config
    monkeypatch.setitem(config.ROSTER, "Pat", "estimator")
    token = agent_tokens.mint_turn("Pat", sheets=["plan.pdf#16"])
    try:
        assert agent_tokens.add_turn_sheets(token, ["plan.pdf#33"]) == ["plan.pdf#16", "plan.pdf#33"]
        assert agent_tokens.turn_sheets(token) == ["plan.pdf#16", "plan.pdf#33"]
        unpicked = agent_tokens.mint_turn("Pat")
        assert agent_tokens.add_turn_sheets(unpicked, ["plan.pdf#33"]) is None and agent_tokens.turn_sheets(unpicked) is None
        # on a metered workspace no pick means no writes, so the first opened sheet starts the run's scope
        assert agent_tokens.add_turn_sheets(unpicked, ["plan.pdf#33"], start=True) == ["plan.pdf#33"]
        assert agent_tokens.turn_sheets(unpicked) == ["plan.pdf#33"]
    finally:
        agent_tokens.revoke_turn(token)




def test_page_one_opened_by_an_agent_is_the_canvas_s_bare_name(env):
    # Retest 2026-11-21: the agent opened "plan.pdf#1" before anyone opened the canvas; the canvas then added "plan.pdf"
    # and the agent's scale and shapes sat on a duplicate sheet the canvas never showed.
    client, root, calls = env
    path = root / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(path.read_text())
    doc["sheets"] = [s for s in doc.get("sheets") or [] if not str(s.get("sheet_id", "")).startswith("plan.pdf")
                     or str(s.get("sheet_id", "")).startswith("plan.pdf#") and not str(s["sheet_id"]).endswith("#1")]
    doc["sheets"] = [s for s in doc["sheets"] if s.get("sheet_id") != "plan.pdf"]
    path.write_text(json.dumps(doc))
    assert client.post("/api/projects/p1/canvas/agent-open-sheet", json={"sheet_id": "plan.pdf#1"}, headers=HDR).status_code == 200
    ids = [s["sheet_id"] for s in json.loads(path.read_text())["sheets"]]
    assert "plan.pdf" in ids and "plan.pdf#1" not in ids
