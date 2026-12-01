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
