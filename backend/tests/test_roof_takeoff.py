"""roof_takeoff on small constructed geometry (pt, 18 pt per ft = 1/4" = 1'-0"). Real-sheet evidence is in the PR."""
import math

import pytest
from shapely.geometry import Polygon

import roof_takeoff as rt

FT = 18.0
PEN = ((0.0, 0.0, 0.0), 1.02, False)


def _rect_segs(x0, y0, x1, y1, pen=PEN):
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    return [(a[0], a[1], b[0], b[1], pen) for a, b in zip(pts, pts[1:])]


def _ft(v):
    return v * FT


def _hip_faces():
    """A 40 x 20 ft hip roof: ridge 20 ft along x, four hips at 45 degrees."""
    a, b, c, d = (0, 0), (_ft(40), 0), (_ft(40), _ft(20)), (0, _ft(20))
    r0, r1 = (_ft(10), _ft(10)), (_ft(30), _ft(10))
    return [Polygon([a, b, r1, r0]), Polygon([b, c, r1]), Polygon([c, d, r0, r1]), Polygon([d, a, r0])]


def _by_type(edges):
    out = {}
    for e in edges:
        out[e["type"]] = out.get(e["type"], 0.0) + e["plan"] / FT
    return out


def test_hip_roof_solves_uniquely_and_types_every_edge():
    F = _hip_faces()
    sol = rt.solve_planes(F)
    assert sol["ok"], sol
    lf = _by_type(rt.classify(F, sol, None))
    assert lf["ridge"] == pytest.approx(20.0)
    assert lf["hip"] == pytest.approx(4 * math.hypot(10, 10))
    assert lf["eave"] == pytest.approx(120.0)
    assert "valley" not in lf and "rake" not in lf


def test_hip_true_lengths_and_sloped_area_at_4_in_12():
    F = _hip_faces()
    sol = rt.solve_planes(F)
    k = 4 / 12
    hips = [e for e in rt.classify(F, sol, None) if e["type"] == "hip"]
    true = sum(math.hypot(e["plan"], e["rise"] * k) for e in hips) / FT
    # a 45-degree hip over a 10 ft run rises 10 * 4/12 ft
    assert true == pytest.approx(4 * math.sqrt(10 ** 2 + 10 ** 2 + (10 * k) ** 2))
    plan = sum(f.area for f in F) / FT ** 2
    assert plan == pytest.approx(800.0)


def test_gable_reads_rakes_and_ridge():
    F = [Polygon([(0, 0), (_ft(40), 0), (_ft(40), _ft(10)), (0, _ft(10))]),
         Polygon([(0, _ft(10)), (_ft(40), _ft(10)), (_ft(40), _ft(20)), (0, _ft(20))])]
    sol = rt.solve_planes(F)
    assert sol["ok"], sol
    lf = _by_type(rt.classify(F, sol, None))
    assert lf == pytest.approx({"ridge": 40.0, "eave": 80.0, "rake": 40.0})


def test_flat_box_is_not_a_pitched_roof():
    # one closed face: every outline edge would have to be an eave at z = 0 or a rake: no plane fits -> withheld, why given
    sol = rt.solve_planes([Polygon([(0, 0), (_ft(10), 0), (_ft(10), _ft(10)), (0, _ft(10))])])
    assert not sol["ok"] and "no plane assignment" in sol["why"]


def test_two_faces_sharing_an_edge_read_as_one_gable():
    F = [Polygon([(0, 0), (_ft(10), 0), (_ft(10), _ft(10)), (0, _ft(10))]),
         Polygon([(_ft(10), 0), (_ft(20), 0), (_ft(20), _ft(10)), (_ft(10), _ft(10))])]
    sol = rt.solve_planes(F)
    assert sol["ok"]
    assert _by_type(rt.classify(F, sol, None)) == pytest.approx({"ridge": 10.0, "eave": 20.0, "rake": 40.0})


def test_wall_left_out_types_headwall():
    """A shed roof against a wall: the edge on the wall is a headwall, not an unexplained outline edge."""
    F = [Polygon([(0, 0), (_ft(20), 0), (_ft(20), _ft(10)), (0, _ft(10))])]
    F2 = F + [Polygon([(_ft(20), 0), (_ft(30), 0), (_ft(30), _ft(10)), (_ft(20), _ft(10))])]
    wall = Polygon([(0, _ft(10)), (_ft(30), _ft(10)), (_ft(30), _ft(12)), (0, _ft(12))])
    sol = rt.solve_planes(F2, wall)
    # two coplanar sheds or a valley pair could both fit a wall-backed rectangle; either way nothing is guessed
    if sol["ok"]:
        types = {e["type"] for e in rt.classify(F2, sol, wall)}
        assert "headwall" in types
    else:
        assert sol["why"]


def test_low_slope_field_parapet_and_panel_roof():
    """A 60 x 40 ft field inside a 1 ft parapet, plus a standing-seam canopy of 8 seam strips outside it."""
    segs = _rect_segs(_ft(10), _ft(10), _ft(72), _ft(52))            # parapet outside face
    segs += _rect_segs(_ft(11), _ft(11), _ft(71), _ft(51))           # inside face = the field
    # canopy 16 x 8 ft hung off the south parapet, seams every 2 ft
    segs += _rect_segs(_ft(20), _ft(52), _ft(36), _ft(60))
    segs += [(_ft(20 + 2 * i), _ft(52), _ft(20 + 2 * i), _ft(60), PEN) for i in range(1, 8)]
    got = rt.low_slope(segs, FT, (_ft(200), _ft(150)))
    assert got is not None
    assert got["field"].area / FT ** 2 == pytest.approx(2400.0)
    assert got["field"].length / FT == pytest.approx(200.0)
    assert got["ring"]["thickness_ft"] == pytest.approx(1.0, abs=0.05)
    assert got["ring"]["lf"] == pytest.approx(200.0, abs=1.0)
    assert len(got["others"]) == 1 and got["others"][0].area / FT ** 2 == pytest.approx(128.0, rel=0.01)


def test_low_slope_without_parapet_withholds_it():
    segs = _rect_segs(_ft(10), _ft(10), _ft(70), _ft(50))
    got = rt.low_slope(segs, FT, (_ft(200), _ft(150)))
    assert got["field"].area / FT ** 2 == pytest.approx(2400.0)
    assert got["ring"] is None


def test_equipment_box_outside_the_field_is_not_roof():
    segs = _rect_segs(_ft(10), _ft(10), _ft(70), _ft(50))
    segs += _rect_segs(_ft(80), _ft(10), _ft(90), _ft(20))             # a 100 SF box with no seams
    got = rt.low_slope(segs, FT, (_ft(200), _ft(150)))
    assert got["others"] == [] and len(got["not_roof"]) == 1


def test_break_line_gap_is_bridged():
    o = _ft(10)                                                       # off the sheet frame
    segs = [(o, o, o + _ft(30), o, PEN), (o + _ft(30) + 10, o, o + _ft(60), o, PEN),     # a 10 pt break in one side
            (o + _ft(60), o, o + _ft(60), o + _ft(40), PEN), (o + _ft(60), o + _ft(40), o, o + _ft(40), PEN),
            (o, o + _ft(40), o, o, PEN)]
    got = rt.low_slope(segs, FT, (_ft(200), _ft(150)))
    assert got is not None and got["field"].area / FT ** 2 == pytest.approx(2400.0, rel=0.002)


@pytest.mark.parametrize("text,inch", [("SCALE: 1/4\" = 1'-0\"", 0.25), ("1/8\" = 1'-0\"", 0.125),
                                       ("SCALE: 1\" = 1'-0\"", 1.0), ("1 1/2\" = 1'-0\"", 1.5)])
def test_scale_text(text, inch):
    m = rt._SCALE.search(text)
    assert m and rt._inches(m.group(1)) == pytest.approx(inch)


@pytest.mark.parametrize("text,low,pitch", [("ROOF SLOPE 1/4\" PER FOOT MINIMUM", 0.25, None),
                                            ("SLOPE 1/8\" PER FT", 0.125, None),
                                            ("SLOPE 4/12", None, 4.0), ("ROOF PITCH 6:12", None, 6.0)])
def test_slope_text(text, low, pitch):
    m = rt._LOW.search(text)
    assert (rt._inches(m.group(1)) if m else None) == low
    p = rt._PITCH.search(text) if not m else None
    assert (float(p.group(1)) if p else None) == pitch


# ── the route and the chat's server-written reply ─────────────────────────────────────────────────────────────────────
from test_agent_shapes import HDR, _read_doc, ws  # noqa: E402,F401 — ws is a fixture


def _roof_sheet(path, pages=16):
    """The ws fixture's sheet 16 (units_per_px 0.05: 10 pt per ft): a 60 x 40 ft membrane field in a 1 ft parapet, a
    16 x 8 ft standing-seam canopy off its south side, three RD tags."""
    import pdf_fixtures as fitz
    doc = fitz.open()
    for _ in range(pages - 1):
        doc.new_page(width=1200, height=800)
    p = doc.new_page(width=1200, height=800)
    k = dict(width=1.02, color=(0, 0, 0))
    p.draw_rect(fitz.Rect(100, 100, 720, 520), **k)
    p.draw_rect(fitz.Rect(110, 110, 710, 510), **k)
    p.draw_rect(fitz.Rect(200, 520, 360, 600), **k)
    for i in range(1, 8):
        p.draw_line((200 + 20 * i, 520), (200 + 20 * i, 600), **k)
    for x, y in ((200, 200), (400, 300), (600, 400)):
        p.insert_text((x, y), "RD", fontsize=7)
    p.insert_text((300, 260), "ROOF SLOPE 1/4\" PER FOOT", fontsize=7)
    p.insert_text((800, 700), "ROOF PLAN", fontsize=12)
    doc.save(path)


def test_the_route_proposes_roof_areas_as_pencil_and_returns_quantities(ws):
    client, root = ws
    (root / "p1" / "source").mkdir()
    _roof_sheet(root / "p1" / "source" / "plan.pdf")
    out = client.post("/api/projects/p1/canvas/roof-takeoff", json={"sheet_id": "plan.pdf#16"}, headers=HDR).json()
    assert out["status"] == "done" and out["kind"] == "low-slope", out
    assert out["plan_sf"] == pytest.approx(2400.0)
    assert out["parapet"]["lf"] == pytest.approx(200.0, abs=1.0) and out["parapet"]["thickness_ft"] == pytest.approx(1.0, abs=0.05)
    assert out["counts"]["tags"] == {"roof drain": 3}
    assert out["proposed_count"] == 2
    doc = _read_doc(root)
    conds = {c["id"]: c for c in doc["conditions"] if c.get("trade") == "roofing"}
    assert {c["finish_tag"] for c in conds.values()} == {"ROOF - LOW-SLOPE FIELD", "ROOF - PANEL ROOF AREA"}
    areas = [s for s in doc["shapes"] if s.get("condition_id") in conds]
    assert len(areas) == 2 and all((s.get("origin") or {}).get("reviewed") is False for s in areas)   # pencil
    # run twice: nothing lands twice
    again = client.post("/api/projects/p1/canvas/roof-takeoff", json={"sheet_id": "plan.pdf#16"}, headers=HDR).json()
    assert again["proposed_count"] == 0




def _reroof_sheet(path):
    """A fictional reroof sheet like a Revit export (9 pt per ft = 1/8" = 1'-0"): the new ROOF PLAN of a 100 x 40 ft
    gable drawn only as thin FILLED slivers (no stroke) with its ridge as a 0.7 ft band, the ROOF DEMOLITION PLAN of the
    same roof below it in ordinary strokes, and a general-notes column down the right edge drawn as a stroked table."""
    import pdf_fixtures as fitz
    doc = fitz.open()
    p = doc.new_page(width=1600, height=1100)
    ft = 9.0
    x0, y0, L, S = 100.0, 80.0, 100 * ft, 40 * ft
    band = 0.7 * ft
    fill = dict(color=None, fill=(0, 0, 0))

    def hsliver(x, y, w):
        p.draw_rect(fitz.Rect(x, y - 0.25, x + w, y + 0.25), **fill)

    def vsliver(x, y, h):
        p.draw_rect(fitz.Rect(x - 0.25, y, x + 0.25, y + h), **fill)
    hsliver(x0, y0, L)
    hsliver(x0, y0 + S, L)
    hsliver(x0, y0 + S / 2 - band / 2, L)
    hsliver(x0, y0 + S / 2 + band / 2, L)
    vsliver(x0, y0, S)
    vsliver(x0 + L, y0, S)
    p.insert_text((x0, y0 + S + 30), "ROOF PLAN", fontsize=12)
    k = dict(width=1.0, color=(0, 0, 0))
    p.draw_rect(fitz.Rect(x0, 560, x0 + L, 560 + S), **k)
    p.insert_text((x0, 560 + S + 30), "ROOF DEMOLITION PLAN", fontsize=12)
    p.draw_rect(fitz.Rect(1220, 25, 1560, 1075), **k)                  # the notes column, top to bottom of the sheet
    for y in (60, 95, 1040):
        p.draw_line((1220, y), (1560, y), **k)
    p.insert_text((1230, 50), "1. ALL ROOF SLOPES ARE EXISTING 4:12.", fontsize=8)
    doc.save(path)


def test_a_revit_reroof_sheet_reads_the_new_gable_not_the_notes_or_the_demolition_plan(tmp_path):
    """Live 2026-11-21 (roofing trade check): the roof drawn as filled slivers was invisible, so the notes column
    "solved" as 4 roof planes (11,040 SF, eave / headwall 230 LF) and the Assistant proposed it."""
    import pdfdoc
    _reroof_sheet(tmp_path / "r.pdf")
    doc = pdfdoc.open_pdf(tmp_path / "r.pdf")
    try:
        got = rt.takeoff_page(doc[0], 9.0, None)
    finally:
        doc.close()
    assert got["ok"] and got["kind"] == "pitched" and got["pitch_in_12"] == 4
    assert got["plan_sf"] == pytest.approx(4000.0, rel=0.01)
    assert got["sloped_sf"] == pytest.approx(4000.0 * math.sqrt(1 + (4 / 12) ** 2), rel=0.01)
    assert got["edges_lf"]["ridge"] == pytest.approx(100.0, abs=0.5)
    assert got["edges_lf"]["eave"] == pytest.approx(200.0, abs=1.0)
    assert got["edges_plan_lf"]["rake"] == pytest.approx(80.0, abs=1.0)
    (area,) = got["areas"]
    assert rt.condition_tag(area["kind"]) == "ROOF - PLANES", "a pitched gable is never booked as a low-slope field"
    ys = [v[1] for v in area["verts_norm"]]
    assert max(ys) < 0.5, "on the new ROOF PLAN, not the demolition plan below it"
    assert all(v[0] < 0.7 for v in area["verts_norm"]), "never the notes column"


@pytest.mark.parametrize("label", ["EXISTING VENT", "EXISTING VENT PENETRATION", "ROOF VENT", "VTR"])
def test_a_reroofs_existing_vent_labels_count_as_vents(label):
    (name,) = [n for n, rx in rt.ITEMS if rx.search(label)][:1]
    assert name == "roof vent / jack"


def test_a_ridge_vent_in_a_note_is_not_a_vent_penetration():
    assert not any(rx.search("SHINGLES AND RIDGE VENT") for n, rx in rt.ITEMS if n == "roof vent / jack")
