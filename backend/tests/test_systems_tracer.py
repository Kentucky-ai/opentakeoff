"""The systems tracer (linear_networks.py, systems_api.py): a sheet's drawn runs as numbered networks the model names
(owner 2026-10-21: "MEP and AEC linear takeoffs"). Fictional drawing: a dash-dot cold-water main printed as separate
dashes with its "CW" label in a gap and a branch teed into it, and a solid sanitary line in the SAME pen crossing it.
Scale: sheet units_per_px 0.05, so 1 pt = 0.1 ft."""
import math

import pytest

import pdf_fixtures as fitz

import linear_networks as ln
from test_agent_shapes import HDR, ws  # noqa: F401 — ws is a fixture


def _dashdot(p, a, b, skip=None):
    """a print-flattened dash-dot line: 9 pt dash, 4.5 gap, 1.5 dot, 4.5 gap; ``skip`` = (lo, hi) left blank for a label"""
    (x0, y0), (x1, y1) = a, b
    horiz = y0 == y1
    L = abs(x1 - x0) if horiz else abs(y1 - y0)
    t = 0.0
    pattern = (9.0, 4.5, 1.5, 4.5)
    k = 0
    while t < L:
        step = pattern[k % 4]
        if k % 2 == 0:
            lo, hi = t, min(L, t + step)
            if not (skip and lo < skip[1] and hi > skip[0]):
                if horiz:
                    p.draw_line((x0 + lo, y0), (x0 + hi, y0), width=1.5)
                else:
                    p.draw_line((x0, y0 + lo), (x0, y0 + hi), width=1.5)
        t += step
        k += 1


def _sheet(path):
    doc = fitz.open()
    for _ in range(15):
        doc.new_page(width=1200, height=800)
    p = doc.new_page(width=1200, height=800)
    _dashdot(p, (200, 300), (600, 300), skip=(180, 212))     # a label gap from x 380 to 412
    p.insert_text((384, 303), "CW", fontsize=8)
    _dashdot(p, (500, 300), (500, 400))                       # branch tees into the main's body
    p.draw_line((300, 250), (300, 450), width=1.5)            # SAN: solid, same pen, crosses the main
    p.insert_text((304, 440), "SAN", fontsize=8)
    p.insert_text((306, 246), '3" SAN UP', fontsize=7)        # a riser at its top end
    p.draw_rect(fitz.Rect(285, 450, 315, 472), width=0.5)     # its bottom end lands on a fixture (another pen)
    p.insert_text((520, 290), '2"', fontsize=7)
    p.insert_text((532, 290), "CW", fontsize=7)
    doc.save(path)


def _setup(root):
    (root / "p1" / "source").mkdir()
    _sheet(root / "p1" / "source" / "plan.pdf")


def test_one_pen_two_linetypes_are_two_networks_and_the_main_carries_its_branch(ws):
    client, root = ws
    _setup(root)
    out = client.get("/api/projects/p1/canvas/systems", params={"sheet": "plan.pdf#16"}, headers=HDR).json()
    nets = out["networks"]
    cw = next(n for n in nets if n["system_hint"] == "CW")
    san = next(n for n in nets if n["system_hint"] == "SAN")
    assert cw["pen"] == san["pen"] and cw["id"] != san["id"]                 # one pen, two systems
    assert cw["linetype"].startswith("dashdot") and san["linetype"] == "solid"
    assert abs(cw["length_ft"] - 50.0) < 1.0                                 # 40 ft main (label gap bridged) + 10 ft branch
    assert abs(san["length_ft"] - 20.0) < 0.5
    assert cw["tees"] == 1 and cw["loose_ends"] == 3
    assert "pipe:2" in cw["sizes_ft"]


def test_the_picture_numbers_the_networks(ws):
    client, root = ws
    _setup(root)
    nets = client.get("/api/projects/p1/canvas/systems", params={"sheet": "plan.pdf#16"}, headers=HDR).json()["networks"]
    r = client.get("/api/projects/p1/canvas/systems-image", params={"sheet": "plan.pdf#16", "ids": [n["id"] for n in nets]},
                   headers=HDR)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content[:4] == b"\x89PNG"
    assert r.headers["x-sheet-crop"].count(",") == 3


def test_measure_issues_candidate_runs_and_proposes_nothing(ws):
    client, root = ws
    _setup(root)
    nets = client.get("/api/projects/p1/canvas/systems", params={"sheet": "plan.pdf#16"}, headers=HDR).json()["networks"]
    cw = next(n for n in nets if n["system_hint"] == "CW")
    out = client.post("/api/projects/p1/canvas/systems-measure", headers=HDR,
                      json={"sheet_id": "plan.pdf#16", "picks": [{"id": cw["id"], "system": "CW", "size": '2"'}]}).json()
    assert out["candidate_mode"] and out["candidate_count"] >= 2              # the main's two sides of the tee + the branch
    assert abs(out["total_lf"] - 50.0) < 1.0 and out["fittings"]["tees"] == 1
    assert all(r["system"] == "CW" for r in out["runs"])
    import json
    assert json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())["shapes"] == []  # candidates only
    # one run of the main between two named points: snapped onto the line, measured along it
    one = client.post("/api/projects/p1/canvas/systems-measure", headers=HDR, json={
        "sheet_id": "plan.pdf#16", "picks": [{"id": cw["id"], "from": [220 / 1200, 296 / 800], "to": [580 / 1200, 305 / 800]}]}).json()
    assert abs(one["total_lf"] - 36.0) < 0.6


def test_a_pick_must_name_a_network_or_a_pen():
    import pytest
    from fastapi import HTTPException  # noqa: F401
    from pydantic import ValidationError
    from systems_api import MeasureBody
    with pytest.raises(ValidationError):
        MeasureBody(sheet_id="plan.pdf#16", picks=[])


def test_runs_cross_a_device_box_to_box():
    """A receptacle's circle in the run's pen is a device: counted, never walked around."""
    page = {"W": 100.0, "H": 100.0, "words": [], "pens": [{"width_pt": 1, "colour": "#000000", "dash": "", "layer": ""}],
            "segs": [(10, 50, 40, 50, 0), (60, 50, 90, 50, 0)], "seg_symbol": {}}
    # a closed 8-chord ring of radius 10 at (50, 50): the runs end on it
    import math
    ring = [(50 + 10 * math.cos(k * math.pi / 4), 50 + 10 * math.sin(k * math.pi / 4)) for k in range(9)]
    for a, b in zip(ring, ring[1:]):
        page["seg_symbol"][len(page["segs"])] = 0
        page["segs"].append((a[0], a[1], b[0], b[1], 0))
    nets = ln.networks(page, min_pt=10)["networks"]
    assert len(nets) == 1 and nets[0]["devices"] == 1
    m = ln.measure(page, nets, [{"id": nets[0]["id"]}], 1.0)
    assert abs(m["total_lf"] - 80.0) < 0.5            # 30 + 20 across the box + 30


def test_ends_are_classified_and_a_tagged_riser_is_a_vertical(ws):
    client, root = ws
    _setup(root)
    nets = client.get("/api/projects/p1/canvas/systems", params={"sheet": "plan.pdf#16"}, headers=HDR).json()["networks"]
    san = next(n for n in nets if n["system_hint"] == "SAN")
    cw = next(n for n in nets if n["system_hint"] == "CW")
    url = "/api/projects/p1/canvas/systems-measure"
    out = client.post(url, headers=HDR, json={"sheet_id": "plan.pdf#16", "picks": [{"id": san["id"]}]}).json()
    kinds = sorted(e["kind"] for e in out["loose_ends"])
    assert kinds == ["at_ink", "vertical"]                       # the fixture below, the riser above
    [v] = out["verticals"]
    assert (v["direction"], v["system"], v["size"], v["height_ft"]) == ("up", "SAN", "pipe:3", None)
    assert out["verticals_without_height"] == 1 and "vertical_note" in out
    given = client.post(url, headers=HDR, json={"sheet_id": "plan.pdf#16", "picks": [{"id": san["id"]}],
                                                "vertical_heights": [{"system": "SAN", "feet": 10}]}).json()
    assert given["vertical_lf_by_system"] == {"SAN pipe:3": 10.0} and given["verticals"][0]["height_source"] == "given"
    # the cold-water main and its branch end in empty space: three open ends, flagged
    main = client.post(url, headers=HDR, json={"sheet_id": "plan.pdf#16", "picks": [{"id": cw["id"]}]}).json()
    assert main["open_end_count"] == 3 and "open_end_note" in main


def test_a_drawn_arrowhead_is_an_end_marker_not_length():
    """USDA E-101's home-run arrows: a filled head drawn as a fan of short strokes. The run is its shaft only."""
    pen = {"width_pt": 0.72, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(10, 50, 82, 50, 0)]                                  # the shaft to the head's base, 72 pt
    for dy in (-4, -2, 0, 2, 4):                                  # the head: five strokes from the tip back to its base
        segs.append((90, 50, 82, 50 + dy, 0))
    segs.append((82, 46, 82, 54, 0))
    page = {"W": 100.0, "H": 100.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    (net,) = ln.networks(page, min_pt=10)["networks"]
    assert abs(ln.measure(page, [net], [{"id": net["id"]}], 1.0)["total_lf"] - 72.0) < 1.0
    assert len(net["loose_ends"]) == 1                            # the tail; the head is a marker
    # "to its arrowhead": the tip is a stop, and a walk to it runs straight on from the shaft, never round the head
    assert net["arrow_nodes"] and tuple(net["nodes"][net["arrow_nodes"][0]]) == (90, 50)
    got = ln.measure(page, [net], [{"id": net["id"], "from": [0.1, 0.5], "to": [0.9, 0.5]}], 1.0)
    assert abs(got["total_lf"] - 80.0) < 0.5
    assert got["snapped"][0]["to"]["on"] == "arrow tip"


def test_a_sewer_is_measured_through_its_manholes_to_their_centres():
    """Tinker C104: reaches are scheduled MH to MH, but the pipe stops at each manhole's rim. Two reaches picked
    together bridge the manhole between them; a reach ending on a manhole is carried to its centre. 1 pt = 0.25 ft."""
    import math
    pipe = {"width_pt": 2.0, "colour": "#808080", "dash": "", "layer": ""}
    rim = {"width_pt": 0.5, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(42, 50, 100, 50, 0), (128, 50, 170, 50, 0)]          # two reaches either side of MH-1 (centre x 114)
    for cx in (114, 184):                                         # MH-1, and MH-2 at the second reach's end
        ring = [(cx + 14 * math.cos(k * math.pi / 8), 50 + 14 * math.sin(k * math.pi / 8)) for k in range(17)]
        segs += [(a[0], a[1], b[0], b[1], 1) for a, b in zip(ring, ring[1:])]
    page = {"W": 300.0, "H": 100.0, "words": [], "pens": [pipe, rim], "segs": segs, "seg_symbol": {}}
    nets = [n for n in ln.networks(page, min_pt=24)["networks"] if n["pen"] == 0]
    assert len(nets) == 2
    m = ln.measure(page, nets, [{"id": n["id"]} for n in nets], 0.25)
    assert len(m["bridges"]) == 1 and abs(m["bridges"][0]["length_ft"] - 7.0) < 0.1      # 28 pt across MH-1
    (end,) = m["structure_ends"]
    assert abs(end["length_ft"] - 3.5) < 0.2 and not end["counted"]                      # listed, not counted
    assert abs(m["total_lf"] - (58 + 28 + 42) * 0.25) < 0.3
    centres = ln.measure(page, nets, [{"id": n["id"]} for n in nets], 0.25, to_structure_centres=True)
    assert abs(centres["total_lf"] - (58 + 28 + 42 + 14) * 0.25) < 0.3


def test_a_double_line_duct_is_measured_on_its_centreline_round_its_elbow():
    """Bessemer M101's supply trunks: a duct drawn as its two faces, no centreline. Picked as a pair, a straight
    120 pt run with a 90 degree elbow (faces 20 pt apart, centre radius 30 pt) measures on the centreline."""
    import math
    pen = {"width_pt": 1.5, "colour": "#000000", "dash": "", "layer": ""}
    segs = []

    def face(r):                                   # straight along y = 50 - r ... then a quarter arc round (100, 50)
        y = 100 - r
        segs.append((0, y, 100, y, 0))
        arc = [(100 + r * math.sin(k * math.pi / 16), 100 - r * math.cos(k * math.pi / 16)) for k in range(9)]
        segs.extend((a[0], a[1], b[0], b[1], 0) for a, b in zip(arc, arc[1:]))
        segs.append((100 + r, 100, 100 + r, 160, 0))
    face(20)
    face(40)
    page = {"W": 300.0, "H": 300.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    assert len(nets) == 2
    m = ln.measure(page, nets, [{"id": nets[0]["id"], "pair": nets[1]["id"]}], 1.0)
    centre = 100 + 30 * math.pi / 2 * (math.sin(math.pi / 32) * 32 / math.pi) + 60    # chords of the 30 pt arc
    assert abs(m["total_lf"] - centre) < 1.5
    assert all(r.get("band_with") for r in m["runs"])


def test_one_run_drawn_as_several_networks_is_one_chained_pick():
    """Tinker S7's gas line: one dashed line broken into four networks at its labels and jogs. ids names them all;
    from/to walks end to end through them, the gaps between their ends joined."""
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    other = {"width_pt": 2.0, "colour": "#888888", "dash": "", "layer": ""}
    segs = [(10, 50, 60, 50, 0), (63, 51, 120, 51, 1), (124, 50, 180, 50, 0)]   # a jog and a pen change between pieces
    page = {"W": 200.0, "H": 100.0, "words": [], "pens": [pen, other], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    assert len(nets) == 3
    m = ln.measure(page, nets, [{"ids": [n["id"] for n in nets], "from": [10 / 200, 0.5], "to": [180 / 200, 0.5]}], 0.25)
    assert not m["refused"] and abs(m["total_lf"] - 170.0 * 0.25) < 0.5      # 1 pt = 0.25 ft: gaps under 4 ft


def test_supply_and_return_picked_together_are_never_bridged_into_one_run():
    """OCHC M102: a twin CHWS/R drawn as two lines 4 pt apart, picked as two runs. Their facing ends are close, but
    the lines lie side by side: two pipes, not one broken at a box. 1 pt = 0.25 ft."""
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    page = {"W": 300.0, "H": 100.0, "words": [], "pens": [pen],
            "segs": [(40, 50, 200, 50, 0), (44, 54, 204, 54, 0)], "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    assert len(nets) == 2
    m = ln.measure(page, nets, [{"id": n["id"]} for n in nets], 0.25)
    assert m["bridges"] == [] and abs(m["total_lf"] - 80.0) < 0.1


def test_an_end_short_of_the_pipes_end_says_where_the_end_is():
    """T2523 M122: a 'from' clicked 8 pt short of the riser's end lands on bare ink; the snap names the end it missed."""
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    page = {"W": 300.0, "H": 100.0, "words": [], "pens": [pen], "segs": [(40, 50, 200, 50, 0)], "seg_symbol": {}}
    (net,) = ln.networks(page, min_pt=24)["networks"]
    m = ln.measure(page, [net], [{"id": net["id"], "from": [48 / 300, 0.5], "to": [200 / 300, 0.5]}], 0.25)
    (sn,) = m["snapped"]
    assert sn["from"]["on"] == "ink" and sn["from"]["stop_near"]["on"] == "end"
    assert abs(sn["from"]["stop_near"]["ft"] - 2.0) < 0.05 and "stop_near" not in sn["to"]


def test_a_ring_pick_measures_the_island_loop_inside_a_bigger_network():
    """Wichita / Gilroy: an island's curb (a 100 x 20 pt rectangle) joined to a drive line running off it. A ring
    pick on the island's edge measures the loop once round, never the drive line; the band ends say how far they
    landed from the named points. 1 pt = 0.5 ft."""
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    rect = [(50, 40), (150, 40), (150, 60), (50, 60), (50, 40)]
    segs = [(a[0], a[1], b[0], b[1], 0) for a, b in zip(rect, rect[1:])] + [(150, 50, 250, 50, 0)]
    page = {"W": 300.0, "H": 100.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    (net,) = ln.networks(page, min_pt=24)["networks"]
    m = ln.measure(page, [net], [{"id": net["id"], "ring": [100 / 300, 0.4]}], 0.5)
    assert abs(m["total_lf"] - 240 * 0.5) < 0.1 and not m["refused"] and not m["detours"]
    off = ln.measure(page, [net], [{"id": net["id"], "from": [60 / 300, 0.3], "to": [240 / 300, 0.5]}], 0.5)
    assert off["snapped"][0]["from"]["off_named_ft"] >= 5


def test_an_ids_pick_joins_two_pieces_straight_across_a_label_break():
    """Tinker C-104: the COMM line breaks for a 'COMM' label 56 pt (14 ft) wide, its pieces two networks. Facing
    each other straight across it they join; a piece off to the side at the same distance does not. 1 pt = 0.25 ft."""
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    other = {"width_pt": 2.0, "colour": "#ff0000", "dash": "", "layer": ""}
    segs = [(20, 50, 100, 50, 0), (156, 50, 260, 50, 1), (130, 90, 130, 140, 1)]
    page = {"W": 300.0, "H": 200.0, "words": [], "pens": [pen, other], "segs": segs, "seg_symbol": {}}
    nets = sorted(ln.networks(page, min_pt=24)["networks"], key=lambda n: n["bbox"][0])
    a, b = nets[0], next(n for n in nets if n["bbox"][0] > 150)
    m = ln.measure(page, nets, [{"ids": [a["id"], b["id"]], "from": [20 / 300, 0.25], "to": [260 / 300, 0.25]}], 0.25)
    assert not m["refused"] and abs(m["total_lf"] - 240 * 0.25) < 0.2
    side = next(n for n in nets if n["bbox"][1] > 80)        # off to the side, aimed at nothing
    r = ln.measure(page, nets, [{"ids": [a["id"], side["id"]], "from": [20 / 300, 0.25], "to": [130 / 300, 0.7]}], 0.25)
    assert r["refused"] and r["refused"][0]["nearest_gap"]["ft"] == 12.5


def test_a_duct_size_goes_to_the_duct_its_written_in_not_the_line_through_it():
    """Reid Hall M21 / ITD M10: '16"x12"' written between a duct's two faces (20 pt apart), a grid line drawn
    through the tag and a room outline round both. The duct's faces are the narrowest pair straddling the tag."""
    duct = {"width_pt": 1.0, "colour": "#ff0000", "dash": "", "layer": ""}
    grid = {"width_pt": 0.3, "colour": "#808080", "dash": "6 2 1 2", "layer": ""}
    room = {"width_pt": 0.5, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(40, 90, 260, 90, 0), (40, 110, 260, 110, 0),                 # the duct's faces, capped
            (40, 90, 40, 110, 0), (260, 90, 260, 110, 0),
            (20, 101, 280, 101, 1),                                          # a grid line through the tag
            (10, 60, 290, 60, 2), (290, 60, 290, 140, 2), (290, 140, 10, 140, 2), (10, 140, 10, 60, 2)]
    page = {"W": 300.0, "H": 200.0, "words": [(140, 96, 160, 104, '16"x12"')], "pens": [duct, grid, room],
            "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    sized = [n["pen"] for n in nets if any(lb.get("size") for lb in n["labels"])]
    assert sized == [0]


def test_list_systems_passes_its_region_and_near_point_to_the_server():
    """region and near are arrays in the tool schema; the server takes them as query params (x0..y1, near_x/near_y).
    The array used to be dropped, so every listing covered the whole sheet."""
    import agent_tools as at
    spec = next(t for t in at.TOOLS if t["name"] == "list_systems")
    _path, params, _body = at._build(spec, "p1", {"sheet_id": "a.pdf#1", "region": [0.1, 0.2, 0.3, 0.4],
                                                  "near": [0.5, 0.6]})
    assert [params[k] for k in ("x0", "y0", "x1", "y1", "near_x", "near_y")] == ["0.1", "0.2", "0.3", "0.4", "0.5", "0.6"]


def test_an_ids_pick_joins_an_end_aimed_at_the_middle_of_another_piece():
    """Tinker C-104 fire water: the line stops 32 pt (8 ft) short of a trench and carries on as part of a bigger
    network beyond it, not at that network's end. The end aimed straight at the other piece joins its nearest node."""
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    other = {"width_pt": 2.0, "colour": "#ff0000", "dash": "", "layer": ""}
    segs = [(100, 20, 100, 100, 0), (100, 132, 100, 180, 1), (40, 132, 100, 132, 1)]
    page = {"W": 300.0, "H": 200.0, "words": [], "pens": [pen, other], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    ids = [n["id"] for n in nets]
    m = ln.measure(page, nets, [{"ids": ids, "from": [100 / 300, 0.1], "to": [100 / 300, 0.9]}], 0.25)
    assert not m["refused"] and abs(m["total_lf"] - 160 * 0.25) < 0.2


def test_a_via_on_a_straight_line_is_not_a_retrace():
    """Neptune C-23: a via named mid-line splits one drawn edge into two legs; that is the line walked once, not a
    stretch walked twice, so no retrace detour is reported and the total is the straight run's."""
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    page = {"W": 300.0, "H": 100.0, "words": [], "pens": [pen], "segs": [(20, 50, 280, 50, 0)], "seg_symbol": {}}
    (net,) = ln.networks(page, min_pt=24)["networks"]
    m = ln.measure(page, [net], [{"id": net["id"], "from": [30 / 300, 0.5], "via": [[150 / 300, 0.5]],
                                  "to": [270 / 300, 0.5]}], 0.5)
    assert abs(m["total_lf"] - 240 * 0.5) < 0.6 and not m["detours"]


def test_a_mixed_number_size_set_as_two_words_is_one_size():
    """Suwannee P1.0-B: '2' '1/2"ø' 'CD' is a 2 1/2" drain, never a 2" and a 1/2" pipe."""
    assert ln._join_fractions(["2", '1/2"ø', "CD"]) == ['2 1/2"ø', "CD"]
    assert ln._join_fractions(["2", "CD"]) == ["2", "CD"]
    assert ln._parse_size(ln._join_fractions(["2", '1/2"ø'])[0]) == {"kind": "pipe", "nps_in": 2.5}


def test_where_another_network_lands_on_a_line_is_named_and_offered():
    """Bessemer P1.01: the water-service riser is drawn as its own network ending on the CW main; an end named
    on it says so, one named beside it is offered it as stop_near (not the next tee along)."""
    main = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    riser = {"width_pt": 0.5, "colour": "#ff0000", "dash": "", "layer": ""}
    segs = [(20, 50, 280, 50, 0), (120, 10, 120, 50, 1)]
    page = {"W": 300.0, "H": 100.0, "words": [], "pens": [main, riser], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    m_ = next(n for n in nets if n["pen"] == 0)
    r_ = next(n for n in nets if n["pen"] == 1)
    on = ln.measure(page, nets, [{"id": m_["id"], "from": [120 / 300, 0.5], "to": [270 / 300, 0.5]}], 0.5)
    assert abs(on["total_lf"] - 150 * 0.5) < 0.6
    assert on["snapped"][0]["from"]["on"] == f"junction: network {r_['id']} lands here"
    # named a little off it: the end stays where it was named and is told of the junction, never moved unasked
    off = ln.measure(page, nets, [{"id": m_["id"], "from": [126 / 300, 0.5], "to": [270 / 300, 0.5]}], 0.5)
    assert off["snapped"][0]["from"]["stop_near"]["on"] == f"junction with network {r_['id']}"


def test_a_band_walks_last_hook_into_a_valve_box_is_not_run():
    """h59 MP101: the band's centreline ran on into the valve box and up and down inside it; a last leg that turns
    hard and is shorter than the band is wide is trimmed, the run ends where the straight band does."""
    rs = [{"points": [(0.0, 0.0), (100.0, 0.0), (100.0, 3.0)], "length_pt": 103.0}]
    ln._trim_band_hooks(rs, 4.0)
    assert rs[0]["points"] == [(0.0, 0.0), (100.0, 0.0)] and rs[0]["length_pt"] == 100.0
    keep = [{"points": [(0.0, 0.0), (100.0, 0.0), (100.0, 30.0)], "length_pt": 130.0}]
    ln._trim_band_hooks(keep, 4.0)
    assert len(keep[0]["points"]) == 3            # a real elbow on the run stays


def test_a_survey_bearing_and_a_stripe_width_are_never_a_run_tag():
    """Newark DE: 'S 80°44'42" W' on a property line is not systems S and W; Neptune C-28: '4" S.Y.L.' is a stripe
    width, never a 4" pipe on the curb beside it."""
    assert ln.BEARING.search('S 80°44\'42" W') and not ln.BEARING.search('6" CHWS')
    assert ln._not_run_size(['4"', "S.Y.L."]) and not ln._not_run_size(['6"', "CW"])


def test_a_short_arc_joining_two_runs_of_its_pen_is_kept():
    """USDA E101: a conductor's 1 ft arc between two receptacles, drawn as its own stroke, is under the minimum
    network length but joins two runs of its pen at both ends: it is a network, not a letter."""
    pen = {"width_pt": 0.5, "colour": "#000000", "dash": "", "layer": ""}
    arc = [(100 + 6 * math.sin(t / 5 * math.pi), 50 - 6 * math.cos(t / 5 * math.pi)) for t in range(6)]
    segs = [(20, 44, 92, 44, 0), (108, 56, 200, 56, 0)] + [(a[0], a[1], b[0], b[1], 0) for a, b in zip(arc, arc[1:])]
    page = {"W": 300.0, "H": 100.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page)["networks"]
    assert any(set(n["segs"]) >= {2, 3, 4} for n in nets)
    lone = {"W": 300.0, "H": 100.0, "words": [], "pens": [pen], "seg_symbol": {},
            "segs": [(a[0], a[1], b[0], b[1], 0) for a, b in zip(arc, arc[1:])]}
    assert not ln.networks(lone)["networks"]                 # alone, the same strokes are a letter's


def test_a_long_band_face_leaning_a_little_still_pairs():
    """Tallahassee C5.0: a curb face merged with the short slanted stub at its end leans ~2 pt over 280 pt; the
    two faces are still one band, measured on the centreline."""
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(10, 50.0, 300, 52.1, 0), (10, 53.9, 300, 53.9, 0)]
    page = {"W": 320.0, "H": 100.0, "words": [], "pens": [pen, pen], "segs": [segs[0], (*segs[1][:4], 1)],
            "seg_symbol": {}}
    a, b = ln.networks(page, min_pt=24)["networks"]
    assert ln.band_centreline(a, b) is not None


def test_a_line_stopping_a_hair_short_at_each_post_keeps_its_full_length():
    """Lambda C101: the fence line stops 0.8 pt short of each post and goes on past it; the ends either side are
    one node, and the hair is run: the length is the line's whole span, not the sum of its strokes."""
    pen = {"width_pt": 0.5, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(20 + 40 * k, 50, 59.2 + 40 * k, 50, 0) for k in range(6)]          # 6 strokes, 0.8 pt hairs between
    page = {"W": 300.0, "H": 100.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    (net,) = ln.networks(page, min_pt=24)["networks"]
    m = ln.measure(page, [net], [{"id": net["id"], "from": [20 / 300, 0.5], "to": [259.2 / 300, 0.5]}], 1.0)
    assert abs(m["total_lf"] - 239.2) < 0.5


def test_a_whole_band_of_interleaved_dashes_is_measured_once():
    """Durham M401: a dashed pair's dashes interleave, each face's dash pairing with the other's, so the band had
    two chains along one centreline; the whole band is one run, not two."""
    rs = [{"points": [(0.0, 0.0), (100.0, 0.0)], "length_pt": 100.0},
          {"points": [(3.0, 0.2), (97.0, 0.2)], "length_pt": 94.0},
          {"points": [(0.0, 30.0), (50.0, 30.0)], "length_pt": 50.0}]
    kept = ln._drop_twin_runs(rs)
    assert [r["length_pt"] for r in kept] == [100.0, 50.0]


def test_a_size_set_tight_against_its_system_is_both():
    """CAD kerning drops the space: '3"LPS' (589A4 M-101) and '2½"CHWS&R' (OCHC M-102) are a size and a system."""
    assert ln._system_word('3"LPS') == "LPS" and ln._parse_size('3"LPS') == {"kind": "pipe", "nps_in": 3.0}
    assert ln._system_word('2½"CHWS&R') == "CHWSR" and ln._parse_size('2½"CHWS&R')["nps_in"] == 2.5
    assert ln._parse_size('12"x10"')["kind"] == "rect" and ln._system_word('3"THK') is None


def test_a_band_named_through_its_radius_elbow_measures_the_centre_arc():
    """Ma-town H2.1's 24x10: from/to through an elbow drawn as concentric arc chords. The centre chord runs between the
    midpoints of the paired chords' ends; the outer chord moved half a width in was walked (and drawn) at its own
    length but counted at the mean, so the elbow came out short."""
    import math
    pen = {"width_pt": 1.5, "colour": "#000000", "dash": "", "layer": ""}
    segs = []

    def face(r):
        y = 100 - r
        segs.append((0, y, 100, y, 0))
        arc = [(100 + r * math.sin(k * math.pi / 16), 100 - r * math.cos(k * math.pi / 16)) for k in range(9)]
        segs.extend((a[0], a[1], b[0], b[1], 0) for a, b in zip(arc, arc[1:]))
        segs.append((100 + r, 100, 100 + r, 160, 0))
    face(20)
    face(40)
    page = {"W": 300.0, "H": 300.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    a, b = ln.networks(page, min_pt=24)["networks"]
    m = ln.measure(page, [a, b], [{"id": a["id"], "pair": b["id"], "from": [10 / 300, 70 / 300],
                                   "to": [130 / 300, 150 / 300]}], 1.0)
    centre = 90 + 30 * 16 * math.sin(math.pi / 32) + 50
    assert abs(m["total_lf"] - centre) < 2.0
    pts = [p for r in m["runs"] for p in r["points_norm"]]
    drawn = sum(math.hypot((q[0] - p[0]) * 300, (q[1] - p[1]) * 300) for p, q in zip(pts, pts[1:]))
    assert abs(drawn - m["total_lf"]) < 2.0               # counted as drawn


def test_a_band_carries_on_past_a_small_tap_on_one_face():
    """VA ER MH102's 16" SA: the bottom face is cut by an 8" tap's opening; the piece beyond it paired with nothing
    (the top face's nearest is the longer piece before the tap), so the band turned down into the tap."""
    pen = {"width_pt": 1.2, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(0, 62, 140, 62, 0), (146, 62, 200, 62, 0), (0, 50, 200, 50, 0),
            (140, 62, 140, 80, 0), (146, 62, 146, 80, 0), (140, 80, 146, 80, 0), (0, 50, 0, 62, 0), (200, 50, 200, 62, 0)]
    page = {"W": 300.0, "H": 300.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    net, = [n for n in ln.networks(page, min_pt=24)["networks"]]
    m = ln.measure(page, [net], [{"id": net["id"], "pair": net["id"], "from": [20 / 300, 56 / 300],
                                  "to": [185 / 300, 56 / 300]}], 1.0)
    assert not m["refused"]
    pts = [p for r in m["runs"] for p in r["points_norm"]]
    assert all(abs(p[1] * 300 - 56) < 1.0 for p in pts)     # straight along the centreline, never down the tap
    assert abs(m["total_lf"] - 165) < 3.0


def test_a_centreline_drawn_inside_a_band_is_named_as_its_centreline():
    """VA ITD P4: a duct's centreline in a hairline pen inside its two drawn faces. Listed alone it reads as the run
    (and its tees are the outline's joint lines); it is flagged as the band's centreline."""
    import systems_api
    face = {"width_pt": 1.2, "colour": "#000000", "dash": "", "layer": ""}
    hair = {"width_pt": 0.24, "colour": "#888888", "dash": "", "layer": ""}
    segs = [(0, 50, 200, 50, 0), (0, 62, 200, 62, 0), (0, 50, 0, 62, 0), (200, 50, 200, 62, 0), (0, 56, 200, 56, 1)]
    page = {"W": 300.0, "H": 300.0, "words": [], "pens": [face, hair], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    got = systems_api.listing("s", page, nets, 0.1, [0, 0, 1, 1], min_ft=0.1)
    centre = [n for n in got["networks"] if n.get("centreline_of")]
    band = [n for n in nets if n["pen"] == 0][0]
    assert len(centre) == 1 and centre[0]["centreline_of"]["band"] == band["id"]


def test_a_riser_circle_on_a_pipe_offers_its_centre_as_a_stop():
    """OCHC M1.02: a rise/drop circle drawn on the run offered only its two edge tees; its centre is where the
    vertical leaves."""
    import math
    import systems_api
    pen = {"width_pt": 0.7, "colour": "#000000", "dash": "", "layer": ""}
    r, cx, cy = 6.0, 100.0, 50.0
    arc = lambda a0: [(cx + r * math.cos(a0 + k * math.pi / 8), cy + r * math.sin(a0 + k * math.pi / 8)) for k in range(9)]
    segs = [(0, cy, cx - r, cy, 0), (cx + r, cy, 200, cy, 0)]
    for a0 in (0.0, math.pi):
        pts = arc(a0)
        segs += [(a[0], a[1], b[0], b[1], 0) for a, b in zip(pts, pts[1:])]
    page = {"W": 300.0, "H": 300.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    net, = ln.networks(page, min_pt=24)["networks"]
    got = systems_api.stops(page, net, 0.1, near=[cx / 300, cy / 300])
    first = got["stops"][0]
    assert net.get("chords")
    assert first["on"].startswith("circle centre")
    assert abs(first["at_norm"][0] * 300 - cx) < 1.0 and abs(first["at_norm"][1] * 300 - cy) < 1.0
    # named there (no exact), the run ends at the centre, never at the circle's near tee
    m = ln.measure(page, [net], [{"id": net["id"], "from": [10 / 300, cy / 300], "to": first["at_norm"]}], 1.0)
    assert abs(m["total_lf"] - (cx - 10)) < 1.0
    assert m["snapped"][0]["to"]["on"].startswith("circle centre")


def test_a_run_named_to_a_riser_circles_centre_is_carried_there():
    """Set E P1.00's 4" RL to the riser and 2" W from the pipe-up: the circle is a closed device symbol, its strokes
    count nothing, and the run stopped at its ring, 0.3-0.4 ft short. Named at the centre (as stops offers it), the
    run is carried from the ring to the centre."""
    import math
    import systems_api
    pen = {"width_pt": 3.0, "colour": "#000000", "dash": "", "layer": ""}
    r, cx, cy = 5.0, 150.0, 50.0
    ring = [(cx + r * math.cos(k * math.pi / 8), cy + r * math.sin(k * math.pi / 8)) for k in range(17)]
    segs = [(20, cy, cx - r, cy, 0)] + [(a[0], a[1], b[0], b[1], 0) for a, b in zip(ring, ring[1:])]
    page = {"W": 300.0, "H": 300.0, "words": [], "pens": [pen], "segs": segs,
            "seg_symbol": {k: 0 for k in range(1, len(segs))}}
    net, = ln.networks(page, min_pt=24)["networks"]
    assert ln.device_centres(net, page)
    got = systems_api.stops(page, net, 1.0, near=[cx / 300, cy / 300])
    assert got["stops"][0]["on"].startswith("circle centre")
    m = ln.measure(page, [net], [{"id": net["id"], "from": [20 / 300, cy / 300], "to": [cx / 300, cy / 300]}], 1.0)
    assert abs(m["total_lf"] - (cx - 20)) < 1.0


def test_a_ring_drawn_as_tiny_pieces_or_in_another_pen_offers_its_centre():
    """IL SPS M2PB.2's 4" LPC riser: a ring of 20 strokes, each its own symbol; Jeffcity FP111's take-off: a ring in a
    pen too slight to make a network, open where the pipe enters it. Neither offered its centre, and the run stopped
    at the ring, 0.2-0.3 ft short."""
    import math
    import systems_api
    pens = [{"width_pt": 1.2, "colour": "#000000", "dash": "", "layer": ""},
            {"width_pt": 0.2, "colour": "#000000", "dash": "", "layer": ""}]
    r, cx, cy = 2.25, 150.0, 50.0
    for own in (True, False):
        k0 = 0 if own else 1
        deg = range(0, 361, 18) if own else range(45, 316, 30)                  # whole, or open 90 degrees east
        ring = [(cx - r * math.cos(math.radians(d)), cy + r * math.sin(math.radians(d))) for d in deg]
        segs = [(cx + r, cy, 250, cy, 0)] + [(a[0], a[1], b[0], b[1], k0) for a, b in zip(ring, ring[1:])]
        page = {"W": 300.0, "H": 300.0, "words": [], "pens": pens, "segs": segs,
                "seg_symbol": {k: k for k in range(1, len(segs))} if own else {}}
        nets = ln.networks(page, min_pt=24)["networks"]
        net = max(nets, key=lambda n: n["length_pt"])
        got = systems_api.stops(page, net, 0.1, near=[cx / 300, cy / 300], nets=nets)
        first = got["stops"][0]
        assert first["on"].startswith("circle centre"), (own, got)
        assert abs(first["at_norm"][0] * 300 - cx) < 0.3 and abs(first["at_norm"][1] * 300 - cy) < 0.3
        m = ln.measure(page, nets, [{"id": net["id"], "from": first["at_norm"], "to": [250 / 300, cy / 300]}], 1.0)
        assert abs(m["total_lf"] - (250 - cx)) < 0.3, (own, m["total_lf"])


def test_two_lines_with_a_systems_supply_and_return_printed_round_them_are_not_one_runs_faces():
    """NAVFAC MP111: HHWS and HHWR lines 0.7 ft apart, their tags read onto one line only; listed as one run's two
    faces, the advice to pair them measured a centreline between two pipes."""
    import systems_api
    a = {"id": 1, "pen": 0, "bbox": (100, 100, 110, 400), "length_pt": 300.0, "labels": [], "nodes": [], "edges": []}
    b = {"id": 2, "pen": 0, "bbox": (106, 100, 116, 400), "length_pt": 300.0, "labels": [], "nodes": [], "edges": []}
    page = {"words": [(130, 200, 150, 210, "HHWS"), (130, 215, 150, 225, "HHWR")]}
    assert systems_api._supply_and_return_beside(a, b, page)
    assert not systems_api._supply_and_return_beside(a, b, {"words": [(130, 200, 150, 210, "SA"), (130, 215, 150, 225, "RA")]})


def test_a_rotated_tag_of_short_words_reads_as_one_tag():
    """T2523 M-210's gas line: '8"' and 'G' rotated up the pipe, each word's box square; read apart, the size went to
    the pipe alone and the lone 'G' was dropped as too ambiguous, so the line took HHWS off a neighbour's tags."""
    got = ln._phrases([(924.5, 1407.1, 934.1, 1415.7, '8"'), (924.5, 1397.0, 934.1, 1404.4, "G"),
                       (960.0, 1407.1, 969.6, 1415.7, '6"')])
    assert [[w[4] for w in ph] for ph in got if len(ph) > 1] == [['8"', "G"]]


def test_a_leaders_arrowhead_marks_the_line_its_tag_names():
    """NAVFAC MP111: the 3/4" HHWS tag's arrow lands on the supply line; a curve from the next tag's text also leaves
    it. The leader with a drawn arrowhead at its far end is the tag's."""
    page = {"segs": [(140, 40, 100, 40, 0), (100, 40, 109, 41.5, 0), (100, 40, 109, 38.5, 0),     # arrow, head at 100
                     (140, 41, 120, 60, 0)]}                                                     # a bare curve
    arrow = {"segs": [0]}
    curve = {"segs": [3]}
    box = (138, 36, 170, 44)
    assert ln._arrowhead(page, arrow, page["segs"], box) and not ln._arrowhead(page, curve, page["segs"], box)


def test_a_tag_follows_a_leader_drawn_in_a_pen_too_slight_for_a_network():
    """Office P-100: the 1/2" CW tag sits under the hot water line, its leader one hairline stroke up across it to the
    cold; read by distance, the tag went to the hot water line and the cold had none."""
    pen = {"width_pt": 1.44, "colour": "#000000", "dash": "", "layer": ""}
    hair = {"width_pt": 0.2, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(100, 70, 300, 70, 0), (100, 85, 300, 85, 0),          # cold water above, hot water below
            (138, 93, 138, 70, 1)]                                   # the leader from the tag's text to the cold
    page = {"W": 400.0, "H": 200.0, "pens": [pen, hair], "segs": segs, "seg_symbol": {},
            "words": [(139.5, 94.0, 151.0, 103.0, '1/2"'), (152.0, 94.0, 160.0, 103.0, "CW")]}
    nets = ln.networks(page, min_pt=24)["networks"]
    cold = next(n for n in nets if n["bbox"][1] < 75)
    assert any(lb.get("system") == "CW" for lb in cold["labels"]), [n["labels"] for n in nets]


def test_a_radius_elbow_drawn_as_an_arc_of_chords_is_one_elbow():
    """Vermillion M310B's 6" CHWS: two radius elbows, each drawn in chords with a turn at every chord, counted as
    four."""
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(20, 50, 100, 50, 0), (100, 50, 103, 53, 0), (103, 53, 103, 150, 0)]   # a bend of two 45-degree turns
    page = {"W": 300.0, "H": 300.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    net, = ln.networks(page, min_pt=24)["networks"]
    assert len(net["turn_nodes"]) == 2
    m = ln.measure(page, [net], [{"id": net["id"], "from": [20 / 300, 50 / 300], "to": [103 / 300, 0.5]}], 1.0)
    assert m["fittings"]["elbows"] == 1


def test_an_elbows_outline_is_no_ring_and_a_named_ring_centre_is_reached():
    """VA Durham M401: an elbow drawn as two concentric arcs and its joint lines chained into a 'circle centre' stop at
    the bend. Set E P1.01: HB-1's ring centre was offered, but a pick naming it snapped to the turn 0.8 ft away."""
    import math
    arc = lambda r, a0, a1, n: [(100 + r * math.cos(math.radians(a0 + (a1 - a0) * k / n)),
                                 100 + r * math.sin(math.radians(a0 + (a1 - a0) * k / n))) for k in range(n + 1)]
    outer, inner = arc(14, 180, 270, 12), arc(5, 180, 270, 6)
    pieces = [(a[0], a[1], b[0], b[1]) for pts in (outer, inner) for a, b in zip(pts, pts[1:])]
    pieces += [(outer[0][0], outer[0][1], inner[0][0], inner[0][1]), (outer[-1][0], outer[-1][1], inner[-1][0], inner[-1][1])]
    assert ln._rings(pieces) == []
    pens = [{"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""},
            {"width_pt": 0.2, "colour": "#000000", "dash": "", "layer": ""}]
    r, cx, cy = 3.37, 481.07, 845.49                        # HB-1's ring; the branch stub ends inside it
    ring = [(cx + r * math.cos(math.radians(d)), cy + r * math.sin(math.radians(d))) for d in range(0, 361, 20)]
    segs = [(535.9, 852.5, 482.0, 852.5, 0), (482.0, 852.5, 481.1, 851.5, 0), (481.1, 851.5, 481.1, 846.5, 0)]
    segs += [(a_[0], a_[1], b_[0], b_[1], 1) for a_, b_ in zip(ring, ring[1:])]
    page = {"W": 1000.0, "H": 1000.0, "words": [], "pens": pens, "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    net = max(nets, key=lambda n: n["length_pt"])
    m = ln.measure(page, nets, [{"id": net["id"], "from": [cx / 1000, cy / 1000], "to": [0.5359, 0.8525]}], 0.1111)
    want = (535.9 - 482.0 + math.hypot(0.9, 1.0) + 851.5 - cy) * 0.1111
    assert abs(m["total_lf"] - want) < 0.1, (m["total_lf"], want)


def test_a_bands_centreline_meets_at_a_square_corner_without_stepping_back():
    """Indian Trail C4.0's curb: at each square corner the centreline ran on to the outer corner and stepped back
    onto the next leg, a point past and back; 337 LF against 330."""
    rs = [{"points": [(0.0, 0.0), (101.0, 0.0), (100.0, -1.0), (100.0, -100.0)], "length_pt": 0.0}]
    rs[0]["length_pt"] = sum(math.dist(a, b) for a, b in zip(rs[0]["points"], rs[0]["points"][1:]))
    ln._square_band_corners(rs, 4.0)
    assert len(rs[0]["points"]) == 3 and abs(rs[0]["length_pt"] - 200.0) < 0.5, rs


def test_a_hair_piece_never_chains_a_face_to_a_stub_across_it():
    """Lambda M-405's 12" SA: a piece with both ends on one node (a hair gap kept as length) had no direction, so it
    joined the duct's bottom face to a damper tick across it; the merged piece ran along the tick and the face
    vanished, and the band would not pair."""
    face = ((608.0, 569.2), (765.0, 569.2), 157.0)
    hair = ((765.0, 569.2), (765.0, 569.2), 0.7)
    tick = ((765.0, 569.2), (765.0, 567.8), 1.4)
    got = ln._merge_collinear([hair, tick, face])
    assert any(abs(L - 157.0) < 0.5 and abs(a[1] - b[1]) < 0.1 for a, b, L in got)


def test_through_fitting_carries_an_end_across_a_fitting_drawn_apart():
    """Bryan SP25's 2" water: the run's last stretch to the main is a connection fitting drawn on the fitting layer,
    in no network of the pipe's pen. Named there with through_fitting, the end is carried on across that ink; not
    across bare paper, and not without the option."""
    pipe = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": "PIPE"}
    fit = {"width_pt": 0.5, "colour": "#000000", "dash": "", "layer": "FIT"}
    segs = [(0, 50, 100, 50, 0), (100, 50, 110, 50, 1), (100, 47, 100, 53, 1), (110, 47, 110, 53, 1)]
    page = {"W": 300.0, "H": 300.0, "words": [], "pens": [pipe, fit], "segs": segs, "seg_symbol": {}}
    net = [n for n in ln.networks(page, min_pt=24)["networks"] if n["pen"] == 0][0]
    pick = {"id": net["id"], "from": [10 / 300, 50 / 300], "to": [110 / 300, 50 / 300]}
    assert abs(ln.measure(page, [net], [pick], 0.1)["total_lf"] - 9.0) < 0.2
    assert abs(ln.measure(page, [net], [dict(pick, through_fitting=True)], 0.1)["total_lf"] - 10.0) < 0.2
    far = dict(pick, to=[125 / 300, 50 / 300], through_fitting=True)     # 2.5 ft on, the last 1.5 over bare paper
    assert abs(ln.measure(page, [net], [far], 0.1)["total_lf"] - 9.0) < 0.2


def test_a_branch_named_on_its_main_is_carried_to_the_mains_centreline_past_a_glyph():
    """Set E P1.00's 2" W: the branch's line stops 7 pt short of the main at a wye glyph, joined to the main only off
    to one side. Named on the main, the run ends where the branch, carried straight on, meets the main's centreline;
    named at the branch's own end, it ends there; and never across bare paper."""
    pipe = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": "PIPE"}
    glyph = {"width_pt": 0.5, "colour": "#000000", "dash": "", "layer": "FIT"}
    # the main along y=100; the branch down x=50 from y=20 to y=93, joined to the main by a stub off to the left
    segs = [(0, 100, 120, 100, 0), (50, 20, 50, 93, 0), (50, 93, 47, 93, 0), (47, 93, 40, 100, 0)]
    page = {"W": 300.0, "H": 300.0, "words": [], "pens": [pipe, glyph], "segs": segs + [(50, 93.5, 50, 99.5, 1)],
            "seg_symbol": {}}
    net = [n for n in ln.networks(page, min_pt=24)["networks"] if n["pen"] == 0][0]
    pick = {"id": net["id"], "from": [50 / 300, 20 / 300], "to": [53 / 300, 100 / 300]}
    assert abs(ln.measure(page, [net], [pick], 0.1)["total_lf"] - 8.0) < 0.05             # 80 pt to the centreline
    at_end = dict(pick, to=[50 / 300, 93 / 300])
    assert abs(ln.measure(page, [net], [at_end], 0.1)["total_lf"] - 7.3) < 0.05
    bare = {"W": 300.0, "H": 300.0, "words": [], "pens": [pipe, glyph], "segs": segs, "seg_symbol": {}}  # bare paper
    assert abs(ln.measure(bare, [net], [pick], 0.1)["total_lf"] - 7.3) < 0.05


def test_a_run_drawn_open_across_a_gate_is_walked_across_it_not_round_the_whole_fence():
    """Jefferson Barracks C-104: the chain link is drawn open across its 20' double swing gate, so the walk from the
    corner to the end went 1421 ft round the whole fence for 570. A gap on the straight line between the named points,
    the line's ink running away from it either side, is bridged as a gate."""
    import linear_networks as ln
    # a closed fence round 300 x 100, its bottom side open across a gate from 140 to 160
    nodes = [(0, 100), (0, 0), (140, 0), (160, 0), (300, 0), (300, 100)]
    edges = [(0, 1, 100.0, ("seg", 0)), (1, 2, 140.0, ("seg", 1)), (3, 4, 140.0, ("seg", 2)), (4, 5, 100.0, ("seg", 3)),
             (5, 0, 300.0, ("seg", 4))]
    net = {"id": 1, "nodes": nodes, "edges": edges, "stops": [], "loose_nodes": [2, 3]}
    named = [(0, 0), (300, 0)]
    long_way = ln.via_path(net, named)
    assert long_way["length_pt"] == pytest.approx(100 + 300 + 100, abs=1)     # round the U
    gated = ln._gate_bridged(net, named, 1.0)                         # 1 ft per point: the 20 ft gate is bridgeable
    assert ln.via_path(gated, named)["length_pt"] == pytest.approx(300, abs=1)
    assert ln._gate_bridged(net, named, 2.0) is None                  # at 2 ft per point the gap is 40 ft: no gate


def test_a_size_in_a_hairlines_label_gap_belongs_to_the_pipe_drawn_through_it(tmp_path):
    """SAWS Oak Haven sheet 7: 'PR 8"SS' sits in the gap a 0.12 pt road line leaves for it, and the 2.16 pt sewer main
    runs straight through the words; the size went to the road line and the main read unsized."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((100, 300), (380, 300), width=0.12), p.draw_line((440, 300), (900, 300), width=0.12)   # road, gapped
    p.draw_line((100, 302), (900, 302), width=2.16)                                                     # the sewer main
    p.insert_text((392, 304), 'PR 8"SS', fontsize=7)
    doc.save(tmp_path / "s.pdf")
    page = ln.read_page(tmp_path / "s.pdf", 0)
    nets = ln.networks(page)["networks"]
    main = max(nets, key=lambda n: page["pens"][n["pen"]]["width_pt"])
    assert any(lb["size"] and lb["size"].get("nps_in") == 8 for lb in main["labels"])
    assert "pipe:8" in main["by_size_pt"]


def test_an_existing_or_proposed_mark_is_no_system_name():
    """Potosi M105 tags '(E) 4" HWS': the (E) is existing, not electrical; SAWS Oak Haven writes 'PR 8"SS' on its sewer,
    PR proposed. Neither names a system."""
    assert ln._system_word("(E)") is None and ln._system_word("( N )") is None
    assert ln._system_word("E") == "E" and ln._system_word("HWS") == "HWS"
    assert "PR" in ln.GAP_STOP and "PROP" in ln.GAP_STOP


def test_a_cad_layer_names_the_system_a_label_does_not():
    """Berkeley M101's unlabelled exhaust duct is on 'M-HVAC-EXHS-DUCT-N', Bryan SP25's water on 'C-WATR-PIPE':
    the layer is the system's last word. Walls, property lines and cable tray name none; 'SUPPLY' is air only on duct."""
    assert ln.layer_system("x12626824- MMOD|M-HVAC-EXHS-DUCT-N") == "EA"
    assert ln.layer_system("M-DUCT-RETURN") == "RA" and ln.layer_system("M-HVAC-SUPP") == "SA"
    assert ln.layer_system("24003-dsn|C-WATR-PIPE") == "W" and ln.layer_system("compressed air") == "CA"
    assert ln.layer_system("M-PIPE-CWS-NEW") == "CWS" and ln.layer_system("FP-LINE") == "FP"
    assert ln.layer_system("P-SANR-PIPE") == "SAN"
    for none in ("A-WALL", "C-PROP-LINE", "XREF-duct|E-CABL-TRAY", "CONDENSATE SUPPLY", "", None):
        assert ln.layer_system(none) is None


def test_a_drop_tagged_off_the_run_with_a_leader_is_a_vertical_where_the_leader_lands(tmp_path):
    """Mascotte P-401's '1'' DCW DOWN' sits 50-76 pt from any end or tee, its leader a short tail off the text then a
    slant to the elbow where the pipe drops: the vertical is at the elbow."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((100, 400), (500, 400), width=1.0), p.draw_line((500, 400), (500, 600), width=1.0)   # the run, an elbow
    p.insert_text((330, 333), '1" CW DOWN', fontsize=8)
    p.draw_line((382, 330), (420, 330), width=0.25), p.draw_line((420, 330), (499, 399), width=0.25)  # tail + slant
    doc.save(tmp_path / "d.pdf")
    page = ln.read_page(tmp_path / "d.pdf", 0)
    nets = ln.networks(page)["networks"]
    run = max(nets, key=lambda n: n["length_pt"])
    got = ln.measure(page, nets, [{"id": run["id"]}], 1 / 9)
    assert any(v["direction"] == "down" and math.hypot(v["at_norm"][0] * 1200 - 500, v["at_norm"][1] * 800 - 400) < 3
               for v in got["verticals"])


def test_a_sized_duct_no_label_names_takes_the_sheets_only_air_system():
    """ITD M10's ducts are sized ('16"x16"') but never named; every air device tag on the sheet is a supply air valve
    ('(SAV-4)'), on branches off the trunk. A sheet whose tagged air devices all name one system has only that air
    system; a sheet with supply and return devices names no duct this way."""
    assert ln.AIR_TERMINAL[ln.AIR_TAG.match("(SAV-4)").group(1)] == "SA"
    assert ln.AIR_TERMINAL[ln.AIR_TAG.match("EF-T1").group(1)] == "EA"
    duct = {"labels": [{"size": {"kind": "rect", "w_in": 16, "h_in": 16}}], "segs": [], "length_pt": 400.0,
            "system": None, "system_source": None}
    devs = [{"labels": [], "segs": [], "length_pt": 20.0, "system": "SA", "system_source": "air device tags"}
            for _ in range(3)]
    ln._air_from_devices({"segs": []}, [duct] + devs)
    assert duct["system"] == "SA"
    duct2 = dict(duct, system=None, system_source=None)
    mixed = devs[:2] + [dict(devs[2], system="RA")]
    ln._air_from_devices({"segs": []}, [duct2] + mixed)
    assert duct2["system"] is None


def test_a_cleanout_or_drain_tag_names_an_unlabelled_pipe_sanitary(tmp_path):
    """ULL P-130's and Troope P-001's waste lines carry sizes but no system; their cleanouts and drains are tagged
    ('FCO', 'FD-1'). A cleanout or drain tag beside a run sized as pipe names it sanitary, last of all sources."""
    assert ln.PIPE_DEVICE[ln.PIPE_DEVICE_TAG.match("FCO").group(1)] == "SAN"
    assert ln.PIPE_DEVICE[ln.PIPE_DEVICE_TAG.match("FD-1").group(1)] == "SAN"
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((100, 400), (600, 400), width=1.5)
    p.insert_text((300, 395), '4"', fontsize=8)
    p.insert_text((560, 395), "FCO", fontsize=8)
    doc.save(tmp_path / "w.pdf")
    page = ln.read_page(tmp_path / "w.pdf", 0)
    run = max(ln.networks(page)["networks"], key=lambda n: n["length_pt"])
    assert run["system"] == "SAN" and run["system_source"] == "plumbing device tags"


def test_a_branch_duct_is_measured_into_the_main_it_tees_into(tmp_path):
    """Hamtramck M4-01's 16x6 branch ends on the face of the 52x10 main it tees into; the run is measured to the main's
    centreline (the tee convention), across the main's empty inside, not stopped at its face."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((200, 300), (200, 500), width=0.7), p.draw_line((240, 300), (240, 500), width=0.7)   # the main, 40 pt
    p.draw_line((240, 400), (440, 400), width=0.5), p.draw_line((240, 412), (440, 412), width=0.5)   # the branch
    doc.save(tmp_path / "t.pdf")
    page = ln.read_page(tmp_path / "t.pdf", 0)
    nets = ln.networks(page)["networks"]
    faces = [n for n in nets if abs(page["pens"][n["pen"]]["width_pt"] - 0.5) < 0.01]
    one, other = faces[0], faces[-1]
    got = ln.measure(page, nets, [{"id": one["id"], "pair": other["id"], "from": [438 / 1200, 406 / 800],
                                   "to": [221 / 1200, 406 / 800]}], 1.0)
    assert not got["refused"] and got["total_lf"] == pytest.approx(218, abs=3)    # 440 -> the main's centre at 220


def test_a_duct_named_round_a_mitred_elbow_is_measured_round_it(tmp_path):
    """Weld M1.0's return duct runs 2.3 ft up from the riser box into a mitred elbow, then east: the faces pair only on
    the long leg, so the band stopped at the elbow's inside corner. A named end round the corner is reached on to the
    corner and then turned to, each leg between the duct's faces."""
    import linear_networks as ln_
    page = {"segs": [(100, 80, 100, 200, 0), (120, 100, 120, 200, 0),      # the short leg's faces, 20 pt apart
                     (100, 80, 400, 80, 0), (120, 100, 400, 100, 0)], "pens": [{"width_pt": 0.5}]}
    assert ln_._between_faces(page, (110, 90), (110, 190), 20.0)        # down the short leg
    assert ln_._between_faces(page, (110, 90), (390, 90), 20.0)         # along the long leg
    assert not ln_._between_faces(page, (110, 210), (110, 300), 20.0)   # past the duct's end: no faces there


def test_a_network_holding_several_systems_names_each_run_by_its_own_tags():
    # one pen, one network: a cold-water main along y 100 and a hot-water main along y 200, each tagged twice on its
    # own ink, plus one stray 'HW' where a hot line crosses the cold main
    lab = lambda w, x, y: {"word": w, "system": w, "size": None, "at": (x, y), "in_run": True, "d": 0.5}
    net = {"system": "HW", "labels": [lab("CW", 150, 100.5), lab("CW", 350, 100.5), lab("HW", 150, 200.5),
                                      lab("HW", 350, 200.5), lab("HW", 420, 200.5)]}
    assert ln._one_run_system(net, [(100, 100), (400, 100)]) == "CW"
    assert ln._one_run_system(net, [(100, 200), (400, 200)]) == "HW"
    assert ln._one_run_system(net, [(100, 300), (400, 300)]) == "HW"       # no tag of its own: the network's
    net["labels"] = [lab("SS", 150, 100.5), lab("SS", 350, 100.5), lab("W", 250, 100.5)]
    net["system"] = "SS"
    assert ln._one_run_system(net, [(100, 100), (400, 100)]) == "SS"       # one stray 'W' renames nothing


def test_a_tag_names_the_run_its_leader_lands_on_not_the_run_nearest_its_text():
    # a supply and a return 12 pt apart in one network, each tagged from text off to the side: the tag's leader lands
    # on its own pipe (the label's seg), however far its text sits from either
    segs = [(100, 100, 400, 100), (100, 112, 400, 112)]
    lab = lambda w, y, seg: {"word": w, "system": w, "size": None, "at": (60, y), "in_run": False, "d": 0.0, "seg": seg}
    net = {"system": "HWR", "labels": [lab("HWS", 100, 0), lab("HWS", 100, 0), lab("HWR", 112, 1), lab("HWR", 112, 1)]}
    assert ln._one_run_system(net, [(150, 100), (350, 100)], segs) == "HWS"
    assert ln._one_run_system(net, [(150, 112), (350, 112)], segs) == "HWR"


def test_a_dash_pattern_counts_short_dashes_per_long_dash_so_a_legend_sample_matches_its_plan_line():
    assert ln._pattern([26, 3.6, 29])[:2] == (1, 0)                       # legend '—— - ——': cold water
    assert ln._pattern([26, 3.6, 3.6, 26])[:2] == (2, 0)                  # '—— - - ——': hot water
    assert ln._pattern([60, 3.6] * 12 + [60])[:2] == (1, 0)               # the plan's long CW line, longer dashes
    assert ln._pattern([20, 1.0, 20, 1.0, 20])[:2] == (0, 1)              # dash-dot
    assert ln._pattern([30]) is None


def test_a_legend_names_systems_from_their_written_names():
    assert ln._legend_name("DOMESTIC COLD WATER") == "CW"
    assert ln._legend_name("DOMESTIC HOT WATER RECIRC") == "HWR"
    assert ln._legend_name("HWR - HOT WATER RETURN") == "HWR"
    assert ln._legend_name("SANITARY WASTE UNDERGROUND") == "SAN"
    assert ln._legend_name("GATE VALVE") is None


def test_an_unnamed_dashed_network_takes_the_one_legend_system_its_pattern_matches():
    legend = [{"pattern": [1, 0], "system": "CW", "marked": False}, {"pattern": [1, 0], "system": "DI", "marked": True},
              {"pattern": [0, 0], "system": "V", "marked": False}, {"pattern": [0, 0], "system": "ST", "marked": False}]
    net = lambda pat: {"system": None, "pattern": pat, "linetype": "dash:5", "bbox": [0, 0, 500, 0]}
    cw, plain, named = net((1, 0, 6.0)), net((0, 0, 5.0)), dict(net((1, 0, 6.0)), system="HW")
    ln._from_legend([cw, plain, named], legend)
    assert cw["system"] == "CW" and cw["system_source"] == "sheet legend"   # the lettered DI line carries its letters
    assert plain["system"] is None                                          # vent or storm: the pattern cannot say
    assert named["system"] == "HW"                                          # a label always outranks the legend


def _face_net(lines):
    nodes, edges = [], []
    for a, b in lines:
        nodes += [a, b]
        edges.append((len(nodes) - 2, len(nodes) - 1, math.dist(a, b), ("seg", len(edges))))
    return {"nodes": nodes, "edges": edges}


def _centre_len(c):
    return sum(L for _u, _v, L, _r in c["edges"])


def test_a_two_line_pipe_carries_through_its_own_tag_and_past_its_joint_rings():
    # 9 pt faces; the tag '6" CHS' written inside the pipe between x 100 and 150, and a joint's two rings across it
    # at x 40 / 44.7 (they pair with each other, 4.7 apart): one straight centreline 0 -> 250
    faces = [((0, 0), (100, 0)), ((0, 9), (100, 9)), ((150, 0), (250, 0)), ((150, 9), (250, 9)),
             ((40, 0), (40, 9)), ((44.7, 0), (44.7, 9))]
    net = _face_net(faces)
    words = [(110, 2, 140, 7, '6" CHS')]
    c = ln.band_centreline(net, net, None, words)
    assert len(c["loose_nodes"]) == 2 and abs(_centre_len(c) - 250) < 1.0
    assert len(ln.band_centreline(net, net)["loose_nodes"]) == 4      # without the words: the tag's gap stays open


def test_a_band_reads_the_name_and_size_written_inside_it():
    page = {"words": [(100, 2, 130, 7, "24x10"), (135, 2, 150, 7, "SA"), (100, 20, 120, 25, "RA")]}
    sys_, size = ln._band_words(page, [(0, 4.5), (300, 4.5)], 9.0)
    assert sys_ == "SA" and size == ln.size_key(ln._parse_size("24x10"))   # 'RA' 15 pt off is another duct's


def test_a_two_line_pipe_pairs_its_own_far_face_not_a_neighbours_longer_one():
    # an 8" pipe (faces y 0 / 12) whose far face is broken at a crossing, beside a 10" pipe whose near face
    # (y -16) runs unbroken: the pipe's centreline is y 6, not y -8 between the two pipes
    faces = [((0, 0), (300, 0)), ((0, 12), (200, 12)), ((220, 12), (300, 12)),
             ((0, -16), (300, -16)), ((0, -30), (300, -30))]
    net = _face_net(faces)
    c = ln.band_centreline(net, net)
    ys = {round(c["nodes"][u][1]) for u, v, L, r in c["edges"] if r[0] == "seg" and L > 50}
    assert 6 in ys and -8 not in ys


def test_a_dashed_line_whose_dashes_end_in_a_tiny_chord_is_still_one_line():
    # each 8 pt dash of a curved circuit line closes with a 0.13 pt chord whose ends snap together: the dash's end
    # stays loose and the 4 pt gap to the next dash is bridged
    page = {"segs": [], "words": [], "W": 400, "H": 200, "pens": [{"width_pt": 0.6, "colour": "#000000", "dash": "",
                                                                   "layer": ""}]}
    xs = 20.0
    while xs < 300:
        page["segs"].append((xs, 100.0, xs + 8, 100.0, 0))
        page["segs"].append((xs + 8, 100.0, xs + 8.1, 100.08, 0))
        xs += 12.0
    nets = ln.networks(page)["networks"]
    assert len(nets) == 1 and nets[0]["length_pt"] > 0.9 * 24 * 8


def test_two_long_reaches_nearly_in_line_bridge_a_longer_gap_a_short_stub_does_not():
    W = H = 1000.0
    run = lambda net, pick, a, b: {"network": net, "pick": pick, "size": "unsized", "points_norm": [[a[0] / W, a[1] / H], [b[0] / W, b[1] / H]]}
    by = {1: {"pen": 0, "linetype": "solid"}, 2: {"pen": 0, "linetype": "dash:5"}}
    # 300 pt reaches, a 50 pt gap (21 ft at 0.42 ft/pt) turning 7 degrees: one sewer under a drive
    got = ln._bridges([run(1, 0, (0, 0), (300, 0)), run(2, 1, (350, 6), (650, 43))], by, W, H, 0.42)
    assert len(got) == 1 and abs(got[0]["length_ft"] - 21.1) < 0.2
    # ...but a 60 pt reach is no reach across a 50 pt gap
    assert ln._bridges([run(1, 0, (0, 0), (300, 0)), run(2, 1, (350, 6), (410, 13))], by, W, H, 0.42) == []


def test_site_plan_sizes_read_in_their_drafted_forms():
    pipe = lambda v: {"kind": "pipe", "nps_in": v}
    assert ln._parse_size("12''") == pipe(12.0)            # inch mark as two single quotes (MSU lot 21)
    assert ln._parse_size('12"R') == pipe(12.0)            # size glued to its system letter (Hillsdale C1)
    assert ln._parse_size("21'~18\"") == pipe(18.0)        # a reach's length and size (Carver lot C401)
    assert not ln._not_run_size(["21'~18\""])
    assert ln._parse_size('4"WIDE') is None and ln._not_run_size(["18'"])


def test_an_unsized_reach_takes_the_size_of_the_callout_its_length_matches():
    runs = [{"pick": 0, "size": "unsized", "length_ft": 108.1, "network": 1},
            {"pick": 1, "size": "unsized", "length_ft": 103.5, "network": 2},
            {"pick": 2, "size": "unsized", "length_ft": 60.0, "network": 3}]
    from collections import defaultdict
    by = defaultdict(float, {"unsized": 271.6})
    ln._size_from_reaches(runs, by, [(108.16, 24.0), (47.46, 15.0), (56.02, 15.0), (60.2, 8.0), (59.9, 6.0)])
    assert runs[0]["size"] == "pipe:24" and runs[1]["size"] == "pipe:15"   # one callout; two of one size end to end
    assert runs[2]["size"] == "unsized"                                    # two sizes match: no call
    assert round(by["pipe:24"], 1) == 108.1 and round(by["unsized"], 1) == 60.0


def test_measure_never_waits_for_ocr_of_a_sets_profiles(tmp_path, monkeypatch):
    import threading
    pdf = tmp_path / "set.pdf"
    pdf.write_bytes(b"%PDF")
    gate = threading.Event()

    def read(path_str, ocr):
        if ocr:
            gate.wait(5)
            return ((110.43, 8.0), (57.0, 18.0))
        return ((57.0, 18.0),)
    monkeypatch.setattr(ln, "_read_reaches", read)
    ln._set_reaches_cached.cache_clear()
    assert ln.set_reaches_now(pdf) == [(57.0, 18.0)]          # the text layer's, at once
    gate.set()
    for _ in range(50):
        got = ln.set_reaches_now(pdf)
        if len(got) == 2:
            break
        threading.Event().wait(0.05)
    assert sorted(got) == [(57.0, 18.0), (110.43, 8.0)]       # the OCR'd, once read
    ln._set_reaches_cached.cache_clear()


def test_the_sets_level_heads_give_floor_to_floor_and_a_tagged_risers_height():
    """SDSU, Garrett and Reid Hall head their levels in sections ('SECOND FLOOR' over 110' - 0", 'LEVEL 1 0"'): the set's
    levels and its storey come from those heads, never from a plan's title or its scale, and a level drawn on another
    datum is dropped. A riser tagged 'UP TO 2ND FLOOR' on the first floor plan spans the storey between them."""
    votes = ln.levels_from_lines(["SECOND FLOOR", "110' - 0\"", "FIRST FLOOR 100' - 0\"", "SECOND FLOOR PLAN",
                                  "1/8\" = 1'-0\"", "THIRD FLOOR", "120' - 0\"", "LEVEL 3 EL. = 21' - 6\"",
                                  "T.O. ROOF", "134' - 6\"", "LEVEL 1 0\""])
    assert votes["L2"] == [110.0] and votes["ROOF"] == [134.5] and sorted(votes["L1"]) == [0.0, 100.0]
    lv = ln.levels_summary({"L1": [100.0, 100.0, 0.0], "L2": [110.0], "L3": [120.0, 120.0, 21.5], "ROOF": [134.5]})
    assert [x["level"] for x in lv["levels"]] == ["L1", "L2", "L3", "ROOF"] and lv["floor_to_floor_ft"] == 10.0
    assert ln.vertical_from_levels('4" CW UP TO 2ND FLOOR', "up", lv, "L1") == 10.0
    assert ln.vertical_from_levels('4" V UP THRU ROOF', "up", lv, "L2") == 24.5
    assert ln.vertical_from_levels('2" HW DN TO FLOOR BELOW', "down", lv, None) == 10.0
    assert ln.vertical_from_levels('24"x24" RA DOWN FROM FLOOR ABOVE', "down", lv, None) == 10.0   # NAVFAC MH103
    assert ln.vertical_from_levels('2" HW UP TO 2ND FLOOR', "up", lv, None) is None     # the sheet's own level unknown
    assert ln.vertical_from_levels('3/4" CW UP', "up", lv, "L1") is None                 # names no level
    assert ln.levels_summary({"L1": [0.0]}) == {"levels": [], "floor_to_floor_ft": None}


def test_a_riser_tagged_to_the_floor_above_takes_its_height_from_the_levels(tmp_path):
    """A riser's tag names the floor it rises to but no height: measured with the set's levels, it spans the storey
    (height_source 'levels'); without them it stays counted, not measured."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((100, 400), (500, 400), width=1.0)
    p.insert_text((505, 395), '2" CW UP TO FLOOR ABOVE', fontsize=8)
    p.insert_text((400, 700), "FIRST FLOOR PLAN", fontsize=12)
    doc.save(tmp_path / "r.pdf")
    page = ln.read_page(tmp_path / "r.pdf", 0)
    nets = ln.networks(page)["networks"]
    run = max(nets, key=lambda n: n["length_pt"])
    lv = {"levels": [{"level": "L1", "elevation_ft": 100.0}, {"level": "L2", "elevation_ft": 114.0}],
          "floor_to_floor_ft": 14.0}
    got = ln.measure(page, nets, [{"id": run["id"]}], 1 / 9, levels=lv)
    up = [v for v in got["verticals"] if v["direction"] == "up"]
    assert up and up[0]["height_ft"] == 14.0 and up[0]["height_source"] == "levels"
    bare = ln.measure(page, nets, [{"id": run["id"]}], 1 / 9)
    assert [v["height_ft"] for v in bare["verticals"] if v["direction"] == "up"] == [None]


def test_a_runs_end_on_a_fixture_counts_a_drop_and_takes_the_height_given(tmp_path):
    """A cold water branch ends at a lavatory drawn in another pen: the end is on the fixture (at_ink), counted under
    fixture_ends_by_system, and the drop to it is measured only once a height is given for the system."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((100, 400), (500, 400), width=1.0)
    p.draw_rect(fitz.Rect(500, 380, 540, 420), width=0.3)                     # the lavatory
    p.insert_text((250, 395), '3/4" CW', fontsize=8)
    doc.save(tmp_path / "f.pdf")
    page = ln.read_page(tmp_path / "f.pdf", 0)
    nets = ln.networks(page)["networks"]
    run = max(nets, key=lambda n: n["length_pt"])
    got = ln.measure(page, nets, [{"id": run["id"]}], 1 / 9)
    assert sum(got["fixture_ends_by_system"].values()) == 1 and got["fixture_drop_lf_by_system"] == {}
    given = ln.measure(page, nets, [{"id": run["id"]}], 1 / 9, fixture_drop_ft={"*": 4.5})
    assert list(given["fixture_drop_lf_by_system"].values()) == [4.5]


def test_white_strokes_are_no_ink(tmp_path):
    """Carver M1.01 masks its duct tags with white boxes drawn inside the duct; white ink shows nothing on the sheet,
    so it is never a run, a face or a stop."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((100, 400), (500, 400), width=1.0)
    p.draw_line((100, 420), (500, 420), width=1.0, color=(1, 1, 1))
    doc.save(tmp_path / "w.pdf")
    page = ln.read_page(tmp_path / "w.pdf", 0)
    assert all(page["pens"][s[4]]["colour"] != "#ffffff" for s in page["segs"])
    assert [round(n["length_pt"]) for n in ln.networks(page, min_pt=0)["networks"]] == [400]


def test_a_water_line_ending_at_a_tagged_fixture_drops_from_the_ceiling_as_an_allowance(tmp_path):
    """A cold water branch ends at lavatory L-1, the ceiling 9 ft: the drop to it is an allowance of the ceiling less a
    lavatory's typical rough-in (9 - 1.75 = 7.25 ft), listed with its basis; a height given for the system wins, and
    a sanitary line (below the floor) or an untagged end takes none."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((100, 400), (500, 400), width=1.0)
    p.draw_rect(fitz.Rect(500, 380, 540, 420), width=0.3)                     # the lavatory
    p.insert_text((250, 395), '3/4" CW', fontsize=8)
    p.insert_text((510, 440), "L-1", fontsize=8)
    doc.save(tmp_path / "f.pdf")
    page = ln.read_page(tmp_path / "f.pdf", 0)
    nets = ln.networks(page)["networks"]
    run = max(nets, key=lambda n: n["length_pt"])
    got = ln.measure(page, nets, [{"id": run["id"]}], 1 / 9, ceiling_ft=9.0)
    assert got["fixture_drop_lf_by_system"] == {"CW": 7.25}
    assert got["fixture_drop_allowances"][0]["fixture"] == "L-1" and "allowance" in got["fixture_drop_allowances"][0]["basis"]
    given = ln.measure(page, nets, [{"id": run["id"]}], 1 / 9, fixture_drop_ft={"CW": 3.0}, ceiling_ft=9.0)
    assert given["fixture_drop_lf_by_system"] == {"CW": 3.0} and given["fixture_drop_allowances"] == []
    san = ln.measure(page, nets, [{"id": run["id"], "system": "SAN"}], 1 / 9, named={run["id"]: {"system": "SAN"}},
                     ceiling_ft=9.0)
    assert san["fixture_drop_lf_by_system"] == {}
    assert ln.CEILING_NOTE.search("CLG HT 9'-0\"") and ln.CEILING_NOTE.search("8'-6\" A.F.F. CLG")


def test_a_silt_fence_drawn_as_dashes_with_ticks_between_is_one_run():
    """JB C-105's silt fence: 14 pt dashes with two short ticks across each 22 pt gap (its linetype's symbol). The
    ticks hold the dashes together as one run; the same gaps bare, past a dash's reach, do not."""
    pen = {"width_pt": 0.0, "colour": "#000000", "dash": "", "layer": ""}
    dashes = [(x, 100.0, x + 14.0, 100.0, 0) for x in range(0, 360, 36)]
    ticks = [(x + 14.0 + d, 98.5, x + 14.0 + d, 101.5, 0) for x in range(0, 324, 36) for d in (7.0, 15.0)]
    page = {"W": 600.0, "H": 300.0, "words": [], "pens": [pen], "segs": dashes + ticks, "seg_symbol": {}}
    longest = max(ln.networks(page, min_pt=0)["networks"], key=lambda n: n["length_pt"])
    assert longest["length_pt"] >= 9 * 36
    bare = {"W": 600.0, "H": 300.0, "words": [], "pens": [pen], "segs": dashes, "seg_symbol": {}}
    assert max(n["length_pt"] for n in ln.networks(bare, min_pt=0)["networks"]) < 2 * 36


def test_a_pipe_layers_pieces_join_across_a_label_gap_with_no_label():
    """Bryan SP25's sanitary on C-SSWR-PIPE is drawn in four pieces broken 17-30 pt apart at crossings, no word in
    the gaps: the layer names the pipe, so its straight pieces are one run. On a layer naming no pipe they stay
    apart."""
    def page_on(layer):
        pen = {"width_pt": 0.0, "colour": "#000000", "dash": "", "layer": layer}
        segs = [(0, 100, 100, 100, 0), (130, 100, 230, 100, 0), (260, 100, 360, 100, 0)]
        return {"W": 600.0, "H": 300.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    joined = ln.networks(page_on("24003-dsn|C-SSWR-PIPE"), min_pt=0)["networks"]
    assert max(n["length_pt"] for n in joined) >= 340
    apart = ln.networks(page_on("A-WALL"), min_pt=0)["networks"]
    assert max(n["length_pt"] for n in apart) <= 101


def test_a_bridge_may_turn_where_the_run_leaves_a_cleanouts_ring(tmp_path):
    """Tallahassee's 4" sanitary service turns 45 degrees at a cleanout, then runs on behind its '4" SAN' label: the
    gap from the cleanout's ring to the next reach is run, though it does not carry on the reach's direction. Away
    from a ring the same turn is no bridge."""
    def build(ring):
        doc = fitz.open()
        p = doc.new_page(width=600, height=400)
        p.draw_line((100, 300), (200, 200), width=1.0)
        p.draw_line((245, 200), (400, 200), width=1.0)
        if ring:
            p.draw_circle((203, 197), 4.0, width=0.3)
        doc.save(tmp_path / f"b{ring}.pdf")
        page = ln.read_page(tmp_path / f"b{ring}.pdf", 0)
        nets = ln.networks(page)["networks"]
        runs = sorted((n for n in nets if n["pen"] == nets[0]["pen"] and n["length_pt"] > 100), key=lambda n: n["bbox"][0])
        picks = [{"id": runs[0]["id"]}, {"id": runs[1]["id"]}]
        return ln.measure(page, nets, picks, 0.1)
    assert len(build(True)["bridges"]) == 1
    assert build(False)["bridges"] == []


def test_between_names_the_network_joining_two_clicks_and_how_far_it_walks():
    """Neptune C-23: asked for the curb between two clicks, the model walked the long way round the island (436 ft for
    307). between lists the networks passing near both points, each walked between them, best first, with a ready
    pick; a line near only one point is not listed."""
    import systems_api
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    other = {"width_pt": 0.5, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(100, 100, 400, 100, 0), (400, 100, 400, 300, 0),          # the run: east then south
            (100, 140, 300, 140, 1)]                                   # a line near the first click only
    page = {"W": 600.0, "H": 400.0, "words": [], "pens": [pen, other], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    got = systems_api.between(page, nets, 0.1, [105 / 600, 103 / 400], [398 / 600, 295 / 400])
    assert len(got) == 1 and got[0]["pick"]["id"] == got[0]["id"]
    assert abs(got[0]["walk_ft"] - 50.0) < 0.5 and got[0]["detour"] > 1.3   # end to end: 300 + 200 pt


def test_between_chains_a_run_drawn_as_pieces_when_no_one_network_joins_the_points():
    """Tinker's comm trench and Troope P100's 3/4\" CW are drawn as pieces of one pen broken at labels and fittings:
    no single network joins the two clicks, so between chains the pen's pieces near and between them (an ids pick
    measure_systems walks), never when one network already joins them about straight."""
    import systems_api
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(100, 100, 200, 100, 0), (240, 100, 300, 100, 0), (340, 100, 440, 100, 0)]   # three pieces, 40 pt gaps
    page = {"W": 600.0, "H": 400.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    nets = [n for n in ln.networks(page, min_pt=24)["networks"]]
    got = systems_api.between(page, nets, 0.1, [102 / 600, 103 / 400], [438 / 600, 97 / 400])
    assert got and "ids" in got[0]["pick"] and abs(got[0]["walk_ft"] - 34.0) < 0.5


def test_snap_lands_a_click_on_the_runs_end_turn_or_line_under_it():
    """Point at a run: two rough clicks miss a run's ends by a tee or a turn (38 of 100 held-out runs pass from clicks
    0.8% of the page off, 66 from clicks 0.1% off), so the canvas snaps each click to the drawn line under it, then
    to that line's end or turn nearby, else to the point under the click; a click on nothing stays where it was."""
    import systems_api
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(100, 100, 400, 100, 0), (400, 100, 400, 300, 0)]          # east then south: ends and a turn
    page = {"W": 600.0, "H": 400.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    end = systems_api.snap(page, nets, [104 / 600, 103 / 400], 0.01)
    assert end["snapped"] and end["kind"] == "end" and end["at"] == [round(100 / 600, 5), 0.25]
    turn = systems_api.snap(page, nets, [397 / 600, 104 / 400], 0.01)
    assert turn["kind"] == "turn" and turn["at"] == [round(400 / 600, 5), 0.25]
    mid = systems_api.snap(page, nets, [250 / 600, 103 / 400], 0.01)
    assert mid["kind"] == "line" and mid["at"] == [round(250 / 600, 5), 0.25]
    none = systems_api.snap(page, nets, [250 / 600, 250 / 400], 0.01)
    assert not none["snapped"] and none["at"] == [round(250 / 600, 5), 0.625]


def test_a_between_pick_measures_the_length_between_listed():
    """between listed a walk and measure_systems returned another for the same pick (held-out 100: walk 66 passes,
    its pick measured 60): an end carried on to a ring's centre or a device crossed differently. A between pick is
    marked walked, measured exactly as listed."""
    import systems_api
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(100, 100, 400, 100, 0), (400, 100, 400, 300, 0)]
    page = {"W": 600.0, "H": 400.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    row = systems_api.between(page, nets, 0.1, [104 / 600, 103 / 400], [398 / 600, 296 / 400])[0]
    assert row["pick"]["walked"] is True
    got = ln.measure(page, nets, [row["pick"]], 0.1)
    assert abs(got["total_lf"] - row["walk_ft"]) < 0.05
    via = systems_api.between(page, nets, 0.1, [104 / 600, 103 / 400], [398 / 600, 296 / 400], via=[0.5, 0.25])[0]
    assert via["pick"]["via"] == [[0.5, 0.25]]


def test_pointed_run_measures_the_run_between_two_clicks_for_the_canvas():
    """Point at a run on the canvas: two snapped clicks in, the run between them measured out (runs the canvas draws,
    LF, the other walks) with no model in the loop; a click pair no line joins says so."""
    import systems_api
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(100, 100, 400, 100, 0), (400, 100, 400, 300, 0)]
    page = {"W": 600.0, "H": 400.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    got = systems_api.pointed_run(page, nets, 0.1, [100 / 600, 0.25], [400 / 600, 0.75])
    assert got["status"] == "ok" and abs(got["total_lf"] - 50.0) < 0.05
    assert got["runs"][0]["points_norm"][0] == [round(100 / 600, 6), 0.25]
    none = systems_api.pointed_run(page, nets, 0.1, [0.1, 0.9], [0.2, 0.95])
    assert none["status"] == "none" and "No drawn line" in none["message"]


def test_pointed_run_steps_through_the_walks_that_join_the_points():
    """Tab on the canvas: two lines join the clicks (a pipe and the line beside it), choice measures the next one."""
    import systems_api
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    other = {"width_pt": 0.5, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(100, 100, 400, 100, 0), (100, 104, 100, 160, 1), (100, 160, 400, 160, 1), (400, 160, 400, 104, 1)]
    page = {"W": 600.0, "H": 400.0, "words": [], "pens": [pen, other], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    first = systems_api.pointed_run(page, nets, 0.1, [100 / 600, 102 / 400], [400 / 600, 102 / 400])
    second = systems_api.pointed_run(page, nets, 0.1, [100 / 600, 102 / 400], [400 / 600, 102 / 400], choice=1)
    assert first["choices"] == 2 and first["choice"] == 0 and abs(first["total_lf"] - 30.0) < 0.1
    assert second["choice"] == 1 and second["total_lf"] > 35
    assert systems_api.pointed_run(page, nets, 0.1, [100 / 600, 102 / 400], [400 / 600, 102 / 400], choice=2)["choice"] == 0


def test_pick_a_run_and_all_like_this():
    """Pick a run: the line under the cursor comes back whole with its LF; All like this: every run in its pen on
    the sheet, longest first, with LF summed by size; a line in another pen is not one of them."""
    import systems_api
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": "E-CONDUIT"}
    other = {"width_pt": 0.3, "colour": "#000000", "dash": "", "layer": "A-WALL"}
    segs = [(100, 100, 400, 100, 0), (400, 100, 400, 300, 0),          # conduit 1: 50 ft
            (100, 350, 300, 350, 0),                                   # conduit 2: 20 ft
            (100, 200, 300, 200, 1)]                                   # a wall line
    page = {"W": 600.0, "H": 400.0, "words": [], "pens": [pen, other], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    got = systems_api.network_at(page, nets, 0.1, [250 / 600, 102 / 400], 0.01)
    assert got["status"] == "ok" and abs(got["total_lf"] - 50.0) < 0.1 and got["layer"] == "E-CONDUIT"
    like = systems_api.networks_like(page, nets, 0.1, got["id"])
    assert [round(n["total_lf"]) for n in like["networks"]] == [50, 20] and abs(like["total_lf"] - 70.0) < 0.1
    assert abs(sum(like["lf_by_size"].values()) - 70.0) < 0.1 and "E-CONDUIT" in like["pen_style"]
    assert systems_api.network_at(page, nets, 0.1, [0.9, 0.95], 0.01)["status"] == "none"


def test_pick_a_run_prefers_the_run_over_the_grey_background_beside_it():
    """Berkeley P1.01: the architecture drawn grey under the pipe, a hair nearer the cursor: the pipe is the run."""
    import systems_api
    pipe = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": "P-SANR"}
    grey = {"width_pt": 0.5, "colour": "#999999", "dash": "", "layer": "I-WALL"}
    segs = [(100, 100, 400, 100, 0), (100, 103, 400, 103, 1)]
    page = {"W": 600.0, "H": 400.0, "words": [], "pens": [pipe, grey], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    got = systems_api.network_at(page, nets, 0.1, [250 / 600, 102.5 / 400], 0.01)
    assert got["status"] == "ok" and got["layer"] == "P-SANR"
    alone = systems_api.network_at(page, nets, 0.1, [250 / 600, 104 / 400], 0.002)
    assert alone["layer"] == "I-WALL"                          # only the grey line within reach: it is the one


def test_a_short_dashed_run_is_a_network_but_a_short_solid_tick_is_not():
    """Elm Creek S11: the NMC bored under the road is two dashed lines 23 pt long at 1"=100' (32.5 ft), under the
    24 pt a letter or tick is held to; a pen with a dash pattern draws linetypes, so its short runs are kept."""
    dashed = {"width_pt": 0.84, "colour": "#000000", "dash": "9 4.4", "layer": ""}
    solid = {"width_pt": 0.84, "colour": "#000000", "dash": "", "layer": ""}
    segs = [(100, 100, 116, 112, 0), (300, 100, 316, 112, 1)]          # 20 pt each
    page = {"W": 600.0, "H": 400.0, "words": [], "pens": [dashed, solid], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page)["networks"]
    assert [n["pen"] for n in nets] == [0]


def test_pointed_run_goes_through_several_clicks_in_order():
    """A long run round several corners: the estimator clicks along it and the walk goes through every click in
    order; without them it takes the shorter way round the loop."""
    import systems_api
    pen = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""}
    # a square loop 300 x 200 pt: start and end both on the bottom edge, the run goes the long way round
    segs = [(100, 300, 400, 300, 0), (400, 300, 400, 100, 0), (400, 100, 100, 100, 0), (100, 100, 100, 300, 0)]
    page = {"W": 600.0, "H": 400.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    a, b = [150 / 600, 300 / 400], [350 / 600, 300 / 400]
    short = systems_api.pointed_run(page, nets, 0.1, a, b)
    assert abs(short["total_lf"] - 20.0) < 0.2                   # straight along the bottom
    long_ = systems_api.pointed_run(page, nets, 0.1, a, b, [[100 / 600, 200 / 400], [250 / 600, 100 / 400], [400 / 600, 200 / 400]])
    assert abs(long_["total_lf"] - 80.0) < 0.5                   # 5 + 20 + 30 + 20 + 5 round the loop


def test_a_box_picks_the_runs_drawn_inside_it():
    """Pick a run by box: the runs mostly inside it, measured whole, in the hovered run's pen when given"""
    import systems_api as sa
    page = {"W": 600.0, "H": 600.0, "words": [], "pens": [{"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""},
                                                          {"width_pt": 0.25, "colour": "#000000", "dash": "", "layer": ""}],
            "segs": [(100, 100, 400, 100, 0), (400, 100, 400, 300, 0), (100, 450, 300, 450, 0), (100, 520, 500, 520, 1)],
            "symbol_segs": set(), "seg_symbol": {}}
    nets = ln.networks(page)["networks"]
    got = sa.networks_in_box(page, nets, 0.1, (80 / 600, 80 / 600, 420 / 600, 470 / 600))
    assert sorted(round(r["total_lf"]) for r in got["networks"]) == [20, 50] and got["total_lf"] == 70.0
    wide = sa.networks_in_box(page, nets, 0.1, (0.0, 0.0, 1.0, 1.0), pen=0)
    assert sorted(round(r["total_lf"]) for r in wide["networks"]) == [20, 50]       # the 0.25 pt wall line: another pen
    assert sa.networks_in_box(page, nets, 0.1, (0.9, 0.9, 0.95, 0.95))["status"] == "none"


def test_tab_reaches_the_next_run_under_the_cursor():
    """Pick a run: two pipes drawn side by side 2 pt apart (a cold and a hot water line) - the nearer one under the
    cursor, Tab (nth) the other, cycling back"""
    import systems_api as sa
    page = {"W": 600.0, "H": 600.0, "words": [], "pens": [{"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": ""},
                                                          {"width_pt": 1.0, "colour": "#0000ff", "dash": "", "layer": ""}],
            "segs": [(100, 100, 400, 100, 0), (100, 102, 300, 102, 1)], "symbol_segs": set(), "seg_symbol": {}}
    nets = ln.networks(page)["networks"]
    first = sa.network_at(page, nets, 0.1, (200 / 600, 100.6 / 600), 0.01)
    second = sa.network_at(page, nets, 0.1, (200 / 600, 100.6 / 600), 0.01, nth=1)
    again = sa.network_at(page, nets, 0.1, (200 / 600, 100.6 / 600), 0.01, nth=2)
    assert first["under"] == 2 and round(first["total_lf"]) == 30 and round(second["total_lf"]) == 20
    assert again["id"] == first["id"]


def test_a_run_tool_refused_says_why(ws):
    """A scan (no vector lines) and an unscaled sheet answer the run tools with the reason, never a silent nothing"""
    client, root = ws
    (root / "p1" / "source").mkdir()
    doc = fitz.open()
    doc.new_page(width=600, height=600).insert_text((100, 100), "SCANNED SHEET", fontsize=12)
    lines = doc.new_page(width=600, height=600)
    lines.draw_line((100, 100), (400, 100), width=1.0)
    doc.save(root / "p1" / "source" / "scan.pdf")
    snap = client.get("/api/projects/p1/canvas/systems-snap", params={"sheet": "scan.pdf#1", "x": 0.5, "y": 0.5, "r": 0.01}, headers=HDR)
    assert snap.status_code == 422 and "no vector linework" in snap.json()["detail"]
    net = client.get("/api/projects/p1/canvas/systems-network", params={"sheet": "scan.pdf#2", "x": 0.4, "y": 1 / 6, "r": 0.01}, headers=HDR)
    assert net.status_code == 422 and "scale" in net.json()["detail"]


def test_a_hand_drawn_line_takes_the_system_of_the_run_it_follows():
    """Linear tool, drawn along: a line drawn by hand a little off a cold water pipe (its CAD layer names it) follows
    it, so it takes CW; a line crossing the pipe, or one only half along it, takes nothing."""
    import systems_api
    pipe = {"width_pt": 1.0, "colour": "#000000", "dash": "", "layer": "P-CWTR-PIPE"}
    wall = {"width_pt": 0.3, "colour": "#000000", "dash": "", "layer": "A-WALL"}
    segs = [(100, 100, 400, 100, 0), (400, 100, 400, 300, 0),          # the CW pipe: 50 ft
            (100, 200, 300, 200, 1)]                                   # a wall line
    page = {"W": 600.0, "H": 400.0, "words": [], "pens": [pipe, wall], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    hand = [[120 / 600, 101.5 / 400], [398 / 600, 101.5 / 400], [398.5 / 600, 280 / 400]]
    got = systems_api.drawn_along(page, nets, 0.1, hand)
    assert got["status"] == "ok" and got["system"] == "CW" and got["covered"] > 0.95
    assert systems_api.drawn_along(page, nets, 0.1, [[250 / 600, 50 / 400], [250 / 600, 150 / 400]])["status"] == "none"
    half = systems_api.drawn_along(page, nets, 0.1, [[100 / 600, 101 / 400], [400 / 600, 101 / 400], [400 / 600, 30 / 400],
                                                     [100 / 600, 30 / 400]])
    assert half["system"] is None and 0.3 < half["covered"] < 0.6


def test_a_read_sheet_is_kept_on_disk_and_read_again_when_the_pdf_changes(tmp_path):
    """sheet_networks with cache_dir: the second read after a restart (the in-memory caches cleared) comes off disk
    with the same networks; a changed PDF is read again; a folder that cannot be written still answers."""
    pdf, cache = tmp_path / "set.pdf", tmp_path / "cache"
    _sheet(pdf)
    first = ln.sheet_networks(pdf, 15, cache_dir=cache)
    assert len(list(cache.glob("*.pickle"))) == 1
    ln._sheet_on_disk.cache_clear(); ln._sheet_cached.cache_clear()
    again = ln.sheet_networks(pdf, 15, cache_dir=cache)
    assert [n["id"] for n in again["networks"]] == [n["id"] for n in first["networks"]]
    doc = fitz.open(pdf); doc[15].draw_line((100, 600), (900, 600), width=1.0); doc.save(tmp_path / "v2.pdf")
    (tmp_path / "v2.pdf").replace(pdf)
    ln.sheet_networks(pdf, 15, cache_dir=cache)
    assert len(list(cache.glob("*.pickle"))) == 2
    blocked = tmp_path / "a-file"
    blocked.write_text("")
    assert ln.sheet_networks(pdf, 15, cache_dir=blocked / "sub")["networks"]


def test_point_at_a_run_down_a_double_line_duct_measures_its_centreline():
    """A duct drawn as its two faces 24 pt apart, round a corner: a click in the middle snaps to the centreline
    (one near a face stays on the face), and the run clicked down the middle (its ends and its corner) is measured
    on the centreline, not along either face."""
    import systems_api
    pen = {"width_pt": 0.5, "colour": "#000000", "dash": "", "layer": "M-DUCT"}
    segs = [(100, 100, 400, 100, 0), (400, 100, 400, 300, 0),          # the outer face
            (100, 124, 376, 124, 0), (376, 124, 376, 300, 0)]          # the inner face
    page = {"W": 600.0, "H": 400.0, "words": [], "pens": [pen], "segs": segs, "seg_symbol": {}}
    nets = ln.networks(page, min_pt=24)["networks"]
    mid = systems_api.snap(page, nets, [250 / 600, 109 / 400], 0.05)
    assert mid["kind"] == "centre" and abs(mid["at"][1] * 400 - 112) < 0.6
    assert systems_api.snap(page, nets, [250 / 600, 102 / 400], 0.05)["kind"] != "centre"
    got = systems_api.pointed_run(page, nets, 0.1, [100 / 600, 112 / 400], [388 / 600, 300 / 400], via=[[388 / 600, 112 / 400]])
    assert got["status"] == "ok" and got.get("band")
    assert abs(got["total_lf"] - 47.6) < 0.03 * 47.6, got["total_lf"]


def test_legend_pages_of_an_indexed_set_come_from_the_index_never_a_whole_set_read(tmp_path, monkeypatch):
    """Reading every page of a large set for its linetype legend held PDFium's process lock for a minute or more, and
    every drawing render waited behind it (live 2026-10-29); an indexed set's text is in the plan index."""
    import linear_networks
    import pdfdoc
    import plan_index
    import store
    record = store.create_project("Fictional Clinic", owner="Pat Manager")
    pdf = store.PROJECTS_DIR / record["id"] / "source" / "plumbing.pdf"
    pdf.write_bytes(b"%PDF-1.4 fictional")
    monkeypatch.setattr(plan_index, "plan_files", lambda d, r: [{"name": "plumbing.pdf", "sha256": "ab" * 32}])
    monkeypatch.setattr(plan_index, "pages_for", lambda d, sha: [
        {"page": 1, "lines": [["FIRST FLOOR PLAN"]]},
        {"page": 2, "lines": [["PLUMBING LEGEND"], ["HOT WATER"], ["COLD WATER"], ["SANITARY"], ["VENT"]]}])
    monkeypatch.setattr(pdfdoc, "open_pdf", lambda *a, **k: pytest.fail("the whole set was read from the PDF"))
    assert linear_networks.legend_pages(pdf) == [1]
