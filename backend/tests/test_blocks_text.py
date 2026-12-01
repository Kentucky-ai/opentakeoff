"""A side-by-side finish legend keeps each entry's colour with its own code."""
import pdf_fixtures as fitz

import sheet_image


def test_each_legend_block_is_one_line(tmp_path):
    doc = fitz.open()
    page = doc.new_page(width=600, height=300)
    page.insert_textbox(fitz.Rect(20, 20, 200, 120), "PT-1 PAINT 1\nCOLOR: MODERN GRAY\nFINISH: MATTE", fontsize=9)
    page.insert_textbox(fitz.Rect(220, 20, 400, 120), "CPTT-1 CARPET TILE\nCOLOR: PIGMENTED SEPIA", fontsize=9)
    doc.save(tmp_path / "set.pdf")
    text = sheet_image.blocks_text(tmp_path, "set.pdf")
    lines = text.splitlines()
    assert "PT-1 PAINT 1 COLOR: MODERN GRAY FINISH: MATTE" in lines
    assert "CPTT-1 CARPET TILE COLOR: PIGMENTED SEPIA" in lines
    assert sheet_image.blocks_text(tmp_path, "missing.pdf") == ""
