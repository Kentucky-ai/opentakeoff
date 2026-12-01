"""extract_sheet_ink — the whole-sheet payload the net room engine reads.

The engine admits walls only through FIGURES, so the contract that matters is
the subpath grain: one drawing → one contiguous [i0, i1) range with a bbox in
the visual frame, `closed` for a figure that returns to its start, and the
paint flags. Words ride as placed rectangles with a baseline-start (x, y).
Built with fitz so a rotated page proves the frame-alignment law too.
"""
import pdf_fixtures as fitz

import sheet_image


def _sheet(tmp_path, rotation=0):
    src = tmp_path / "source"
    src.mkdir()
    doc = fitz.open()
    pg = doc.new_page(width=1000, height=700)
    if rotation:
        pg.set_rotation(rotation)
    sh = pg.new_shape()
    sh.draw_rect(fitz.Rect(100, 100, 400, 300))          # a closed figure (a room outline)
    sh.finish(width=1.5)
    sh.draw_polyline([(500, 100), (800, 100), (800, 400)])   # an open L — two strokes, one figure
    sh.finish(width=0.5, closePath=False)
    sh.commit()
    pg.insert_text((120, 200), "101", fontsize=12)
    doc.save(src / "A-1.pdf")
    doc.close()
    return src


def test_ink_subpaths_follow_the_drawing_grain(tmp_path):
    src = _sheet(tmp_path)
    ink = sheet_image.extract_sheet_ink(src, "A-1.pdf")
    assert ink["seg_count"] == 6                      # 4 rect edges + 2 polyline legs
    sps = ink["subpaths"]
    assert len(sps) == 2
    rect, ell = sps
    assert (rect["i0"], rect["i1"]) == (0, 4) and rect["closed"] is True
    assert abs(rect["x0"] - 0.1) < 1e-6 and abs(rect["x1"] - 0.4) < 1e-6
    assert abs(rect["y0"] - 100 / 700) < 1e-6 and abs(rect["y1"] - 300 / 700) < 1e-6
    assert (ell["i0"], ell["i1"]) == (4, 6) and ell["closed"] is False
    # widths ride in POINTS; the engine derives the pen nibble itself
    assert ink["widths"][0] == 1.5 and ink["widths"][4] == 0.5
    # the word "101" is a placed rectangle inside the rect, baseline start (x, y)
    words = ink["texts"]
    assert len(words) == 1
    w = words[0]
    assert 0.1 < w["x"] < 0.4 and w["w"] > 0 and w["h"] > 0
    assert 100 / 700 < w["y"] < 300 / 700


def test_ink_is_uncapped_and_frame_aligned_on_a_rotated_page(tmp_path):
    src = _sheet(tmp_path, rotation=90)
    ink = sheet_image.extract_sheet_ink(src, "A-1.pdf")
    # visual frame: a 1000×700 page rotated 90° reads 700 wide × 1000 tall
    assert ink["page_pt"] == [700.0, 1000.0]
    rect = ink["subpaths"][0]
    # the unrotated (100..400, 100..300) rect lands at visual x ∈ (400..600)/700
    # under a 90° rotation — the same law extract_sheet_text obeys
    assert 0.5 < rect["x0"] < rect["x1"] < 0.9
    assert 0.05 < rect["y0"] < rect["y1"] < 0.45
    assert ink["texts"][0]["x"] > 0.5
