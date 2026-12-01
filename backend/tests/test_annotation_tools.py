import pdf_fixtures as fitz
import pytest

from canvas_export import _PageCtx, _draw_markup
from annotation_tools import note_lines


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_highlight_preserves_black_pdf_content_and_colors_white(rotation):
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.set_rotation(rotation)
    ctx = _PageCtx(page)
    shape = page.new_shape()
    shape.draw_polyline([ctx.pt(20, 20), ctx.pt(40, 20), ctx.pt(40, 40), ctx.pt(20, 40)])
    shape.finish(fill=(0, 0, 0), color=None, closePath=True)
    shape.commit()
    quad = [[x / ctx.W, y / ctx.H] for x, y in [(10, 10), (80, 10), (80, 60), (10, 60)]]
    _draw_markup(ctx, {"type": "highlight", "quads": [quad],
                       "annotation_style": {"color": "#ffd60a", "opacity": .4}})
    # Reopen the actual PDF bytes, so this checks the export and graphics state.
    saved = fitz.open(stream=doc.tobytes(), filetype="pdf")
    pix = saved[0].get_pixmap(alpha=False)
    assert max(pix.pixel(30, 30)) <= 2
    yellow = pix.pixel(65, 30)
    assert yellow[0] > 245 and yellow[1] > 200 and yellow[2] < 200


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_arrow_cloud_and_multiline_callout_export_on_rotated_pages(rotation):
    doc = fitz.open()
    page = doc.new_page(width=600, height=600)
    page.set_rotation(rotation)
    ctx = _PageCtx(page)
    style = {"color": "#dc3d43", "stroke_pt": 2, "head": "open", "both": True}
    _draw_markup(ctx, {"type": "arrow", "from": [.1, .1], "to": [.3, .3], "annotation_style": style})
    _draw_markup(ctx, {"type": "cloud", "rect": [[.5, .1], [.8, .3]], "text": "VERIFY DETAIL", "annotation_style": style})
    _draw_markup(ctx, {"type": "callout", "target": [.2, .5], "at": [.4, .5], "text": "CHECK WIDTH\nAT DOOR", "annotation_style": style})
    saved = fitz.open(stream=doc.tobytes(), filetype="pdf")
    assert "CHECK WIDTH" in saved[0].get_text()
    assert "AT DOOR" in saved[0].get_text()
    assert "VERIFY DETAIL" in saved[0].get_text()
    assert len(saved[0].get_drawings()) >= 8


def test_note_wrap_preserves_paragraphs_and_long_tags():
    lines = note_lines("A" * 80 + "\nCHECK WIDTH")
    assert "".join(lines[:3]) == "A" * 80
    assert max(map(len, lines)) <= 36
    assert lines[-1] == "CHECK WIDTH"
