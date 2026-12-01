"""The OpenTakeoff mark on what the app exports (owner 2026-11-21: "proposals and exported items need to have the vector star
of OpenTakeoff's watermark, that way everyone knows where it came from").

The mark is the scan star (frontend/src/brand/marks.jsx ScanStar): a four-point star cut into horizontal scan rows, drawn
here as true vector rectangles, beside the words "Made with OpenTakeoff". It sits small and grey in the bottom-right
margin of every page, clear of the company's own letterhead and of the drawing, so it says where the document came from
without competing with it. Source plan sheets (the architect's drawings) are never marked.

stamp_pdf(bytes) -> bytes   every page of a PDF (proposal, marked planset, bid summary, saved versions)
stamp_xlsx(workbook)        the printed footer of every sheet, and the file's author
stamp_docx(document)        the footer of every section
Each one never raises: a mark that cannot be drawn leaves the export exactly as it was.
"""
from __future__ import annotations

import logging

log = logging.getLogger("spline.watermark")

TEXT = "Made with OpenTakeoff"
GREY = (0.62, 0.64, 0.66)          # quiet on white paper, still legible in a photocopy


def star_rows(rows: int = 11, reach: float = 1.0) -> list[tuple[float, float, float, float]]:
    """The scan star's rows in its own space (y in -1..1, x in -reach..reach): [(x, y, w, h)]. The same pinched-astroid
    rule as marks.jsx scanStarRows, so the printed star is the app's star."""
    p, q, fill = (0.9, 1.5, 0.7) if rows <= 7 else (0.8, 1.7, 0.64) if rows <= 11 else (0.7, 1.9, 0.64)
    pitch, mid = 2 / rows, (rows - 1) / 2
    h = pitch * fill
    out = []
    for i in range(rows):
        y = -1 + pitch * (i + 0.5)
        w = reach if i == mid else max(h / 2, reach * max(0.0, 1 - abs(y) ** p) ** q)
        out.append((-w, y - h / 2, 2 * w, h))
    return out


def _to_pdf(sx: float, sy: float, r: int, W: float, H: float) -> tuple[float, float]:
    """A point on the page as SEEN (origin top-left, y down, after /Rotate) -> unrotated PDF user space (y up)."""
    return {0: (sx, H - sy), 90: (sy, sx), 180: (W - sx, sy), 270: (W - sy, H - sx)}[r]


def _to_seen(X: float, Y: float, r: int, W: float, H: float) -> tuple[float, float]:
    return {0: (X, H - Y), 90: (Y, X), 180: (W - X, Y), 270: (H - Y, W - X)}[r]


def stamp_pdf(data: bytes, *, size_pt: float = 9.0) -> bytes:
    """Every page gets the vector star and "Made with OpenTakeoff" in its bottom-right margin (as the page is seen).
    Written with pypdf + reportlab: product code never draws with PyMuPDF (tests/test_pdf_engine_confinement.py)."""
    try:
        import io
        from pypdf import PdfReader, PdfWriter
        from reportlab.pdfbase.pdfmetrics import stringWidth
        from reportlab.pdfgen import canvas
        writer = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
        font = size_pt * 0.85
        text_w = stringWidth(TEXT, "Helvetica", font)
        half = size_pt / 2
        for page in writer.pages:
            box = page.mediabox
            ox, oy, W, H = float(box.left), float(box.bottom), float(box.width), float(box.height)
            r = int(page.get("/Rotate", 0) or 0) % 360
            sw, sh = (H, W) if r in (90, 270) else (W, H)
            margin = max(14.0, min(sw, sh) * 0.018)
            cx = sw - margin - text_w - size_pt * 0.9          # star centre, left of the words
            cy = sh - margin - size_pt / 2
            mark = [cx - size_pt, cy - size_pt, sw - margin + 2, cy + size_pt]
            # annotations draw over page content: a label box already in this corner (the marked set's sheet label)
            # would hide the mark, so it moves left of it
            for ref in page.get("/Annots") or []:
                try:
                    x0, y0, x1, y1 = (float(v) for v in ref.get_object()["/Rect"])
                except Exception:  # noqa: BLE001
                    continue
                pts = [_to_seen(x - ox, y - oy, r, W, H) for x, y in ((x0, y0), (x1, y1))]
                bx0, bx1 = sorted(p[0] for p in pts)
                by0, by1 = sorted(p[1] for p in pts)
                if bx0 < mark[2] and bx1 > mark[0] and by0 < mark[3] and by1 > mark[1]:
                    shift = mark[2] - bx0 + size_pt
                    cx -= shift
                    mark[0] -= shift
                    mark[2] -= shift
            buf = io.BytesIO()
            c = canvas.Canvas(buf, pagesize=(ox + W, oy + H))
            c.setFillColorRGB(*GREY)
            for x, y, w, h in star_rows(11, 1.0):
                p1 = _to_pdf(cx + x * half, cy + y * half, r, W, H)
                p2 = _to_pdf(cx + (x + w) * half, cy + (y + h) * half, r, W, H)
                c.rect(ox + min(p1[0], p2[0]), oy + min(p1[1], p2[1]), abs(p2[0] - p1[0]), abs(p2[1] - p1[1]), stroke=0, fill=1)
            tx, ty = _to_pdf(cx + half + size_pt * 0.45, cy + size_pt * 0.3, r, W, H)
            c.saveState()
            c.translate(ox + tx, oy + ty)
            c.rotate(r)
            c.setFont("Helvetica", font)
            c.drawString(0, 0, TEXT)
            c.restoreState()
            c.save()
            page.merge_page(PdfReader(io.BytesIO(buf.getvalue())).pages[0], over=True)
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()
    except Exception:  # noqa: BLE001 - the export goes out unmarked rather than not at all
        log.warning("could not mark a PDF export", exc_info=True)
        return data


def stamp_pdf_file(path) -> None:
    """stamp_pdf in place on a file on disk."""
    try:
        from pathlib import Path
        p = Path(path)
        p.write_bytes(stamp_pdf(p.read_bytes()))
    except Exception:  # noqa: BLE001
        log.warning("could not mark %s", path, exc_info=True)


def stamp_xlsx(wb) -> None:
    """Each sheet's printed footer says "Made with OpenTakeoff ✦", and the workbook's author is OpenTakeoff."""
    try:
        wb.properties.creator = wb.properties.creator or "OpenTakeoff"
        wb.properties.lastModifiedBy = "OpenTakeoff"
        for ws in wb.worksheets:
            ws.oddFooter.right.text = f"✦ {TEXT}"
            ws.oddFooter.right.size = 8
            ws.oddFooter.right.color = "9EA3A8"
            ws.evenFooter.right.text = f"✦ {TEXT}"
    except Exception:  # noqa: BLE001
        log.warning("could not mark a workbook export", exc_info=True)


def stamp_xlsx_file(path) -> None:
    """stamp_xlsx on a saved .xlsx in place."""
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path)
        stamp_xlsx(wb)
        wb.save(path)
    except Exception:  # noqa: BLE001
        log.warning("could not mark %s", path, exc_info=True)


def stamp_docx_file(path) -> None:
    """Every section's footer ends with a small grey "✦ Made with OpenTakeoff", right-aligned."""
    try:
        import docx
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Pt, RGBColor
        d = docx.Document(str(path))
        for section in d.sections:
            para = section.footer.add_paragraph()
            para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            run = para.add_run(f"✦ {TEXT}")
            run.font.size = Pt(7.5)
            run.font.color.rgb = RGBColor(0x9E, 0xA3, 0xA8)
        d.save(str(path))
    except Exception:  # noqa: BLE001
        log.warning("could not mark %s", path, exc_info=True)


def stamp_xlsx_bytes(data: bytes) -> bytes:
    """stamp_xlsx on a workbook held in memory."""
    try:
        import io
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data))
        stamp_xlsx(wb)
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()
    except Exception:  # noqa: BLE001
        log.warning("could not mark a workbook export", exc_info=True)
        return data
