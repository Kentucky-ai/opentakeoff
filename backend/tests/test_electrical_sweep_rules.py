"""Symbol-sweep rules added on 2026-10-22 (Bank / USDA ARS / Reid Hall trials), on synthetic geometry only.

Each test pins one rule: a stroke longer than a symbol is not part of it, a plain circle is swept at 1:1 only, a
graphic scale bar and the sheet border hold no devices, each legend row learns its own legend-to-plan ratio, fixtures
drawn as plain rectangles are counted by their tags, and text symbols ("$3") are read from text runs.
"""
import math

import numpy as np

import electrical_symbols as es
import tagged_shapes


def _circle(cx, cy, r, n=16):
    pts = [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]
    return [[*pts[i], *pts[i + 1]] for i in range(n)]


def _box(x0, y0, x1, y1):
    return [[x0, y0, x1, y0], [x1, y0, x1, y1], [x1, y1, x0, y1], [x0, y1, x0, y0]]


def _cell_fill(x0, y0, x1, y1):
    """A filled box drawn as two triangles, the way USDA's scale bar is."""
    a = np.array([[x0, y0], [x1, y0], [x0, y1], [x0, y0]], dtype=np.float32)
    b = np.array([[x1, y0], [x0, y1], [x1, y1], [x1, y0]], dtype=np.float32)
    return ([a, b], 0)


def test_stroke_extent_chains_smooth_strokes_only():
    wall = [[0, 0, 40, 0], [40, 0, 80, 0], [80, 0, 120, 0]]       # one long stroke in three pieces
    ring = _circle(300, 300, 8)                                       # a symbol's circle: one stroke its own size
    corner = [[500, 0, 520, 0], [520, 0, 520, 20]]                    # a right-angle turn: two strokes
    ext = es.stroke_extent(np.array(wall + ring + corner, dtype=np.float32))
    assert all(abs(e - 120) < 1 for e in ext[:3])
    assert all(15 < e < 24 for e in ext[3:3 + len(ring)])
    assert all(e < 21 for e in ext[-2:])
    assert es.local_limit(20) < 120                                   # the wall can never be part of that symbol


def test_plain_circle_is_only_a_bare_ring():
    assert es.plain_circle(_circle(0, 0, 10))
    crossed = _circle(0, 0, 10) + [[-7, -7, 7, 7], [-7, 7, 7, -7]]    # an exit sign's circle-X
    assert not es.plain_circle(crossed)
    assert not es.plain_circle(_box(0, 0, 20, 10))


def test_plain_rectangle_includes_a_box_with_one_lamp_line():
    assert es.plain_rectangle(_box(0, 0, 40, 10))
    assert es.plain_rectangle(_box(0, 0, 40, 10) + [[0, 5, 40, 5]])
    assert not es.plain_rectangle(_box(0, 0, 40, 10) + [[0, 0, 40, 10]])   # a diagonal: a real glyph


def test_scale_bar_checker_is_excluded_and_a_row_of_fixtures_is_not():
    W, H = 1000.0, 800.0
    px = es.PX
    # a two-row checker of unequal cells, touching corner to corner, no readable label (drawn as glyph outlines)
    cells = [(100, 100, 115, 109), (130, 100, 166, 109), (115, 91, 130, 100), (166, 91, 202, 100)]
    ink = {"page_pt": (W, H), "fills": [_cell_fill(*[v * px for v in c]) for c in cells], "lines": []}
    bars = es.scale_bars(ink)
    assert len(bars) == 1
    b = bars[0]
    assert b[0] <= 100 / W <= 202 / W <= b[2] and b[1] <= 95 / H <= b[3]
    # filled emergency fixtures in a row, apart from each other: not a scale bar
    fixtures = [(100 + 60 * i, 400, 120 + 60 * i, 408) for i in range(5)]
    ink2 = {"page_pt": (W, H), "fills": [_cell_fill(*[v * px for v in c]) for c in fixtures], "lines": []}
    assert es.scale_bars(ink2) == []


def test_drawing_frame_is_the_innermost_border():
    W, H = 1000.0, 800.0
    px = es.PX
    border = _box(20 * px, 20 * px, 980 * px, 780 * px)
    inner = _box(400 * px, 300 * px, 420 * px, 310 * px)
    ink = {"page_pt": (W, H), "segs": np.array(border + inner, dtype=np.float32), "lum": None, "fills": []}
    f = es.drawing_frame(ink)
    assert f is not None and f[0] > 0.02 and f[2] < 0.98 and f[1] > 0.025 and f[3] < 0.975


def test_each_row_learns_its_own_ratio_and_blind_rows_are_probed():
    rows = [{"row": 0, "segs": _circle(0, 0, 10) + [[-10, 0, 10, 0]]},   # a duplex: evidence at 0.8
            {"row": 1, "segs": _circle(0, 0, 10) + [[-7, -7, 7, 7], [-7, 7, 7, -7]]},  # an exit sign: no evidence
            {"row": 2, "segs": _circle(0, 0, 10)},                        # a plain circle: 1:1 only
            {"row": 3, "segs": _box(0, 0, 20, 20) + [[0, 0, 20, 20]]}]    # found at 1:1, no near-match elsewhere
    wins = {0: [0.8, 0.8, 0.8, 0.75], 2: [0.6, 0.6, 0.6]}
    ratios, blind, set_k = es.plan_row_ratios(wins, {3}, rows)
    assert ratios[0] == (1.0, 0.8)
    assert ratios[2] == (1.0,)                    # its 0.6 "evidence" is the ring of every larger round symbol
    assert ratios[3] == (1.0,)
    assert [t["row"] for t in blind] == [1]
    assert set_k == 0.8 or set_k == 0.6
    # a probe ratio counts across the set's sheets: one exit sign on each of two plans is two placements
    picked = es.pick_probed([{1: {0.6: 1}}, {1: {0.6: 1, 0.8: 1}}, {}])
    assert picked == {1: 0.6}
    assert es.pick_probed([{1: {0.6: 1}}]) == {}


def test_tagged_rectangles_count_by_tag_family():
    segs, texts = [], []
    # five 40x10 strips tagged C4, two more tagged C4E, one untagged strip in a C4 run, and a door jamb box untagged
    for i in range(5):
        x = 100 + 80 * i
        segs += _box(x, 100, x + 40, 110)
        texts.append({"text": "C4", "x0": x + 10, "y0": 112, "x1": x + 22, "y1": 120})
    segs += _box(500, 100, 540, 110)                                   # in the run, no tag of its own
    for i in range(2):
        x = 100 + 80 * i
        segs += _box(x, 300, x + 40, 310)
        texts.append({"text": "C4E", "x0": x + 10, "y0": 312, "x1": x + 28, "y1": 320})
    segs += _box(900, 600, 940, 610)                                   # far from any tag
    segs += _box(700, 300, 740, 310)
    texts.append({"text": "OS", "x0": 710, "y0": 312, "x1": 722, "y1": 320})   # a sensor, not a fixture type
    res = tagged_shapes.count(np.array(segs, dtype=np.float32), texts)
    by = {t["label"]: t for t in res["types"]}
    assert set(by) == {"C4", "C4E"}
    assert by["C4"]["count"] == 6 and by["C4"]["tagged"] == 5
    assert by["C4E"]["count"] == 2


def test_text_symbols_read_from_text_runs():
    lines = [{"text": "$", "bbox": [0.30, 0.30, 0.305, 0.31]}, {"text": "3", "bbox": [0.305, 0.308, 0.309, 0.315]},
             {"text": "$", "bbox": [0.50, 0.50, 0.505, 0.51]},
             {"text": "$", "bbox": [0.90, 0.10, 0.905, 0.11]}]                       # inside the legend zone
    rows = [{"row": 0, "text_key": "$", "text_sub": ""}, {"row": 1, "text_key": "$", "text_sub": "3"}]
    found = es.text_symbol_matches(lines, rows, [[0.85, 0.05, 0.95, 0.2, "legend"]], (1000.0, 800.0))
    assert sorted(m["row"] for m in found) == [0, 1]
    assert all(m["method"] == "text" for m in found)


def test_side_by_side_variants_split_into_rows():
    plain = _circle(10, 10, 8) + [[7, 4, 7, 16], [13, 4, 13, 16]]
    gfci = _circle(40, 10, 8) + [[37, 4, 37, 16], [43, 4, 43, 16], [36, 9, 44, 9], [36, 11, 44, 11]]
    segs = np.array(plain + gfci, dtype=np.float32)
    g = {"rect": [[2, 2], [48, 18]], "kind": "symbol_group", "caption": "DUPLEX RECEPTACLE", "seedable": False}
    out = es._split_variants([g], segs)
    assert [o["caption"] for o in out] == ["DUPLEX RECEPTACLE", "DUPLEX RECEPTACLE (drawn variant 2)"]
    assert all(o["seedable"] for o in out) and out[0]["rect"][1][0] < out[1]["rect"][0][0]
    # one symbol with a small mark beside it stays whole
    tick = [[22, 10, 24, 10], [24, 10, 24, 12]]
    whole = es._split_variants([{**g, "rect": [[2, 2], [25, 18]]}], np.array(plain + tick, dtype=np.float32))
    assert len(whole) == 1


def test_word_tags_are_not_fixture_types():
    segs, texts = [], []
    for i in range(4):
        x = 100 + 80 * i
        segs += _box(x, 100, x + 40, 110)
        texts.append({"text": "SHEET", "x0": x + 5, "y0": 112, "x1": x + 30, "y1": 120})
    res = tagged_shapes.count(np.array(segs, dtype=np.float32), texts)
    assert res["types"] == []


def test_isolated_ground_labels_do_not_establish_a_luminaire_type_without_a_schedule():
    # Repeated IG receptacle labels must not supersede device matches as LUMINAIRE IG.
    segs, texts = [], []
    for i in range(4):
        x = 100 + 80 * i
        segs += _box(x, 100, x + 40, 110)
        texts.append({"text": "IG", "x0": x + 10, "y0": 112, "x1": x + 22, "y1": 120})
    ink = np.array(segs, dtype=np.float32)
    assert tagged_shapes.count(ink, texts)["types"] == []
    # A source fixture schedule can explicitly use that mark; keep that supported case.
    types = tagged_shapes.count(ink, texts, marks={"IG"})["types"]
    assert [(t["label"], t["count"]) for t in types] == [("IG", 4)]


# Office Building E001A, the "NEMA STARTER SIZE" leader's arrowhead (PDF points x2 = canvas px): a filled triangle whose fill
# and outline walk the same three edges
_ARROWHEAD = [[1371.8, 1474.6, 1386.2, 1485.8], [1386.2, 1485.8, 1388.6, 1481.8], [1388.6, 1481.8, 1371.8, 1474.6],
              [1371.8, 1474.6, 1386.2, 1485.8], [1386.2, 1485.8, 1388.6, 1481.8], [1388.6, 1481.8, 1371.8, 1474.6]]


def test_a_leaders_arrowhead_is_no_device_sample():
    """2026-10-28, Office Building E-sheets: the legend reader took a leader's arrowhead as a row's sample and the sweep counted
    107 leader arrows and keynote hexagon corners, 29 of them on the demolition plans' arrows; it was 6 strokes, past
    the <= 4 bare-outline rule, because a filled shape's edges are read twice."""
    assert es.unique_strokes(_ARROWHEAD) == 3
    assert es.bare_outline(np.array(_ARROWHEAD, dtype=np.float32), has_text=False)


def test_inner_text_mismatch_excludes_other_numbered_bubbles():
    """Keyed-note bubbles carrying '2'/'3'/'4'/'5' are excluded rather than dumped into withheld when seed reads '1'."""
    W, H = 600.0, 400.0
    px = es.PX
    bubbles = [(100, 200, "1"), (200, 200, "1"), (300, 200, "2"), (400, 200, "3"), (500, 200, "4")]
    segs = []
    words = []
    for cx, cy, lbl in bubbles:
        segs += _circle(cx * px, cy * px, 10 * px) + [[(cx + 10) * px, cy * px, (cx + 22) * px, cy * px]]
        words.append((lbl, cx * px, cy * px))
    tpl_segs = np.array(_circle(100 * px, 200 * px, 10 * px) + [[110 * px, 200 * px, 122 * px, 200 * px]], dtype=np.float32)
    tpl = {
        "row": 0, "caption": "keynote 1", "segs": tpl_segs, "pen": None, "fills": [],
        "inner_text": "1", "length_px": float(np.hypot(tpl_segs[:, 2] - tpl_segs[:, 0], tpl_segs[:, 3] - tpl_segs[:, 1]).sum()),
        "segments": len(tpl_segs), "fill_paths_only": True,
    }
    ink = {"page_pt": (W, H), "segs": np.array(segs, dtype=np.float32), "lum": None, "fills": [], "text": words, "lines": []}
    res = es.sweep_sheet(ink, [tpl], [])
    assert len(res["matches"]) == 2
    assert len(res["withheld"]) == 0
    assert sum(1 for e in res["excluded"] if e.get("zone") == "lettering") == 3
    assert es.bare_outline(np.array(_ARROWHEAD, dtype=np.float32), has_text=True) is None   # a lettered sample is kept
    assert es.bare_outline(np.zeros((0, 4), np.float32), has_text=False) is None               # a text row is kept
    assert es.bare_outline(np.array(_circle(50, 50, 6), dtype=np.float32), has_text=False) is None


