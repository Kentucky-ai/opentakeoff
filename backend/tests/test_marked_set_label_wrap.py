"""A long note must not run off across the marked set.

Kilwins, 2026-08-18: a TCNA EJ171 callout ("...1/4in min perimeter/restraint joint
at every wall, column and change of plane; field joints as shown; any slab joint
carries straight through the tile...") rendered as ONE unbounded line straight
across the sheet, over the SALES room finish schedule it was drawn beside. Every
markup that carries text goes through ctx.label, so this was every note.
"""
import pdf_fixtures as fitz

import canvas_export


def _ctx(w=2592, h=1728):
    doc = fitz.open()
    page = doc.new_page(width=w, height=h)
    return doc, page, canvas_export._PageCtx(page, dark=False, units="imperial")


LONG = ("SPT-1 MOVEMENT JOINTS PER TCNA EJ171: 1/4in MIN PERIMETER / RESTRAINT JOINT "
        "AT EVERY WALL, COLUMN AND CHANGE OF PLANE; FIELD JOINTS AS SHOWN, SALES 101 "
        "SPLIT INTO TWO 22 FT BAYS; ANY SLAB CONTROL / EXPANSION JOINT CARRIES "
        "STRAIGHT THROUGH THE TILE.")


def test_a_long_note_wraps_instead_of_streaking_across_the_sheet():
    doc, page, ctx = _ctx()
    ctx.label(0.5 * ctx.W, 0.5 * ctx.H, LONG, size=8)
    # the chip is the only drawing on the page — its width is what would have
    # been the full text length on one line
    chip = page.get_drawings()[0]["rect"]
    assert chip.width < ctx.W * 0.30, f"chip is {chip.width:.0f}pt wide on a {ctx.W:.0f}pt sheet"
    assert chip.height > 8 * 3, "a wrapped block should be several lines tall"
    doc.close()


def test_every_word_survives_the_wrap():
    doc, page, ctx = _ctx()
    ctx.label(0.5 * ctx.W, 0.5 * ctx.H, LONG, size=8)
    printed = " ".join(page.get_text().split())
    for word in ("EJ171", "PERIMETER", "COLUMN", "BAYS", "TILE."):
        assert word in printed
    doc.close()


def test_a_short_label_is_still_one_line():
    doc, page, ctx = _ctx()
    ctx.label(0.5 * ctx.W, 0.5 * ctx.H, "EJ171", size=8)
    chip = page.get_drawings()[0]["rect"]
    assert chip.height < 8 * 2, "a five-character label must not gain rows"
    doc.close()


def test_a_pathological_note_is_capped_not_page_filling():
    doc, page, ctx = _ctx()
    ctx.label(0.5 * ctx.W, 0.5 * ctx.H, "WORD " * 4000, size=8)
    chip = page.get_drawings()[0]["rect"]
    assert chip.height < ctx.H * 0.12
    assert "..." in page.get_text()   # ASCII — helv is WinAnsi
    doc.close()


def test_an_unbreakable_token_is_left_whole():
    """A product code or a dimension string is worth an over-wide line."""
    doc, page, ctx = _ctx()
    code = "DALTILE-0100-WHITE-SEMIGLOSS-3X6-GROUT-546-CAPE-GRAY-EXTRA-LONG-SKU"
    ctx.label(0.5 * ctx.W, 0.5 * ctx.H, code, size=8)
    assert code in " ".join(page.get_text().split())
    doc.close()


def test_run_labels_that_would_stack_are_left_off_and_other_labels_never_are():
    """Triage 2026-12-02, Baker County EOC A101: a wall network added branch by branch stacked "WALL S6B · 0.7 LF" chips
    over each other on the marked set. A run's label that lands on another run's label is left off (the legend carries
    the totals); a note or an area label is always drawn."""
    doc, page, ctx = _ctx()
    x, y = 0.5 * ctx.W, 0.5 * ctx.H
    assert ctx.label(x, y, "WALL S6B · 12.9 LF", avoid=True) is True
    assert ctx.label(x + 6, y + 3, "WALL S6B · 0.7 LF", avoid=True) is False       # on top of the first: left off
    assert ctx.label(x + 400, y, "WALL S8A · 59 LF", avoid=True) is True           # clear of it: drawn
    assert ctx.label(x, y, "a note", size=8) is True                                # never avoided
    printed = page.get_text()
    assert "12.9 LF" in printed and "0.7 LF" not in printed and "59 LF" in printed and "a note" in printed
    doc.close()


def test_a_run_is_labelled_at_the_middle_of_its_length():
    assert canvas_export._along([(0, 0), (100, 0)], 0.5) == (50, 0)
    assert canvas_export._along([(0, 0), (10, 0), (10, 90)], 0.5) == (10, 40)
    assert canvas_export._along([(5, 5), (5, 5)], 0.5) == (5, 5)


def test_branch_runs_of_one_wall_on_the_marked_set_do_not_pile_up(tmp_path):
    """Thirty short runs side by side (one wall network's branches): far fewer chips than runs, none overlapping."""
    doc, page, ctx = _ctx()
    cond = {"id": "c", "finish_tag": "WALL S6B", "color": "#7b3fe4"}
    for i in range(30):
        y = 0.4 + i * 0.002
        canvas_export._draw_shape(ctx, {"measure_role": "linear", "verts_norm": [[0.40, y], [0.42, y]],
                                        "computed": {"length_ft": 5.0}}, cond)
    boxes = ctx._run_boxes
    assert 1 <= len(boxes) < 30
    assert not any(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3] for i, a in enumerate(boxes) for b in boxes[i + 1:])
    doc.close()
