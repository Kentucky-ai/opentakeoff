"""A vendor price list or quote that arrives as a document — a typed PDF, a scanned PDF, or a photo / fax image —
read into rows of words in one bounded process (reading.launch.run_json), for the cost library import
(costbook_imports.read: the Library import wizard and the Assistant's company-file intake).

    python -m backend.price_documents <pdf> <max pages> [text | os-ocr]
      -> {"pages", "text_pages", "ocr_pages", "tables": [], "lines": [{"page", "ocr", "words"}], "needs_ocr": [page]}

``text`` (the default) reads the text layer only: each page's words, grouped into printed lines, with their boxes; the
pages with no text layer (a scan, a photo) are listed in ``needs_ocr`` and not read. Those go to Kentucky AI's hosted
price-list reader (price_list_reader.py: free for every account), which answers this same shape. ``os-ocr`` is the
offline reading when the hosted reader cannot be reached: the text-less pages are read by the open-source app's on-device
OCR (os_ocr.py, PaddleOCR PP-OCRv5 through the open-source code), and a photo held sideways or upside down is read turned
until it is legible. Each word keeps its box and, from OCR, its confidence, so the parent can rebuild columns and flag
what it could not read with certainty. Nothing is interpreted here: no prices, no units. No Plan Indexer reading code
runs here (no table reader, no RapidOCR).
"""
from __future__ import annotations

import json
import os
import sys

LINE_TOL = 0.45   # words whose vertical centres differ by under this share of the text height sit on one line


def _segments(page) -> list[dict]:
    """The text layer's words (PDFium text runs, split on spaces) with their boxes, top-left origin, points."""
    textpage = page.get_textpage()
    try:
        height = page.get_height()
        words = []
        for i in range(textpage.count_rects()):
            left, bottom, right, top = textpage.get_rect(i)
            text = textpage.get_text_bounded(left, bottom, right, top)
            pieces = text.split()
            if not pieces:
                continue
            # a run holds several words; share its width by character count so columns still separate
            total = sum(len(p) for p in pieces) + len(pieces) - 1
            x = left
            per = (right - left) / max(1, total)
            for piece in pieces:
                x1 = x + per * len(piece)
                words.append({"text": piece, "bbox": [round(x, 2), round(height - top, 2), round(x1, 2),
                                                       round(height - bottom, 2)], "conf": 1.0})
                x = x1 + per
        return words
    finally:
        textpage.close()


def group_lines(words: list[dict]) -> list[list[dict]]:
    """Words → printed lines, top to bottom, each left to right."""
    words = sorted((w for w in words if str(w.get("text") or "").strip() and not w.get("vertical")),
                   key=lambda w: ((w["bbox"][1] + w["bbox"][3]) / 2, w["bbox"][0]))
    lines: list[list[dict]] = []
    for word in words:
        y0, y1 = word["bbox"][1], word["bbox"][3]
        mid, height = (y0 + y1) / 2, max(1.0, y1 - y0)
        line = lines[-1] if lines else None
        if line:
            ly = sum((w["bbox"][1] + w["bbox"][3]) / 2 for w in line) / len(line)
            lh = max(1.0, sum(w["bbox"][3] - w["bbox"][1] for w in line) / len(line))
            if abs(mid - ly) <= LINE_TOL * max(height, lh):
                line.append(word)
                continue
        lines.append([word])
    return [sorted(line, key=lambda w: w["bbox"][0]) for line in lines]


IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".gif")
MAX_IMAGE_PIXELS = 40_000_000


def image_pdf(path: str) -> str:
    """A photo or fax of a quote as a one-page PDF (one page per frame of a multi-page TIFF), so it reads like a scan."""
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    out = path + ".pdf"
    with Image.open(path) as img:
        frames = []
        for index in range(min(getattr(img, "n_frames", 1), 20)):
            img.seek(index)
            frame = ImageOps.exif_transpose(img).convert("RGB")
            # a phone photo is large; 2200 px on the long side keeps type legible for OCR at a bounded cost
            frame.thumbnail((2200, 2200))
            frames.append(frame)
    # 150 dpi pages, the OCR reader's own render resolution, so a pixel of the photo is a pixel of the read
    frames[0].save(out, "PDF", resolution=150.0, save_all=True, append_images=frames[1:])
    return out


def _words(result: dict) -> list[tuple[str, float]]:
    """(text, confidence) of every word a read holds: its printed lines' words and its table cells' (confidence 1)."""
    words = [(str(w.get("text") or ""), float(w.get("conf", 1.0)))
             for line in result.get("lines") or [] for w in line["words"]]
    return words + [(token, 1.0) for table in result.get("tables") or [] for row in table.get("rows") or []
                    for cell in row for token in str(cell or "").split()]


def _real_word(text: str, conf: float) -> bool:
    import re
    alnum = len(re.findall(r"[A-Za-z0-9]", text))
    return alnum >= 3 and alnum >= 0.6 * len(text) and conf >= 0.6


def _upright(result: dict) -> bool:
    """A read that is plainly upright however short it is: at least three real words, and most of what it read is
    real words (an upside-down photo reads as fragments). A three-row quote has nine words, never the fifteen
    ENOUGH_LEGIBLE asks for, and was read four times over (integration 2026-11-20)."""
    words = [w for w in _words(result) if w[0].strip()]
    real = sum(1 for text, conf in words if _real_word(text, conf))
    return real >= 3 and real >= 0.7 * len(words)


def _legibility(result: dict) -> float:
    """How much of a read is real words: confidence times length of the OCR strings of three or more letters/digits,
    in its printed lines AND its table cells (a photo read as a table is legible: scoring only its lines sent an
    upright three-row quote round three more turned OCR passes, 0.9 s to 21 s; integration 2026-11-20)."""
    import re
    return sum(conf * min(len(re.findall(r"[A-Za-z0-9]", text)), 12)
               for text, conf in _words(result) if _real_word(text, conf))


ENOUGH_LEGIBLE = 150.0   # about fifteen real words: a photo read this well is upright


def read(path: str, max_pages: int, mode: str = "text") -> dict:
    """A document's printed lines. ``mode`` "text": the text layer only (text-less pages listed in ``needs_ocr``);
    "os-ocr": text-less pages read by the open-source OCR too. In "os-ocr", a photo whose first read is hardly legible
    (held upside down, or turned a way the reader misses) is read turned a quarter, a half and three quarters too, and
    the most legible reading wins."""
    if mode not in ("text", "os-ocr"):
        raise ValueError(f"unknown mode {mode!r}")
    ocr = mode == "os-ocr"
    if not path.lower().endswith(IMAGE_SUFFIXES):
        return _read(path, max_pages, ocr)
    from PIL import Image
    first = _read(image_pdf(path), max_pages, ocr)
    if not ocr or first.get("ocr_unavailable") or _legibility(first) >= ENOUGH_LEGIBLE or _upright(first):
        return first
    best, best_score = first, _legibility(first)
    with Image.open(path) as img:
        if getattr(img, "n_frames", 1) > 1:
            return first   # a multi-page fax is read as filed
    for degrees in (90, 180, 270):
        turned = f"{path}.turn{degrees}.png"
        with Image.open(path) as img:
            from PIL import ImageOps
            ImageOps.exif_transpose(img).convert("RGB").rotate(degrees, expand=True).save(turned, "PNG")
        candidate = _read(image_pdf(turned), max_pages, ocr)
        if _legibility(candidate) > best_score:
            best, best_score = candidate, _legibility(candidate)
        if best_score >= ENOUGH_LEGIBLE:
            break
    return best


def _read(path: str, max_pages: int, ocr: bool = False) -> dict:
    try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
    except ImportError: from backend import pdfium_guard  # noqa: F401
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(path)
    try:
        pages = len(doc)
        texts = {}
        for number in range(1, min(pages, max_pages) + 1):
            page = doc[number - 1]
            try:
                textpage = page.get_textpage()
                has_text = textpage.count_chars() > 0
                textpage.close()
                texts[number] = _segments(page) if has_text else None
            finally:
                page.close()
    finally:
        doc.close()
    scans = [n for n, words in texts.items() if words is None]
    read_by_ocr = {}
    out = {"pages": pages, "text_pages": len(texts) - len(scans), "ocr_pages": 0, "tables": [], "lines": []}
    if scans and ocr:
        try:
            from backend import os_ocr
        except ImportError:
            import os_ocr
        try:
            read_by_ocr = os_ocr.read_pages(path, scans, json.loads(os.environ.get("OTP_OS_OCR_MODELS") or "null"))
        except os_ocr.Unavailable as e:
            return {**out, "ocr_unavailable": str(e), "needs_ocr": scans}
        out.update(ocr_pages=len(scans), offline=True, reader=os_ocr.READER)
    elif scans:
        out["needs_ocr"] = scans
    for number in range(1, min(pages, max_pages) + 1):
        words = texts.get(number)
        from_ocr = words is None
        if from_ocr:
            words = read_by_ocr.get(number)
            if words is None:
                continue
        for line in group_lines(words):
            out["lines"].append({"page": number, "ocr": from_ocr, "words": [
                {"text": w["text"], "x0": w["bbox"][0], "x1": w["bbox"][2], "y0": w["bbox"][1], "y1": w["bbox"][3],
                 "conf": round(float(w.get("conf", 1.0)), 3)} for w in line]})
    return out


def main():
    from backend.reading.sidecar.run import guard_parent
    guard_parent()
    print(json.dumps(read(sys.argv[1], int(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "text")))


if __name__ == "__main__":
    main()
