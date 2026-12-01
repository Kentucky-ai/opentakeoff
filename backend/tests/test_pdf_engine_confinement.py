"""PyMuPDF (AGPL) is the rollback engine only: product code reads PDFs through pdfdoc (PDFium) and the reading sidecars.

2026-10-25: PDF-5 confined it to pdfdoc, yet nine later modules imported it directly again (scale notes, base notes,
wall-type legends, set levels, floor-model words, company setup, inbox attachments, addendum sheet numbers, title
blocks). The licence gate's source scan names every one, but it runs only in the CI licences job; with PyMuPDF 2.0
allowed by the requirement those paths read a different engine than the rest of the product, or none where it is not
installed. Pinned here in the suite: the gate's scan is clean, and the boundary helpers the ported callers use.
"""
import pytest
import importlib.util
from pathlib import Path

import pdf_fixtures
import pdfdoc

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("licence_gate_scan", ROOT / "scripts/check_licenses.py")
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)
# library_intake's PDFs are read by price_documents.py (text layer) and the hosted price-list reader.
PENDING = {"backend/library_intake.py", "backend/tests/test_library_intake.py"}


def test_the_gate_skips_only_the_unshipped_research_kit():
    """eval/ (indexer research: archived reader copies, scorers) is never shipped and is outside the source scan; every
    shipped tree is not."""
    assert gate.UNSHIPPED_DIRS == {"eval"}


def test_only_the_pdf_boundary_imports_pymupdf():
    found = [e for e in gate.source_violations(ROOT, True) if e.split(":", 1)[0] not in PENDING]
    assert found == [], "read PDFs through pdfdoc / reading.pdfiumtext, not PyMuPDF"


def test_line_texts_keep_the_space_a_style_change_would_drop(tmp_path):
    """A bold label and a regular value on one line ("CONSTRUCTION TYPE:" + "VB", demo-plans A0.0): PDFium's spans join
    them as "TYPE:VB", which a TYPE\\b or a label regex misses; the line text keeps the space."""
    from reportlab.pdfgen import canvas
    path = tmp_path / "label.pdf"
    c = canvas.Canvas(str(path), pagesize=(400, 200))
    t = c.beginText(40, 100)
    t.setFont("Helvetica-Bold", 9)
    t.textOut("CONSTRUCTION TYPE: ")
    t.setFont("Helvetica", 9)
    t.textOut("VB")
    c.drawText(t)
    c.save()
    with pdfdoc.open_pdf(path) as doc:
        page = doc[0]
        assert [t for _, t in pdfdoc.line_texts(page)] == ["CONSTRUCTION TYPE: VB"]
        (line, _), = pdfdoc.line_texts(page)
        assert len(line["spans"]) == 2 and line["bbox"][0] < 41


def _turned(path, rotation):
    doc = pdf_fixtures.open()
    page = doc.new_page(width=600, height=400)
    page.insert_text((50, 60), "SCALE: 1/8\" = 1'-0\"", fontsize=10)
    page.insert_text((300, 300), "ALL CARPET TO RECEIVE B-1 BASE.", fontsize=8)
    if rotation:
        page.set_rotation(rotation)
    doc.save(path)


def test_open_area_reads_a_turned_sheet_without_pymupdf(tmp_path, monkeypatch):
    """open_area mapped door/wall points into the visual frame with fitz.Point on turned sheets: with PDFium the default
    (PyMuPDF absent) a rotated sheet raised ImportError. It uses the pdfdoc boundary's Point now."""
    import sys
    import open_area
    path = tmp_path / "turned.pdf"
    _turned(path, 90)
    monkeypatch.setitem(sys.modules, "fitz", None)          # `import fitz` now raises ImportError
    open_area._sheet.cache_clear()
    sheet = open_area._sheet(str(path), 0, path.stat().st_mtime_ns, 0.1)
    assert (sheet["W"], sheet["H"]) == (400.0, 600.0)        # the sheet as shown
