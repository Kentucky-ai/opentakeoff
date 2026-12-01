"""Large open areas traced from the wall linework (open_area.py, POST canvas/trace-open-area, agent tool trace_open_area).

Live 2026-11-06 (restaurant set): the assistant traced the small rooms and refused DINING / SERVICE / DRIVE THRU / PREP
KITCHEN as "one open sweep ... guesswork". A synthetic plan at 1/4" = 1'-0" (18 pt per foot) pins the estimator's rules:
- the outline sits on the innermost wall faces; a door is closed on the wall centerline; a cased opening with a header
  line drawn across is closed on its centerline; a window runs straight along the face; casework and hatch never cut it;
  an isolated column is wrapped (a hole);
- the area open to a neighbour comes back as one, and split_by_hatch cuts it where the floor pattern changes;
- split_lines_norm cuts it along a given line; an excluded room is cut out;
- the route proposes each piece as pencil under its condition (holes as deducts) and its reply tells the model to
  propose, never to ask.
"""
import json

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

import agent_tools
import config
import main
import open_area
import store
import takeoff_methods

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
W, H = 800, 600
SHEET = "plan.pdf"
FPP = 1 / 18          # ft per PDF point (1/4" scale)
UPP = FPP / 2         # ft per canvas px
WALL, PEN, THIN, HAIR = 0.96, 0.36, 0.36, 0.24
DOOR = (380, 434)                     # kitchen door in the y=300..307.5 partition
STUB_END, PART_X = 600, 457.5         # the stub at y=200..207.5 runs from the east wall to x=600; the partition face
WINDOW = (300, 372)                   # in the south wall
COLUMN = (290, 390, 314, 414)


def _wall(p, rect):
    """A cut wall drawn as its outline at the wall pen (faces and ends), filled white like a CAD export."""
    p.draw_rect(rect, width=WALL, color=(0, 0, 0), fill=(1, 1, 1))


def _grid(p, rect, pitch, grey, diag=False):
    x0, y0, x1, y1 = rect
    x = x0 + pitch
    while x < x1 - 0.1:
        p.draw_line((x, y0), (x, y1), width=HAIR, color=(grey, grey, grey))
        x += pitch
    y = y0 + pitch
    while y < y1 - 0.1:
        p.draw_line((x0, y), (x1, y), width=HAIR, color=(grey, grey, grey))
        y += pitch
    if diag:
        clip = box(*rect)
        k = -(y1 - y0)
        from shapely.geometry import LineString
        while k < x1 - x0:
            seg = LineString([(x0 + k, y0), (x0 + k + (y1 - y0), y1)]).intersection(clip)
            if not seg.is_empty and seg.length > 1:
                (a, b) = seg.coords[0], seg.coords[-1]
                p.draw_line(a, b, width=HAIR, color=(0.8, 0.8, 0.8))
            k += 6


class _Shifted:
    """A page drawn with every coordinate moved by (dx, dy): the same building placed elsewhere on another sheet."""

    def __init__(self, page, dx, dy):
        self.p, self.dx, self.dy = page, dx, dy

    def _pt(self, q):
        return (q[0] + self.dx, q[1] + self.dy)

    def draw_rect(self, r, **kw):
        self.p.draw_rect((r[0] + self.dx, r[1] + self.dy, r[2] + self.dx, r[3] + self.dy), **kw)

    def draw_line(self, a, b, **kw):
        self.p.draw_line(self._pt(a), self._pt(b), **kw)

    def draw_bezier(self, a, b, c, d, **kw):
        self.p.draw_bezier(self._pt(a), self._pt(b), self._pt(c), self._pt(d), **kw)

    def insert_text(self, a, t, **kw):
        self.p.insert_text(self._pt(a), t, **kw)


def _make_pdf(path, hatch=True, finish_sheet=False):
    """Page 1: the plan (hatched unless hatch=False). finish_sheet: page 2 is the finish plan, the same building drawn
    40 pt right and 30 pt down with the floor patterns, page 1 left without them."""
    doc = fitz.Document()
    _draw(doc.new_page(width=W, height=H), hatch and not finish_sheet)
    if finish_sheet:
        _draw(_Shifted(doc.new_page(width=W, height=H), 40, 30), True)
    doc.save(path)


def _draw(p, hatch):
    # exterior walls 8 in (12 pt): interior faces x 112..688, y 112..488; the south wall has a 4 ft window
    _wall(p, (100, 100, 700, 112))
    _wall(p, (100, 112, 112, 488))
    _wall(p, (688, 112, 700, 488))
    _wall(p, (100, 488, WINDOW[0], 500))
    _wall(p, (WINDOW[1], 488, 700, 500))
    for y in (490, 494, 498):           # glazing and sill lines across the window
        p.draw_line((WINDOW[0], y), (WINDOW[1], y), width=THIN)
    # kitchen partitions 5 in (7.5 pt) with a 3 ft door; the door leaf open into the kitchen, its swing a quarter circle
    _wall(p, (112, 300, DOOR[0], 307.5))
    _wall(p, (DOOR[1], 300, 457.5, 307.5))
    _wall(p, (450, 112, 457.5, 300))
    p.draw_rect((DOOR[1] - 1.5, 246, DOOR[1], 300), width=0.5)          # the leaf, open
    k = 0.5523 * 54
    p.draw_bezier((DOOR[1], 246), (DOOR[1] - k, 246), (DOOR[0], 300 - k), (DOOR[0], 300), width=HAIR)
    # a storage area behind a cased opening: a stub from the east wall, a dashed header line across the gap
    _wall(p, (STUB_END, 200, 688, 207.5))
    p.draw_line((PART_X, 203.75), (STUB_END, 203.75), width=HAIR, dashes=(4, 3))
    # casework against the south wall (a counter, never a cut) and an isolated column (wrapped)
    p.draw_rect((550, 440, 650, 488), width=PEN)
    p.draw_line((550, 446), (650, 446), width=PEN)
    p.draw_rect(COLUMN, width=WALL, color=(0, 0, 0), fill=(0, 0, 0))
    if hatch:
        _grid(p, (112, 307.5, 400, 488), 36, 0.45)                      # pattern A: 2 ft grid, darker
        _grid(p, (400, 307.5, 688, 488), 18, 0.8, diag=True)            # pattern B: 1 ft grid + diagonal, lighter
        _grid(p, (457.5, 207.5, 688, 307.5), 18, 0.8, diag=True)
    p.insert_text((250, 400), "DINING", fontsize=8)
    p.insert_text((250, 200), "KITCHEN", fontsize=8)
    p.insert_text((560, 150), "STORAGE", fontsize=8)


def _dining():
    """The expected open area: the dining L, the cased opening and the door closed on their centerlines, the column out."""
    g = unary_union([box(112, 307.5, 688, 488), box(PART_X, 207.5, 688, 307.5), box(PART_X, 203.75, STUB_END, 207.5),
                     box(DOOR[0], 303.75, DOOR[1], 307.5)])
    return g.difference(box(*COLUMN))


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
        "sheets": [{"sheet_id": SHEET, "units_per_px": UPP}],
        "conditions": [{"id": "c1", "finish_tag": "FT-1"}, {"id": "c2", "finish_tag": "FT-2"}], "shapes": []}))
    open_area._sheet.cache_clear()
    c = TestClient(main.app)
    c.cookies.clear()
    return c, tmp_path


def _poly(r):
    return Polygon([(x * W, y * H) for x, y in r["verts_norm"]], [[(x * W, y * H) for x, y in h] for h in r["holes_norm"]])


def test_open_area_sits_on_the_faces_doors_on_the_centerline_window_straight(ws):
    _, tmp = ws
    r = open_area.trace(tmp / "p1" / "source" / SHEET, SHEET, FPP, label="DINING")
    assert r["status"] == "ok", r
    got, want = _poly(r), _dining()
    assert abs(got.area - want.area) / want.area < 0.01, (got.area * FPP * FPP, want.area * FPP * FPP)
    assert got.symmetric_difference(want).area * FPP * FPP < 3.0
    kinds = {c["kind"] for c in r["openings_crossed"]}
    assert {"door", "cased_opening"} <= kinds
    assert r["holes_sf"] and abs(r["holes_sf"][0] - 24 * 24 * FPP * FPP) < 0.2       # the column is wrapped
    assert "DINING" in r["labels_inside"] and "KITCHEN" not in r["labels_inside"]
    assert r["side_lf_by_source"].get("window", 0) >= 3.5                           # straight along the face
    assert not r["closed_without_line"]


def test_kitchen_and_storage_are_their_own_areas(ws):
    _, tmp = ws
    src = tmp / "p1" / "source" / SHEET
    k = open_area.trace(src, SHEET, FPP, label="KITCHEN")
    s = open_area.trace(src, SHEET, FPP, label="STORAGE")
    assert k["status"] == s["status"] == "ok"
    assert abs(k["sf"] - (338 * 188 + 54 * 3.75) * FPP * FPP) < 1.0                 # its side of the door's centerline
    assert abs(s["sf"] - ((688 - PART_X) * (203.75 - 112) + (688 - STUB_END) * 0) * FPP * FPP) < 1.5


def test_split_by_hatch_cuts_where_the_pattern_changes(ws):
    _, tmp = ws
    src = tmp / "p1" / "source" / SHEET
    r = open_area.trace(src, SHEET, FPP, label="DINING")
    sp = open_area.split(src, SHEET, FPP, verts_norm=r["verts_norm"], holes_norm=r["holes_norm"], by_hatch=True)
    assert sp["status"] == "ok", sp
    by = {}
    for pc in sp["pieces"]:
        by[pc["pattern"]] = by.get(pc["pattern"], 0) + pc["sf"]
    a = (box(112, 307.5, 400, 488).area - 24 * 24) * FPP * FPP
    assert len(by) == 2
    small, big = sorted(by.values())
    assert abs(small - a) / a < 0.03, (small, a)
    assert abs(small + big - r["sf"]) < 0.5


def test_split_along_a_given_line_and_exclude_a_room(ws):
    _, tmp = ws
    src = tmp / "p1" / "source" / SHEET
    r = open_area.trace(src, SHEET, FPP, label="DINING")
    cut = [[[400 / W, 300 / H], [400 / W, 500 / H]]]
    sp = open_area.split(src, SHEET, FPP, verts_norm=r["verts_norm"], holes_norm=r["holes_norm"], lines_norm=cut)
    assert sp["status"] == "ok" and len(sp["pieces"]) == 2
    assert abs(sum(p["sf"] for p in sp["pieces"]) - r["sf"]) < 0.5
    # no wall between the storage and the dining once the header line is gone: the excluded room is closed off by the
    # caller's boundary, never silently kept
    e = open_area.trace(src, SHEET, FPP, label="DINING", exclude_labels=["KITCHEN"])
    assert e["status"] == "ok" and abs(e["sf"] - r["sf"]) < 0.5          # the kitchen is behind a wall already


def test_an_area_with_no_closing_wall_says_so_and_takes_a_boundary(tmp_path):
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    _wall(p, (100, 100, 700, 112))
    _wall(p, (100, 112, 112, 488))
    _wall(p, (688, 112, 700, 488))          # no south wall: an open front
    path = tmp_path / SHEET
    doc.save(path)
    open_area._sheet.cache_clear()
    r = open_area.trace(path, SHEET, FPP, seed_norm=[0.5, 0.5])
    assert r["status"] == "escaped"
    r = open_area.trace(path, SHEET, FPP, seed_norm=[0.5, 0.5], boundaries_norm=[[[100 / W, 488 / H], [700 / W, 488 / H]]])
    assert r["status"] == "ok" and abs(r["sf"] - 576 * 376 * FPP * FPP) < 1.0
    assert r["side_lf_by_source"]["boundary"] == pytest.approx(576 * FPP, abs=0.2)


def test_route_reads_then_proposes_pieces_under_their_conditions(ws):
    c, tmp = ws
    body = {"sheet_id": SHEET, "label": "DINING", "split_by_hatch": True}
    r = c.post("/api/projects/p1/canvas/trace-open-area", headers=HDR, json=body)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["status"] == "ok" and j["area"]["anchor"]["corners_ok"] is True
    assert len(j["patterns"]) == 2 and "propose" in j["next"].lower() and "never call it guesswork" in j["next"]
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    assert doc["shapes"] == []                                    # reading writes nothing
    a, b = sorted(j["patterns"], key=lambda x: x["sf"])
    r = c.post("/api/projects/p1/canvas/trace-open-area", headers=HDR, json={
        **body, "propose": True, "assign": [{"pattern": a["pattern"], "condition_id": "c1", "label": "DINING - FT-1"},
                                            {"pattern": b["pattern"], "condition_id": "c2", "label": "SERVICE - FT-2"}]})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["proposed"] >= 2 and j["status"] == "done"
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    rows = doc["shapes"]
    assert {s["condition_id"] for s in rows} == {"c1", "c2"}
    assert all(s["origin"]["reviewed"] is False and "open_area" in s["origin"] for s in rows)
    assert any(s["measure_role"] == "deduct" for s in rows)      # the column, under the piece that holds it


def test_route_refusals_and_tool_wiring(ws):
    c, _ = ws
    assert c.post("/api/projects/p1/canvas/trace-open-area", json={"sheet_id": SHEET, "label": "DINING"}).status_code in (401, 403)
    assert c.post("/api/projects/p1/canvas/trace-open-area", headers=HDR, json={"sheet_id": SHEET}).status_code == 422
    assert c.post("/api/projects/p1/canvas/trace-open-area", headers=HDR,
                  json={"sheet_id": SHEET, "seed_norm": [2, 0]}).status_code == 422
    r = c.post("/api/projects/p1/canvas/trace-open-area", headers=HDR, json={"sheet_id": SHEET, "label": "NOWHERE"})
    assert r.status_code == 200 and r.json()["status"] == "not_found" and "seed_norm" in r.json()["next"]
    spec = agent_tools.BY_NAME["trace_open_area"]
    assert spec["path"].endswith("/canvas/trace-open-area") and spec["kind"] == "pencil"
    assert "trace_open_area" in takeoff_methods.method("floor")["method"]


def test_split_by_the_finish_plan_on_another_sheet_and_an_existing_outline(tmp_path, monkeypatch):
    """Run C (2026-11-06): asked to split the FT-1 outline on the floor plan "along the finish line on A601", the
    assistant read only A601's text. The finish plan's GRAPHICS decide: the outline is laid on the finish plan by the walls
    both sheets draw and cut by its hatch."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    _make_pdf(src / SHEET, finish_sheet=True)
    open_area._sheet.cache_clear()
    r = open_area.trace(src / SHEET, SHEET, FPP, label="DINING")
    assert r["status"] == "ok"
    one = open_area.split(src / SHEET, SHEET, FPP, verts_norm=r["verts_norm"], holes_norm=r["holes_norm"], by_hatch=True)
    assert one["status"] == "no_pattern"                      # the floor plan draws no pattern: never a guessed split
    sp = open_area.split(src / SHEET, SHEET, FPP, verts_norm=r["verts_norm"], holes_norm=r["holes_norm"], by_hatch=True,
                         hatch_path=src / SHEET, hatch_sheet_id=f"{SHEET}#2")
    assert sp["status"] == "ok" and sp["registration"]["dx"] == 40 and sp["registration"]["dy"] == 30
    by = {}
    for pc in sp["pieces"]:
        by[pc["pattern"]] = by.get(pc["pattern"], 0) + pc["sf"]
    a = (box(112, 307.5, 400, 488).area - 24 * 24) * FPP * FPP
    assert len(by) == 2 and abs(min(by.values()) - a) / a < 0.03
    # the route splits a shape already on the canvas, and the reply says to withdraw it once the pieces land
    d = tmp_path / "p1" / "takeoff_canvas"
    d.mkdir(parents=True)
    (d / "annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": SHEET, "units_per_px": UPP}, {"sheet_id": f"{SHEET}#2", "units_per_px": UPP}],
        "conditions": [{"id": "c1", "finish_tag": "FT-1"}, {"id": "c2", "finish_tag": "FT-2"}],
        "shapes": [{"id": "big", "sheet_id": SHEET, "condition_id": "c1", "measure_role": "floor_area",
                    "verts_norm": r["verts_norm"], "origin": {"reviewed": False}}]}))
    c = TestClient(main.app)
    c.cookies.clear()
    j = c.post("/api/projects/p1/canvas/trace-open-area", headers=HDR, json={
        "sheet_id": SHEET, "outline_shape_id": "big", "split_by_hatch": True, "split_hatch_sheet_id": f"{SHEET}#2",
        "propose": True, "condition_id": "c2"}).json()
    assert j["status"] == "done" and j["proposed"] >= 2 and "withdraw_proposal" in j["next"]


def test_an_outline_already_on_the_sheet_is_not_proposed_again():
    """Bench 2026-11-07 (restaurant A110): room 106's trace returned room 103's outline, and nothing stopped a second
    proposal. A piece covering 90% of a floor shape already on the sheet (or of an earlier piece) is dropped with what it
    matched; its deducts go with it; the shape a call replaces never counts; a different room still lands."""
    import main
    sq = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.4], [0.1, 0.4]]
    other = [[0.5, 0.5], [0.8, 0.5], [0.8, 0.8], [0.5, 0.8]]
    ann = {"shapes": [{"id": "shp-103", "sheet_id": "a.pdf#1", "label": "103 DINING", "verts_norm": sq},
                      {"id": "shp-x", "sheet_id": "a.pdf#2", "label": "other sheet", "verts_norm": other}]}
    shapes = [{"sheet_id": "a.pdf#1", "measure_role": "floor_area", "label": "106", "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.39], [0.1, 0.4]]},
              {"sheet_id": "a.pdf#1", "measure_role": "deduct", "label": "106 - column/chase 1", "verts_norm": [[0.2, 0.2], [0.21, 0.2], [0.21, 0.21]]},
              {"sheet_id": "a.pdf#1", "measure_role": "floor_area", "label": "107", "verts_norm": other},
              {"sheet_id": "a.pdf#1", "measure_role": "floor_area", "label": "107 again", "verts_norm": other}]
    keep, dropped = main._open_area_duplicates(ann, shapes)
    assert [s["label"] for s in keep] == ["107"]
    assert dropped[0] == {"label": "106", "same_as": "shp-103", "same_as_label": "103 DINING"}
    assert dropped[1]["label"] == "107 again" and dropped[1]["same_as"] is None
    keep, dropped = main._open_area_duplicates(ann, shapes[:2], replaces="shp-103")
    assert [s["label"] for s in keep] == ["106", "106 - column/chase 1"] and not dropped


def test_a_tone_fill_behind_the_plan_is_not_a_wall(tmp_path):
    """A multifamily corridor finish plan (ruler 2026-11-07): the units are screened grey (a fill under the plan) and every trace came back
    on_wall. A fill's parts thicker than any wall are a tone; its thin parts, a filled column and a poché wall still bound."""
    assert open_area.thin_fill(box(0, 0, 360, 360), FPP).is_empty                       # 20 x 20 ft tone: gone
    wall = box(0, 0, 360, 9)                                                               # 6 in wall: kept whole
    assert open_area.thin_fill(wall, FPP).equals(wall)
    col = box(0, 0, 36, 36)                                                                # 2 x 2 ft column: kept
    assert open_area.thin_fill(col, FPP).equals(col)
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    p.draw_rect((90, 90, 710, 498), width=0, color=None, fill=(0.75, 0.75, 0.75))        # the tone, drawn first
    for r in ((100, 100, 700, 112), (100, 476, 700, 488), (100, 112, 112, 476), (688, 112, 700, 476)):
        _wall(p, r)
    path = tmp_path / SHEET
    doc.save(path)
    open_area._sheet.cache_clear()
    r = open_area.trace(path, SHEET, FPP, seed_norm=[0.5, 0.5])
    assert r["status"] == "ok" and abs(r["sf"] - 576 * 364 * FPP * FPP) < 2.0


def test_walls_are_read_once_per_sheet(ws, monkeypatch):
    _, tmp = ws
    src = tmp / "p1" / "source" / SHEET
    first = open_area.trace(src, SHEET, FPP, label="DINING")
    calls = []
    real = open_area._walls
    monkeypatch.setattr(open_area, "_walls", lambda *a, **k: calls.append(1) or real(*a, **k))
    again = open_area.trace(src, SHEET, FPP, label="DINING")
    assert calls == [] and again["sf"] == first["sf"] and again["sides"] == first["sides"]


def test_an_outline_that_takes_in_a_deck_is_flagged_and_never_proposed(tmp_path):
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    _wall(p, (100, 100, 700, 112))
    _wall(p, (100, 112, 112, 488))
    _wall(p, (688, 112, 700, 488))
    p.insert_text((380, 420), "DECK", fontsize=10)
    path = tmp_path / SHEET
    doc.save(path)
    open_area._sheet.cache_clear()
    r = open_area.trace(path, SHEET, FPP, seed_norm=[0.5, 0.5], boundaries_norm=[[[100 / W, 488 / H], [700 / W, 488 / H]]])
    assert r["status"] == "ok" and "DECK" in r["check"]


def test_escaped_and_on_wall_fall_back_to_room_by_room():
    for k in ("escaped", "on_wall", "check"):
        assert "propose_floor_from_walls" in main.OPEN_AREA_NEXT[k]
    assert "once" in main.OPEN_AREA_NEXT["escaped"] and "Never loop" in main.OPEN_AREA_NEXT["escaped"]
    assert "Do not give up" not in main.OPEN_AREA_NEXT["escaped"]
    m = takeoff_methods.method("floor")["method"]
    assert "helper, never the only path" in m and "one by one" in m


def _restroom(path, *, extension_line=True):
    """A 10 x 16 ft restroom at 1/4" (18 pt per ft) drawn like a CAD restroom plan: 6 in poché walls; a row of toilet
    stalls across the north end whose front is a 1 in filled partition bar (T-12) from the west wall to 2 ft short of the
    east wall; a dimension extension line run across the room 4 ft above the south wall (restroom plan 2026-11-07)."""
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    for r in ((100, 100, 289, 109), (100, 397, 289, 406), (100, 109, 109, 397), (280, 109, 289, 397)):
        p.draw_rect(r, width=WALL, color=(0, 0, 0), fill=(0, 0, 0))
    p.draw_rect((109, 190, 244, 191.5), width=WALL, color=(0, 0, 0), fill=(0, 0, 0))   # 1 in partition, 7.5 ft long
    p.draw_rect((200, 109, 201.5, 190), width=WALL, color=(0, 0, 0), fill=(0, 0, 0))   # stall divider, 4.5 ft
    if extension_line:
        p.draw_line((60, 325), (330, 325), width=HAIR)
    p.insert_text((150, 300), "WOMEN", fontsize=8)
    doc.save(path)
    open_area._sheet.cache_clear()


def test_toilet_partitions_are_not_walls_the_room_runs_under_them(tmp_path):
    """A restroom plan (2026-11-07): the 1 in T-12 partition bars are fills, and read as walls they shut the stall row out
    of the room (traced 104 SF of a 191 SF women's room). A filled bar thinner than any wall is a partition."""
    assert open_area.is_partition(box(0, 0, 135, 1.5), FPP)            # 1 in x 7.5 ft bar
    assert not open_area.is_partition(box(0, 0, 135, 9), FPP)          # 6 in wall
    assert not open_area.is_partition(box(0, 0, 18, 1.5), FPP)         # 1 ft jamb / mullion bit: still bounds
    path = tmp_path / SHEET
    _restroom(path)
    r = open_area.trace(path, SHEET, FPP, label="WOMEN")
    assert r["status"] == "ok" and abs(r["sf"] - 171 * 288 * FPP * FPP) < 2.0      # the whole room, stalls in


def test_a_wall_running_on_past_a_break_in_its_run_is_not_an_opening():
    """A stub's face line broken mid-length ends the reader's run there; the rest of the stub ahead is the wall itself, so
    the gap starts where the stub stops (restroom plan 2026-11-07: a 9 ft "cased opening" counted the stub's own 3.9 ft
    and its lines as a header, and cut the men's room off at its entry alcove)."""
    from shapely.geometry import LineString
    stub, far = box(-4, -4.5, 70, 4.5), box(160, -50, 170, 50)
    walls_g = unary_union([stub, far])
    ray = LineString([(1.5, 0), (400, 0)])
    assert open_area._first_gap(ray.intersection(walls_g), (0, 0), (1, 0), 4.5, walls_g, FPP) == (70.0, 160.0)
    jamb = box(-4, -4.5, 6, 4.5)                                       # a 6 in jamb piece is passed over, gap from the end
    walls_j = unary_union([jamb, far])
    assert open_area._first_gap(ray.intersection(walls_j), (0, 0), (1, 0), 4.5, walls_j, FPP) == (0.0, 160.0)


def test_room_check_flags_a_ring_on_a_partition_or_a_dimension_line(tmp_path):
    """The model's hand-written ring is read against the walls: a side on the partition or on a dimension line is not on a
    wall, and a ring the walls enclose clearly more than is short_of_walls with the walls' outline to revise to."""
    path = tmp_path / SHEET
    _restroom(path)
    nv = lambda pts: [[x / W, y / H] for x, y in pts]                  # noqa: E731
    short = open_area.room_check(path, SHEET, FPP, nv([(109, 191.5), (280, 191.5), (280, 325), (109, 325)]))
    assert {s["index"] for s in short["sides_not_on_walls"]} == {0, 2}   # the partition side and the dimension line
    assert short["short_of_walls"]["missing_sf"] > 60 and short["short_of_walls"]["walls_verts_norm"]
    whole = open_area.room_check(path, SHEET, FPP, nv([(109, 109), (280, 109), (280, 397), (109, 397)]))
    assert whole == {"sides_not_on_walls": []}


def test_propose_floor_from_walls_reports_a_ring_short_of_the_walls(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Rest"}))
    _restroom(src / SHEET)
    d = tmp_path / "p1" / "takeoff_canvas"
    d.mkdir(parents=True)
    (d / "annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1", "sheets": [{"sheet_id": SHEET, "units_per_px": UPP}],
        "conditions": [{"id": "c1", "finish_tag": "PTF-1"}], "shapes": []}))
    c = TestClient(main.app)
    c.cookies.clear()
    ring = [[109 / W, 191.5 / H], [280 / W, 191.5 / H], [280 / W, 325 / H], [109 / W, 325 / H]]
    r = c.post("/api/projects/p1/canvas/agent-shapes-from-walls", headers=HDR,
               json={"shapes": [{"sheet_id": SHEET, "condition_id": "c1", "verts_norm": ring, "label": "A103 WOMEN"}]})
    assert r.status_code == 200, r.text
    rep = r.json()["anchor"][0]
    assert rep["short_of_walls"]["walls_sf"] > rep["short_of_walls"]["ring_sf"] and "Never report" in rep["fix"]
    line = agent_tools.summarize("propose_floor_from_walls", {}, {"json": r.json()})
    assert "NOT on the walls: A103 WOMEN" in line


def test_a_sheet_with_no_walls_says_so_instead_of_failing(tmp_path):
    """A plan of plain lines (a roof plan, a scan's few strokes) has no wall barrier: the tiled wall index is empty and the
    trace says no_walls (the tiling once raised 'Clipping rectangle must be non-empty' there)."""
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    p.draw_line((100, 100), (700, 100), width=HAIR)
    path = tmp_path / SHEET
    doc.save(path)
    open_area._sheet.cache_clear()
    assert open_area.trace(path, SHEET, FPP, seed_norm=[0.5, 0.5])["status"] == "no_walls"
    assert open_area.room_check(path, SHEET, FPP, [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]) == {}


def test_a_turned_sheet_reads_in_the_visual_frame_without_pymupdf(tmp_path, monkeypatch):
    """open_area turned a rotated sheet's points with fitz.Point, so a trace on a turned sheet failed wherever PyMuPDF is
    not installed (the product reads PDFs through PDFium). The PDF boundary's own Point/Matrix turns them now."""
    import sys
    monkeypatch.setitem(sys.modules, "fitz", None)          # PyMuPDF absent: any import of it raises
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    _wall(p, (100, 100, 700, 107.5))
    p.insert_text((150, 200), "LOBBY", fontsize=10)
    p.set_rotation(90)
    path = tmp_path / SHEET
    doc.save(path)
    open_area._sheet.cache_clear()
    sh = open_area._sheet(str(path), 0, path.stat().st_mtime_ns, FPP)
    assert (sh["W"], sh["H"]) == (H, W)                     # the page as shown: turned a quarter
    (word,) = [w for w in sh["words"] if w[0] == "LOBBY"]
    assert 0 <= word[1] <= word[3] <= sh["W"] and 0 <= word[2] <= word[4] <= sh["H"]
