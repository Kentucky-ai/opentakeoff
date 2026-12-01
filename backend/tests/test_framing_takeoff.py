"""framing_takeoff (wall_types.py): walls typed by the sheet's WALL TYPES legend hatch, measured, drawn as pencil.

Live 2026-10-19 (Multi-Trade A1.0, owner: "can we do a framing takeoff now"): the chat answered from dimension strings
and drew nothing. Pinned here: the legend's swatches and descriptions, a run per hatched wall, single vs cross hatch,
two types sharing one hatch told apart by wall thickness, by-others walls reported and never framed, studs/track/board,
and the route drawing pencil lines under one framing condition per type.
"""
import pdf_fixtures as fitz
import pdfdoc
import pytest

import wall_types
from test_agent_shapes import HDR, _read_doc, ws  # noqa: F401 — ws is a fixture

FT_PER_PT = 0.1            # the ws fixture's sheet: units_per_px 0.05, page points = 2 canvas px
GRAY, THIN, HEAVY = (0.1, 0.1, 0.1), 0.24, 0.72


def _hatch_h(page, x0, x1, y, thick, angle=45, width=THIN, color=GRAY, step=3.0):
    """A horizontal wall from x0 to x1 centred on y, hatched face to face at 45 (and/or 135) degrees."""
    x = x0
    while x + thick <= x1:
        if angle in (45, "x"):
            page.draw_line((x, y + thick / 2), (x + thick, y - thick / 2), width=width, color=color)
        if angle in (135, "x"):
            page.draw_line((x, y - thick / 2), (x + thick, y + thick / 2), width=width, color=color)
        x += step


def _hatch_v(page, x, y0, y1, thick, width=THIN, color=GRAY, step=3.0):
    y = y0
    while y + thick <= y1:
        page.draw_line((x - thick / 2, y + thick), (x + thick / 2, y), width=width, color=color)
        y += step


def _sheet(path, pages=16):
    doc = fitz.open()
    for _ in range(pages - 1):
        doc.new_page(width=1200, height=800)
    p = doc.new_page(width=1200, height=800)
    t358 = (3.625 + 2 * 0.625) / 12 / FT_PER_PT      # 4.06 pt
    t6 = (6 + 0.625) / 12 / FT_PER_PT                 # 5.52 pt
    _hatch_h(p, 100, 300, 100, t358)                  # 20 ft of 3-5/8"
    _hatch_v(p, 500, 100, 250, t358)                  # 15 ft of 3-5/8"
    _hatch_h(p, 100, 220, 300, t6)                    # 12 ft of 6" (same hatch, thicker wall)
    _hatch_h(p, 600, 700, 400, 6, angle="x")          # 10 ft of cooler wall by others (cross hatch)
    _hatch_h(p, 600, 680, 500, 6, angle="x", width=HEAVY, color=(0, 0, 0))   # 8 ft of 1-hour (heavy cross hatch)
    # the legend: swatches left of their descriptions, the title under them (N.T.S.: swatch sizes mean nothing)
    rows = [('NEW 3-5/8" METAL STUD @ 16" O.C. WALL WITH 5/8"', 'GYP. BD. EA. SIDE', 45, THIN, GRAY),
            ('NEW 6" METAL STUD WALL WITH 5/8" GYP. BD.', "ON FINISH SIDE ONLY", 45, THIN, GRAY),
            ('NEW COOLER/ FREEZER WALL BY C/F MFG.', "", "x", THIN, GRAY),
            ('NEW 1-HOUR FIRE RATED WALL W/ 20 GA. MTL STUDS @ 16" O.C.', "TO DECK EA. SIDE", "x", HEAVY, (0, 0, 0))]
    for i, (a, b, ang, w, col) in enumerate(rows):
        y = 600 + i * 30
        _hatch_h(p, 120, 200, y, 6, angle=ang, width=w, color=col)
        p.insert_text((260, y - 2), a, fontsize=7)
        if b:
            p.insert_text((260, y + 7), b, fontsize=7)
    p.insert_text((260, 740), "WALL TYPES", fontsize=9)
    doc.save(path)


def _page(tmp_path):
    _sheet(tmp_path / "plan.pdf")
    return pdfdoc.open_pdf(tmp_path / "plan.pdf")[15]


def test_walls_are_typed_by_the_legend_and_measured(tmp_path):
    out = wall_types.takeoff(_page(tmp_path), FT_PER_PT, height_ft=10)
    by = {t["label"][:12]: t for t in out["types"]}
    s358, s6 = by['NEW 3-5/8" ME'[:12]], by['NEW 6" METAL'[:12]]
    assert s358["ours"] and s358["board_sides"] == 2 and s358["stud_in"] == 3.625 and s358["spacing_in"] == 16
    assert abs(s358["lf"] - 35) < 1.5 and s358["runs"] == 2                     # 20 ft + 15 ft
    assert abs(s6["lf"] - 12) < 1.0 and s6["runs"] == 1 and s6["board_sides"] == 1   # same hatch, told by thickness
    assert s6["label"].endswith("ON FINISH SIDE ONLY")                         # a two-line description is one type
    cooler = by["NEW COOLER/ "]
    assert not cooler["ours"] and cooler["lf"] > 8 and "studs" not in cooler    # by the C/F manufacturer: never framed
    rated = by["NEW 1-HOUR F"]
    assert rated["ours"] and rated["rated"] and abs(rated["lf"] - 8) < 1.0
    lens = [r["length_ft"] for r in out["runs"] if r["type"] == s358["label"]]
    assert s358["studs"] == sum(-(-x * 12 // 16) + 1 for x in lens) == 29        # per run at 16" o.c., one extra each
    assert s358["track_lf"] == round(2 * s358["lf"], 1) and s358["board_sf"] == round(s358["lf"] * 10 * 2, 1)
    assert s6["board_sf"] == round(s6["lf"] * 10, 1)


def test_no_height_no_board_and_no_legend_no_takeoff(tmp_path):
    out = wall_types.takeoff(_page(tmp_path), FT_PER_PT)
    assert all("board_sf" not in t for t in out["types"]) and any("no wall height" in a for a in out["assumptions"])
    doc = fitz.open(); doc.new_page(width=600, height=400).draw_line((10, 10), (200, 10)); doc.save(tmp_path / "bare.pdf")
    assert wall_types.takeoff(pdfdoc.open_pdf(tmp_path / "bare.pdf")[0], FT_PER_PT)["ok"] is False


def test_the_route_draws_pencil_runs_under_a_framing_condition_per_type(ws):
    client, root = ws
    (root / "p1" / "source").mkdir()
    _sheet(root / "p1" / "source" / "plan.pdf")
    out = client.post("/api/projects/p1/canvas/framing-takeoff", json={"sheet_id": "plan.pdf#16", "height_ft": 9},
                      headers=HDR).json()
    assert out["status"] == "done" and out["proposed_count"] == 4               # 2 + 1 + 1 runs; the cooler is not ours
    doc = _read_doc(root)
    conds = {c["id"]: c for c in doc["conditions"] if c.get("trade") == "framing"}
    assert len(conds) == 3 and all(c.get("measure_kind") == "linear" for c in conds.values())
    assert all(c["params"]["height_ft"] == 9 for c in conds.values())
    assert all(c["parameter_metadata"]["height_ft"]["state"] == "candidate" for c in conds.values())
    assert all(c["parameter_metadata"]["height_ft"]["source_refs"][0]["ref"] == "height supplied to framing_takeoff" for c in conds.values())
    assert all(not c["parameter_metadata"]["height_ft"]["source_refs"][0]["sheet_id"] for c in conds.values())
    lines = [s for s in doc["shapes"] if s.get("condition_id") in conds]
    assert len(lines) == 4 and all(s["measure_role"] == "linear" and len(s["verts_norm"]) == 2 for s in lines)
    assert all((s.get("origin") or {}).get("reviewed") is False for s in lines)  # pencil, awaiting Accept
    assert "runs" not in out and "Do not re-measure" in out["next"] and "ask for it" not in out["next"]   # height given


def test_the_route_needs_the_sheet_scale(ws):
    client, root = ws
    (root / "p1" / "source").mkdir()
    _sheet(root / "p1" / "source" / "plan.pdf")
    r = client.post("/api/projects/p1/canvas/framing-takeoff", json={"sheet_id": "plan.pdf#3"}, headers=HDR)
    assert r.status_code == 422 and "scale" in r.json()["detail"]


def test_a_run_off_its_build_up_is_withheld_not_counted(tmp_path):
    """Live 2026-10-19, Set R A1.0: ~16 LF of the south wall carries the 3-5/8" hatch drawn 1.5" thick
    (the build-up is 4.9"): reported as withheld with where and why, never silently dropped or counted."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    _hatch_h(p, 100, 300, 100, (3.625 + 1.25) / 12 / FT_PER_PT)        # 20 ft at the build-up
    _hatch_h(p, 100, 260, 200, 1.3)                                     # 16 ft drawn 1.6" thick
    _hatch_h(p, 120, 200, 600, 6)
    p.insert_text((260, 598), 'NEW 3-5/8" METAL STUD @ 16" O.C. WALL WITH 5/8" GYP. BD. EA. SIDE', fontsize=7)
    p.insert_text((260, 640), "WALL TYPES", fontsize=9)
    doc.save(tmp_path / "w.pdf")
    out = wall_types.takeoff(pdfdoc.open_pdf(tmp_path / "w.pdf")[0], FT_PER_PT)
    t = out["types"][0]
    assert abs(t["lf"] - 20) < 1 and t["misfit_runs"] == 1 and out["confidence"] == "ok"
    (w,) = out["withheld"]
    assert abs(w["length_ft"] - 16) < 1 and w["drawn_thickness_in"] < 2 and w["build_up_in"] == 4.88 and len(w["line_norm"]) == 2


def test_scraps_of_hatch_read_as_low_confidence_and_draw_nothing(ws):
    """Partition-type detail sheets carry a WALL TYPES title over short hatched details: never drawn as walls."""
    client, root = ws
    (root / "p1" / "source").mkdir()
    doc = fitz.open()
    for _ in range(15):
        doc.new_page(width=1200, height=800)
    p = doc.new_page(width=1200, height=800)
    for i in range(12):                                                  # twelve 1.5 ft hatched bits
        _hatch_h(p, 100 + (i % 4) * 150, 115 + (i % 4) * 150, 100 + (i // 4) * 120, (3.625 + 1.25) / 12 / FT_PER_PT)
    _hatch_h(p, 120, 200, 600, 6)
    p.insert_text((260, 598), 'NEW 3-5/8" METAL STUD @ 16" O.C. WALL WITH 5/8" GYP. BD. EA. SIDE', fontsize=7)
    p.insert_text((260, 640), "WALL TYPES", fontsize=9)
    doc.save(root / "p1" / "source" / "plan.pdf")
    out = client.post("/api/projects/p1/canvas/framing-takeoff", json={"sheet_id": "plan.pdf#16"}, headers=HDR).json()
    # the hatch reads as scraps, so the walls are read from the linework instead (framing_any): here there are none
    assert out["status"] == "no_walls" and out["proposed_count"] == 0 and "trace_line" in out["next"]
    assert not [c for c in _read_doc(root)["conditions"] if c.get("trade") == "framing"]


def _model_sheet(path):
    t = (3.625 + 1.25) / 12 / FT_PER_PT
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    _hatch_h(p, 100, 300, 100, t)                        # wall A: 20 ft ...
    _hatch_h(p, 330, 430, 100, t)                        # ... a 3 ft door gap, then 10 ft more
    _hatch_v(p, 100, 100 + t / 2, 250, t)                # a corner at A's west end
    _hatch_v(p, 200, 100 + t / 2, 200, t)                # a tee into A's side
    _hatch_h(p, 100, 200, 400, t)                        # 3-5/8" ...
    _hatch_h(p, 200, 260, 400, 6, angle="x", width=HEAVY, color=(0, 0, 0))   # ... a 1-hour stretch on the same line ...
    _hatch_h(p, 260, 360, 400, t)                        # ... and 3-5/8" again: a type change, not an opening
    rows = [('NEW 3-5/8" METAL STUD @ 16" O.C. WALL WITH 5/8" GYP. BD. EA. SIDE', 45, THIN, GRAY),
            ('NEW 1-HOUR FIRE RATED WALL W/ 20 GA. MTL STUDS @ 16" O.C. EA. SIDE', "x", HEAVY, (0, 0, 0))]
    for i, (a, ang, w, col) in enumerate(rows):
        _hatch_h(p, 120, 200, 600 + i * 30, 6, angle=ang, width=w, color=col)
        p.insert_text((260, 598 + i * 30), a, fontsize=7)
    p.insert_text((260, 690), "WALL TYPES", fontsize=9)
    doc.save(path)


def test_openings_corners_tees_and_their_studs(tmp_path):
    _model_sheet(tmp_path / "m.pdf")
    page = pdfdoc.open_pdf(tmp_path / "m.pdf")[0]
    gap = [(315 / 1200), (100 / 800)]
    out = wall_types.takeoff(page, FT_PER_PT, height_ft=9,
                             doors=[{"mark": "101", "at": [gap[0], gap[1] + 0.01], "w_ft": 3.0, "h_ft": 7.0, "ref": "door schedule row 101"}])
    (o,) = out["openings"]                                   # the door gap; the 1-hour stretch is a type change
    assert o["mark"] == "101" and o["width_ft"] == 3.0 and o["height_ft"] == 7.0 and "door tag" in o["source"]
    kinds = sorted(j["kind"] for j in out["junctions"])
    assert kinds == ["corner", "tee"]
    t = next(x for x in out["types"] if x["label"].startswith('NEW 3-5/8"'))
    b = t["stud_breakdown"]
    assert t["openings"] == 1 and t["headers"] == 1 and t["header_lf"] == 4.0 and t["corners"] == 1 and t["tees"] == 1
    assert b["jamb"] == 4 and b["cripple"] == 3 and b["corner"] == 2 and b["tee_backer"] == 2
    assert t["studs"] == sum(b.values())
    # board: (LF x 9 ft - the 3 x 7 door) x 2 sides
    assert t["board_sf"] == round((t["lf"] * 9 - 21) * 2, 1)


def test_a_door_tag_beside_a_wall_with_no_opening_is_reported(tmp_path):
    _model_sheet(tmp_path / "m.pdf")
    page = pdfdoc.open_pdf(tmp_path / "m.pdf")[0]
    out = wall_types.takeoff(page, FT_PER_PT, doors=[{"mark": "102", "at": [150 / 1200, 105 / 800], "w_ft": 3.0}])
    assert out["openings"][0].get("mark") is None
    (d,) = out["doors_off_walls"]
    assert d["mark"] == "102" and "no opening" in d["why"]


def test_the_route_warns_on_a_renovation_sheet_it_cannot_tell_new_walls_from_existing(ws):
    """USDA Building 63 AE101: the plan is all 'existing wall to remain' and the framing run listed every wall as new with
    no word. The walls are still drawn as pencil (Keep / Dismiss), under a warning in the answer, never a smaller one."""
    client, root = ws
    (root / "p1" / "source").mkdir()
    doc = fitz.open()
    for _ in range(15):
        doc.new_page(width=1200, height=800)
    p = doc.new_page(width=1200, height=800)
    for x0, y0, x1, y1 in ((100, 200, 500, 200), (100, 500, 500, 500), (100, 200, 100, 500), (500, 200, 500, 500),
                           (300, 200, 300, 500)):
        nx, ny = (0, 2) if y0 == y1 else (2, 0)
        p.draw_line((x0 - nx, y0 - ny), (x1 - nx, y1 - ny), width=0.3)
        p.draw_line((x0 + nx, y0 + ny), (x1 + nx, y1 + ny), width=0.3)
    for i in range(3):
        p.insert_text((120, 560 + 14 * i), "EXISTING WALL TO REMAIN", fontsize=7)
    doc.save(root / "p1" / "source" / "plan.pdf")
    out = client.post("/api/projects/p1/canvas/framing-takeoff", json={"sheet_id": "plan.pdf#16", "height_ft": 9},
                      headers=HDR).json()
    assert out["status"] == "done" and out["proposed_count"] > 0
    assert out["warning"].startswith("Renovation set: these may be existing walls")
    assert out["existing_check"]["status"] == "warn" and out["next"].startswith("WARNING: Renovation set")
    # every suggested run carries the check, which is what the card's "Check first" line and bulk Keep read
    runs = [s for s in _read_doc(root)["shapes"] if (s.get("origin") or {}).get("reviewed") is False]
    assert len(runs) == out["proposed_count"] and all(s["origin"]["existing_check"]["status"] == "warn" for s in runs)
    assert not any(s["origin"]["existing_check"].get("likely_existing") for s in runs)     # 4.8 in partitions: caution only


def test_the_route_marks_a_thick_run_likely_existing_on_its_shape(ws):
    client, root = ws
    (root / "p1" / "source").mkdir()
    doc = fitz.open()
    for _ in range(15):
        doc.new_page(width=1200, height=800)
    p = doc.new_page(width=1200, height=800)
    for y0, half in ((200, 2), (500, 6)):             # a 4.8 in wall and a 12 in wall, 40 ft each
        p.draw_line((100, y0 - half), (500, y0 - half), width=0.3)
        p.draw_line((100, y0 + half), (500, y0 + half), width=0.3)
    for x in (100, 500):
        p.draw_line((x - 2, 200), (x - 2, 500), width=0.3)
        p.draw_line((x + 2, 200), (x + 2, 500), width=0.3)
    for i in range(3):
        p.insert_text((120, 560 + 14 * i), "EXISTING WALL TO REMAIN", fontsize=7)
    doc.save(root / "p1" / "source" / "plan.pdf")
    out = client.post("/api/projects/p1/canvas/framing-takeoff", json={"sheet_id": "plan.pdf#16", "height_ft": 9}, headers=HDR).json()
    assert out["status"] == "done"
    marks = [(s["origin"]["existing_check"].get("likely_existing")) for s in _read_doc(root)["shapes"]
             if (s.get("origin") or {}).get("reviewed") is False]
    assert any(m and "in thick" in m for m in marks) and any(m is None for m in marks)
