"""Floor areas drawn from the wall lines: propose_floor_from_walls and its corner check.

The chat proposes a room the way an estimator measures one: corners read off get_sheet_vectors.
The server checks each corner against the sheet's own strokes (wall_anchor.check_ring) and
appends only fully anchored rings, as pencil.

Contract pinned:
- a ring on the wall faces passes; a corner out in the room is refused with its distance and the
  nearest stroke, and is never moved;
- hairline hatch does not anchor a corner while a wall is near;
- an uncalibrated sheet refuses (inches need the scale);
- the route is agent-only, appends anchored rings as standard pencil (origin mcp_agent_v1,
  reviewed False) and refuses the rest in the same reply;
- the chat advertises propose_floor_from_walls and still hides propose_takeoff.
"""
import json

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import agent_tools
import config
import main
import store
import wall_anchor

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
PAGE_W, PAGE_H = 200, 100
SHEET = "plan.pdf"
UPP = 0.05            # ft per canvas px → 0.1 ft per PDF point: 1 pt = 1.2 in
# a 6-in wall drawn as two faces: outer (35,15)-(95,75), inner room face (40,20)-(90,70)
ROOM = [[40 / PAGE_W, 20 / PAGE_H], [90 / PAGE_W, 20 / PAGE_H], [90 / PAGE_W, 70 / PAGE_H], [40 / PAGE_W, 70 / PAGE_H]]


def _make_pdf(path):
    doc = fitz.open()
    p = doc.new_page(width=PAGE_W, height=PAGE_H)
    p.draw_rect(fitz.Rect(35, 15, 95, 75), color=(0, 0, 0), width=0.96)
    p.draw_rect(fitz.Rect(40, 20, 90, 70), color=(0, 0, 0), width=0.96)
    for x in range(45, 90, 5):        # plank hatch at hairline weight across the floor
        p.draw_line(fitz.Point(x, 20), fitz.Point(x, 70), width=0.24)
    doc.save(path)
    doc.close()


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    _make_pdf(src / SHEET)
    d = tmp_path / "p1" / "takeoff_canvas"
    d.mkdir(parents=True)
    (d / "annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": SHEET, "units_per_px": UPP}, {"sheet_id": f"{SHEET}#9", "units_per_px": 0}],
        "conditions": [{"id": "c1", "finish_tag": "LVT-1"}], "shapes": []}))
    wall_anchor._strokes.cache_clear()
    c = TestClient(main.app)
    c.cookies.clear()
    return c, tmp_path


def test_ring_on_the_wall_faces_passes(ws):
    _, tmp = ws
    r = wall_anchor.check_ring(tmp / "p1" / "source", SHEET, ROOM, UPP)
    assert r["ok"] and r["off"] == [] and r["max_off_in"] < 0.5 and r["raster"] is False


def test_a_corner_out_in_the_room_is_refused_with_the_nearest_stroke(ws):
    _, tmp = ws
    ring = [list(v) for v in ROOM]
    ring[2] = [75 / PAGE_W, 55 / PAGE_H]      # 15 pt = 18 in in from both faces, on a hatch line
    r = wall_anchor.check_ring(tmp / "p1" / "source", SHEET, ring, UPP)
    assert not r["ok"]
    (off,) = r["off"]
    assert off["index"] == 2 and off["vertex"] == [0.375, 0.55]
    assert 17 <= off["off_in"] <= 19          # hatch does not anchor it: the distance is to the wall
    assert off["nearest"] is not None


def test_uncalibrated_sheet_refuses(ws):
    _, tmp = ws
    with pytest.raises(ValueError):
        wall_anchor.check_ring(tmp / "p1" / "source", SHEET, ROOM, 0)


def _post(client, body, headers=HDR):
    return client.post("/api/projects/p1/canvas/agent-shapes-from-walls", json=body, headers=headers)


def test_route_is_agent_only(ws):
    client = TestClient(main.app)
    shape = {"sheet_id": SHEET, "condition_id": "c1", "verts_norm": ROOM}
    assert _post(client, {"shapes": [shape]}, headers={}).status_code in (401, 403)


def test_route_appends_anchored_rings_as_pencil_and_refuses_the_rest(ws):
    client, tmp = ws
    bad = [list(v) for v in ROOM]
    bad[2] = [75 / PAGE_W, 55 / PAGE_H]
    r = _post(client, {"shapes": [{"sheet_id": SHEET, "condition_id": "c1", "verts_norm": ROOM, "label": "101 — LVT-1"},
                                  {"sheet_id": SHEET, "condition_id": "c1", "verts_norm": bad, "label": "guess"}]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["proposed"] == 1 and out["pending_review"] is True
    (refused,) = out["refused"]
    assert refused["index"] == 1 and refused["label"] == "guess" and refused["off_corners"][0]["index"] == 2
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    (shape,) = doc["shapes"]
    assert shape["label"] == "101 — LVT-1" and shape["measure_role"] == "floor_area"
    assert shape["origin"]["method"] == "mcp_agent_v1" and shape["origin"]["reviewed"] is False


def test_route_refuses_whole_request_on_bad_input(ws):
    client, _ = ws
    line = {"sheet_id": SHEET, "condition_id": "c1", "verts_norm": ROOM[:2], "measure_role": "linear"}
    assert _post(client, {"shapes": [line]}).status_code == 422
    unscaled = {"sheet_id": f"{SHEET}#9", "condition_id": "c1", "verts_norm": ROOM}
    assert _post(client, {"shapes": [unscaled]}).status_code == 422
    assert _post(client, {"shapes": [{"sheet_id": SHEET, "condition_id": "c1", "verts_norm": ROOM}], "tol_in": 40}).status_code == 422


def test_chat_offers_walls_tool_and_still_hides_raw_coordinates():
    names = {t["name"] for t in agent_tools.schemas(project_open=True)}
    assert "propose_floor_from_walls" in names
    assert "propose_takeoff" not in names


def test_triangular_roof_facet_needs_no_room_walls(ws):
    """The existing endpoint traces a drawn roof triangle; no room/flood engine is involved."""
    client, tmp = ws
    path = tmp / "p1" / "source" / SHEET
    path.unlink()
    doc = fitz.open()
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    points = [(40, 20), (90, 20), (40, 70)]
    for a, b in zip(points, points[1:] + points[:1]):
        page.draw_line(fitz.Point(*a), fitz.Point(*b), color=(0, 0, 0), width=0.96)
    doc.save(path)
    doc.close()
    wall_anchor._strokes.cache_clear()
    ann_path = tmp / "p1" / "takeoff_canvas" / "annotations.json"
    ann = json.loads(ann_path.read_text())
    ann["conditions"] = [{"id": "c1", "finish_tag": "ROOF-A", "trade": "roofing", "measure_kind": "area"}]
    ann_path.write_text(json.dumps(ann))
    r = _post(client, {"shapes": [{"sheet_id": SHEET, "condition_id": "c1",
        "verts_norm": [[x / PAGE_W, y / PAGE_H] for x, y in points], "label": "Roof A triangular facet"}]})
    assert r.status_code == 200, r.text
    assert r.json()["proposed"] == 1 and not r.json()["refused"]
    shape, = json.loads(ann_path.read_text())["shapes"]
    # The route stores geometry; the shared ruler computes current quantities on read.
    checked = main.quantity_check("p1", offset=0, limit=200)
    assert checked["status"] == "passed", checked
    assert checked["shape_checks"][0]["quantities"]["area_sf"] == pytest.approx(12.5)
    assert shape["origin"]["reviewed"] is False
