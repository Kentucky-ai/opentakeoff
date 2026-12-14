"""Plumbing field test, round 2 (2026-12-04): a 1/2" printed as a diagonal fraction read as 12"; drain drops tagged
by a leader that lands on the drain symbol; an enlarged-plan boundary and a keyed-note flag read as runs. Fictional
geometry, points, 1/8" = 1'-0" (9 pt a foot)."""
import linear_networks as ln

PIPE = {"width_pt": 3.0, "colour": "#000000", "dash": "", "layer": ""}
LEAD = {"width_pt": 0.84, "colour": "#000000", "dash": "", "layer": ""}
GREY = {"width_pt": 0.48, "colour": "#ababab", "dash": "", "layer": ""}
BOX = {"width_pt": 1.68, "colour": "#000000", "dash": "", "layer": ""}


def _page(segs, words, pens=(PIPE, LEAD, GREY, BOX)):
    return {"W": 2592.0, "H": 1728.0, "pens": list(pens), "segs": segs, "words": words, "seg_symbol": {}}


def test_a_diagonal_fraction_is_read_as_a_fraction(monkeypatch):
    class P:
        def __init__(self, x, y):
            self.x, self.y = x, y
    monkeypatch.setattr(ln, "_stacked_points", lambda page, rm: [P(282.0, 621.0)])
    words = [(280.0, 617.0, 307.0, 630.0, '12"CW'), (400.0, 617.0, 427.0, 630.0, '12"CW'), (500.0, 600, 520, 610, "12")]
    got = ln._stacked_fractions(None, None, words)
    assert [w[4] for w in got] == ['1/2"CW', '12"CW', "12"]             # only where the glyphs show the fraction


def test_a_size_too_big_for_its_system_is_the_fraction_it_was_printed_as():
    assert ln._sane_size({"kind": "pipe", "nps_in": 12.0}, "CW")["nps_in"] == 0.5
    assert ln._sane_size({"kind": "pipe", "nps_in": 34.0}, "HW")["nps_in"] == 0.75
    assert ln._sane_size({"kind": "pipe", "nps_in": 12.0}, "SS")["nps_in"] == 12.0      # a 12" sewer is a 12" sewer
    assert ln._sane_size({"kind": "pipe", "nps_in": 4.0}, "CW")["nps_in"] == 4.0


def test_two_tags_side_by_side_are_two_tags():
    # as printed: '3" W UP TO FD-1' twice on one baseline, 10.5 pt apart (words 1-4 pt apart within each)
    one = [(0, 7, '3"'), (10, 16, "W"), (19, 30, "UP"), (33, 41, "TO"), (45, 63, "FD-1")]
    words = [(x + a, 1491.0, x + b, 1500.5, t) for x in (725.0, 799.0) for a, b, t in one]
    phrases = [" ".join(w[4] for w in p) for p in ln._phrases(words)]
    assert phrases == ['3" W UP TO FD-1', '3" W UP TO FD-1'], phrases


def test_a_drain_tag_whose_leader_lands_on_the_drain_box_sizes_the_drop_that_ends_there():
    segs = [(100, 400, 500, 400, 0),                       # the 4" main
            (300, 400, 300, 440, 0),                       # a drop to the floor drain
            (290, 445, 310, 445, 2), (310, 445, 310, 465, 2), (310, 465, 290, 465, 2), (290, 465, 290, 445, 2),  # drain box
            (318, 488, 302, 458, 1), (318, 488, 324, 488, 1)]   # the tag's leader, its arrow inside the drain box
    one = [(0, 7, '3"'), (10, 16, "W"), (19, 30, "UP"), (33, 41, "TO"), (45, 63, "FD-1")]
    words = [(120.0, 404.0, 150.0, 414.0, '4"W')] + [(326.0 + a, 483.0, 326.0 + b, 492.5, t) for a, b, t in one]
    nets = ln.networks(_page(segs, words), ft_per_pt=1 / 9)["networks"]
    main = next(n for n in nets if n["pen"] == 0)
    drop = [k for k, (u, v, _L, r) in enumerate(main["edges"]) if r[0] == "seg" and r[1] == 1]
    assert drop and all(main["edge_size"][k] == "pipe:3" for k in drop), (main["edge_size"], main["labels"])


def test_an_enlarged_plan_boundary_is_never_a_run():
    def dashed(x0, y0, x1, y1):
        out, horiz = [], abs(y0 - y1) < 0.1
        a, b = (min(x0, x1), max(x0, x1)) if horiz else (min(y0, y1), max(y0, y1))
        t = a
        while t < b:
            e = min(b, t + 14.0)
            out.append((t, y0, e, y0, 3) if horiz else (x0, t, x0, e, 3))
            t = e + 4.0
        return out
    segs = dashed(600, 1280, 930, 1280) + dashed(600, 1460, 930, 1460) + dashed(600, 1280, 600, 1460) + \
        dashed(930, 1280, 930, 1460) + [(100, 1300, 590, 1300, 0)]
    words = [(960.0, 1478.0, 982.0, 1488.0, "P4.01"), (300.0, 1304.0, 330.0, 1314.0, '1"CW'),
             (700.0, 1464.0, 712.0, 1474.0, "RA")]
    nets = ln.networks(_page(segs, words), ft_per_pt=1 / 9)["networks"]
    box = [n for n in nets if n["pen"] == 3]
    assert box and all(n.get("not_trade") == "enlarged-plan boundary" and not n.get("system") for n in box)
