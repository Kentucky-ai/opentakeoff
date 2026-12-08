"""A floor ring never follows a dimension line and never runs over a wall band (Michael 2026-12-04, Pizza Hut A1.0).

Live: the Assistant's kitchen ring ran over the hatched 6" and 3-5/8" stud walls on its edges, and the lobby ring stepped
down along the 3'-4" / 7'-4" dimension string by the counter, leaving a tab past the wall. A synthetic plan at
1/4" = 1'-0" pins:
- wall_anchor.dimension_mask: a line with a tick crossing it at each end and its figure beside it is a dimension line,
  the short lines ending on its ticks are extension lines; wall faces (even one a dimension ends on, or one with a mitre
  at each end) are not;
- a corner on a dimension line alone no longer anchors; a ring side along one is refused by the route, named;
- open_area.hatched_bands reads a hatched stud wall as a wall band; clip_to_walls takes it out of a ring and drops the
  tab cut off past it; the route proposes the clipped ring and says so.
"""
import json

import numpy as np
import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Polygon

import config
import main
import open_area
import store
import wall_anchor

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
W, H = 800, 600
SHEET = "plan.pdf"
FPP = 1 / 18
UPP = FPP / 2
WALL = 0.96
DIM_Y = 380.0          # a horizontal dimension string across the room's floor, x 200..420
DIM2_Y = 420.0         # a dimension string from the west wall face to the east one
BAND = (112, 470, 500, 479)   # a 6" hatched stud wall along the south, 9 pt thick, inside the exterior wall


def _n(x, y):
    return [x / W, y / H]


def _draw(p):
    # the room: exterior walls 8 in (12 pt), inner faces x 112..688, y 112..488
    for r in ((100, 100, 700, 112), (100, 112, 112, 488), (688, 112, 700, 488), (100, 488, 700, 500)):
        p.draw_rect(r, width=WALL, color=(0, 0, 0), fill=(1, 1, 1))
    # the hatched stud wall: two faces, end caps, diagonal hatch between
    x0, y0, x1, y1 = BAND
    p.draw_line((x0, y0), (x1, y0), width=0.72)
    p.draw_line((x0, y1), (x1, y1), width=0.72)
    p.draw_line((x1, y0), (x1, y1), width=0.72)
    x = x0 + 2
    while x + (y1 - y0) < x1:
        p.draw_line((x, y1), (x + (y1 - y0), y0), width=0.24)
        x += 4
    # the dimension string: the line, a 45-degree tick crossing it at each end, extension lines up to the line
    for tx in (200.0, 420.0):
        p.draw_line((tx - 3, DIM_Y + 3), (tx + 3, DIM_Y - 3), width=0.6)
        p.draw_line((tx, DIM_Y - 4), (tx, DIM_Y + 30), width=0.6)          # extension line
    p.draw_line((196.0, DIM_Y), (424.0, DIM_Y), width=0.6)
    p.insert_text((300, DIM_Y - 3), "12'-2\"", fontsize=6)
    for tx in (112.0, 688.0):
        p.draw_line((tx - 3, DIM2_Y + 3), (tx + 3, DIM2_Y - 3), width=0.6)
    p.draw_line((112.0, DIM2_Y), (688.0, DIM2_Y), width=0.6)
    # a wall face that a dimension ends on part-way along it (x = 600 partition, y 112..300) and a dimension to it
    p.draw_rect((600, 112, 607.5, 300), width=WALL, color=(0, 0, 0), fill=(1, 1, 1))
    p.draw_line((530, 200), (600, 200), width=0.6)
    p.draw_line((597, 203), (603, 197), width=0.6)
    p.draw_line((527, 203), (533, 197), width=0.6)
    p.insert_text((555, 197), "3'-10\"", fontsize=6)


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    doc = fitz.Document()
    _draw(doc.new_page(width=W, height=H))
    doc.save(src / SHEET)
    d = tmp_path / "p1" / "takeoff_canvas"
    d.mkdir(parents=True)
    (d / "annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": SHEET, "units_per_px": UPP}],
        "conditions": [{"id": "c1", "finish_tag": "T-M1"}], "shapes": []}))
    # the Plan Indexer's placed walls are not recorded for this fixture: the walls here are the drawn faces and the
    # hatched band (open_area's pen pairs and hatched_bands); the text layer is the two dimension figures
    import served_reading

    def placed(path, page_no, part, fpp=None):
        return {"runs": []} if part == "walls" else {"doors": []}
    monkeypatch.setattr(served_reading, "placed", placed)
    monkeypatch.setattr(served_reading, "native_words", lambda path, page_no: [
        {"text": "12'-2\"", "bbox": [292 / W, (DIM_Y - 9) / H, 312 / W, (DIM_Y - 3) / H]},
        {"text": "3'-10\"", "bbox": [555 / W, 191 / H, 575 / W, 197 / H]},
        {"text": "32'-0\"", "bbox": [390 / W, (DIM2_Y - 9) / H, 410 / W, (DIM2_Y - 3) / H]}])
    open_area._sheet.cache_clear()
    wall_anchor._strokes.cache_clear()
    wall_anchor._dim_strokes.cache_clear()
    c = TestClient(main.app)
    c.cookies.clear()
    return c, tmp_path


def _segs(tmp):
    import sheet_image
    pv = sheet_image._page_vectors(tmp / "p1" / "source", SHEET)
    return np.asarray(pv["segs"]).reshape(-1, 4) * [pv["W"], pv["H"], pv["W"], pv["H"]]


def test_dimension_and_extension_lines_are_read_but_wall_faces_are_not(ws):
    _, tmp = ws
    s = _segs(tmp)
    _W, _H, dims, mask = wall_anchor._dim_strokes(str(tmp / "p1" / "source"), SHEET, 0)
    flagged = s[mask]

    def has(x0, y0, x1, y1):
        return any(np.allclose(sorted([tuple(r[:2]), tuple(r[2:])]), sorted([(x0, y0), (x1, y1)]), atol=0.6) for r in flagged)

    assert has(196, DIM_Y, 424, DIM_Y)                       # the dimension line
    assert has(200, DIM_Y - 4, 200, DIM_Y + 30)              # its extension lines
    assert has(420, DIM_Y - 4, 420, DIM_Y + 30)
    assert has(530, 200, 600, 200)                           # the dimension to the partition
    # the partition's face the dimension ends on, the exterior faces and the hatched band's faces are walls
    for r in flagged:
        assert not (abs(r[0] - 600) < 0.6 and abs(r[2] - 600) < 0.6), r
        assert not (abs(r[1] - BAND[1]) < 0.6 and abs(r[3] - BAND[1]) < 0.6), r
        assert not (abs(r[1] - 112) < 0.6 and abs(r[3] - 112) < 0.6), r


def test_a_side_along_a_dimension_line_is_named_and_a_corner_on_one_does_not_anchor(ws):
    _, tmp = ws
    src = tmp / "p1" / "source"
    # the room's north half, split along the dimension line: its south side runs on the dimension
    ring = [_n(112, 112), _n(424, 112), _n(424, DIM_Y), _n(196, DIM_Y), _n(112, DIM_Y)]
    sides = wall_anchor.dimension_sides(src, SHEET, ring, UPP)
    assert [x["index"] for x in sides] == [2]
    # a corner out on the dimension line, a foot from any wall, is off the drawing now
    r = wall_anchor.check_ring(src, SHEET, [_n(112, 112), _n(300, 112), _n(300, DIM_Y), _n(112, DIM_Y)], UPP)
    assert not r["ok"] and {o["index"] for o in r["off"]} == {2}
    # the room on its faces has no dimension side
    assert wall_anchor.dimension_sides(src, SHEET, [_n(112, 112), _n(600, 112), _n(600, 470), _n(112, 470)], UPP) == []


def test_the_hatched_stud_wall_is_a_band_and_a_ring_over_it_is_clipped(ws):
    _, tmp = ws
    path = tmp / "p1" / "source" / SHEET
    sh = open_area._sheet(str(path), 0, path.stat().st_mtime_ns, FPP)
    bands = open_area.hatched_bands(sh, FPP)
    assert any(abs(b.bounds[1] - BAND[1]) < 0.6 and abs(b.bounds[3] - BAND[3]) < 0.6 for b in bands)
    # the ring runs down over the stud wall to the exterior face: the band comes out of it
    ring = [_n(112, 320), _n(450, 320), _n(450, 488), _n(112, 488)]
    cl = open_area.clip_to_walls(path, SHEET, FPP, ring)
    assert cl and cl["over_walls_sf"] > 5
    g = Polygon([(x * W, y * H) for x, y in cl["verts_norm"]])
    assert g.bounds[3] == pytest.approx(BAND[1], abs=0.6)    # stops on the stud wall's room face
    assert cl["dropped_sf"] > 0                              # the strip between the stud wall and the exterior is a tab
    # a ring on the faces is left as drawn
    assert open_area.clip_to_walls(path, SHEET, FPP, [_n(112, 320), _n(450, 320), _n(450, BAND[1]), _n(112, BAND[1])]) == {}


def test_route_refuses_a_dimension_side_and_clips_a_ring_over_a_wall(ws):
    c, _ = ws
    shapes = [
        {"sheet_id": SHEET, "condition_id": "c1", "label": "LOBBY",       # corners on the faces, its south side on DIM2
         "verts_norm": [_n(112, 112), _n(600, 112), _n(600, 300), _n(688, 300), _n(688, DIM2_Y), _n(112, DIM2_Y)]},
        {"sheet_id": SHEET, "condition_id": "c1", "label": "KITCHEN",     # down over the stud wall to the exterior face
         "verts_norm": [_n(112, 300), _n(600, 300), _n(600, 488), _n(112, 488)]},
    ]
    r = c.post("/api/projects/p1/canvas/agent-shapes-from-walls", headers=HDR, json={"shapes": shapes})
    assert r.status_code == 200, r.text
    body = r.json()
    (ref,) = body["refused"]
    assert ref["label"] == "LOBBY" and ref["sides_on_dimension_lines"] and "dimension" in ref["fix"]
    assert body["proposed"] == 1
    kit = next(a for a in body["anchor"] if a["label"] == "KITCHEN")
    band_sf = (BAND[2] - BAND[0]) * (BAND[3] - BAND[1]) * FPP * FPP
    assert kit["clipped_to_walls"]["over_walls_sf"] == pytest.approx(band_sf, abs=0.5)
    ann = json.loads((store.PROJECTS_DIR / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    (shp,) = [s for s in ann["shapes"] if s.get("measure_role") == "floor_area"]
    g = Polygon([(x * W, y * H) for x, y in shp["verts_norm"]])
    # the strip between the stud wall and the exterior stays: it opens to the floor east of the stud wall's end
    assert g.area == pytest.approx((600 - 112) * (488 - 300) - (BAND[2] - BAND[0]) * (BAND[3] - BAND[1]), rel=0.02)
    assert not g.buffer(-0.3).intersects(Polygon([(BAND[0], BAND[1]), (BAND[2], BAND[1]), (BAND[2], BAND[3]), (BAND[0], BAND[3])]))
