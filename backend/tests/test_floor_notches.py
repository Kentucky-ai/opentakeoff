"""floor_notches: fill the notches/holes the floor model cuts along hatch gaps (live 2026-10-18, Office AE-102)."""
import floor_notches as fn
from shapely.geometry import Polygon

FX = FY = 100.0


class L:     # a merged wall line as wall_boxes hands it over: c, lo, hi in normalized units
    def __init__(self, c, lo, hi):
        self.c, self.lo, self.hi = c / 100, lo / 100, hi / 100


def walls(*, v=(), h=()):
    return fn.WallIndex([L(*a) for a in v], [L(*a) for a in h], FX, FY)


ROOM_WALLS = dict(v=[(0, 0, 30), (40, 0, 30)], h=[(0, 0, 40), (30, 0, 40)])


def row(ext, holes=None, **kw):
    r = {"verts_norm": [[x / 100, y / 100] for x, y in ext], "index": kw.pop("index", 1), "area_sf_model": Polygon(ext).area}
    if holes:
        r["holes_norm"] = [[[x / 100, y / 100] for x, y in h] for h in holes]
    return r


def area(r):
    return Polygon([(x * 100, y * 100) for x, y in r["verts_norm"]],
                   [[(x * 100, y * 100) for x, y in h] for h in r.get("holes_norm") or []]).area


# the outline of a 40 x 30 ft room with a 1.5 x 4 ft slit cut in from the top wall (6 SF)
SLIT = [(0, 0), (10, 0), (10, 4), (11.5, 4), (11.5, 0), (40, 0), (40, 30), (0, 30)]


def test_a_slit_on_no_wall_is_filled():
    r = row(SLIT)
    rep = fn.fill_rows([r], walls(**ROOM_WALLS), FX, FY)
    assert abs(area(r) - 1200) < 0.01 and rep[0]["sf"] == 6.0 and "filled" in r["note"]
    assert abs(r["area_sf_model"] - 1200) < 0.01


def test_a_pocket_bounded_by_a_wall_stays():
    # the same cut, but a wall is drawn along its bottom edge (a real alcove)
    r = row(SLIT)
    fn.fill_rows([r], walls(v=ROOM_WALLS['v'], h=ROOM_WALLS['h'] + [(4, 10, 11.5)]), FX, FY)
    assert abs(area(r) - 1194) < 0.01


def test_never_fills_across_a_wall():
    # a wall line runs through the slit's mouth region
    r = row(SLIT)
    fn.fill_rows([r], walls(v=ROOM_WALLS['v'] + [(10.75, 0.5, 6)], h=ROOM_WALLS['h']), FX, FY)
    assert abs(area(r) - 1194) < 0.01


def test_never_fills_into_a_neighbouring_room():
    r = row(SLIT)
    neighbour = row([(10, 0), (11.5, 0), (11.5, 4), (10, 4)], index=2)
    fn.fill_rows([r, neighbour], walls(**ROOM_WALLS), FX, FY)
    assert abs(area(r) - 1194) < 0.01


def test_a_notch_over_the_size_bound_stays():
    big = [(0, 0), (10, 0), (10, 25), (12.5, 25), (12.5, 0), (40, 0), (40, 30), (0, 30)]    # 62 SF > MAX_NOTCH_SF
    r = row(big)
    fn.fill_rows([r], walls(**ROOM_WALLS), FX, FY)
    assert abs(area(r) - (1200 - 62.5)) < 0.01


def test_a_hole_on_no_wall_is_filled_and_a_wall_bounded_one_stays():
    hatch_gap = [(10, 10), (11, 10), (11, 14), (10, 14)]
    column = [(25, 10), (27, 10), (27, 12), (25, 12)]
    box = [(0, 0), (40, 0), (40, 30), (0, 30)]
    colwalls = dict(v=[(25, 10, 12), (27, 10, 12)], h=[(10, 25, 27), (12, 25, 27)])
    r = row(box, [hatch_gap, column])
    rep = fn.fill_rows([r], walls(v=ROOM_WALLS["v"] + colwalls["v"], h=ROOM_WALLS["h"] + colwalls["h"]), FX, FY)
    assert len(r["holes_norm"]) == 1 and abs(area(r) - (1200 - 4)) < 0.01 and rep[0]["filled"][0]["kind"] == "hole"


def test_a_room_with_no_notches_is_untouched():
    r = row([(0, 0), (40, 0), (40, 30), (0, 30)])
    before = dict(r)
    assert fn.fill_rows([r], walls(**ROOM_WALLS), FX, FY) == [] and r == before


def test_an_unreadable_sheet_leaves_rows_alone(tmp_path):
    r = row(SLIT)
    assert fn.fill_sheet_rows(tmp_path, "nope.pdf#1", [r], 0.11) == [] and abs(area(r) - 1194) < 0.01
