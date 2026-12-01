"""The floor hatch read from the PDF's vectors (hatch_match.py): line statistics of a room against the legend swatches.
Patterns below are drawn in code, not taken from any project."""
import math

import hatch_match as HM

RECT = (0.0, 0.0, 60.0, 60.0)


def _hexes(step=4.0, r=1.2):
    segs = []
    for i in range(15):
        for j in range(15):
            cx, cy = i * step + (step / 2 if j % 2 else 0), j * step
            pts = [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))) for a in range(0, 360, 60)]
            segs += [(*pts[k], *pts[(k + 1) % 6]) for k in range(6)]
    return segs


def _bond(course=1.5, joint=6.0):
    segs = [(0.0, y * course, 60.0, y * course) for y in range(41)]
    for y in range(40):
        off = joint / 2 if y % 2 else 0.0
        segs += [(off + k * joint, y * course, off + k * joint, (y + 1) * course) for k in range(10)]
    return segs


def _planks(course=3.0, joint=18.0):
    segs = [(0.0, y * course, 60.0, y * course) for y in range(21)]
    for y in range(20):
        off = (y % 3) * joint / 3
        segs += [(off + k * joint, y * course, off + k * joint, (y + 1) * course) for k in range(4)]
    return segs


def _crosshatch(step=8.0):
    segs = []
    for k in range(-8, 16):
        segs += [(k * step, 0.0, k * step + 60.0, 60.0), (k * step + 60.0, 0.0, k * step, 60.0)]
    return [c for c in (HM._clip(s, RECT) for s in segs) if c]


def _swatches():
    return {code: {"sig": HM.signature(segs, RECT)} for code, segs in
            (("CPT-1", _hexes()), ("TL-1", _bond()), ("LVT-1", _planks()))}


def _match(segs):
    sig = HM.signature(segs, RECT)
    ranked = sorted((HM.distance(sig, v["sig"]), c) for c, v in _swatches().items())
    return ranked[0][1] if ranked[0][0] <= HM.MATCH_MAX and ranked[1][0] >= HM.MARGIN * ranked[0][0] else None


def test_each_pattern_reads_as_its_own_swatch():
    assert _match(_hexes(step=4.2)) == "CPT-1"
    assert _match(_bond(course=1.6)) == "TL-1"
    assert _match(_planks(course=3.2)) == "LVT-1"


def test_a_hatch_the_legend_does_not_draw_matches_nothing():
    # the long diagonal crosshatch over existing areas (Office Building A161A offices A104-A107) is in no finish legend
    assert _match(_crosshatch()) is None


def test_a_window_with_almost_no_lines_is_no_hatch():
    assert HM.signature([(0, 0, 60, 60), (60, 0, 0, 60)], RECT) is None


def test_a_misprinted_legend_code_names_its_schedule_code():
    # the sheet prints PFT-2 beside the swatch the schedule calls PTF-2
    codes = {"PTF2": "PTF-2", "PTF3": "PTF-3", "CPT2": "CPT-2"}
    assert HM._code_for("PFT-2", codes) == "PTF-2" and HM._code_for("CPT-2", codes) == "CPT-2"
    assert HM._code_for("XYZ-2", codes) is None


def test_a_room_with_the_sheets_not_in_scope_hatch_reads_as_out_of_scope():
    # Office Building: a crosshatched swatch beside "CROSS HATCH INDICATES / AREAS NOT PART OF SCOPE." on every plan sheet
    scope = [{"sig": HM.signature(_crosshatch(), RECT), "note": "CROSS HATCH INDICATES AREAS NOT PART OF SCOPE."}]
    sig = HM.signature(_crosshatch(step=8.5), RECT)
    d_out = HM.distance(sig, scope[0]["sig"])
    nearest_finish = min(HM.distance(sig, v["sig"]) for v in _swatches().values())
    assert d_out <= HM.MATCH_MAX and nearest_finish >= HM.MARGIN * d_out
    assert HM._SCOPE_NOTE.search("AREAS NOT PART OF SCOPE.") and HM._SCOPE_NOTE.search("N.I.C.")
    assert not HM._SCOPE_NOTE.search("SEE SCOPE OF WORK")
