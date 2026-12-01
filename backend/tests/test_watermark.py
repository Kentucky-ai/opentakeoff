"""Exports carry the OpenTakeoff mark (owner 2026-11-21: "everyone knows where it came from")."""
import io

import openpyxl
import pdfdoc

pymupdf = pdfdoc.legacy_engine()   # the test builds fixture PDFs; the product reads through pdfdoc

import watermark


def _pdf(rotation=0):
    d = pymupdf.open()
    p = d.new_page(width=612, height=792)
    p.set_rotation(rotation)
    return d.tobytes()


def test_every_pdf_page_gets_the_vector_star_and_the_words_at_any_rotation():
    for rot in (0, 90, 180, 270):
        out = pymupdf.open(stream=watermark.stamp_pdf(_pdf(rot)), filetype="pdf")[0]
        assert "Made with OpenTakeoff" in out.get_text()
        star = [g for g in out.get_drawings() if g.get("fill") and abs(g["fill"][0] - watermark.GREY[0]) < 0.01]
        assert star, f"vector star missing at rotation {rot}"
        visible = star[0]["rect"] * out.rotation_matrix
        visible.normalize()
        assert out.rect.contains(visible), f"star off the visible page at rotation {rot}"


def test_the_mark_steps_left_of_a_label_box_already_in_the_corner():
    d = pymupdf.open()
    p = d.new_page(width=612, height=792)
    p.add_freetext_annot(pymupdf.Rect(400, 740, 612, 792), "sheet label", fill_color=(1, 1, 1))
    out = pymupdf.open(stream=watermark.stamp_pdf(d.tobytes()), filetype="pdf")[0]
    star = [g for g in out.get_drawings() if g.get("fill") and abs(g["fill"][0] - watermark.GREY[0]) < 0.01][0]
    assert star["rect"].x1 < 400


def test_a_workbook_footer_names_opentakeoff():
    wb = openpyxl.Workbook()
    buf = io.BytesIO()
    wb.save(buf)
    out = openpyxl.load_workbook(io.BytesIO(watermark.stamp_xlsx_bytes(buf.getvalue())))
    assert "Made with OpenTakeoff" in out.active.oddFooter.right.text


def test_a_broken_pdf_goes_out_unchanged():
    assert watermark.stamp_pdf(b"not a pdf") == b"not a pdf"
