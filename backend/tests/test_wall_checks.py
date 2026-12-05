"""wall_checks: a run is set aside only when the walk-in box AND a construction signal agree; real walls beside it stay.
Synthetic vectors (page points, 1/4" = 1'-0": 18 pt per foot)."""
import wall_checks as WC

FPP = 1 / 18.0          # ft per pt


def _page(monkeypatch, segs, words, fills=()):
    import linear_networks
    pg = {"W": 2000.0, "H": 1400.0, "segs": segs, "words": words, "pens": []}
    monkeypatch.setattr(linear_networks, "read_page", lambda path, page: pg)
    monkeypatch.setattr(WC, "_fills", lambda *a: list(fills))


def _rect(x0, y0, x1, y1, pen):
    return [(x0, y0, x1, y0, pen), (x1, y0, x1, y1, pen), (x1, y1, x0, y1, pen), (x0, y1, x0, y0, pen)]


def _hatch(x0, y0, x1, y1, pen, step=6.0, size=6.0, both=True):
    """Short diagonal strokes along a band (horizontal when wider than tall)."""
    out = []
    if x1 - x0 >= y1 - y0:
        x = x0
        while x < x1:
            out.append((x, y1, x + size * 0.7071, y1 - size * 0.7071, pen))
            if both:
                out.append((x, y1 - size * 0.7071, x + size * 0.7071, y1, pen))
            x += step
    else:
        y = y0
        while y < y1:
            out.append((x0, y, x0 + size * 0.7071, y + size * 0.7071, pen))
            if both:
                out.append((x0 + size * 0.7071, y, x0, y + size * 0.7071, pen))
            y += step
    return out


def _walls_with_faces(x0, y0, x1, y1, t, pen, hatch_pen, both=False):
    """A box of walls drawn with two faces t pt apart and a hatch between them, inner faces at the given box."""
    segs = _rect(x0, y0, x1, y1, pen) + _rect(x0 - t, y0 - t, x1 + t, y1 + t, pen)
    segs += _hatch(x0 - t, y0 - t, x1 + t, y0, hatch_pen, size=t * 1.4, both=both)        # top band
    segs += _hatch(x0 - t, y1, x1 + t, y1 + t, hatch_pen, size=t * 1.4, both=both)        # bottom band
    segs += _hatch(x0 - t, y0, x0, y1, hatch_pen, size=t * 1.4, both=both)                # left band
    segs += _hatch(x1, y0, x1 + t, y1, hatch_pen, size=t * 1.4, both=both)                # right band
    return segs


def _legend(pen):
    """Legend row: its cooler-wall sample (crossed hatch, pen) and the text naming it."""
    segs = [(100, 1100, 200, 1100, 9), (100, 1106, 200, 1106, 9)]
    x = 100
    while x < 200:
        segs += [(x, 1106, x + 2.97, 1103.03, pen), (x, 1103.03, x + 2.97, 1106, pen)]
        x += 6
    words = [(210, 1098, 240, 1108, "NEW"), (242, 1098, 300, 1108, "COOLER/FREEZER"), (302, 1098, 330, 1108, "WALL"),
             (332, 1098, 345, 1108, "BY"), (347, 1098, 370, 1108, "C/F"), (372, 1098, 400, 1108, "MFG.")]
    return segs, words


def test_cooler_panels_in_the_legend_hatch_are_flagged_the_room_wall_beside_stays(monkeypatch):
    # cooler box 10 ft x 12 ft (180 x 216 pt) drawn in the legend's cooler hatch (pen 1, crossed, 4.2 pt strokes,
    # 6 pt = 4" thick); the kitchen's real wall runs along its right side 3 ft away in a single-direction stud hatch
    leg_segs, leg_words = _legend(pen=1)
    cooler = _walls_with_faces(400, 300, 580, 516, 3.0, 2, 1, both=True)
    room = [(634, 200, 634, 700, 3), (643, 200, 643, 700, 3)] + _hatch(634, 200, 643, 700, 4, both=False)
    _page(monkeypatch, leg_segs + cooler + room, leg_words + [(470, 400, 510, 410, "COOLER")])
    runs = [{"verts": [[401.5, 516 + 1.5], [578.5, 516 + 1.5]], "thickness_in": 4},     # cooler bottom panel
            {"verts": [[638.5, 210], [638.5, 690]], "thickness_in": 6}]               # kitchen wall beside it
    got = WC.check_runs("x.pdf", 0, FPP, runs)
    assert got[0]["flag"] and "cooler" in got[0]["reason"], got[0]
    assert not got[1]["flag"], got[1]


def test_single_line_walkin_box_is_flagged_the_filled_room_wall_it_sits_against_stays(monkeypatch):
    # a walk-in drawn as single thin lines (no second face, no fill) inside a room whose wall has two faces + poche
    walkin = _rect(400, 300, 580, 516, 5)
    room = [(380, 200, 380, 700, 3), (389, 200, 389, 700, 3)]           # 6" wall, its left face 20 pt from the box
    fills = [(380, 200, 389, 700)]
    _page(monkeypatch, walkin + room, [(450, 400, 480, 408, "WALK-IN"), (482, 400, 520, 408, "COOLER")], fills)
    runs = [{"verts": [[580, 310], [580, 506]], "thickness_in": 4},          # the walk-in's right side: one line
            {"verts": [[384.5, 210], [384.5, 690]], "thickness_in": 6}]      # the room wall (in the 2 ft margin)
    got = WC.check_runs("x.pdf", 0, FPP, runs)
    assert got[0]["flag"] and "single line" in got[0]["reason"], got[0]
    assert not got[1]["flag"], got[1]


def test_two_faces_and_fill_are_never_set_aside_without_the_cooler_legend(monkeypatch):
    # a walk-in box drawn as a real stud wall (two faces + stud hatch), no cooler legend on the sheet: kept
    box = _walls_with_faces(400, 300, 580, 516, 7.0, 2, 4, both=False)
    _page(monkeypatch, box, [(470, 400, 510, 410, "FREEZER")])
    got = WC.check_runs("x.pdf", 0, FPP, [{"verts": [[401, 519.5], [579, 519.5]], "thickness_in": 5}])
    assert not got[0]["flag"], got[0]
    assert got[0]["signals"]["faces_and_fill"] >= 0.5


def test_a_single_line_with_no_walkin_label_is_kept(monkeypatch):
    # one signal alone (single line, no fill) never sets a run aside
    _page(monkeypatch, _rect(400, 300, 580, 516, 5), [(470, 400, 510, 410, "STORAGE")])
    got = WC.check_runs("x.pdf", 0, FPP, [{"verts": [[580, 310], [580, 506]], "thickness_in": 4}])
    assert not got[0]["flag"]


def test_dimension_text_naming_a_freezer_is_not_a_room_label():
    words = [(800, 364, 810, 404, "FREEZER"), (900, 290, 940, 300, "FREEZER"), (100, 100, 120, 110, "9'-0\""),
             (122, 100, 160, 110, "FREEZER")]
    assert [w[4] for w in WC.room_labels(words)] == ["FREEZER"]


# ── counter / casework edge and grab bar / accessory (restaurant floor plan A1.0) ────────────────────────────────────

PENS = [{"width_pt": 0.24}, {"width_pt": 0.72}]       # 0 light (casework), 1 the sheet's wall pen


def _page_pens(monkeypatch, segs, words, fills=()):
    import linear_networks
    pg = {"W": 2000.0, "H": 1400.0, "segs": segs, "words": words, "pens": PENS}
    monkeypatch.setattr(linear_networks, "read_page", lambda path, page: pg)
    monkeypatch.setattr(WC, "_fills", lambda *a: list(fills))


def _counter_sheet(monkeypatch):
    # the lobby wall: heavy faces 9 pt (6") apart, filled, y 440..449, x 400..700; a counter drawn as a light double
    # line 7.5 pt (5") apart up from it, x 396.25 / 403.75, y 300..440, its COUNTER label beside it
    wall = [(400, 440, 700, 440, 1), (400, 449, 700, 449, 1), (380, 200, 380, 700, 1), (389, 200, 389, 700, 1)]
    counter = [(396.25, 300, 396.25, 440, 0), (403.75, 300, 403.75, 440, 0), (396.25, 300, 403.75, 300, 0)]
    fills = [(400, 440, 700, 449), (380, 200, 389, 700)]
    _page_pens(monkeypatch, wall + counter, [(430, 360, 480, 370, "COUNTER")], fills)


def test_a_run_along_a_counter_edge_is_set_aside_the_lobby_wall_beside_it_stays(monkeypatch):
    _counter_sheet(monkeypatch)
    runs = [{"verts": [[400, 302], [400, 438]], "thickness_in": 5},          # the model's run up the counter edge
            {"verts": [[402, 444.5], [698, 444.5]], "thickness_in": 6},      # the real lobby wall it meets
            {"verts": [[384.5, 210], [384.5, 690]], "thickness_in": 6}]      # the real wall 1 ft from the counter
    got = WC.check_runs("x.pdf", 0, FPP, runs)
    assert got[0]["flag"] and got[0]["rule"] == "counter" and "counter / casework" in got[0]["reason"], got[0]
    assert not got[1]["flag"] and not got[1]["pieces"], got[1]
    assert not got[2]["flag"] and not got[2]["pieces"], got[2]


def test_a_run_turning_off_a_real_wall_onto_a_counter_is_split_only_the_counter_stretch_set_aside(monkeypatch):
    _counter_sheet(monkeypatch)
    import page_tools
    import plan_models
    monkeypatch.setattr(plan_models, "cached", lambda pdir, kind: {"s#1": {"fpp": FPP}})
    monkeypatch.setattr(page_tools, "parse_key", lambda sheet: ("x.pdf", 1))
    W, H = 2000.0, 1400.0
    pts = [[400, 302], [400, 444.5], [698, 444.5]]                 # up the counter 7.9 ft, then 16.6 ft of real wall
    items = [{"id": "w2:b0", "sheet_id": "s#1", "verts": [[x / W, y / H] for x, y in pts], "qty": {"lf": 24.5}}]
    n = WC.flag_items("p1", items)
    assert n == 1 and len(items) == 2, items
    out = [i for i in items if i.get("not_a_wall")]
    kept = [i for i in items if not i.get("not_a_wall")]
    assert len(out) == 1 and len(kept) == 1
    assert out[0]["check_rule"] == "counter" and 6.5 <= out[0]["qty"]["lf"] <= 8.5, out[0]
    assert kept[0]["qty"]["lf"] >= 16.0 and min(y for x, y in kept[0]["verts"]) * H > 440, kept[0]
    assert {i["split_from"] for i in items} == {"w2:b0"}


def _restroom_sheet(monkeypatch, bar=True):
    monkeypatch.setattr(WC, "GRAB_ON", True)              # held back from shipping; the rule itself is tested
    # restroom 10 ft square, heavy walls with two faces; its rear wall's inner face y = 480; a grab bar (two light lines
    # 2.1 pt = 1.4" apart, 4.6" - 6" off the face) along it, x 400..450
    segs = _rect(300, 300, 480, 480, 1) + _rect(291, 291, 489, 489, 1)
    if bar:
        segs += [(400, 470.5, 450, 470.5, 0), (400, 472.6, 450, 472.6, 0), (400, 470.5, 400, 480, 0), (450, 470.5, 450, 480, 0)]
    fills = [(291, 480, 489, 489)]
    _page_pens(monkeypatch, segs, [(370, 380, 420, 388, "RESTROOM")], fills)


def test_a_short_piece_along_a_restroom_grab_bar_is_set_aside_the_wall_behind_it_stays(monkeypatch):
    _restroom_sheet(monkeypatch)
    runs = [{"verts": [[402, 479.5], [448, 479.5]], "thickness_in": 1.5},    # 2.6 ft on the face along the bar
            {"verts": [[300, 484.5], [480, 484.5]], "thickness_in": 6},      # the rear wall itself: 10 ft
            {"verts": [[304.5, 300], [304.5, 350]], "thickness_in": 6}]      # a short real wall piece, no bar beside it
    got = WC.check_runs("x.pdf", 0, FPP, runs)
    assert got[0]["flag"] and got[0]["rule"] == "grab_bar", got[0]
    assert not got[1]["flag"], got[1]
    assert not got[2]["flag"], got[2]


def test_no_grab_bar_drawn_keeps_the_short_restroom_piece(monkeypatch):
    _restroom_sheet(monkeypatch, bar=False)
    got = WC.check_runs("x.pdf", 0, FPP, [{"verts": [[402, 479.5], [448, 479.5]], "thickness_in": 1.5}])
    assert not got[0]["flag"], got[0]


def test_an_existing_to_remain_run_is_checked_too_and_leaves_existing(monkeypatch):
    _restroom_sheet(monkeypatch)
    import page_tools
    import plan_models
    monkeypatch.setattr(plan_models, "cached", lambda pdir, kind: {"s#1": {"fpp": FPP}})
    monkeypatch.setattr(page_tools, "parse_key", lambda sheet: ("x.pdf", 1))
    W, H = 2000.0, 1400.0
    items = [{"id": "bar", "sheet_id": "s#1", "existing": True, "verts": [[402 / W, 479.5 / H], [448 / W, 479.5 / H]]},
             {"id": "rear", "sheet_id": "s#1", "existing": True, "verts": [[300 / W, 484.5 / H], [480 / W, 484.5 / H]]}]
    assert WC.flag_items("p1", items) == 1
    assert items[0].get("not_a_wall") and not items[0].get("existing") and items[0]["was_existing"]
    assert items[1]["existing"] and not items[1].get("not_a_wall")


def test_the_receipt_recounts_existing_walls_when_one_was_set_aside(monkeypatch):
    from procedures import measure as M

    def flag(pid, items):
        items[0]["not_a_wall"] = "a grab bar"
        items[0].pop("existing")
        items[0]["was_existing"] = True
        return 1
    monkeypatch.setattr(WC, "flag_items", flag)

    class R:
        project_id, measure_notes = "p1", ["2 existing-to-remain walls shown under 'Existing to remain', not priced"]
        record = type("Rec", (), {"sheet_label": staticmethod(lambda s: "A1.0")})()
    items = [{"id": "7:b1", "sheet_id": "s#1", "existing": True, "qty": {"lf": 1.7}},
             {"id": "8", "sheet_id": "s#1", "existing": True, "qty": {"lf": 2.8}}]
    M._check_walls(R(), items)
    assert R.measure_notes[0] == "1 existing-to-remain wall shown under 'Existing to remain', not priced", R.measure_notes
    assert "set aside" in R.measure_notes[1] and "7:b1" in R.measure_notes[1]


# ── fur-down / soffit (restaurant floor plan A1.0 keynote 5) ─────────────────────────────────────────────────────────

def _bubble(cx, cy, rx=14.0, ry=6.0, n=16):
    """A keynote bubble: an ellipse flattened into short strokes."""
    import math
    pts = [(cx + rx * math.cos(2 * math.pi * k / n), cy + ry * math.sin(2 * math.pi * k / n)) for k in range(n + 1)]
    return [(a[0], a[1], b[0], b[1], 0) for a, b in zip(pts, pts[1:])]


def _furdown_sheet(monkeypatch, leader=True, legend_text=True):
    # a fur-down outline drawn as one light line, x 400..500 at y 300 (5.6 ft), counter word far away; keynote 5 bubble
    # at (380, 260) with a leader to (440, 300); the keynote legend row "5 FRAMED FUR DOWN, FINISHES AT 6'-8" A.F.F."
    # and a real two-face filled wall below, y 600..609
    segs = [(400, 300, 500, 300, 0), (300, 600, 700, 600, 1), (300, 609, 700, 609, 1)] + _bubble(380, 260)
    if leader:
        segs.append((394, 262, 440, 299.5, 0))
    words = [(378, 255, 383, 265, "5"), (100, 1000, 105, 1010, "5")]
    txt = "FRAMED FUR DOWN, FINISHES AT 6'-8\" A.F.F." if legend_text else "NEW ELECTRIC PANEL BY OWNER"
    x = 115
    for t in txt.split():
        words.append((x, 1000, x + 6 * len(t), 1010, t))
        x += 6 * len(t) + 3
    _page_pens(monkeypatch, segs, words, [(300, 600, 700, 609)])


def test_a_run_a_fur_down_keynote_points_at_is_booked_as_a_fur_down_with_its_bottom_elevation(monkeypatch):
    _furdown_sheet(monkeypatch)
    got = WC.check_runs("x.pdf", 0, FPP, [{"verts": [[400, 300], [500, 300]], "thickness_in": 4},
                                         {"verts": [[300, 604.5], [700, 604.5]], "thickness_in": 6}])
    fd = got[0].get("fur_down")
    assert fd and fd["bottom_ft"] == round(6 + 8 / 12, 4) and "keynote 5" in fd["source"], got[0]
    assert not got[1].get("fur_down") and not got[1]["flag"], got[1]


def test_no_fur_down_note_leaves_the_run_as_it_was(monkeypatch):
    for kw in ({"leader": False}, {"legend_text": False}):
        _furdown_sheet(monkeypatch, **kw)
        got = WC.check_runs("x.pdf", 0, FPP, [{"verts": [[400, 300], [500, 300]], "thickness_in": 4}])
        assert not got[0].get("fur_down"), (kw, got[0])


def test_flag_items_books_the_fur_down_not_the_check(monkeypatch):
    _furdown_sheet(monkeypatch)
    import page_tools
    import plan_models
    monkeypatch.setattr(plan_models, "cached", lambda pdir, kind: {"s#1": {"fpp": FPP}})
    monkeypatch.setattr(page_tools, "parse_key", lambda sheet: ("x.pdf", 1))
    W, H = 2000.0, 1400.0
    items = [{"id": "fd", "sheet_id": "s#1", "verts": [[400 / W, 300 / H], [500 / W, 300 / H]], "qty": {"lf": 5.6}}]
    assert WC.flag_items("p1", items) == 1
    assert items[0]["fur_down"]["bottom_ft"] and not items[0].get("not_a_wall"), items[0]


def test_a_soffit_label_beside_a_real_two_face_wall_leaves_the_wall(monkeypatch):
    # Eval check on multifamily unit plans: "SOFFIT COFFER" labels sat beside real unit walls
    segs = [(300, 600, 700, 600, 1), (300, 609, 700, 609, 1)]
    _page_pens(monkeypatch, segs, [(450, 615, 490, 625, "SOFFIT"), (492, 615, 530, 625, "COFFER")], [(300, 600, 500, 609)])
    got = WC.check_runs("x.pdf", 0, FPP, [{"verts": [[300, 604.5], [700, 604.5]], "thickness_in": 6}])
    assert not got[0].get("fur_down"), got[0]
    # the same label beside a single line (a soffit edge) books it
    _page_pens(monkeypatch, [(300, 600, 700, 600, 0)], [(450, 605, 490, 615, "SOFFIT")])
    got = WC.check_runs("x.pdf", 0, FPP, [{"verts": [[300, 600], [700, 600]], "thickness_in": 4}])
    assert got[0].get("fur_down") and got[0]["fur_down"]["kind"] == "label", got[0]


def test_legend_hatch_typing_splits_a_run_by_the_hatch_along_it_and_skips_a_liner_beside_it():
    import wall_checks as W
    fpp = 1 / 18
    def ch(t, a0, a1, c=100.0):
        return {"type": t, "_g": ("h", c, a0, a1, 3.6 / 12 / fpp)}
    chains = [ch("STUD", 0, 70), ch("RATED", 70, 195), ch("STUD", 195, 285)]
    st = W._type_stretches([[0, 100], [285, 100]], chains, fpp)
    assert [c["type"] for _, _, c in st] == ["STUD", "RATED", "STUD"]
    assert abs(sum(t1 - t0 for t0, t1, _ in st) - 285) < 1e-6          # no length lost by the split
    # an exterior wall whose centreline sits 4" off a stud liner's hatch is not typed by it
    off = 100 + 4 / 12 / fpp
    assert all(c is None for _, _, c in W._type_stretches([[0, off], [285, off]], chains, fpp))
