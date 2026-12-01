"""Base never runs along a storefront, a window wall or glazing (glazing.py; live 2026-10-18, Multi-Trade A1.1: the lobby's
vinyl base came out 55.7 LF against the human takeoff's 26.77).

The line patterns below are the ones measured across the real walls of Multi-Trade A1.1 and Set G A130 (offsets in
feet out from the room's edge, stroke widths in points); a stub Reader carries them so the classification is pinned
without a plan PDF. Pinned here:
- a storefront (frame faces with a glass line between, real strokes, nothing built) is glass;
- a partition whose faces are drawn doubled is a wall, hatched or not, whatever sits between;
- a hairline pair is the back of a counter only with the counter's front in front of it; otherwise it stays base;
- a door in a storefront is glass, a short glass reading is not;
- a storefront read from its inside face (a lone sill line, then the frame 0.27 ft behind, Office A801) is still glass;
  a partition whose near face is drawn doubled is not (Set G A130);
- a piece of base left alone between two cuts, shorter than MIN_RUN_FT, is dropped;
- derive_base cuts what glazing finds and says so on each run; glazing:false keeps the old runs;
- rejecting a pencil room withdraws the base and transition runs derived from it.
"""
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Polygon

import config
import glazing
import main
import store


def _reader(walls, room=((0, 0), (20, 0), (20, 10), (0, 10)), wall_w=0.72, sf_tags=((21.5, 5.0),)):
    """A Reader over hand-placed lines: `walls` = [(x0, y0, x1, y1, width, flags)] in feet; `sf_tags`: where a storefront
    tag ("SF 2") is printed (feet)."""
    r = glazing.Reader.__new__(glazing.Reader)
    r._sf_pts = np.array(sf_tags, dtype=float).reshape(-1, 2)
    r.fx = r.fy = 1.0
    segs = np.array([w[:4] for w in walls], dtype=float)
    r.segs, r.widths, r.flags = segs, np.array([w[4] for w in walls]), np.array([w[5] for w in walls], dtype=int)
    d = segs[:, 2:] - segs[:, :2]
    r.len = np.hypot(d[:, 0], d[:, 1])
    r.dir = d / r.len[:, None]
    r.wall_w, r.room = wall_w, Polygon(room)
    r.white = np.array([len(w) > 6 and w[6] for w in walls], dtype=bool)      # a 7th field True: a white mask stroke
    return r


def _east(offsets, widths, y0=0.0, y1=10.0, extra=(), mullions=False):
    """Lines parallel to the room's east edge (x = 20), `offsets` feet out from it; mullions=True adds the frame's short
    cross strokes every 4 ft."""
    out = [(20 + o, y0, 20 + o, y1, w, 0) for o, w in zip(offsets, widths)] + list(extra)
    if mullions:
        y = y0
        while y <= y1:
            out.append((20 + offsets[0], y, 20 + offsets[-1], y, 0.72, 0))
            y += 4.0
    return out


def test_a_storefront_reads_as_glass_and_a_doubled_face_partition_as_wall():
    store_front = _reader(_east([0.0, 0.195, 0.381], [0.72, 0.72, 0.72], mullions=True))
    assert store_front.what((20, 5), (0, 1)) == "glass"
    # the same three lines with no mullion across them: finish layers, not a frame
    assert _reader(_east([0.0, 0.195, 0.381], [0.72, 0.72, 0.72])).what((20, 5), (0, 1)) == "wall"
    # Office A801's office fronts: faces drawn as thin filled strips, two pane lines between
    office_front = _reader(_east([0.015, 0.068, 0.255, 0.308, 0.368, 0.422], [0.24] * 6, mullions=True,
                                 extra=[(20 + o, 0, 20 + o, 10, 0.0, glazing.SEG_FILLONLY) for o in (0.015, 0.068, 0.368, 0.422)]),
                           wall_w=0.24)
    assert office_front.what((20, 5), (0, 1)) == "glass"
    # Set G A130: finish layers on a filled wall, and an exterior wall with hatched insulation right behind
    layers = _east([-0.002, 0.051, 0.104], [0.36, 0.24, 0.36], mullions=True,
                   extra=[(20.104, -50, 20.104, 60, 0.0, glazing.SEG_FILLONLY), (20.611, -50, 20.611, 60, 0.0, glazing.SEG_FILLONLY),
                          (20.104, 60, 20.611, 60, 0.0, glazing.SEG_FILLONLY), (20.104, -50, 20.611, -50, 0.0, glazing.SEG_FILLONLY)])
    assert _reader(layers).what((20, 5), (0, 1)) == "wall"
    insulated = _east([0.029, 0.086, 0.246], [0.48, 0.36, 0.48], mullions=True, extra=[(20.45, 4.8, 20.75, 5.1, 0.24, 0)])
    assert _reader(insulated).what((20, 5), (0, 1)) == "wall"
    partition = _reader(_east([0.0, 0.052, 0.264, 0.352, 0.405], [0.72, 0.96, 0.24, 0.96, 0.72]))   # PF A130, a fixture inside
    assert partition.what((20, 5), (0, 1)) == "wall"
    hatched = _reader(_east([0.0, 0.052, 0.352, 0.405], [0.72, 0.96, 0.96, 0.72],
                            extra=[(20.06, 4.9, 20.34, 5.2, 0.24, 0)]))
    assert hatched.what((20, 5), (0, 1)) == "wall"
    poche = _reader(_east([0.0, 0.19, 0.38], [0.72, 0.72, 0.72], mullions=True,
                          extra=[(20.1, 0, 20.1, 10, 0.0, glazing.SEG_FILLONLY)]))
    assert poche.what((20, 5), (0, 1)) == "wall"


def test_the_back_of_a_counter_carries_no_base_but_the_same_lines_on_open_floor_do():
    knee = _east([0.0, 0.406], [0.24, 0.24], extra=[(0, 0, 20, 0, 0.72, 0), (0, 10, 20, 10, 0.72, 0)])
    assert _reader(knee).what((20, 5), (0, 1)) == "wall"
    counter_front = [(16.6, 0, 16.6, 10, 0.24, 0)]                    # 3.4 ft into the room: Multi-Trade's service counter
    assert _reader(knee + counter_front).what((20, 5), (0, 1)) == "casework"


def test_split_run_cuts_the_storefront_bridges_its_door_and_keeps_short_readings():
    lines = (_east([0.0, 0.195, 0.381], [0.72] * 3, 0, 4, mullions=True) + _east([0.0, 0.195, 0.381], [0.72] * 3, 7, 10, mullions=True)
             + _east([0.0, 0.052, 0.352, 0.405], [0.72, 0.96, 0.96, 0.72], 10, 20))
    r = _reader(lines, room=((0, 0), (20, 0), (20, 20), (0, 20)))
    runs, found, where = glazing.split_run(r, [[20, 0], [20, 20]])
    assert found["glass"] == pytest.approx(10.0, abs=0.6)               # 0-4 glass, 4-7 the door, 7-10 glass
    assert [round(glazing.run_lf(x, 1, 1), 1) for x in runs] == [pytest.approx(10.0, abs=0.6)]
    assert where[0]["kind"] == "glass" and where[0]["cut"] is True
    short = _reader(_east([0.0, 0.195, 0.381], [0.72] * 3, 0, 1.0, mullions=True) + _east([0.0, 0.052, 0.352, 0.405], [0.72] * 4, 1.0, 10))
    runs, found, _ = glazing.split_run(short, [[20, 0], [20, 10]])
    assert found["glass"] == 0.0 and round(glazing.run_lf(runs[0], 1, 1), 1) == 10.0


# ── derive_base cuts it; a rejected room takes its derived runs ──────────────

TOKEN = "glazing-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
PENCIL = {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False}
RING = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]]


@pytest.fixture
def ws(tmp_path, monkeypatch):
    import pdf_fixtures as fitz
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1" / "source").mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Glass"}))
    doc = fitz.open()
    doc.new_page(width=200, height=100)
    doc.save(tmp_path / "p1" / "source" / "plan.pdf")
    doc.close()
    ann = {"schema": "spline.takeoff_canvas.v1", "project_id": "p1", "rev": 1,
           "sheets": [{"sheet_id": "plan.pdf", "units_per_px": 0.05}],
           "conditions": [{"id": "cf", "finish_tag": "T-M2"}, {"id": "cb", "finish_tag": "B-M2", "flooring_type": "base"},
                          {"id": "ct", "finish_tag": "FLOOR TRANSITION"}],
           "shapes": [{"id": "lobby", "sheet_id": "plan.pdf", "condition_id": "cf", "measure_role": "floor_area",
                       "verts_norm": RING, "origin": dict(PENCIL), "computed": {"perimeter_lf": 32.0}}]}
    (tmp_path / "p1" / "takeoff_canvas").mkdir()
    (tmp_path / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(ann))
    return tmp_path


class _GlassEast(glazing.Reader):
    """Everything along the east side of the test ring is storefront."""

    def __init__(self, source_dir, sheet_id, ring_norm, ft_per_pt):
        self.fx, self.fy = 200 * ft_per_pt, 100 * ft_per_pt

    def with_rooms(self, others):
        return self

    def what(self, p, u):
        return "glass" if abs(p[0] - 0.5 * self.fx) < 0.05 else "wall"


def test_derive_base_cuts_glazing_and_glazing_false_keeps_the_runs(ws, monkeypatch):
    monkeypatch.setattr(glazing, "Reader", _GlassEast)
    c = TestClient(main.app)
    c.cookies.clear()
    body = {"source_condition": "cf", "condition": "cb", "include_pencil": True}
    cut = c.post("/api/projects/p1/canvas/derive-base", json=body, headers=HDR).json()["rooms"][0]
    whole = c.post("/api/projects/p1/canvas/derive-base", json={**body, "glazing": False}, headers=HDR).json()["rooms"][0]
    assert whole["gross_lf"] == 32.0 and "glass_lf" not in whole
    assert cut["glass_lf"] == pytest.approx(4.0, abs=0.6) and cut["gross_lf"] == pytest.approx(20.0, abs=0.6)   # 24 LF ring, 4 LF of glass
    made = c.post("/api/projects/p1/canvas/derive-base", json={**body, "propose": True}, headers=HDR).json()
    runs = [s for s in main._read_annotations("p1")["shapes"] if s["id"] in made["shape_ids"]]
    assert runs and all(r["origin"]["derived"]["glass_lf"] == pytest.approx(4.0, abs=0.6) for r in runs)


def test_rejecting_a_pencil_room_withdraws_the_runs_derived_from_it(ws):
    doc = main._read_annotations("p1")
    base = {"id": "b1", "sheet_id": "plan.pdf", "condition_id": "cb", "measure_role": "linear", "verts_norm": RING,
            "origin": {**PENCIL, "derived": {"from_shape_id": "lobby"}}}
    trans = {"id": "t1", "sheet_id": "plan.pdf", "condition_id": "ct", "measure_role": "linear",
             "verts_norm": [[0.5, 0.1], [0.5, 0.5]], "origin": {**PENCIL, "derived": {"between_shape_ids": ["lobby", "x"]}}}
    kept = {"id": "b2", "sheet_id": "plan.pdf", "condition_id": "cb", "measure_role": "linear", "verts_norm": RING,
            "origin": {**PENCIL, "reviewed": True, "derived": {"from_shape_id": "lobby"}}}
    doc["shapes"] += [base, trans, kept]
    with main.project_write_lock("p1"), main._ANN_LOCK:
        rev = main._write_annotations("p1", doc)
    c = TestClient(main.app)                                         # the estimator's canvas: rejects the room
    sent = {**doc, "base_rev": rev, "shapes": [s for s in doc["shapes"] if s["id"] != "lobby"],
            "rejected_proposals": [{"shape_id": "lobby", "origin": dict(PENCIL), "rejected_ts": "2026-10-18T12:00:00Z",
                                    "reject_mode": "deleted_before_accept"}]}
    r = c.put("/api/projects/p1/canvas/annotations", json=sent)
    assert r.status_code == 200, r.text
    after = main._read_annotations("p1")
    assert {s["id"] for s in after["shapes"]} == {"b2"}                # a kept run stays: a human accepted it
    tombs = {t["shape_id"]: t for t in after["rejected_proposals"]}
    assert tombs["b1"]["reject_mode"] == tombs["t1"]["reject_mode"] == "withdrawn_by_agent"
    # a stale tab re-sending the withdrawn runs does not bring them back
    stale = {**after, "base_rev": after["rev"], "shapes": after["shapes"] + [base, trans]}
    assert c.put("/api/projects/p1/canvas/annotations", json=stale).status_code == 200
    assert {s["id"] for s in main._read_annotations("p1")["shapes"]} == {"b2"}


# ── open sides, slivers and doorways (Office A801's merged open area, 2026-10-18) ─────────────────────────────

def test_a_room_beside_another_with_no_wall_between_reads_open_and_a_partition_between_them_does_not():
    from shapely.prepared import prep
    lobby = Polygon([(20, 0), (40, 0), (40, 10), (20, 10)])             # the next room's floor starts right at the edge
    seal = _reader([(0, 0, 20, 0, 0.72, 0)])
    seal.neighbours = [prep(lobby)]
    assert seal.what((20, 5), (0, 1)) == "open"                          # a door seal or an inset border: no base
    partition = _reader(_east([-0.2, 0.2], [0.72, 0.72]))                 # rooms traced to the centreline of a partition
    partition.neighbours = [prep(lobby)]
    assert partition.what((20, 5), (0, 1)) == "wall"                     # its two faces stand between: base on both sides


def test_a_merged_area_running_through_a_wall_body_reads_sliver():
    r = _reader(_east([0.0, 0.4], [0.72, 0.72]), room=((0, 0), (30, 0), (30, 0.8), (20, 0.8), (20, 10), (0, 10)))
    r.core = r.room.buffer(-glazing.SLIVER_FT / 2, join_style=2).buffer(glazing.SLIVER_FT / 2, join_style=2)
    assert r.what((25, 0.8), (1, 0)) == "sliver"                         # the 0.8 ft strip running on over the wall
    assert r.what((10, 10), (1, 0)) != "sliver"


def test_a_doorway_with_its_swing_beside_it_reads_door():
    swing = [(20 + 3 * np.cos(t), 2 + 3 * np.sin(t), 20 + 3 * np.cos(t + 0.2), 2 + 3 * np.sin(t + 0.2), 0.24, glazing.SEG_CURVE)
             for t in np.arange(1.6, 3.1, 0.2)]
    assert _reader([(0, 0, 20, 0, 0.72, 0)] + swing).what((20, 3.5), (0, 1)) == "door"
    assert _reader([(0, 0, 20, 0, 0.72, 0)]).what((20, 3.5), (0, 1)) == "line"     # nothing behind at all: no wall


# ── the building envelope (Office A801, 2026-10-18: base on the outside of the lobby storefront, and across the ITM) ──

def test_an_edge_on_the_outer_face_of_an_exterior_wall_reads_outside():
    # the floor model's outline runs on the wall's OUTER face: both faces lie on the room's side of the edge, the outer
    # face drawn doubled (+0.10 ft), and nothing beyond it (Office A801's lobby storefront, outer face 0.0 / +0.10)
    wall = _east([-0.62, -0.32, 0.0, 0.10], [0.72, 0.72, 0.72, 0.72])
    assert _reader(wall).what((20, 5), (0, 1)) == "outside"
    # white mask strokes out there are not linework: still outside
    masked = wall + [(20 + o, 0, 20 + o, 10, 0.24, 0, True) for o in (0.35, 0.85)]
    assert _reader(masked).what((20, 5), (0, 1)) == "outside"
    # the ordinary case, the edge on the inner face with the wall out beyond it: a wall
    assert _reader(_east([0.0, 0.32, 0.62], [0.72, 0.72, 0.72])).what((20, 5), (0, 1)) == "wall"


def test_a_partition_whose_far_face_the_outline_rides_is_read_from_the_rooms_side():
    from shapely.prepared import prep
    office = prep(Polygon([(20.2, 0), (40, 0), (40, 10), (20.2, 10)]))           # another room's floor beyond the edge
    # Office A801: the open area's outline on the office side of a glass office front: no base on either side
    front = _reader(_east([-0.381, -0.195, 0.0], [0.72, 0.72, 0.72], mullions=True))
    front.neighbours = [office]
    assert front.what((20, 5), (0, 1)) == "glass"
    # a built partition with a room beyond keeps its base (its own face is a few inches back, the length is the same)
    wall = _reader(_east([-0.62, -0.32, 0.0, 0.10], [0.72, 0.72, 0.72, 0.72]))
    wall.neighbours = [office]
    assert wall.what((20, 5), (0, 1)) == "wall"
    # the same glass front with nothing beyond: the outside of an exterior storefront
    assert _reader(_east([-0.381, -0.195, 0.0], [0.72, 0.72, 0.72], mullions=True)).what((20, 5), (0, 1)) == "outside"


def test_an_outline_cutting_a_corner_across_a_wall_reads_line():
    # Office A801: the open area's ring cuts diagonally across the ITM's west wall; the wall's lines cross the edge at
    # 45 degrees and none runs along it
    across = [(19.5 + k * 0.3, 4, 21 + k * 0.3, 5.5, 0.72, 0) for k in range(3)]
    assert _reader(across).what((20, 5), (0, 1)) == "line"
    # a single light line with nothing behind it: a canopy or site line (the north strip of A801)
    assert _reader(_east([0.05], [0.4])).what((20, 5), (0, 1)) == "line"
    # the same light line with a wall behind it stays a wall
    assert _reader(_east([0.05, 0.6, 0.9], [0.24, 0.72, 0.72])).what((20, 5), (0, 1)) == "wall"


def test_a_box_past_the_extractors_segment_cap_is_read_again_in_quarters(monkeypatch):
    """Set G A130's gym: the concrete stipple filled the room's box past the 60,000-segment cap and hid the
    free-standing L wall, which then read as no wall at all."""
    import sheet_image
    calls = []

    def fake(source_dir, sheet_id, crop=None, include_luminance=False):
        calls.append(crop)
        x0, y0, x1, y1 = crop
        if x1 - x0 > 0.5:
            return {"segs": [[0, 0, 0.1, 0]], "flags": [0], "widths": [0.24], "lum": [0], "truncated": True}
        seg = [0.45, 0.2, 0.55, 0.2]                       # crosses the quarter line: comes back from two quarters
        hit = x0 <= 0.55 and x1 >= 0.45 and y0 <= 0.2 <= y1
        return {"segs": [seg] if hit else [], "flags": [0] if hit else [], "widths": [0.96] if hit else [],
                "lum": [0] if hit else [], "truncated": False}
    monkeypatch.setattr(sheet_image, "extract_sheet_vectors", fake)
    segs, flags, widths, white = glazing._segments(None, "s", (0.1, 0.1, 0.9, 0.9), 100.0, 100.0)
    assert len(calls) == 5 and len(segs) == 1 and widths.tolist() == [0.96] and not white.any()


def test_a_storefront_read_from_its_inside_face_is_still_glass():
    # Office A801's west storefront, from the floor outline on its inside face (live 2026-10-19)
    frame = _east([0.27, 0.35, 0.41], [0.24] * 3, mullions=True)               # mullions cross the frame only
    r = _reader(_east([0.0], [0.24]) + frame, wall_w=0.24)
    assert r.what((20, 5), (0, 1)) == "glass"
    # a partition with its near face drawn doubled is no sill line (Set G A130: 0.0 / 0.05 / 0.36 / 0.48)
    pf = _reader(_east([0.0, 0.05, 0.36, 0.48], [0.24] * 4, mullions=True), wall_w=0.24)
    assert pf.what((20, 5), (0, 1)) == "wall"


def test_a_piece_of_base_left_between_two_cuts_is_dropped_when_shorter_than_a_run():
    # glass from 0.5 ft to the end of the east edge: the half foot of wall left at the corner is no base run (live
    # 2026-10-19: Set R's 0.06 / 0.08 LF and Office' 0.5 LF corner bits)
    walls = _east([0.0, 0.195, 0.381], [0.72, 0.72, 0.72], y0=0.5, y1=10.0, mullions=True)
    runs, found, _ = glazing.split_run(_reader(walls), [[20, 0], [20, 10]])
    assert found["glass"] >= 9.0 and runs == []


# ── a storefront set into the wall's depth (Restaurant A110, 2026-10-20) ──

def _storefront_bays(y0, y1, bay=2.68, deep=(0.333, 0.607, 0.693, 0.753), widths=(0.24, 0.48, 0.48, 0.24), stop=True):
    """Bays along the east edge between y0 and y1, as Restaurant A110's north storefront SF 2 measures out from the dining
    room's edge: frame faces 0.333 / 0.753 ft, two glass lines 0.607 / 0.693, each bay's lines running mullion box to
    mullion box (boxes 0.21 ft wide, 0.72 pt). stop=False runs the same lines on through the boxes (wall layers)."""
    out, y = [], y0
    while True:                      # a box, then a bay up to the next box; the run ends on a box
        out += [(20 + deep[0], y, 20 + deep[-1], y, 0.72, 0), (20 + deep[0], y + 0.21, 20 + deep[-1], y + 0.21, 0.72, 0)]
        if y + 0.21 >= y1 - 0.21:
            break
        nxt = min(y + 0.21 + bay, y1 - 0.21)
        if stop:
            out += [(20 + o, y + 0.21, 20 + o, nxt, w, 0) for o, w in zip(deep, widths)]
        y = nxt
    if not stop:
        out += [(20 + o, y0, 20 + o, y1, w, 0) for o, w in zip(deep, widths)]
    return out


def test_a_storefront_set_into_the_wall_reads_glass_bay_by_bay():
    # live 2026-10-20, Restaurant A110: the dining room's north storefront SF 2 sits 0.33-0.75 ft out, behind a
    # light head line on the edge and a dashed one 0.05 ft out; the band read stopped at those two and called it wall
    head = [(20.0, 0, 20.0, 12, 0.24, 0)] + [(20.053, y, 20.053, y + 0.5, 0.24, 0) for y in np.arange(0, 12, 1.0)]
    bays = _storefront_bays(0, 12)
    assert _reader(head + bays, wall_w=0.48).what((20, 4.5), (0, 1)) == "glass"
    # the same lines running on through the boxes are a wall's layers with ticks in them, not a frame
    assert _reader(head + _storefront_bays(0, 12, stop=False), wall_w=0.48).what((20, 4.5), (0, 1)) == "wall"
    # a wall face as heavy as the sheet's walls between the room and the bay: the bay is not what the edge runs along
    assert _reader([(20.0, 0, 20.0, 12, 0.48, 0)] + bays, wall_w=0.48).what((20, 4.5), (0, 1)) == "wall"
    # a run of hatch across the bay: built
    hatch = [(20.35 + 0.0, y, 20.75, y + 0.4, 0.24, 0) for y in np.arange(3.2, 5.6, 0.3)]
    assert _reader(head + bays + hatch, wall_w=0.48).what((20, 4.5), (0, 1)) == "wall"
    # the storefront's tag drawn over the frame (Restaurant's SF 2 hexagon) crosses it with two edges: still glass
    tag = [(20.3, 4.0, 20.9, 4.35, 0.24, 0), (20.3, 5.0, 20.9, 4.65, 0.24, 0)]
    assert _reader(head + bays + tag, wall_w=0.48).what((20, 4.5), (0, 1)) == "glass"
    # one lone bay between the same two strokes with no box or next bay past them: a wall between two jambs
    lone = [(20.333, 3.0, 20.753, 3.0, 0.72, 0), (20.333, 5.6, 20.753, 5.6, 0.72, 0)] + [
        (20 + o, 3.0, 20 + o, 5.6, w, 0) for o, w in zip((0.333, 0.607, 0.693, 0.753), (0.24, 0.48, 0.48, 0.24))]
    assert _reader(head + lone, wall_w=0.48).what((20, 4.5), (0, 1)) == "wall"
    # the same mullioned bay with no storefront tag printed near it: a punched window with a sill, base runs on under it
    # (live 2026-10-20, Bank A-1.1 offices)
    assert _reader(head + bays, wall_w=0.48, sf_tags=()).what((20, 4.5), (0, 1)) == "wall"
    assert _reader(head + bays, wall_w=0.48, sf_tags=((60.0, 4.5),)).what((20, 4.5), (0, 1)) == "wall"


def test_split_run_cuts_the_storefront_bays_and_keeps_the_piers_between():
    # Restaurant A110's north wall: storefront 0-8.6 ft, a solid pier 8.6-16.6 ft (its faces 0.0 / 1.09 ft, heavy), more
    # storefront 16.6-24.6 ft
    head = [(20.0, 0, 20.0, 8.6, 0.24, 0), (20.0, 16.6, 20.0, 24.6, 0.24, 0)]
    pier = [(20.0, 8.6, 20.0, 16.6, 0.48, 0), (21.09, 8.6, 21.09, 16.6, 0.48, 0), (20.0, 8.6, 21.09, 8.6, 0.48, 0),
            (20.0, 16.6, 21.09, 16.6, 0.48, 0)]
    lines = head + _storefront_bays(0, 8.6) + pier + _storefront_bays(16.6, 24.6)
    r = _reader(lines, room=((0, 0), (20, 0), (20, 25), (0, 25)), wall_w=0.48, sf_tags=((21.5, 4.3), (21.5, 20.6)))
    runs, found, _ = glazing.split_run(r, [[20, 0], [20, 24.6]])
    assert found["glass"] == pytest.approx(16.6, abs=1.2)
    assert len(runs) == 1 and glazing.run_lf(runs[0], 1, 1) == pytest.approx(8.0, abs=1.2)


def test_the_segment_index_gives_every_probe_exactly_the_full_scan_answer():
    """Reader probes ask a spatial index for the segments near them (live 2026-10-21, Delta #5: ~1,900 probes per
    floor-model click each tested every segment of the room's crop). On a dense random sheet of walls, glass bands,
    hatch, poché, swings and white masks, every probe answers exactly as with the index off (the whole crop scanned)."""
    rng = np.random.default_rng(1021)
    walls = list(_east([0.0, 0.19, 0.38], [0.72, 0.35, 0.72], mullions=True))
    for _ in range(1500):
        x, y = rng.uniform(-5, 30), rng.uniform(-5, 15)
        if rng.random() < 0.5:                                   # axis-aligned lines, short and long
            L = rng.choice([0.2, 1.0, 4.0, 25.0])
            x1, y1 = (x + L, y) if rng.random() < 0.5 else (x, y + L)
        else:                                                    # hatch and odd angles
            a, L = rng.uniform(0, np.pi), rng.uniform(0.1, 3.0)
            x1, y1 = x + L * np.cos(a), y + L * np.sin(a)
        flags = int(rng.choice([0, 0, 0, glazing.SEG_CURVE, glazing.SEG_FILLONLY]))
        walls.append((x, y, x1, y1, float(rng.choice([0.25, 0.35, 0.72, 1.4])), flags, bool(rng.random() < 0.05)))
    indexed = _reader(walls)
    full = _reader(walls)
    full._near = lambda box: np.arange(len(full.segs))           # no index: every segment, as before
    ring = [(0, 0), (20, 0), (20, 10), (0, 10)]
    for t in range(400):
        i = t % 4
        p0, p1 = np.array(ring[i], float), np.array(ring[(i + 1) % 4], float)
        u = (p1 - p0) / np.hypot(*(p1 - p0))
        p = p0 + (p1 - p0) * rng.random()
        n = np.array([-u[1], u[0]])
        lo, hi = sorted(rng.uniform(-1.5, 1.5, 2))
        got = [(r.what(p, u), r._behind(p, u, n), r._behind(p, u, -n, plain=True), r._parallel_offsets(p, u, n, lo, hi),
                r._counter_in_front(p, u, n), r._swing_near(p), r._far_face(p, u, n), r._mullion_near(p, u, n, lo, hi),
                r._in_fill(p + n * 0.2, u)) for r in (indexed, full)]
        assert got[0] == got[1], (t, got)


def test_the_page_words_for_storefront_tags_are_read_once_per_page_file(monkeypatch, tmp_path):
    """Every room's Reader re-read the page's words (Delta #5: 61 text reads, 13 s of a 20 s click); now once per file."""
    import floor_model_check
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4 fictional")
    calls = []

    def words(source_dir, sheet_id):
        calls.append(sheet_id)
        return [{"text": "SF-2", "bbox": [0.5, 0.5, 0.52, 0.51]}, {"text": "OFFICE", "bbox": [0.1, 0.1, 0.2, 0.12]}]
    monkeypatch.setattr(floor_model_check, "native_words", words)
    glazing._TAG_CACHE.clear()
    for _ in range(5):
        pts = glazing._storefront_tags_norm(tmp_path, "a.pdf#1")
    assert calls == ["a.pdf#1"] and pts.tolist() == [[0.51, 0.505]]
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4 fictional, revised")        # a new upload of the file reads again
    glazing._storefront_tags_norm(tmp_path, "a.pdf#1")
    assert calls == ["a.pdf#1", "a.pdf#1"]


def test_a_sheet_with_no_storefront_tag_never_reads_the_type_elevations(monkeypatch, tmp_path):
    """Bench 2026-11-07: the type-elevation read opens every page of the set (4.4 s, ~1.4 GB on 56 pages); a sheet with
    no storefront tag of its own skips it."""
    import floor_model_check
    import glazing
    import sheet_image
    import storefront_sill
    calls = []
    monkeypatch.setattr(storefront_sill, "sills", lambda d: calls.append(d) or {"SF1": 1.6})
    monkeypatch.setattr(sheet_image, "sheet_page_pt", lambda d, s: (100.0, 100.0, 0))
    monkeypatch.setattr(floor_model_check, "native_words", lambda d, s: [{"text": "OFFICE", "bbox": [0.1, 0.1, 0.2, 0.12]}])
    glazing._RAISED_CACHE.clear()
    assert len(glazing._raised_tags_norm(tmp_path, "none.pdf#1")) == 0 and calls == []
    monkeypatch.setattr(floor_model_check, "native_words", lambda d, s: [{"text": "SF1", "bbox": [0.5, 0.5, 0.52, 0.51]}])
    glazing._RAISED_CACHE.clear()
    out = glazing._raised_tags_norm(tmp_path, "tags.pdf#1")
    assert calls and len(out) == 1
