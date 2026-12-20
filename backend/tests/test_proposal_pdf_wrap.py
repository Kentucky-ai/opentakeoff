"""Proposal retest W10, items b and f (testers on build 90d2dcfa9): a 96-character GC name ran off the PDF page and pushed
the Subcontractor block off it, and a long unbroken string was cut at the page edge. Fictional data only."""
import re

import pytest

import proposal_export as px


# ── b, f) a 96-character GC name and long unbroken strings on the PDF page ─────────────────────────────────────────

def _pdf_text(tmp_path, html, name):
    try:
        pytest.importorskip("weasyprint")
    except OSError:
        pytest.skip("WeasyPrint system libraries unavailable")
    import pdf_render
    import pypdfium2 as pdfium
    src, out = tmp_path / f"{name}.html", tmp_path / f"{name}.pdf"
    src.write_text(html)
    assert pdf_render.html_to_pdf(src, out)
    doc = pdfium.PdfDocument(str(out))
    pages = []
    for i in range(len(doc)):
        tp = doc[i].get_textpage()
        n = tp.count_chars()
        right = max((tp.get_charbox(k)[2] for k in range(n)), default=0)
        pages.append((tp.get_text_range(), right, doc[i].get_width()))
    return pages


@pytest.mark.parametrize("template", ["default", "letterhead"])
def test_long_unbroken_text_wraps_inside_the_pdf_page(tmp_path, template):
    """W10 b: a 96-character GC name ran off the page and pushed the Subcontractor block off it. W10 f: a long unbroken
    string (an exclusion, a scope line) was cut at the page edge. Each wraps inside the page, every character kept."""
    import library_render
    ctx = px.sample_context()
    gc = "G" * 96
    word = "X" * 150
    ctx["gc"] = {**ctx["gc"], "name": gc}
    ctx["exclusions"] = ctx["exclusions"] + [word]
    ctx["inclusions"] = ctx["inclusions"] + ["Y" * 150]
    tpl = {"body": library_render.LETTERHEAD_PROPOSAL} if template == "letterhead" else None
    pages = _pdf_text(tmp_path, px.render_html(ctx, tpl), template)
    for text, right, width in pages:
        assert right <= width - 36, f"text runs to x={right:.0f} on a {width:.0f} pt page"
    flat = re.sub(r"\s+", "", "".join(text for text, _, _ in pages))
    assert gc in flat and word in flat
    first = pages[0][0]
    assert "Subcontractor" in first or "SUBCONTRACTOR" in first
