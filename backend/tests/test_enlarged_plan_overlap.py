"""Pipe drawn on an overall plan inside an enlarged-plan boundary is taken off on the enlarged plan only (field test
2026-12-04: counted on both). The boundary is a broken-line box with a callout to the enlarged sheet. Fictional sheet,
points, 1/8" = 1'-0" (9 pt a foot)."""
import linear_networks as ln

PEN = [{"width_pt": 1.68, "colour": "#000000", "dash": "", "layer": ""},
       {"width_pt": 1.32, "colour": "#000000", "dash": "", "layer": ""}]


def _dashed(x0, y0, x1, y1, pen=0, dash=14.0, gap=4.0):
    out, horiz = [], abs(y0 - y1) < 0.1
    a, b = (min(x0, x1), max(x0, x1)) if horiz else (min(y0, y1), max(y0, y1))
    t = a
    while t < b:
        e = min(b, t + dash)
        out.append((t, y0, e, y0, pen) if horiz else (x0, t, x0, e, pen))
        t = e + gap
    return out


def _page(words):
    segs = (_dashed(600, 1280, 930, 1280) + _dashed(600, 1460, 930, 1460) + _dashed(600, 1280, 600, 1460)
            + _dashed(930, 1280, 930, 1460))
    return {"W": 2592.0, "H": 1728.0, "pens": PEN, "segs": segs, "words": words}


def test_the_boundary_with_its_callout_is_found():
    page = _page([(960.0, 1478.0, 982.0, 1488.0, "P4.01"), (2400.0, 1630.0, 2510.0, 1676.0, "P1.01")])
    assert ln.enlarged_areas(page, refs_ok={"P4.01"}) == [{"bbox": [600.0, 1280.0, 930.0, 1460.0], "ref": "P4.01"}]


def test_a_box_whose_callout_is_not_an_enlarged_plan_is_not_one():
    page = _page([(960.0, 1478.0, 982.0, 1488.0, "A5.01")])
    assert ln.enlarged_areas(page, refs_ok={"P4.01"}) == []


def test_the_run_inside_the_boundary_is_left_to_the_enlarged_plan():
    W, H = 2592.0, 1728.0
    # a 1" cold water run from 450 to 800 pt along y 1300: 150 pt outside the box, 200 pt inside
    runs = [{"size": "pipe:1", "system": "CW", "length_ft": 350 / 9,
             "points_norm": [[450 / W, 1300 / H], [800 / W, 1300 / H]]}]
    left = ln.leave_enlarged(runs, [{"bbox": [600.0, 1280.0, 930.0, 1460.0], "ref": "P4.01"}], W, H, 1 / 9)
    assert left == [{"ref": "P4.01", "size": "pipe:1", "system": "CW", "length_ft": round(200 / 9, 2)}]
    assert len(runs) == 1 and abs(runs[0]["length_ft"] - 150 / 9) < 0.05
    assert runs[0]["on_enlarged_plan"] == ["P4.01"]


def test_a_run_wholly_inside_is_dropped_and_one_outside_is_untouched():
    W, H = 2592.0, 1728.0
    runs = [{"size": "pipe:1", "length_ft": 10.0, "points_norm": [[650 / W, 1300 / H], [740 / W, 1300 / H]]},
            {"size": "pipe:2", "length_ft": 10.0, "points_norm": [[100 / W, 100 / H], [190 / W, 100 / H]]}]
    ln.leave_enlarged(runs, [{"bbox": [600.0, 1280.0, 930.0, 1460.0], "ref": "P4.01"}], W, H, 1 / 9)
    assert [r["size"] for r in runs] == ["pipe:2"] and runs[0]["length_ft"] == 10.0


def test_isometric_sheets_are_named_so_the_result_can_say_they_were_not_read(tmp_path):
    import pdf_fixtures as fitz
    doc = fitz.open()
    for number, title in (("P2.0", "WASTE AND VENT PLAN"), ("P3.0", "WASTE ISOMETRIC")):
        p = doc.new_page(width=1224, height=792)
        p.insert_text((1080, 760), number, fontsize=18)
        p.insert_text((100, 100), title, fontsize=10)
        p.insert_text((100, 120), "SEE 2/P3.0", fontsize=6)
    path = tmp_path / "set.pdf"
    doc.save(path)
    assert ln.isometric_sheets([path]) == [{"file": "set.pdf", "page": 2, "sheet": "P3.0"}]
