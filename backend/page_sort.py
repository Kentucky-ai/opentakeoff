"""Page sizes, page copies and page ranges: what the app knows about an upload's pages without reading them.

Which pages of a mixed PDF are drawings and which a specification book is the Plan Indexer's to say (owner: the paid
line is meaning; reading page text is paid). An upload is kept whole and shown as one document with its page sizes
(sizes, size_summary); after indexing, the result's documents[] splits a mixed file and document_split.apply copies the
listed pages unchanged (write_pages) into "<stem> - Drawings.pdf" and "<stem> - Specifications.pdf". ranges() writes the
1-based page ranges the result and the Documents tab use ("1-3, 7-8").
"""
from __future__ import annotations

import io
from pathlib import Path

VERSION = 2                  # 2: size only at upload; the Plan Indexer sorts the pages
SHEET_MIN_PT = 1300          # longer side above this: a drawing sheet (11x17 is 1224, 18x24 is 1728)
DOCUMENT_MAX_PT = 1010       # longer side at or below this: letter (792) or legal (1008)


def sizes(path: Path) -> list[list[float]]:
    """Every page's [width, height] in points as shown (rotation and /UserUnit applied). No page content is read.

    Read from the page tree (pdfdoc's page frame, the same one the canvas and the scale reads use): PDFium loads each
    page's content to answer a size, which for a 1 GB plan set held the whole file in memory just to count sheets. The
    file must still open in PDFium (the readers' engine) and have the same number of pages, or the file is refused."""
    import pdfdoc
    import pypdf
    try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
    except ImportError: from backend import pdfium_guard  # noqa: F401
    import pypdfium2 as pdfium
    path = Path(path)
    try:
        with path.open("rb") as handle:
            frames = [pdfdoc._PageFrame(page) for page in pypdf.PdfReader(handle).pages]
    except Exception:   # noqa: BLE001 - a page tree pypdf cannot read: PDFium repairs more, so it answers
        return _pdfium_sizes(path)
    with pdfdoc._NATIVE_LOCK:     # PDFium is process-global and not thread safe: a background pass reads it too
        pdf = pdfium.PdfDocument(str(path))
        try:
            same = len(pdf) == len(frames)
        finally:
            pdf.close()
    if not same:
        return _pdfium_sizes(path)
    return [[round(float(f.rect.width), 1), round(float(f.rect.height), 1)] for f in frames]


def _pdfium_sizes(path: Path) -> list[list[float]]:
    import pdfdoc
    try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
    except ImportError: from backend import pdfium_guard  # noqa: F401
    import pypdfium2 as pdfium
    out = []
    with pdfdoc._NATIVE_LOCK:
        pdf = pdfium.PdfDocument(str(path))
        try:
            for i in range(len(pdf)):
                page = pdf[i]
                try:
                    w, h = page.get_size()          # PDFium's page size has the /Rotate applied
                    out.append([round(float(w), 1), round(float(h), 1)])
                finally:
                    page.close()
        finally:
            pdf.close()
    return _with_user_units(path, out)


def _with_user_units(path: Path, sizes: list[list[float]]) -> list[list[float]]:
    """PDFium deliberately ignores /UserUnit (pdfdoc applies it on every page it opens): a sheet drawn at 2 points to
    the unit is twice the size its box says. The size shown here and the sheet sizes the Documents tab sorts on must
    be the sheet's real size, as the canvas and the scale reads already have it."""
    try:
        from pypdf import PdfReader
        with Path(path).open("rb") as handle:   # not PdfReader(path): that reads a 1 GB plan set whole into memory
            pages = PdfReader(handle).pages
            if len(pages) != len(sizes):
                return sizes
            units = [float(page.get("/UserUnit", 1) or 1) for page in pages]
    except Exception:   # noqa: BLE001 - PDFium's size stands when the page tree cannot be read a second way
        return sizes
    return [[round(w * u, 1), round(h * u, 1)] if u > 0 and u != 1 else [w, h] for (w, h), u in zip(sizes, units)]


def size_summary(page_sizes: list) -> list[dict]:
    """[{w_in, h_in, pages}] in page order of first appearance: "4 pages 36 x 24 in, 6 pages 8.5 x 11 in"."""
    out: list[dict] = []
    for w, h in page_sizes or []:
        key = (round(w / 72 * 2) / 2, round(h / 72 * 2) / 2)
        row = next((r for r in out if (r["w_in"], r["h_in"]) == key), None)
        if row is None:
            out.append({"w_in": key[0], "h_in": key[1], "pages": 1})
        else:
            row["pages"] += 1
    return out


def write_pages(path: Path, pages: list[int]) -> bytes:
    """The listed pages (1-based, in order) of the PDF as a new PDF's bytes, the pages copied unchanged."""
    from pypdf import PdfReader, PdfWriter
    reader = PdfReader(str(path))
    writer = PdfWriter()
    for n in pages:
        writer.add_page(reader.pages[n - 1])
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def ranges(pages: list[int]) -> str:
    """[1,2,3,7,8] -> "1-3, 7-8"."""
    out, start, prev = [], None, None
    for n in pages:
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append(f"{start}-{prev}" if prev != start else str(start))
            start = prev = n
    if start is not None:
        out.append(f"{start}-{prev}" if prev != start else str(start))
    return ", ".join(out)
