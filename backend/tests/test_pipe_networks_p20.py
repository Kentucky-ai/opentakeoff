"""Piping read apart from the plan it is drawn over (live 2026-12-04, Pizza Hut Fox Lake P2.0, run ait_70f3e00b5403):
the walk-in cooler's grey panels booked as 77 LF of 1" HW, the exterior wall as 110 LF of 3/4" CW, a title-block rule
as 116 LF of unsized GAS, and the cold water main sized from the hot water main's tag. Fixtures use P2.0's own
coordinates (points, 2448 x 1584 sheet, 1/4" = 1'-0": 18 pt a foot)."""
import linear_networks as ln

GREY = {"width_pt": 0.24, "colour": "#808080", "dash": "", "layer": ""}
WALL = {"width_pt": 0.48, "colour": "#808080", "dash": "", "layer": ""}
PIPE = {"width_pt": 1.44, "colour": "#000000", "dash": "", "layer": ""}
RULE = {"width_pt": 0.72, "colour": "#000000", "dash": "", "layer": ""}


def _rect(x0, y0, x1, y1, pen):
    return [(x0, y0, x1, y0, pen), (x1, y0, x1, y1, pen), (x1, y1, x0, y1, pen), (x0, y1, x0, y0, pen)]


def _page(segs, words):
    return {"W": 2448.0, "H": 1584.0, "words": words, "pens": [GREY, WALL, PIPE, RULE], "segs": segs, "seg_symbol": {}}


def _plan():
    """P2.0's water plan under the piping: the exterior wall (paired faces) and the walk-in cooler's paired panels"""
    segs = _rect(238, 1074, 1366, 1467, 1) + _rect(244, 1080, 1360, 1461, 1)
    segs += _rect(517, 892, 711, 1236, 0) + _rect(521, 896, 707, 1232, 0)
    return segs


def _by_pen(nets, pen):
    return [n for n in nets if n["pen"] == pen]


def test_a_pipe_tag_beside_the_cooler_wall_goes_to_the_pipe_never_the_grey_plan():
    # '1"HW' written 6 pt off the cooler's grey panel face (x 711) and 16 pt off the black hot water pipe (x 733)
    segs = _plan() + [(733, 1000, 733, 1200, 2)]
    words = [(712.0, 1090.0, 722.0, 1114.0, '1"HW')]
    nets = ln.networks(_page(segs, words), ft_per_pt=1 / 18)["networks"]
    pipe = _by_pen(nets, 2)[0]
    assert pipe["system"] == "HW" and pipe["by_size_pt"] == {"pipe:1": 200.0}, pipe["labels"]
    for n in _by_pen(nets, 0) + _by_pen(nets, 1):
        assert not n.get("system") and n["not_trade"] == "underlay" and not n["labels"], n["labels"]


def test_a_tag_on_the_exterior_wall_is_never_a_system_and_the_wall_never_a_run():
    # '3/4"CW' sits on the wall's face with no pipe in reach: the wall still carries no system (P2.0's 110 LF)
    segs = _plan() + [(546, 1229, 1015, 1229, 2)]
    words = [(800.0, 1068.0, 826.0, 1078.0, '3/4"CW')]
    nets = ln.networks(_page(segs, words), ft_per_pt=1 / 18)["networks"]
    assert all(not n.get("system") for n in _by_pen(nets, 1))


def test_title_block_and_border_rules_are_off_the_plan():
    # P2.0's bottom title rule (y 1521-1545, x 71-2203) with 'GAS' in it, and the keyed-notes underline at x 1709
    segs = _plan() + [(71, 1533, 2203, 1533, 3), (1709, 902, 1961, 902, 3), (546, 1229, 1015, 1229, 2)]
    words = [(1100.0, 1525.0, 1130.0, 1531.0, "GAS"), (1800.0, 892.0, 1830.0, 900.0, "GAS"),
             (700.0, 1219.0, 730.0, 1227.0, '2"GAS')]
    nets = ln.networks(_page(segs, words), ft_per_pt=1 / 18)["networks"]
    rules = _by_pen(nets, 3)
    assert len(rules) == 2 and all(n["not_trade"] == "off the plan" and not n.get("system") for n in rules)
    assert _by_pen(nets, 2)[0]["system"] == "GAS"
    assert ln.not_trade(_by_pen(nets, 2)[0], _page(segs, words)) is None


def test_no_underlay_rule_on_a_sheet_not_drawn_over_a_grey_plan():
    # grey is a minority of the ink (a set that draws its runs in light grey): nothing is set aside
    page = {"W": 600.0, "H": 400.0, "words": [], "pens": [GREY, PIPE],
            "segs": [(10, 10, 60, 10, 0), (100, 100, 500, 100, 1), (100, 200, 500, 200, 1)], "seg_symbol": {}}
    assert ln.underlay(page) is None
    nets = ln.networks(page, ft_per_pt=1)["networks"]
    assert not any(n.get("not_trade") for n in nets)


def test_a_stacked_fraction_in_the_mains_label_gap_sizes_the_cold_main_not_the_hot_main_under_it():
    # P2.0: '3' over '4"CW' in the gap of the cold water main (y 1229), the 1"HW main 12 pt under it (y 1241)
    segs = _plan() + [(546, 1229, 668, 1229, 2), (700, 1229, 1015, 1229, 2),
                      (578, 1241, 667, 1241, 2), (696, 1241, 1015, 1241, 2)]
    words = [(670.1, 1222.7, 673.8, 1230.2, "3"), (674.9, 1223.9, 697.7, 1235.0, '4"CW'),
             (669.8, 1235.9, 694.1, 1246.4, '1"HW')]
    merged = ln._merged_words(words)
    assert any(w[4] == '3/4"CW' for w in merged)
    nets = ln.networks(_page(segs, words), ft_per_pt=1 / 18)["networks"]
    cold = [n for n in _by_pen(nets, 2) if n["bbox"][1] < 1235]
    hot = [n for n in _by_pen(nets, 2) if n["bbox"][1] > 1235]
    assert cold and all(n.get("system") in (None, "CW") for n in cold)
    assert any(lb["word"] == '3/4"CW' for n in cold for lb in n["labels"])
    assert not any(lb["word"] == '3/4"CW' for n in hot for lb in n["labels"])
    assert any(lb["word"] == '1"HW' for n in hot for lb in n["labels"])


def test_a_network_joining_two_systems_at_a_crossing_names_and_sizes_each_run_by_its_own_tag():
    # P2.0's net 21: the 1/2"HW loop and the 1"CW main in one pen, touching where a drop crosses; each tag in its
    # own line, the size followed along the pipe from its tag, never taken from the parallel line beside it
    segs = _plan() + [(340, 1113, 1015, 1113, 2), (340, 1113, 340, 1220, 2), (340, 1220, 472, 1220, 2),
                      (472, 1220, 472, 1229, 2), (418, 1229, 546, 1229, 2), (418, 1229, 418, 1245, 2),
                      (321, 1245, 418, 1245, 2)]
    words = [(633.8, 1108.0, 660.5, 1120.3, '12"HW'), (375.1, 1214.1, 408.4, 1226.1, '12"HWR'),
             (548.6, 1223.9, 572.8, 1234.4, '1"CW'), (360.0, 1239.5, 390.0, 1250.5, '3/4"CW')]
    page = _page(segs, words)
    nets = ln.networks(page, ft_per_pt=1 / 18)["networks"]
    (net,) = _by_pen(nets, 2)
    rs = ln.runs(net)

    def at(x, y):
        return [(r["size"], r.get("system")) for r in rs if any(abs(p[0] - x) < 1 and abs(p[1] - y) < 1 for p in r["points"])]
    assert at(1015, 1113) == [("pipe:12", "HW")], rs          # the 1/2"HW loop
    assert at(546, 1229) == [("pipe:1", "CW")], rs            # the 1"CW main, its tag in its own label gap
    assert at(321, 1245) == [("pipe:0.75", "CW")], rs         # the 3/4"CW branch
    assert ("pipe:12", "HWR") in at(472, 1220), rs           # the 1/2"HWR leg


def test_a_tag_box_and_a_small_symbol_on_the_plan_are_never_runs():
    segs = _plan() + _rect(600, 1300, 620, 1310, 2) + [(546, 1229, 1015, 1229, 2)]
    segs += _rect(640, 1150, 654, 1180, 2)        # P2.0 gas meter K: a box, no size on it
    segs += _rect(420, 1270, 428, 1295, 2)        # P2.0 backflow preventer BFP-1: a box, '1"CW' written beside it
    words = [(602.0, 1301.0, 618.0, 1309.0, "WCO"), (700.0, 1219.0, 730.0, 1227.0, '4"SS'),
             (660.0, 1170.0, 670.0, 1178.0, "FS"), (431.0, 1278.0, 455.0, 1288.0, '1"CW')]
    nets = ln.networks(_page(segs, words), ft_per_pt=1 / 18)["networks"]
    kinds = {n["bbox"][0]: n.get("not_trade") for n in _by_pen(nets, 2)}
    assert kinds[600] == "tag box" and kinds[640] == "symbol" and kinds[420] == "symbol" and kinds[546] is None, kinds


def test_a_mixed_number_whose_fraction_bar_was_dropped_reads_as_the_mixed_number():
    assert ln._parse_size('212"GAS') == {"kind": "pipe", "nps_in": 2.5}
    assert ln._parse_size('114"GAS') == {"kind": "pipe", "nps_in": 1.25}
    assert ln._parse_size('112"GAS') == {"kind": "pipe", "nps_in": 1.5}
    assert ln._parse_size('4"SS') == {"kind": "pipe", "nps_in": 4.0}
