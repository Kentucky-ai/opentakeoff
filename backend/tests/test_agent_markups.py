"""Agent markup endpoints — the server-side home of annotate / link_annotation.

These two closed the last GET-merge-PUT gap: the MCP tools used to read the whole
annotations doc, merge one markup client-side, and PUT it back (base_rev-guarded,
but still a second merging client — the #93 clobber class). Contract pinned here:

- agent-only surface (403 for a signed-in manager, 401 for anonymous);
- shape validation mirrors the tool: cloud/highlight need rect, text/callout need
  at, callout needs target; coordinates REJECTED off-sheet, never clamped;
- unknown sheet/condition are 422s; unknown annotation on link is a 404;
- the minted record is byte-compatible with the legacy path (id/type/text/
  condition_id/rfi_id/created_at/at/target/rect) PLUS origin {mcp_agent_v1,
  agent:mcp, created_ts} — attribution, not a review gate (a note moves no
  quantity, the server.js doctrine holds);
- link attaches ANY markup (human or agent) and "" detaches;
- everything else in the doc rides through untouched, rev bumps per write.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}


def _seed(tmp, markups=()):
    doc = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": "plan.pdf#16", "units_per_px": 0.05}],
        "conditions": [{"id": "c1", "finish_tag": "CPT-01", "flooring_type": "carpet"}],
        "shapes": [], "markups": list(markups),
    }
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))
    return doc


def _read_doc(tmp):
    return json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    _seed(tmp_path)
    c = TestClient(main.app)
    c.cookies.clear()   # the agent calls: agent header only, no human session
    return c, tmp_path


def _add(client, body, headers=HDR):
    return client.post("/api/projects/p1/canvas/agent-markups", json=body, headers=headers)


def _link(client, body, headers=HDR):
    return client.post("/api/projects/p1/canvas/agent-markups/link", json=body, headers=headers)


def test_markup_is_agent_only(ws):
    client, _ = ws
    body = {"sheet_id": "plan.pdf#16", "type": "text", "at": [0.5, 0.5]}
    human = TestClient(main.app)   # a signed-in manager, no agent token
    assert _add(human, body, headers={}).status_code == 403
    assert _link(human, {"annotation_id": "mk-x", "condition_id": ""}, headers={}).status_code == 403
    assert _add(client, body, headers={}).status_code == 401   # anonymous


def test_cloud_mints_with_origin_and_survives_alongside_the_doc(ws):
    client, tmp = ws
    r = _add(client, {"sheet_id": "plan.pdf#16", "type": "cloud", "text": "verify substrate",
                      "condition_id": "c1", "rect": [[0.1, 0.1], [0.3, 0.2]]})
    assert r.status_code == 200
    out = r.json()
    assert out["ok"] and out["condition"] == "CPT-01"
    doc = _read_doc(tmp)
    (m,) = doc["markups"]
    assert m["id"] == out["id"] and m["id"].startswith("mk-")
    assert m["type"] == "cloud" and m["text"] == "verify substrate"
    assert m["condition_id"] == "c1" and m["rfi_id"] == "" and m["created_at"]
    assert m["rect"] == [[0.1, 0.1], [0.3, 0.2]]
    # attribution, not a review gate — deliberately NO reviewed key
    assert m["origin"]["method"] == "mcp_agent_v1"
    assert m["origin"]["actor"] == "agent:mcp"
    assert "reviewed" not in m["origin"]
    # the rest of the doc rides through untouched
    assert doc["conditions"][0]["finish_tag"] == "CPT-01"
    assert doc["rev"] >= 1


def test_shape_rules_mirror_the_tool(ws):
    client, _ = ws
    cases = [
        ({"sheet_id": "plan.pdf#16", "type": "cloud"}, "rect"),
        ({"sheet_id": "plan.pdf#16", "type": "highlight"}, "rect"),
        ({"sheet_id": "plan.pdf#16", "type": "text"}, "at"),
        ({"sheet_id": "plan.pdf#16", "type": "callout", "at": [0.5, 0.5]}, "target"),
        ({"sheet_id": "plan.pdf#16", "type": "stamp"}, "type"),
    ]
    for body, needle in cases:
        r = _add(client, body)
        assert r.status_code == 422, body
        assert needle in r.json()["detail"], body


def test_coordinates_rejected_never_clamped(ws):
    client, tmp = ws
    r = _add(client, {"sheet_id": "plan.pdf#16", "type": "text", "at": [1.2, 0.5]})
    assert r.status_code == 422 and "off-sheet" in r.json()["detail"]
    assert _read_doc(tmp).get("markups", []) == []


def test_unknown_sheet_and_condition_are_422(ws):
    client, _ = ws
    r = _add(client, {"sheet_id": "nope.pdf#1", "type": "text", "at": [0.5, 0.5]})
    assert r.status_code == 422 and "unknown sheet_id" in r.json()["detail"]
    r = _add(client, {"sheet_id": "plan.pdf#16", "type": "text", "at": [0.5, 0.5],
                      "condition_id": "c-gone"})
    assert r.status_code == 422 and "unknown condition_id" in r.json()["detail"]


def test_link_attaches_any_markup_and_empty_detaches(ws):
    client, tmp = ws
    # a HUMAN markup (no origin) — link must not care whose note it is
    _seed(tmp, markups=[{"id": "mk-h1", "sheet_id": "plan.pdf#16", "type": "text",
                         "text": "by hand", "condition_id": "", "rfi_id": "",
                         "created_at": "t", "at": [0.4, 0.4]}])
    r = _link(client, {"annotation_id": "mk-h1", "condition_id": "c1"})
    assert r.status_code == 200 and r.json()["condition"] == "CPT-01"
    assert _read_doc(tmp)["markups"][0]["condition_id"] == "c1"
    r = _link(client, {"annotation_id": "mk-h1", "condition_id": ""})
    assert r.status_code == 200 and r.json()["condition_id"] == ""
    assert _read_doc(tmp)["markups"][0]["condition_id"] == ""


def test_link_404_on_unknown_annotation_422_on_unknown_condition(ws):
    client, tmp = ws
    assert _link(client, {"annotation_id": "mk-gone", "condition_id": "c1"}).status_code == 404
    _seed(tmp, markups=[{"id": "mk-h1", "sheet_id": "plan.pdf#16", "type": "text",
                         "text": "x", "condition_id": "", "rfi_id": "", "created_at": "t",
                         "at": [0.4, 0.4]}])
    assert _link(client, {"annotation_id": "mk-h1", "condition_id": "c-gone"}).status_code == 422


def test_agent_markup_interleaved_with_client_put_neither_loses(ws):
    """The reason these endpoints exist: an agent write between a canvas read
    and its PUT must never be clobbered. The stale PUT 409s (the #93 contract),
    the canvas re-reads (its annReconcile path), and BOTH writes survive."""
    client, tmp = ws
    doc = client.get("/api/projects/p1/canvas/annotations", headers=HDR).json()
    r = _add(client, {"sheet_id": "plan.pdf#16", "type": "text", "at": [0.5, 0.5], "text": "meanwhile"})
    assert r.status_code == 200

    doc["base_rev"] = doc.get("rev", 0)
    doc["conditions"][0]["color"] = "#123456"
    r = client.put("/api/projects/p1/canvas/annotations", json=doc, headers=HDR)
    assert r.status_code == 409, "a stale whole-doc PUT must refuse, not clobber the markup"

    fresh = client.get("/api/projects/p1/canvas/annotations", headers=HDR).json()
    assert len(fresh.get("markups", [])) == 1
    fresh["conditions"][0]["color"] = "#123456"
    fresh["base_rev"] = fresh["rev"]
    assert client.put("/api/projects/p1/canvas/annotations", json=fresh, headers=HDR).status_code == 200
    final = _read_doc(tmp)
    assert len(final["markups"]) == 1 and final["conditions"][0]["color"] == "#123456"
