"""The wall-fills tier — the mechanism, on ink built by hand.

Each case is a claim about the painted-wall room ring: the ring sits on the
inner faces of the fills, a door is crossed on the wall centerline, a text
block and an arrowhead are not walls, a compound fill figure still paints every
loop, an undrawn open side leaks until a split line is stated, and casework
inside a stated rect is floor. Ink is in the `extract_sheet_ink` shape: page
fractions, one figure per subpath.
"""
import math

import pytest

pytest.importorskip("shapely")
import wall_fills  # noqa: E402

PAGE = (720.0, 480.0)          # points
FT_PER_PT = 0.1                # 1 pt = 0.1 ft → a 6 in wall is 5 pt


class Ink:
    """Build an ink payload figure by figure."""

    def __init__(self):
        self.segs, self.flags, self.widths, self.subpaths = [], [], [], []

    def figure(self, pts_pt, *, filled=False, width=0.0, closed=True, curve=False):
        W, H = PAGE
        i0 = len(self.flags)
        n = len(pts_pt)
        rng = range(n) if closed else range(n - 1)
        for k in rng:
            a, b = pts_pt[k], pts_pt[(k + 1) % n]
            self.segs += [a[0] / W, a[1] / H, b[0] / W, b[1] / H]
            self.flags.append((4 if filled else 0) | (1 if curve else 0))
            self.widths.append(0.0 if filled else width)
        xs = [p[0] / W for p in pts_pt]; ys = [p[1] / H for p in pts_pt]
        self.subpaths.append({"i0": i0, "i1": len(self.flags), "x0": min(xs), "y0": min(ys),
                              "x1": max(xs), "y1": max(ys), "closed": closed,
                              "filled": filled, "flags": 4 if filled else 0})
        return self

    def rect(self, x0, y0, x1, y1, **kw):
        return self.figure([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], **kw)

    def arc(self, cx, cy, r, a0_deg, a1_deg, n=12):
        pts = [(cx + r * math.cos(math.radians(a0_deg + (a1_deg - a0_deg) * k / n)),
                cy + r * math.sin(math.radians(a0_deg + (a1_deg - a0_deg) * k / n))) for k in range(n + 1)]
        return self.figure(pts, filled=False, width=0.3, closed=False, curve=True)

    def payload(self):
        return {"page_pt": list(PAGE), "segs": self.segs, "flags": self.flags,
                "widths": self.widths, "subpaths": self.subpaths, "texts": []}


def norm(x_pt, y_pt):
    return [x_pt / PAGE[0], y_pt / PAGE[1]]


def _room_with_door(ink, x0=100, y0=100, x1=300, y1=250, t=5, door=(180, 210)):
    """A rectangular room of four wall fills, thickness t, with a doorway in the
    TOP wall from door[0] to door[1] and its swing drawn inside the room:
    hinge at (door[0], y0), strike at (door[1], y0)."""
    ink.rect(x0 - t, y0 - t, x1 + t, y0, filled=True)        # top wall (outer y0-t .. face y0)...
    # ...split around the door so the opening is real
    ink.subpaths.pop(); ink.segs = ink.segs[:-16]; ink.flags = ink.flags[:-4]; ink.widths = ink.widths[:-4]
    ink.rect(x0 - t, y0 - t, door[0], y0, filled=True)
    ink.rect(door[1], y0 - t, x1 + t, y0, filled=True)
    ink.rect(x0 - t, y1, x1 + t, y1 + t, filled=True)        # bottom
    ink.rect(x0 - t, y0, x0, y1, filled=True)                # left
    ink.rect(x1, y0, x1 + t, y1, filled=True)                # right
    w = door[1] - door[0]
    ink.arc(door[0], y0, w, 0, 90)                            # swing: hinge at (door[0], y0), strike at (door[1], y0), leaf tip below
    return ink


def test_ring_sits_on_the_inner_faces_and_crosses_the_door_on_the_centerline():
    ink = _room_with_door(Ink())
    fs = wall_fills.build(ink.payload(), FT_PER_PT)
    assert fs.meta["doors"] == 1, fs.meta
    res = fs.trace(norm(200, 180))
    assert res["status"] == "ok", res
    xs = [p[0] * PAGE[0] for p in res["verts_norm"]]
    ys = [p[1] * PAGE[1] for p in res["verts_norm"]]
    # the four faces, to within the barrier pad
    assert abs(min(xs) - 100) < 0.5 and abs(max(xs) - 300) < 0.5
    assert abs(max(ys) - 250) < 0.5
    # the door notch: the ring climbs into the opening up to the wall centerline (y0 - t/2 = 97.5)
    assert abs(min(ys) - 97.5) < 0.6, min(ys)
    # quantities: 200 x 150 pt = 20 x 15 ft = 300 SF, plus the notch (3 ft x 0.25 ft)
    assert abs(res["area_sf"] - (300 + 3 * 0.25)) < 1.0, res["area_sf"]
    assert res["doors_crossed"] == 1
    door = [e for e in res["open_edges"] if e["kind"] == "door"]
    assert len(door) == 1 and abs(door[0]["width_ft"] - 3.0) < 0.05     # the door's own width, not the padded edge


def test_two_rooms_sharing_a_door_share_the_centerline_segment():
    ink = _room_with_door(Ink())
    # a second room ABOVE the wall (y 20..95), sharing the top wall's doorway
    ink.rect(95, 15, 305, 20, filled=True)
    ink.rect(95, 20, 100, 95, filled=True)
    ink.rect(300, 20, 305, 95, filled=True)
    fs = wall_fills.build(ink.payload(), FT_PER_PT)
    a = fs.trace(norm(200, 180)); b = fs.trace(norm(200, 60))
    assert a["status"] == "ok" and b["status"] == "ok"
    ya = [p[1] * PAGE[1] for p in a["verts_norm"]]; yb = [p[1] * PAGE[1] for p in b["verts_norm"]]
    assert abs(min(ya) - 97.5) < 0.6 and abs(max(yb) - 97.5) < 0.6      # both stop on the centerline


def test_a_text_block_and_an_arrowhead_are_not_walls():
    ink = _room_with_door(Ink())
    ink.rect(150, 150, 250, 165, filled=True)                          # a printed label block, 1.5 ft tall
    ink.figure([(120, 200), (128, 196), (128, 204)], filled=True)      # a leader arrowhead
    fs = wall_fills.build(ink.payload(), FT_PER_PT)
    assert fs.meta["dropped"]["text"] == 1 and fs.meta["dropped"]["arrow"] == 1
    res = fs.trace(norm(200, 180))
    assert res["status"] == "ok" and abs(res["area_sf"] - 300.75) < 1.0 and not res["holes_norm"]


def test_a_compound_fill_figure_paints_every_loop():
    """Two wall pieces drawn as ONE path (a jamb block and a wall run): the ring
    self-touches, buffer(0) would keep only the odd-even remainder, and the room
    would leak through the piece that vanished."""
    ink = Ink()
    ink.rect(95, 95, 305, 100, filled=True)      # top
    ink.rect(95, 250, 305, 255, filled=True)     # bottom
    ink.rect(95, 100, 100, 250, filled=True)     # left
    # right wall as a compound path: lower piece then upper piece in one figure
    ink.figure([(300, 175), (305, 175), (305, 250), (300, 250), (300, 175),
                (300, 100), (305, 100), (305, 175), (300, 175)], filled=True)
    fs = wall_fills.build(ink.payload(), FT_PER_PT)
    res = fs.trace(norm(200, 180))
    assert res["status"] == "ok", res
    assert abs(res["area_sf"] - 300.0) < 0.6, res["area_sf"]


def test_an_undrawn_open_side_leaks_until_a_split_is_stated():
    ink = Ink()
    ink.rect(95, 95, 305, 100, filled=True)      # top
    ink.rect(95, 250, 305, 255, filled=True)     # bottom
    ink.rect(95, 100, 100, 250, filled=True)     # left; NO right wall — opens onto a big hall
    ink.rect(600, 95, 605, 255, filled=True)     # the hall's far wall
    ink.rect(95, 95, 605, 100, filled=True)
    ink.rect(95, 250, 605, 255, filled=True)
    fs = wall_fills.build(ink.payload(), FT_PER_PT)
    merged = fs.trace(norm(200, 180))
    assert merged["status"] == "ok" and merged["area_sf"] > 700       # room + hall as one space
    fs2 = wall_fills.build(ink.payload(), FT_PER_PT, splits=[[norm(300, 100), norm(300, 250)]])
    room = fs2.trace(norm(200, 180))
    assert room["status"] == "ok" and abs(room["area_sf"] - 300.0) < 1.5, room["area_sf"]
    # the split side is the room's open edge (in pieces where the barrier thickens at the walls)
    assert abs(sum(e["lf"] for e in room["open_edges"] if e["kind"] == "open") - 15.0) < 0.8


def test_a_heavy_line_is_a_finish_split_but_a_hairline_is_not():
    ink = Ink()
    ink.rect(95, 95, 305, 100, filled=True); ink.rect(95, 250, 305, 255, filled=True)
    ink.rect(95, 100, 100, 250, filled=True); ink.rect(300, 100, 305, 250, filled=True)
    ink.figure([(200, 100), (200, 250)], filled=False, width=0.3, closed=False)     # a hairline (hatch, leader)
    fs = wall_fills.build(ink.payload(), FT_PER_PT)
    assert abs(fs.trace(norm(150, 180))["area_sf"] - 300.0) < 0.6
    ink.figure([(200, 100), (200, 250)], filled=False, width=1.3, closed=False)     # a heavy finish-change line
    fs = wall_fills.build(ink.payload(), FT_PER_PT)
    assert abs(fs.trace(norm(150, 180))["area_sf"] - 150.0) < 1.0


def test_casework_inside_a_stated_rect_is_floor():
    ink = _room_with_door(Ink())
    ink.rect(100, 200, 110, 250, filled=True)     # a 1-ft-deep counter run along the left wall, wall-thin
    fs = wall_fills.build(ink.payload(), FT_PER_PT)
    assert fs.trace(norm(200, 180))["area_sf"] < 297                # the counter run is carved out...
    fs = wall_fills.build(ink.payload(), FT_PER_PT, excludes=[[*norm(100, 100), *norm(300, 250)]])
    assert fs.meta["dropped"]["casework"] == 1
    assert abs(fs.trace(norm(200, 180))["area_sf"] - 300.75) < 1.0  # ...and runs under it once stated


def test_a_seed_on_a_wall_says_so():
    ink = _room_with_door(Ink())
    fs = wall_fills.build(ink.payload(), FT_PER_PT)
    res = fs.trace(norm(97, 180))
    assert res["status"] == "tiny" and "move it" in res["reason"]


def test_needs_a_scale():
    with pytest.raises(ValueError):
        wall_fills.build(Ink().payload(), 0)


@pytest.mark.parametrize("paint, visible", [
    ({"fill_rgb":[1,1,1], "fill_opacity":1}, False),
    ({"fill_rgb":[0,0,0], "fill_opacity":0}, False),
    ({"fill_rgb":[0,0,0], "fill_opacity":1}, True),
    ({"fill_rgb":[.5,.5,.5], "fill_opacity":.5}, True),
    ({"fill_rgb":[.96,.96,.96], "fill_opacity":.05}, True),
    ({}, True),
])
def test_white_masks_and_transparent_fills_are_not_wall_evidence(paint, visible):
    from wall_fills import has_visible_fill
    assert has_visible_fill({"filled":True, **paint}) is visible
