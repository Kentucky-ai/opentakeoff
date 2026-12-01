"""Fictional single-sheet PDFs for the systems-tracer canvas scripts (linear-along, pick-a-run, pick-by-system,
run-duct, run-chain, run-points) and the 100-point sheet regional-calibration uses. Each geometry is the one the
script's header describes, in PDF points; nothing here comes from a real drawing.

    python e2e/w1-run-sheets.py OUT_DIR    -> OUT_DIR/{M101,E101,P101,D101,regions}.pdf
"""
import sys
from pathlib import Path

# the suite's PDF writer (backend/tests/pdf_fixtures.py), not PyMuPDF: test_pdf_engine_confinement
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "tests"))
import pdf_fixtures as fx  # noqa: E402


def polyline(page, points, width=1.0):
    """A drawn run: its segments joined end to end, in one pen."""
    for a, b in zip(points, points[1:]):
        page.draw_line(a, b, width=width)


def _page(doc, w=600, h=600):
    return doc.new_page(width=w, height=h)


def m101(path):
    """a 1" CW line (100,100)-(400,100) and a 3/4" HW line (100,200)-(300,200), each labelled"""
    doc = fx.open()
    p = _page(doc)
    p.draw_line((100, 100), (400, 100), width=1.0)
    p.insert_text((230, 95), '1" CW', fontsize=8)
    p.draw_line((100, 200), (300, 200), width=1.0)
    p.insert_text((180, 195), '3/4" HW', fontsize=8)
    doc.save(path)


def e101(path):
    """two conduits in one pen (an L of 50 ft and a straight 20 ft at 0.1 ft/pt) and a wall line in a thinner pen"""
    doc = fx.open()
    p = _page(doc)
    polyline(p, [(100, 100), (400, 100), (400, 300)], width=1.0)
    p.insert_text((230, 95), '3/4" C', fontsize=8)
    p.draw_line((100, 450), (300, 450), width=1.0)
    p.insert_text((180, 445), '3/4" C', fontsize=8)
    p.draw_line((100, 520), (500, 520), width=0.25)
    doc.save(path)


def p101(path):
    """one run (100,100) -> (400,100) -> (400,300), labelled 1" CW"""
    doc = fx.open()
    p = _page(doc)
    polyline(p, [(100, 100), (400, 100), (400, 300)], width=1.0)
    p.insert_text((230, 95), '1" CW', fontsize=8)
    doc.save(path)


def d101(path):
    """a double-line duct: faces (100,100)-(400,100)-(400,300) and (100,124)-(376,124)-(376,300), '24x12' between"""
    doc = fx.open()
    p = _page(doc)
    polyline(p, [(100, 100), (400, 100), (400, 300)], width=0.5)
    polyline(p, [(100, 124), (376, 124), (376, 300)], width=0.5)
    p.insert_text((230, 115), "24x12", fontsize=7)
    doc.save(path)


def regions(path):
    """a 100 x 100 pt sheet: a plan on the left, a detail on the right (and a blank second sheet)"""
    doc = fx.open()
    p = _page(doc, 100, 100)
    p.draw_rect(fx.Rect(5, 5, 45, 95), width=0.5)
    p.draw_rect(fx.Rect(55, 5, 95, 95), width=0.5)
    p.insert_text((10, 50), "PLAN", fontsize=5)
    p.insert_text((60, 50), "DETAIL", fontsize=5)
    # a second sheet, so the restore branch (OTP_E2E_REGION_RESTORE=1) can open another tab and close this one
    _page(doc, 100, 100).insert_text((10, 50), "SECOND SHEET", fontsize=5)
    doc.save(path)


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for name, fn in (("M101", m101), ("E101", e101), ("P101", p101), ("D101", d101), ("regions", regions)):
        fn(out / f"{name}.pdf")
    print(out)
