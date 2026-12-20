"""A dimension string reads to the quarter inch (live test r30, item 17c: 13'-9 1/2" read 13'-9", rounded to the inch).
The canvas (frontend/src/lib/units.js dimReadout, scripts/test_dim_readout.mjs) and the marked set's PDF say the same."""
import pdf_fixtures as fitz

import canvas_export


def test_the_dimension_label_reads_to_the_quarter_inch():
    assert canvas_export.dim_readout(13 + 9.5 / 12) == "13'-9½\""
    assert canvas_export.dim_readout(13.79) == "13'-9½\""          # as stored (len_ft to 2 places)
    assert canvas_export.dim_readout(13.75) == "13'-9\""
    assert canvas_export.dim_readout(2 + 0.25 / 12) == "2'-0¼\""
    assert canvas_export.dim_readout(2 + 0.75 / 12) == "2'-0¾\""
    assert canvas_export.dim_readout(11.999) == "12'-0\""                # 12" rolls up to the next foot
    assert canvas_export.dim_readout(10) == "10'-0\""


def test_the_marked_set_prints_the_fraction():
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    ctx = canvas_export._PageCtx(page, dark=False, units="imperial")
    canvas_export._draw_markup(ctx, {"type": "dimension", "from": [0.2, 0.5], "to": [0.8, 0.5], "len_ft": 13.79, "text": ""})
    text = page.get_text()
    assert "13'-9½\"" in text, text          # helv is WinAnsi: ½ prints (a prime would not)
    doc.close()
