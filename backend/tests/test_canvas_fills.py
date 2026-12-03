"""The painted-wall (fills) tier on the HUMAN side — the canvas's One-Click
endpoint and derive_base reading a room's openings off the plan.

- canvas/trace-fills is estimator-auth (the canvas's own path), takes the
  canvas's live scale, and answers with the ring plus how much of it has a
  painted wall behind it (Auto mode's fallback signal);
- derive_base fills:true reads the base RUNS off the painted walls: the door
  is the gap, its width from the swing arc, and the rest of the ring is base;
- a stated opening still beats the read one, and a sheet that paints nothing
  falls back to the ring.
"""
import json

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

pytest.importorskip("shapely")

import config  # noqa: E402
import main  # noqa: E402
import store  # noqa: E402

TOKEN = "test-agent-token"
AGENT = {"X-Spline-Agent-Token": TOKEN}
PAGE_W, PAGE_H = 400, 300
SHEET = "plan.pdf"
UPP = 0.05                      # ft per baseline px → ft_per_pt 0.1: a 5 pt fill is a 6 in wall
T = 5                           # wall thickness, pt
X0, Y0, X1, Y1 = 100, 100, 300, 250   # the room's inner faces: 20 ft x 15 ft
DOOR = (180, 210)               # a 3 ft doorway in the top wall


def _make_pdf(path):
    doc = fitz.open()
    p = doc.new_page(width=PAGE_W, height=PAGE_H)
    blk = dict(color=None, fill=(0, 0, 0))
    p.draw_rect(fitz.Rect(X0 - T, Y0 - T, DOOR[0], Y0), **blk)        # top wall, left of the door
    p.draw_rect(fitz.Rect(DOOR[1], Y0 - T, X1 + T, Y0), **blk)        # top wall, right of the door
    p.draw_rect(fitz.Rect(X0 - T, Y1, X1 + T, Y1 + T), **blk)         # bottom
    p.draw_rect(fitz.Rect(X0 - T, Y0, X0, Y1), **blk)                 # left
    p.draw_rect(fitz.Rect(X1, Y0, X1 + T, Y1), **blk)                 # right
    # the swing: hinge at the left jamb, leaf tip below it, strike at the right jamb
    w = DOOR[1] - DOOR[0]
    p.draw_sector(fitz.Point(DOOR[0], Y0), fitz.Point(DOOR[1], Y0), 90, color=(0, 0, 0), width=0.3, fullSector=False)
    doc.save(path)


def _seed_ann(tmp, shapes=()):
    doc = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": SHEET, "units_per_px": UPP}],
        "conditions": [{"id": "c1", "finish_tag": "CPT-01"}, {"id": "c2", "finish_tag": "RB-1"}],
        "shapes": list(shapes),
    }
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))


def _room_on_faces(sid="shp-room-1"):
    """The room as an estimator draws it: on the inner faces, straight across the doorway."""
    ring = [[X0 / PAGE_W, Y0 / PAGE_H], [X1 / PAGE_W, Y0 / PAGE_H], [X1 / PAGE_W, Y1 / PAGE_H], [X0 / PAGE_W, Y1 / PAGE_H]]
    return {"id": sid, "gid": f"g-{sid}", "sheet_id": SHEET, "condition_id": "c1",
            "measure_role": "floor_area", "verts_norm": ring, "label": "OFFICE 101",
            "computed": {"area_sf": 300.0, "perimeter_lf": 70.0},
            "origin": {"method": "one_click_v1", "reviewed": True}}


def _agent():
    """The MCP agent: token header and no human session (a cookie would win)."""
    c = TestClient(main.app)
    c.cookies.clear()
    c.headers.update(AGENT)
    return c


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    _make_pdf(src / SHEET)
    _seed_ann(tmp_path, [_room_on_faces()])
    main._FILL_SHEETS.clear()
    return TestClient(main.app), tmp_path


def test_canvas_trace_fills_rings_the_room_off_the_painted_walls(ws):
    client, _ = ws
    r = client.post("/api/projects/p1/canvas/trace-fills",
                    json={"sheet_id": SHEET, "seed_norm": [200 / PAGE_W, 180 / PAGE_H], "units_per_px": UPP})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "ok", out
    assert abs(out["area_sf"] - (300 + 3 * 0.25)) < 1.5, out["area_sf"]       # faces + the centerline notch
    assert out["doors_crossed"] == 1
    assert out["wall_backed_frac"] > 0.9                                         # a painted plan
    assert out["build"]["wall_fills"] == 5
    # the saved sheet scale serves when the canvas sends none
    r2 = client.post("/api/projects/p1/canvas/trace-fills",
                     json={"sheet_id": SHEET, "seed_norm": [200 / PAGE_W, 180 / PAGE_H]})
    assert r2.status_code == 200 and abs(r2.json()["area_sf"] - out["area_sf"]) < 0.01


def test_canvas_trace_fills_refuses_without_a_scale(ws):
    client, tmp = ws
    _seed_ann(tmp, [])
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    doc["sheets"] = []
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = client.post("/api/projects/p1/canvas/trace-fills", json={"sheet_id": SHEET, "seed_norm": [0.5, 0.6]})
    assert r.status_code == 422 and "scale" in r.json()["detail"]


def test_derive_base_fills_reads_the_door_off_the_plan(ws):
    client, _ = ws
    body = {"source_condition": "CPT-01", "condition": "RB-1", "fills": True}
    r = _agent().post("/api/projects/p1/canvas/derive-base", json=body)
    assert r.status_code == 200, r.text
    room = r.json()["rooms"][0]
    assert room["openings_from"] == "fills" and room["fills_doors"] == 1 and room["wall_hug"] is True
    # 70 LF of faces less the 3 ft doorway (the seal's pad reaches a hair past the jambs)
    assert abs(room["skipped_open_lf"] - 3.0) < 0.5, room
    assert abs(room["gross_lf"] - 67.0) < 0.5 and abs(room["net_lf"] - 67.0) < 0.5, room
    assert room["openings_lf"] == 0.0
    # propose: ONE run (the ring opens at the door — not a closed loop), receipt on origin.derived
    r = _agent().post("/api/projects/p1/canvas/derive-base", json={**body, "propose": True})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["proposed"] == 1
    ann = client.get("/api/projects/p1/canvas/annotations").json()
    run = next(s for s in ann["shapes"] if s["id"] == out["shape_ids"][0])
    assert run["measure_role"] == "linear" and run["origin"]["derived"]["openings_from"] == "fills"
    assert run["origin"]["derived"]["fills_doors"] == 1
    assert run["verts_norm"][0] != run["verts_norm"][-1]      # open at the doorway


def test_derive_base_stated_opening_beats_the_read_one(ws):
    client, _ = ws
    body = {"source_condition": "CPT-01", "condition": "RB-1", "fills": True,
            "openings": [{"shape_id": "shp-room-1", "lf": 6.0}]}
    r = _agent().post("/api/projects/p1/canvas/derive-base", json=body)
    assert r.status_code == 200, r.text
    room = r.json()["rooms"][0]
    assert "openings_from" not in room and room["openings_lf"] == 6.0


def test_wall_runs_declines_a_ring_the_walls_do_not_back():
    """A ring drawn in the open (no painted wall behind most of it) is not
    the fills tier's to net — None, and derive_base falls back."""
    import wall_fills
    from tests.test_wall_fills import Ink, PAGE, FT_PER_PT, _room_with_door
    fs = wall_fills.build(_room_with_door(Ink()).payload(), FT_PER_PT)
    assert fs.wall_runs([[0.7, 0.7], [0.9, 0.7], [0.9, 0.9], [0.7, 0.9]]) is None
    runs = fs.wall_runs([[100 / PAGE[0], 100 / PAGE[1]], [300 / PAGE[0], 100 / PAGE[1]],
                         [300 / PAGE[0], 250 / PAGE[1]], [100 / PAGE[0], 250 / PAGE[1]]])
    assert runs is not None and runs["doors"] == 1 and len(runs["runs"]) == 1
    assert abs(runs["kept_lf"] + runs["skipped_lf"] - 70.0) < 0.05


def test_saved_sheet_aids_serve_every_tracer(ws):
    """A split line the estimator drew on the canvas (saved on the sheet record)
    is read by trace-fills and by the agent verb when the call states none —
    and an explicitly empty list from the canvas overrides it."""
    client, tmp = ws
    ann_p = tmp / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(ann_p.read_text())
    # a split across the room at x = 150 pt, face to face (clear of the doorway at 180-210,
    # where the free space reaches the centerline and a face-to-face line would leak round its end)
    doc["sheets"][0]["fills_splits"] = [[[150 / PAGE_W, Y0 / PAGE_H], [150 / PAGE_W, Y1 / PAGE_H]]]
    ann_p.write_text(json.dumps(doc))
    main._FILL_SHEETS.clear()
    seed = [125 / PAGE_W, 180 / PAGE_H]
    r = client.post("/api/projects/p1/canvas/trace-fills", json={"sheet_id": SHEET, "seed_norm": seed})
    assert r.status_code == 200 and abs(r.json()["area_sf"] - 75.0) < 2.0, r.json().get("area_sf")   # 5 ft x 15 ft
    r = _agent().post("/api/projects/p1/canvas/agent-trace-room",
                    json={"sheet_id": SHEET, "seed_norm": seed, "engine": "fills"})
    assert r.status_code == 200 and abs(r.json()["area_sf"] - 75.0) < 2.0, r.json().get("area_sf")
    r = client.post("/api/projects/p1/canvas/trace-fills", json={"sheet_id": SHEET, "seed_norm": seed, "splits": [], "excludes": []})
    assert r.status_code == 200 and r.json()["area_sf"] > 290, r.json().get("area_sf")


@pytest.mark.parametrize('engine', ['flood', 'boxes', 'cells', 'net', 'sam2'])
@pytest.mark.parametrize('aids', [
    {'splits': [[[.2,.3],[.6,.3]]]}, {'excludes': [[.2,.2,.3,.3]]},
])
def test_nonfill_room_tracers_refuse_ignored_controls_before_tracing(tmp_path, monkeypatch, engine, aids):
    from fastapi import HTTPException
    monkeypatch.setattr(main, '_engine_conversation', lambda *a, **k: pytest.fail('unsupported trace must not run'))
    body = main.AgentTraceRoomBody(sheet_id='plan.pdf', seed_norm=[.4,.4], engine=engine, **aids)
    with pytest.raises(HTTPException, match="require engine:'fills'") as error:
        main._trace_room_geometry(tmp_path, body, {}, .05, [400,300], None)
    assert error.value.status_code == 422


def test_fill_room_tracer_receives_the_explicit_source_controls(tmp_path, monkeypatch):
    from types import SimpleNamespace
    aids = {'splits': [[[.2,.3],[.6,.3]]], 'excludes': [[.2,.2,.3,.3]]}
    seen = {}
    def fake_fill(source_dir, sheet, scale, splits, excludes):
        seen.update(splits=splits, excludes=excludes)
        return SimpleNamespace(meta={}, trace=lambda seed: {'status':'open','reason':'test opening'})
    monkeypatch.setattr(main, '_fill_sheet', fake_fill)
    body = main.AgentTraceRoomBody(sheet_id='plan.pdf', seed_norm=[.4,.4], engine='fills', **aids)
    main._trace_room_geometry(tmp_path, body, {}, .05, [400,300], None)
    assert seen == aids


def test_derive_base_without_the_plan_indexer_falls_back_to_the_wall_hug(ws, monkeypatch):
    # review 2026-12-03: derive_base returned 402 unless called with openings and fills:false. The fills read the sheet's
    # words through the Plan Indexer; without it the free wall hug answers (a door the walls leave open is still skipped)
    import kentucky_ai
    import main

    def locked(*a, **k):
        raise kentucky_ai.PaidFeatureLocked("plan_indexer", "Reading your plans is the Plan Indexer")
    monkeypatch.setattr(main, "_fill_sheet", locked)
    r = _agent().post("/api/projects/p1/canvas/derive-base", json={"source_condition": "CPT-01", "condition": "RB-1", "fills": True})
    assert r.status_code == 200, r.text
    room = r.json()["rooms"][0]
    assert room.get("openings_from") != "fills" and room["gross_lf"] > 0
