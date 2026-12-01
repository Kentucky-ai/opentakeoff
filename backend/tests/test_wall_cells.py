"""Wall-following polygons — the mechanism, on linework built by hand.

Each case is a claim: the flood follows the walls, a doorway does not let it out,
and a genuine opening does.
"""
import wall_cells
from wall_boxes import Face


def _tiles(segs, widths, page=(720.0, 480.0), ft_per_pt=0.1):
    """One tile payload in the extract_sheet_vectors shape."""
    return [{"segs": segs, "widths": widths, "flags": [0] * len(widths),
             "page_pt": [page[0], page[1]], "ft_per_pt": ft_per_pt}]


def _rect_walls(x0, y0, x1, y1, w=1.2):
    """Four heavy strokes bounding a rectangle, in normalized coords."""
    segs = [x0, y0, x1, y0,   x1, y0, x1, y1,   x1, y1, x0, y1,   x0, y1, x0, y0]
    return segs, [w] * 4


def test_sealed_runs_closes_a_doorway_but_not_an_open_side():
    # one line with a 3 ft gap in the middle and a 20 ft gap after
    lines = [Face(0.5, 0.0, 0.10, True), Face(0.5, 0.13, 0.30, True),
             Face(0.5, 0.60, 0.80, True)]
    # door_max in the same (normalized) units as lo/hi: 0.05 seals the 0.03 gap
    runs = wall_cells._sealed_runs(lines, 0.5, tol=1e-6, door_max=0.05)
    assert runs == [(0.0, 0.30), (0.60, 0.80)]      # doorway closed, open side kept


def test_inside_len_measures_only_the_asked_for_span():
    runs = [(0.0, 0.25), (0.60, 1.00)]
    assert abs(wall_cells._inside_len(runs, 0.20, 0.70) - (0.05 + 0.10)) < 1e-9


def test_axis_snaps_in_normalized_units_not_feet():
    """The bug that collapsed a 144 ft sheet into a 5x6 grid: `snap` is a
    fraction of the sheet, never feet."""
    lines = [Face(0.10, 0, 1, True), Face(0.1001, 0, 1, True), Face(0.40, 0, 1, True)]
    xs = wall_cells._axis(lines, 0.0, 1.0, snap=0.001)
    assert xs == [0.10, 0.40]                       # the twin face collapses, 0.40 does not
    xs_fine = wall_cells._axis(lines, 0.0, 1.0, snap=1e-6)
    assert len(xs_fine) == 3


def test_contour_of_an_L_shape_has_six_corners():
    cells = {(0, 0), (1, 0), (0, 1)}
    xs = [0.0, 0.1, 0.2]
    ys = [0.0, 0.1, 0.2]
    ring = wall_cells._contour(cells, xs, ys)
    assert len(ring) == 6                           # an L, not a rectangle
    assert [0.2, 0.0] in ring and [0.0, 0.2] in ring


def test_contour_drops_collinear_vertices():
    cells = {(0, 0), (1, 0)}                        # one 2x1 block
    ring = wall_cells._contour(cells, [0.0, 0.1, 0.2], [0.0, 0.1])
    assert len(ring) == 4


def test_a_walled_room_traces_to_its_walls():
    segs, widths = _rect_walls(0.20, 0.20, 0.50, 0.50)
    res = wall_cells.trace_cells(_tiles(segs, widths), [0.35, 0.35])
    assert res["status"] == "ok"
    xs = [p[0] for p in res["verts_norm"]]
    ys = [p[1] for p in res["verts_norm"]]
    assert abs(min(xs) - 0.20) < 1e-6 and abs(max(xs) - 0.50) < 1e-6
    assert abs(min(ys) - 0.20) < 1e-6 and abs(max(ys) - 0.50) < 1e-6


def test_no_walls_is_a_refusal_not_a_guess():
    res = wall_cells.trace_cells(_tiles([], []), [0.5, 0.5])
    assert res["status"] != "ok"
