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
        rotation = page.get_rotation() % 360
        mx0, my0, mx1, my1 = page.get_mediabox()
        width0, height0 = mx1 - mx0, my1 - my0       # the page as stored, before its /Rotate
        words, turned_words = [], []
        wide = tall = 0
        for i in range(textpage.count_rects()):
            left, bottom, right, top = textpage.get_rect(i)
            text = textpage.get_text_bounded(left, bottom, right, top)
            pieces = text.split()
            if not pieces:
                continue
            if len(text.strip()) >= 4:
                if (right - left) >= (top - bottom):
                    wide += 1
                else:
                    tall += 1
            left, right, bottom, top = left - mx0, right - mx0, bottom - my0, top - my0
            upright = (left, height0 - top, right, height0 - bottom)
            # a landscape bid tab stored portrait with /Rotate 90 reads across its rows only once turned
            if rotation == 90:
                turned = (bottom, left, top, right)
            elif rotation == 180:
                turned = (width0 - right, bottom, width0 - left, top)
            elif rotation == 270:
                turned = (height0 - top, width0 - right, height0 - bottom, width0 - left)
            else:
                turned = upright
            for target, box in ((words, upright), (turned_words, turned)):
                # a run holds several words; share its width by character count so columns still separate
                total = sum(len(p) for p in pieces) + len(pieces) - 1
                x = box[0]
                per = (box[2] - box[0]) / max(1, total)
                for piece in pieces:
                    x1 = x + per * len(piece)
                    target.append({"text": piece, "bbox": [round(x, 2), round(box[1], 2), round(x1, 2), round(box[3], 2)], "conf": 1.0})
                    x = x1 + per
        if rotation and turned_words and tall > wide:
            # some files store the text upright and only flag the page as turned; others store it turned so it prints
            # upright: their runs of letters stand taller than wide as stored, and only the turned reading runs across
            return turned_words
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
        first = _read(path, max_pages, ocr)
        if not ocr or not first.get("ocr_pages") or first.get("text_pages") or first.get("ocr_unavailable") \
                or _legibility(first) >= ENOUGH_LEGIBLE or _upright(first) or first.get("pages", 0) > 4:
            return first
        # a scanned PDF filed sideways or upside down (a faxed sheet turned 90 degrees): read turned, the most legible wins
        best, best_score = first, _legibility(first)
        for degrees in (90, 270, 180):
            turned = _turned_pdf(path, degrees, max_pages)
            if not turned:
                break
            candidate = _read(turned, max_pages, ocr)
            if _legibility(candidate) > best_score:
                best, best_score = candidate, _legibility(candidate)
            if best_score >= 3 * ENOUGH_LEGIBLE and _upright(best):
                break                                  # a clearly upright page: no need to try the other turns
        return best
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


def _turned_pdf(path: str, degrees: int, max_pages: int):
    """The scanned PDF's pages rendered and turned `degrees`, saved as a new image PDF; None when that fails."""
    try:
        try: import pdfium_guard  # noqa: F401,E401
        except ImportError: from backend import pdfium_guard  # noqa: F401
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(path)
        images = []
        try:
            for number in range(min(len(doc), max_pages)):
                page = doc[number]
                try:
                    images.append(page.render(scale=200 / 72).to_pil().convert("RGB").rotate(degrees, expand=True))
                finally:
                    page.close()
        finally:
            doc.close()
        if not images:
            return None
        out = f"{path}.turn{degrees}.pdf"
        images[0].save(out, "PDF", resolution=200.0, save_all=True, append_images=images[1:])
        return out
    except Exception:   # noqa: BLE001 - the first reading stands
        return None


def _skew(gray) -> float:
    """The angle (degrees) that makes a scanned page's text lines horizontal: the rotation whose row ink profile is
    sharpest (projection-profile method on a small binarized copy). 0 when the page is straight or unclear."""
    import numpy as np
    from PIL import Image
    small = gray.copy()
    small.thumbnail((900, 900))
    ink = np.asarray(small) < 128
    if ink.mean() < 0.002:
        return 0.0
    img = Image.fromarray((ink * 255).astype('uint8'))
    best, best_score = 0.0, None
    for angle in [a / 4 for a in range(-16, 17)]:     # -4 to +4 degrees, quarter-degree steps
        rows = np.asarray(img.rotate(angle, resample=Image.NEAREST, expand=False)).sum(axis=1).astype('float64')
        score = float(((rows[1:] - rows[:-1]) ** 2).sum())
        if best_score is None or score > best_score:
            best, best_score = angle, score
    return best if abs(best) >= 0.25 else 0.0


def _prepare_scans(path: str, scans: list[int]):
    """Scanned pages straightened (deskew) and their contrast stretched before OCR: a page fed in 1-3 degrees crooked or
    faded loses whole lines otherwise. Returns (pdf path, {prepared page: original page}); the original when nothing
    needed doing or anything fails, so the read is never worse than before."""
    try:
        import pypdfium2 as pdfium
        from PIL import Image, ImageOps
        doc = pdfium.PdfDocument(path)
        images, changed = [], False
        try:
            for number in scans:
                page = doc[number - 1]
                try:
                    width, height = page.get_width(), page.get_height()
                    gray = page.render(scale=200 / 72, grayscale=True).to_pil().convert('L')
                finally:
                    page.close()
                angle = _skew(gray)
                lo, hi = gray.getextrema()
                if angle:
                    gray = gray.rotate(angle, resample=Image.BICUBIC, expand=False, fillcolor=255)
                    changed = True
                if hi - lo < 200:
                    gray = ImageOps.autocontrast(gray, cutoff=1)
                    changed = True
                images.append((gray, width, height))
        finally:
            doc.close()
        if not changed:
            return path, {n: n for n in scans}
        out = path + '.prepared.pdf'
        first, rest = images[0][0], [i[0] for i in images[1:]]
        first.save(out, 'PDF', resolution=200.0, save_all=True, append_images=rest)
        return out, {i + 1: n for i, n in enumerate(scans)}
    except Exception:   # noqa: BLE001 - preparation is extra care; the page is read as it is
        return path, {n: n for n in scans}


def _blank(page) -> bool:
    """A text-less page with no ink on it (a blank separator sheet in a scan): nothing to read, so the OCR skips it. Judged
    on a small grayscale render: almost every pixel the same shade."""
    try:
        image = page.render(scale=0.12, grayscale=True).to_pil().convert('L')
    except Exception:   # noqa: BLE001 - when in doubt, read the page
        return False
    hist = image.histogram()
    total = sum(hist) or 1
    return max(hist) / total > 0.995 or sum(hist[:200]) / total < 0.002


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
                texts[number] = _segments(page) if has_text else ([] if _blank(page) else None)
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
            prepared, mapping = _prepare_scans(path, scans)
            got = os_ocr.read_pages(prepared, sorted(mapping), json.loads(os.environ.get("OTP_OS_OCR_MODELS") or "null"))
            read_by_ocr = {mapping[n]: words for n, words in got.items() if n in mapping}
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
