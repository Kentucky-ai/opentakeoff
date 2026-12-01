"""Remove wholly covered page objects from an AI input copy; preserve other objects."""
import json
import sys
import ctypes
from collections import Counter

try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
except ImportError: from backend import pdfium_guard  # noqa: F401
import pypdfium2 as pdfium
import pypdfium2.raw as raw
from backend.reading.pdfiumtext import device_map, to_frame, path_figures


def _characters(text):
    return Counter(character for character in text.upper() if not character.isspace())


def _object_text(obj, textpage):
    size = raw.FPDFTextObj_GetText(obj, textpage, None, 0)
    if size <= 2 or size % 2:
        return None
    buffer = (ctypes.c_ushort * (size // 2))()
    if raw.FPDFTextObj_GetText(obj, textpage, buffer, size) != size:
        return None
    try:
        text = bytes(buffer)[:-2].decode("utf-16-le")
    except UnicodeError:
        return None
    if not text.strip() or any(not ch.isprintable() and not ch.isspace() for ch in text) or "\ufffd" in text:
        return None
    return text


def _covered_rule(a, b, rules):
    """A straight segment must lie on measured cell edges for its full length."""
    tolerance = .2
    vertical = abs(a[0] - b[0]) <= tolerance
    horizontal = abs(a[1] - b[1]) <= tolerance
    if not vertical and not horizontal:
        return False
    axis = 0 if vertical else 1
    along = 1 - axis
    start, end = sorted((a[along], b[along]))
    intervals = sorted((min(c[along], d[along]), max(c[along], d[along])) for c, d in rules
                       if abs(c[axis] - a[axis]) <= tolerance and abs(d[axis] - a[axis]) <= tolerance)
    for lo, hi in intervals:
        if hi < start - tolerance:
            continue
        if lo > start + tolerance:
            return False
        start = max(start, hi)
        if start >= end - tolerance:
            return True
    return False


def _only_grid_rules(page, mapping, cells):
    # Forms, images, annotations, shading and unremoved text still need interpretation.
    if raw.FPDFPage_GetAnnotCount(page.raw) != 0:
        return False
    objects = list(page.get_objects(max_depth=1))
    if not objects or any(obj.type != raw.FPDF_PAGEOBJ_PATH for obj in objects):
        return not objects
    width, height = page.get_size()
    rules = []
    for x0, y0, x1, y1 in cells:
        x0, x1, y0, y1 = x0 * width, x1 * width, y0 * height, y1 * height
        rules.extend([((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)),
                      ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))])
    figures = path_figures(page, mapping)
    if not figures:
        return False
    for figure in figures:
        if figure["filled"] or not figure["stroked"] or figure["width"] > 1.5 or not figure.get("items"):
            return False
        for piece in figure["items"]:
            if piece[0] == "l":
                segments = [(piece[1], piece[2])]
            elif piece[0] == "re":
                x0, y0, x1, y1 = piece[1]
                segments = [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)),
                            ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]
            else:
                return False
            if any(not _covered_rule(a, b, rules) for a, b in segments):
                return False
    return True


def main():
    job = json.load(sys.stdin)
    removed = 0
    omitted = []
    with pdfium.PdfDocument(job["src"]) as doc:
        original_pages = len(doc)
        for page_number, regions in job["regions"].items():
            page = doc[int(page_number) - 1]
            try:
                mapping = device_map(page)
                width, height = page.get_size()
                boxes = [[box[0]*width, box[1]*height, box[2]*width, box[3]*height] for box in regions]
                budgets = [_characters(text) for text in job.get("texts", {}).get(page_number, [])]
                objects = list(page.get_objects(filter=[raw.FPDF_PAGEOBJ_TEXT], max_depth=1))
                # Capture text before mutating the page: a textpage may retain
                # pointers to objects that removal subsequently destroys.
                textpage = page.get_textpage()
                try:
                    texts = [_object_text(obj.raw, textpage.raw) for obj in objects]
                finally:
                    textpage.close()
                # Never recurse into forms: a form spanning an unread region stays intact.
                for obj, text in zip(objects, texts):
                    bounds = to_frame(mapping, *obj.get_bounds())
                    if text is None:
                        continue
                    characters = _characters(text)
                    covered = next((i for i, box in enumerate(boxes) if i < len(budgets)
                                    and bounds[0] >= box[0]-.1 and bounds[1] >= box[1]-.1
                                    and bounds[2] <= box[2]+.1 and bounds[3] <= box[3]+.1
                                    and not characters - budgets[i]), None)
                    if covered is None:
                        continue
                    if not raw.FPDFPage_RemoveObject(page, obj):
                        raise RuntimeError("PDFium could not remove a covered object")
                    raw.FPDFPageObj_Destroy(obj)
                    removed += 1
                    budgets[covered].subtract(characters)
                if not raw.FPDFPage_GenerateContent(page):
                    raise RuntimeError("PDFium could not regenerate the input copy")
                cells = job.get("cells", {}).get(page_number, [])
                if cells and _only_grid_rules(page, mapping, cells):
                    omitted.append(int(page_number))
            finally:
                page.close()
        # PDFium cannot save a zero-page PDF. A fully covered file keeps its
        # disposable copy locally and is sent to providers as cited facts only.
        if len(omitted) < original_pages:
            for number in sorted(omitted, reverse=True):
                doc.del_page(number - 1)
        doc.save(job["dst"])
    print(json.dumps({"ok": True, "objects_removed": removed,
                      "pages_omitted": omitted, "original_pages": original_pages,
                      "model_page_map": [number for number in range(1, original_pages + 1) if number not in omitted]}))


if __name__ == "__main__":
    main()
