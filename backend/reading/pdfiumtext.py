# Ported from Kentucky AI research opentakeoff/bakeoff/pdfiumtext.py @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
"""The table reader's reading of a page through PDFium (pypdfium2: BSD-3-Clause and Apache-2.0).

The reader used to read words, pictures and paths through PyMuPDF, which is licensed under the AGPL-3.0 (or
Artifex's commercial licence) and so cannot ship in this product. PDFium, Google's PDF engine, reads the same
things under a permissive licence. Everything here is in the page's displayed frame, as PyMuPDF gave it to the
reader: points, origin at the top-left of the visible page, y down, the page's own rotation applied.

page_words: a page's words. pdfminer is not used for them, for the reasons celltext.page_words gives (it drops
glyphs and reads rotated headers backwards). A word is a run of characters split as MuPDF's text device split them.
The characters are taken in the order the page draws them: PDFium's text page gathers a line's pieces in an order of
its own, and a word drawn in two pieces came apart ('HEA' and 'D' of a door schedule's HEAD). A space in the text
splits; so does a character on another baseline, turned more than 2.5 degrees from the last (TURN_COS: lettering set
round a seal is a word a letter), stepping back, or standing more than SPACE_DIST of its size apart from where the
last one's advance ended. The size is the font's size through the character's matrix (PDFium's font size is the
font's before its matrix, which on a CAD sheet is often 1). The advance is PDFium's loose box along the run; for a
character turned neither upright nor a quarter turn the box is square to the page, its projection runs past the
advance (a turned label's words ran together), and the advance is solved from the box and the font's height. The
run's direction is the character's own matrix (FPDFText_GetCharAngle reads the other way on a page turned 270
degrees). A character outside the MediaBox is dropped, as MuPDF's TEXT_MEDIABOX_CLIP dropped it, and annotations'
drawings (a markup's text, a stamp) are flattened into the page in memory first, as MuPDF's page ran them. PDFium
marks a hyphen it finds at a line's end as U+0002; it is a hyphen. One difference is left: MuPDF boxed some upside-
down words on the wrong side of their baseline (456 of the 1,481 on the 120 schedule pages, plot stamps and room
names on sheets turned a quarter); the box here is where the letters are drawn.
"""
from __future__ import annotations

import ctypes
import hashlib
import io
import itertools
import math
from pathlib import Path

try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
except ImportError: from backend import pdfium_guard  # noqa: F401
import pypdfium2 as pdfium
import pypdfium2.raw as R

IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
SCALE = 100          # device units per point when PDFium's page-to-device map is read
SPACE_DIST = 0.15    # a gap this much of the size is a space (MuPDF's stext device)
LINE_DIST = 0.8      # a baseline offset, or a step back, this much is another line
TURN_COS = 0.99905   # cos 2.5 degrees: a character turned further from the last starts another line (measured: MuPDF
                     # split letters turned 2.9 degrees apart and joined ones turned 2.3)
EM_PER_LOOSE = 1.15  # a loose character box's height in ems
NOT_TEXT = {"\x00", "￾", "￿"}
# A PDFium handle's address (None for NULL): ctypes.cast(obj, c_void_p).value at a third of its cost, per character.
_address = ctypes.c_void_p.from_buffer
COLLAPSED_PT = 1.0   # an invisible text object whose box is smaller than this both ways is collapsed to a point (hidden_objects)
GLYPH_BOX_PT = 0.15  # a glyph's box from its font program stands this near PDFium's box of the character, at most ...
GLYPH_BOX_SHARE = 0.04  # ... or this share of the box, where that is more (_unmapped_text)
SPACED_AGREE_MIN = 4    # a font's glyphs are named a way (its own names, or the standard Macintosh order) only where at
                        # least this many codes its map names a character for draw a glyph so named, none another (_spaced_text)


def open_page(doc, page_no: int, flatten: bool = False):
    """Page page_no (1-based) of an open PdfDocument; with flatten, its annotations' drawings merged into its
    content in memory (the document on disk is untouched)."""
    page = doc[page_no - 1]
    if flatten and R.FPDFPage_GetAnnotCount(page.raw):
        R.FPDFPage_Flatten(page.raw, R.FLAT_NORMALDISPLAY)
        page.close()
        page = doc[page_no - 1]
    return page


def device_map(page) -> tuple:
    """(a, b, c, d, e, f) taking PDF page space to the displayed frame: x' = a*x + c*y + e, y' = b*x + d*y + f.
    PDFium's own page-to-device map (as it renders the page: the visible box, the rotation), read at a large scale
    so its integer output keeps a hundredth of a point."""
    w, h = page.get_size()
    sx, sy = int(round(w * SCALE)), int(round(h * SCALE))
    dx, dy = ctypes.c_int(), ctypes.c_int()

    def to_dev(x: float, y: float) -> tuple:
        if not R.FPDF_PageToDevice(page.raw, 0, 0, sx, sy, 0, float(x), float(y), dx, dy):
            raise RuntimeError("PDFium could not map the page to its displayed frame")
        return dx.value / SCALE, dy.value / SCALE

    o = to_dev(0, 0)
    px = to_dev(10000, 0)
    py = to_dev(0, 10000)
    return ((px[0] - o[0]) / 10000, (px[1] - o[1]) / 10000,
            (py[0] - o[0]) / 10000, (py[1] - o[1]) / 10000, o[0], o[1])


def to_frame(m: tuple, x0: float, y0: float, x1: float, y1: float) -> tuple:
    """A page-space box's box in the displayed frame."""
    a, b, c, d, e, f = m
    xs = [a * x + c * y + e for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
    ys = [b * x + d * y + f for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
    return min(xs), min(ys), max(xs), max(ys)


def page_words(pdf: Path | str, page_no: int = 1, ink: bool = True, *, with_sources: bool = False, force_ink: bool = False, pre_read_ink: list | None = None) -> list:
    """The page's words (_page_words). Holds the process's PDFium lock for the whole read: it makes thousands of small
    PDFium calls, and taking the lock per call while other threads read cost 4 threads 65% over one (2026-11-21);
    held once, the calls inside are cheap re-entries."""
    with pdfium_guard.lock():
        return _page_words(pdf, page_no, ink, with_sources=with_sources, force_ink=force_ink, pre_read_ink=pre_read_ink)


def _page_words(pdf: Path | str, page_no: int = 1, ink: bool = True, *, with_sources: bool = False, force_ink: bool = False, pre_read_ink: list | None = None) -> list:
    """[(x0, y0, x1, y1, word, turn, line, word_no)] in the displayed frame, in the page's text order. turn is the
    direction the word reads in, in whole degrees counter-clockwise on the displayed page (0 upright, 90 reading up
    the page, 180 upside down, 270 reading down it), for the table reader to know a table set on its side; line is 0
    (no reader reads it) but -1 on a word read from strokes; word_no counts the page's words. The words AutoCAD drew
    as linework and kept in its SHX-text comments come after the page's own (shx_words), read as upright; then, with
    ink, the words the page letters in strokes that neither gives, read from the strokes (inktext, #564)."""
    doc = pdfium.PdfDocument(str(pdf))
    try:
        # Read before flattening: flattening a page removes its annotations, the SHX comments with them, and draws
        # their appearances into the page among the strokes the ink reader reads.
        first = doc[page_no - 1]
        try:
            comments = shx_comments(first)
            strings = (pre_read_ink if pre_read_ink is not None else _ink_strings(pdf, page_no, first, force=force_ink)) if ink else []
        finally:
            first.close()
        page = open_page(doc, page_no, flatten=True)
        m = device_map(page)
        mx0, my0, mx1, my1 = page.get_mediabox()
        lo_x, hi_x, lo_y, hi_y = min(mx0, mx1), max(mx0, mx1), min(my0, my1), max(my0, my1)
        tp = page.get_textpage()
        try:
            vis = page_visibility(page, tp)
            words = _words(tp.raw, m, (lo_x, hi_x, lo_y, hi_y), _drawing_order(page), vis.hidden, vis.chars, (str(pdf), page_no))
        finally:
            tp.close()
        shx = shx_words(comments, m, words)
        drawn = words + shx
        strokes = []
        if strings:
            from . import inktext
            strokes = inktext.ink_words(strings, m, drawn, [c[:4] for c in comments])
        if with_sources:
            return [(*word, source) for group, source in ((words, "text"), (shx, "shx"), (strokes, "ink")) for word in group]
        return drawn + strokes
    finally:
        doc.close()


def _ink_strings(pdf: Path | str, page_no: int, page, *, force=False) -> list:
    import os
    if not force and os.environ.get("OTP_READ_INK", "off") != "on":
        return []
    """The page's lettering drawn as strokes (inktext.page_reading), or none where the reader or its templates are
    not here."""
    try:
        from . import inktext
    except ImportError:
        return []
    return inktext.page_reading(str(pdf), page_no, page)


SHX_COMMENT_TITLE = "AutoCAD SHX Text"
ONE_LINE_ADVANCE = 0.3   # one line of drawn text advances at least this share of its height per character (shxText.ts)


def _annot_string(annot, key: bytes) -> str:
    n = R.FPDFAnnot_GetStringValue(annot, key, None, 0)
    if n <= 2:
        return ""
    buf = ctypes.create_string_buffer(n)
    R.FPDFAnnot_GetStringValue(annot, key, ctypes.cast(buf, ctypes.POINTER(R.FPDF_WCHAR)), n)
    return buf.raw[:n - 2].decode("utf-16-le", "replace")


def shx_comments(page) -> list:
    """[(x0, y0, x1, y1, text)] in page space: the page's AutoCAD SHX-text comments. A drawing lettered in an SHX font
    prints its words as strokes, and AutoCAD keeps each text object's words as a hidden comment over it, a borderless
    Square annotation titled "AutoCAD SHX Text" (its PDFSHX export setting, on by default): web/src/lib/shxText.ts reads
    them into every page's text on the app's side, and so does this on the table reader's."""
    out = []
    rect = R.FS_RECTF()
    for k in range(R.FPDFPage_GetAnnotCount(page.raw)):
        annot = R.FPDFPage_GetAnnot(page.raw, k)
        if not annot:
            continue
        try:
            if _annot_string(annot, b"T") != SHX_COMMENT_TITLE:
                continue
            text = " ".join(_annot_string(annot, b"Contents").split())
            if not text or not R.FPDFAnnot_GetRect(annot, rect):
                continue
            x0, x1 = sorted((rect.left, rect.right))
            y0, y1 = sorted((rect.bottom, rect.top))
            out.append((x0, y0, x1, y1, text))
        finally:
            R.FPDFPage_CloseAnnot(annot)
    return out


def shx_words(comments: list, m: tuple, drawn: list) -> list:
    """The words of the page's SHX-text comments (shx_comments), in page_words' shape and frame, numbered after the
    page's own words (drawn). As shxText.ts takes them: a comment over one line of text gives its words, spread along
    its box by their characters; one standing on end with more than one character reads bottom to top; a comment over
    a paragraph is left out (its box spans several lines with no way to place each, and AutoCAD repeats fragments of
    its words); and a comment whose words the page already prints at its place is not added again."""
    compact = lambda t: "".join(str(t).split()).upper()  # noqa: E731
    out: list = []
    for x0, y0, x1, y1, text in comments:
        w, h = x1 - x0, y1 - y0
        if not (w > 0 and h > 0):
            continue
        chars = len(text)
        across = w >= h or chars == 1
        run, size = (w, h) if across else (h, w)
        if run / chars < ONE_LINE_ADVANCE * size:
            continue
        fx0, fy0, fx1, fy1 = to_frame(m, x0, y0, x1, y1)
        pad = size / 2
        here = [d for d in drawn if fx0 - pad <= (d[0] + d[2]) / 2 <= fx1 + pad and fy0 - pad <= (d[1] + d[3]) / 2 <= fy1 + pad]
        if here and compact(text) in compact("".join(d[4] for d in here)):
            continue
        at = 0
        for token in text.split(" "):
            a, b = at / chars, (at + len(token)) / chars
            at += len(token) + 1
            box = (x0 + a * w, y0, x0 + b * w, y1) if across else (x0, y0 + a * h, x1, y0 + b * h)
            bx0, by0, bx1, by1 = to_frame(m, *box)
            out.append((bx0, by0, bx1, by1, token, 0, 0, len(drawn) + len(out)))
    return out


def _drawing_order(page, text_clips=None) -> dict:
    """Each text object's place in the order the page draws it: its content's order, a form's objects where the
    form is drawn."""
    order: dict = {}
    get_type, form, text = R.FPDFPageObj_GetType, R.FPDF_PAGEOBJ_FORM, R.FPDF_PAGEOBJ_TEXT
    # (the object getter, its container, count, next index, outer matrix, inherited clips); getter(container, k) is
    # PDFium's own call: a page's tens of thousands of paths are walked here, so no Python frame is added per object
    stack = [(R.FPDFPage_GetObject, page.raw, R.FPDFPage_CountObjects(page.raw), 0, IDENTITY, ())]
    while stack:
        get, container, count, k, outer, inherited = stack.pop()
        while k < count:
            obj = get(container, k)
            k += 1
            t = get_type(obj)
            if t == form:
                matrix = R.FS_MATRIX()
                inner = _mul((matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f), outer) if R.FPDFPageObj_GetMatrix(obj, matrix) else outer
                clip = _clip_box(obj, outer) if text_clips is not None else None
                chain = inherited + ((clip,) if clip else ())
                stack.append((get, container, count, k, outer, inherited))
                stack.append((R.FPDFFormObj_GetObject, obj, R.FPDFFormObj_CountObjects(obj), 0, inner, chain))
                break
            if t == text:
                key = _address(obj).value
                order[key] = len(order)
                if text_clips is not None:
                    clip = _clip_box(obj, outer)
                    chain = inherited + ((clip,) if clip else ())
                    if chain:
                        text_clips[key] = (max(c[0] for c in chain), max(c[1] for c in chain),
                                           min(c[2] for c in chain), min(c[3] for c in chain))
    return order


def _font_data(font) -> bytes | None:
    """A font's embedded program, as its file stream holds it decoded, or None."""
    n = ctypes.c_size_t(0)
    R.FPDFFont_GetFontData(font, None, 0, ctypes.byref(n))
    if not n.value:
        return None
    buf = (ctypes.c_uint8 * n.value)()
    if not R.FPDFFont_GetFontData(font, buf, n.value, ctypes.byref(n)):
        return None
    return bytes(buf)


def _font_program(font, data: bytes | None = None):
    """A font's embedded program as fontTools reads it (TrueType or OpenType), or None."""
    data = _font_data(font) if data is None else data
    if not data:
        return None
    try:
        from fontTools.ttLib import TTFont
        program = TTFont(io.BytesIO(data), lazy=True)
        program.getGlyphOrder()
        return program
    except Exception:          # no fontTools, or a program it does not read (Type 1, bare CFF): left as PDFium read it
        return None


def _glyph_readings(program) -> list:
    """Each way a character code may name one of the program's glyphs, as a function code -> glyph name or None: the
    code as the glyph's index (a CID font's Identity map, or a simple font written by glyph index), then the program's
    own symbol and Macintosh cmaps."""
    order = program.getGlyphOrder()
    readings = [lambda code: order[code] if 0 <= code < len(order) else None]
    cmap = program["cmap"] if "cmap" in program else None
    for t in (cmap.tables if cmap else ()):
        if (t.platformID, t.platEncID) == (3, 0):
            table = dict(t.cmap)
            readings.append(lambda code, table=table: table.get(0xF000 + code) or table.get(code))
        elif (t.platformID, t.platEncID) == (1, 0):
            table = dict(t.cmap)
            readings.append(lambda code, table=table: table.get(code))
    return readings


def _glyph_letters(program) -> dict:
    """glyph name -> the character the program's own Unicode cmap gives it (its lowest code point where several do),
    else the character its name spells in the Adobe Glyph List."""
    out: dict = {}
    cmap = program["cmap"] if "cmap" in program else None
    for t in (cmap.tables if cmap else ()):
        if t.isUnicode():
            for cp, name in sorted(t.cmap.items()):
                if chr(cp).isprintable() and not 0xE000 <= cp <= 0xF8FF:   # a symbol font's private codes name no character
                    out.setdefault(name, chr(cp))
    try:
        from fontTools.agl import toUnicode
    except ImportError:
        return out
    for name in program.getGlyphOrder():
        if name not in out and not name.startswith("glyph"):
            u = toUnicode(name)
            if len(u) == 1 and u.isprintable():
                out[name] = u
    return out


def _glyph_box(program, name):
    """A glyph's box in font units, or None where it draws nothing: a TrueType glyph's own bounds (as the rasteriser
    places it; fontTools draws a glyph moved to its advance's side bearing), else its outline's."""
    if "glyf" in program:
        try:
            glyf = program["glyf"]
            g = glyf[name]
            if g.numberOfContours == 0:
                return None
            g.recalcBounds(glyf)
            return (g.xMin, g.yMin, g.xMax, g.yMax)
        except Exception:
            return None
    try:
        from fontTools.pens.boundsPen import BoundsPen
        glyphs = program.getGlyphSet()
        pen = BoundsPen(glyphs)
        glyphs[name].draw(pen)
        return pen.bounds
    except Exception:
        return None


def _unmapped_text(raw, indices) -> dict:
    """{character index: its character} for the characters PDFium reads no character for (#574), from their fonts'
    own programs. 02_UT's S010 prints its DESIGN FLOOR LOADING SCHEDULE's FINISH and LIVE LOAD figures, and the B, W
    and Y of LOBBY, CATWALK and CAB, in an embedded LucidaConsole with no map from its codes to characters: PDFium
    read the codes themselves ('\x10', '\x17\x13', '%', ':'), pdf.js the same, and the cells as nothing or LO%%<.
    The codes are the program's glyph indices, and its own Unicode cmap names each glyph's character: '-', '40', B.

    A font's reading (its code as a glyph index, or through its symbol or Macintosh cmap) is taken only where every
    such character of that font on the page reads as a glyph the program names a character for, and each glyph's own
    box, through the character's matrix at its size, is PDFium's box of the character (GLYPH_BOX_PT, GLYPH_BOX_SHARE):
    the glyph read is the glyph drawn. A font with no program, or one fontTools does not read, is left as PDFium read
    it."""
    by_font: dict = {}
    for i in indices:
        if not R.FPDFText_HasUnicodeMapError(raw, i):
            u = R.FPDFText_GetUnicode(raw, i)
            if not (u and u < 32 and u not in (2, 9, 10, 13)):
                continue
        obj = R.FPDFText_GetTextObject(raw, i)
        font = R.FPDFTextObj_GetFont(obj) if obj else None
        if font:
            by_font.setdefault(ctypes.cast(font, ctypes.c_void_p).value, (font, []))[1].append(i)
    if not by_font:
        return {}
    l, r, b, t = ctypes.c_double(), ctypes.c_double(), ctypes.c_double(), ctypes.c_double()
    mtx = R.FS_MATRIX()
    out: dict = {}
    for font, chars in by_font.values():
        program = _font_program(font)
        if program is None:
            continue
        upm = program["head"].unitsPerEm if "head" in program else 1000
        letters = _glyph_letters(program)
        boxes: dict = {}
        for reading in _glyph_readings(program):
            got: dict = {}
            for i in chars:
                name = reading(R.FPDFText_GetUnicode(raw, i))
                letter = letters.get(name) if name else None
                if not letter:
                    break
                if name not in boxes:
                    boxes[name] = _glyph_box(program, name)
                gb = boxes[name]
                if not R.FPDFText_GetCharBox(raw, i, l, r, b, t) or not R.FPDFText_GetMatrix(raw, i, mtx):
                    break
                if gb is None:
                    if r.value - l.value > GLYPH_BOX_PT and t.value - b.value > GLYPH_BOX_PT:
                        break      # PDFium boxes ink where the glyph read draws none
                else:
                    k = R.FPDFText_GetFontSize(raw, i) / upm
                    xs = [mtx.a * x * k + mtx.c * y * k for x in (gb[0], gb[2]) for y in (gb[1], gb[3])]
                    ys = [mtx.b * x * k + mtx.d * y * k for x in (gb[0], gb[2]) for y in (gb[1], gb[3])]
                    w, h = max(xs) - min(xs), max(ys) - min(ys)
                    if abs((r.value - l.value) - w) > max(GLYPH_BOX_PT, GLYPH_BOX_SHARE * w) or \
                            abs((t.value - b.value) - h) > max(GLYPH_BOX_PT, GLYPH_BOX_SHARE * h):
                        break
                got[i] = letter
            else:
                out.update(got)
                break
    return out


def _glyph_box_fits(raw, i, gb, upm, l, r, b, t, mtx) -> bool:
    """Whether a glyph's box (font units), through character i's matrix at its size, is PDFium's box of the character
    (GLYPH_BOX_PT, GLYPH_BOX_SHARE): the glyph read is the glyph drawn."""
    if not R.FPDFText_GetCharBox(raw, i, l, r, b, t) or not R.FPDFText_GetMatrix(raw, i, mtx):
        return False
    k = R.FPDFText_GetFontSize(raw, i) / upm
    xs = [mtx.a * x * k + mtx.c * y * k for x in (gb[0], gb[2]) for y in (gb[1], gb[3])]
    ys = [mtx.b * x * k + mtx.d * y * k for x in (gb[0], gb[2]) for y in (gb[1], gb[3])]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    return abs((r.value - l.value) - w) <= max(GLYPH_BOX_PT, GLYPH_BOX_SHARE * w) and \
        abs((t.value - b.value) - h) <= max(GLYPH_BOX_PT, GLYPH_BOX_SHARE * h)


def _space_fonts(raw, indices) -> dict:
    """{font address: (font, [character index])}: the characters PDFium reads as a space, by font, of each font such a
    character of which may draw ink: the glyph PDFium draws for a space through the font's map draws some, or such a
    character set upright or a quarter turn has a box both ways (a space's box is its advance, one way only)."""
    fonts: dict = {}
    for i in indices:
        if R.FPDFText_GetUnicode(raw, i) != 32:
            continue
        obj = R.FPDFText_GetTextObject(raw, i)
        font = R.FPDFTextObj_GetFont(obj) if obj else None
        if font:
            fonts.setdefault(ctypes.cast(font, ctypes.c_void_p).value, (font, []))[1].append(i)
    l, r, b, t = ctypes.c_double(), ctypes.c_double(), ctypes.c_double(), ctypes.c_double()
    mtx = R.FS_MATRIX()
    out: dict = {}
    for key, (font, chars) in fonts.items():
        path = R.FPDFFont_GetGlyphPath(font, 32, ctypes.c_float(12.0))
        inked = bool(path) and R.FPDFGlyphPath_CountGlyphSegments(path) > 0
        for i in ([] if inked else chars):
            if R.FPDFText_GetCharBox(raw, i, l, r, b, t) and R.FPDFText_GetMatrix(raw, i, mtx) \
                    and (abs(mtx.b) + abs(mtx.c) < 1e-6 or abs(mtx.a) + abs(mtx.d) < 1e-6) \
                    and r.value - l.value > GLYPH_BOX_PT and t.value - b.value > GLYPH_BOX_PT:
                inked = True
                break
        if inked:
            out[key] = (font, chars)
    return out


def _font_maps(pdf, page_no: int, wanted: set) -> dict:
    """{sha1 of an embedded TrueType program: its font's map from codes to characters (ToUnicode)} for the fonts of the
    page, and of the forms it draws, whose programs are among `wanted`; read by pdfminer, since PDFium gives neither a
    font's map nor a character's code. A code here is pdfminer's: a simple font's byte, a composite font's CID."""
    from pdfminer.pdfdocument import PDFDocument
    from pdfminer.pdfinterp import PDFResourceManager
    from pdfminer.pdfpage import PDFPage
    from pdfminer.pdfparser import PDFParser
    from pdfminer.pdftypes import PDFStream, resolve1
    from pdfminer.psparser import literal_name

    out: dict = {}
    with open(pdf, "rb") as fp:
        page = next(itertools.islice(PDFPage.create_pages(PDFDocument(PDFParser(fp))), page_no - 1, None), None)
        if page is None:
            return out
        rm = PDFResourceManager(caching=False)
        seen: set = set()
        stack = [page.resources]
        while stack:
            res = resolve1(stack.pop())
            if not isinstance(res, dict):
                continue
            fonts = resolve1(res.get("Font"))
            for ref in (fonts.values() if isinstance(fonts, dict) else ()):
                spec = resolve1(ref)
                if not isinstance(spec, dict) or id(spec) in seen:
                    continue
                seen.add(id(spec))
                held = spec
                if literal_name(spec.get("Subtype")) == "Type0":
                    kids = resolve1(spec.get("DescendantFonts"))
                    held = resolve1(kids[0]) if isinstance(kids, list) and kids else {}
                desc = resolve1(held.get("FontDescriptor")) if isinstance(held, dict) else None
                file2 = resolve1(desc.get("FontFile2")) if isinstance(desc, dict) else None
                if not isinstance(file2, PDFStream):
                    continue
                sha = hashlib.sha1(file2.get_data(), usedforsecurity=False).hexdigest()
                if sha in wanted and sha not in out:
                    font = rm.get_font(None, spec)
                    if font.unicode_map is not None:
                        out[sha] = dict(font.unicode_map.cid2unichr)
            forms = resolve1(res.get("XObject"))
            for ref in (forms.values() if isinstance(forms, dict) else ()):
                x = resolve1(ref)
                if isinstance(x, PDFStream) and id(x) not in seen and literal_name(x.get("Subtype")) == "Form":
                    seen.add(id(x))
                    stack.append(x.get("Resources"))
    return out


def _spaced_glyphs(program, cmap: dict) -> list:
    """[(glyph box, character)] for each glyph drawing ink that a code the font's map sends to a space draws, named the
    way the font's other glyphs are named: by the program's own names (_glyph_letters), or by the glyph's place in the
    standard Macintosh order (fontTools' standardGlyphOrder), which a TrueType font keeps where a subset of it keeps its
    glyphs' places. A way is taken where at least SPACED_AGREE_MIN of the codes the map names a character for draw the
    glyph so named and none another, through one of the program's readings of codes (_glyph_readings); a glyph two ways
    so taken name differently is not read."""
    from fontTools.agl import toUnicode
    from fontTools.ttLib.standardGlyphOrder import standardGlyphOrder

    place = {name: k for k, name in enumerate(program.getGlyphOrder())}
    letters = _glyph_letters(program)

    def standard(name):
        k = place.get(name)
        u = toUnicode(standardGlyphOrder[k]) if k is not None and k < len(standardGlyphOrder) else ""
        return u if len(u) == 1 and u.isprintable() and not u.isspace() else None

    named = [(code, u) for code, u in cmap.items() if len(u) == 1 and u.isprintable() and not u.isspace()]
    spaced = [code for code, u in cmap.items() if u == " "]
    if not spaced or len(named) < SPACED_AGREE_MIN:
        return []
    found: dict = {}      # glyph name -> {character}
    for reading in _glyph_readings(program):
        for naming in (letters.get, standard):
            agree = 0
            for code, u in named:
                name = reading(code)
                got = naming(name) if name else None
                if got is None:
                    continue
                if got != u:
                    break
                agree += 1
            else:
                if agree >= SPACED_AGREE_MIN:
                    for code in spaced:
                        name = reading(code)
                        got = naming(name) if name else None
                        if got:
                            found.setdefault(name, set()).add(got)
    out = []
    for name, chars in found.items():
        gb = _glyph_box(program, name) if len(chars) == 1 else None
        if gb is not None:
            out.append((gb, next(iter(chars))))
    return out


def _spaced_text(pdf, page_no: int, raw, indices) -> dict:
    """{character index: its character} for the characters PDFium reads as a space whose glyphs draw a letter (#607).
    074_CA's E002 titles its panel schedules PANEL: A2-SEC2, A3-SEC2 and A4-SEC2 in an embedded ArialNarrow,Bold whose
    map (ToUnicode) sends the code of its 2 to a space: PDFium and pdf.js read PANEL: A -SEC, A3-SEC and A4-SEC, and
    its key plans' A6 as A. The program names no glyph (symbol cmaps, no glyph names), but it keeps its glyphs at the
    standard Macintosh order's places, as its other codes show (each of its 11 other codes draws the glyph at the place
    of the character the map names for it), and the code sent to a space draws the glyph at the 2's place.

    The page's fonts (_space_fonts) whose characters read as a space may draw ink are read for their maps by pdfminer
    (_font_maps); their glyphs are named by _spaced_glyphs; a character so read is taken where exactly one such glyph's
    box, through the character's matrix at its size, is PDFium's box of it (a space of the same font stays a space). A
    font with no program, or one fontTools does not read, is left as PDFium read it."""
    fonts = _space_fonts(raw, indices)
    if not fonts:
        return {}
    data = {key: _font_data(font) for key, (font, _chars) in fonts.items()}
    sha = {key: hashlib.sha1(d, usedforsecurity=False).hexdigest() for key, d in data.items() if d}
    if not sha:
        return {}
    try:
        maps = _font_maps(pdf, page_no, set(sha.values()))
    except Exception:          # pdfminer cannot read the file or the page: left as PDFium read it
        return {}
    l, r, b, t = ctypes.c_double(), ctypes.c_double(), ctypes.c_double(), ctypes.c_double()
    mtx = R.FS_MATRIX()
    out: dict = {}
    for key, (font, chars) in fonts.items():
        cmap = maps.get(sha.get(key))
        program = _font_program(font, data[key]) if cmap else None
        glyphs = _spaced_glyphs(program, cmap) if program is not None else []
        if not glyphs:
            continue
        upm = program["head"].unitsPerEm if "head" in program else 1000
        for i in chars:
            fits = {ch for gb, ch in glyphs if _glyph_box_fits(raw, i, gb, upm, l, r, b, t, mtx)}
            if len(fits) == 1:
                out[i] = fits.pop()
    return out


def _words(raw, m: tuple, clip: tuple, order: dict, hidden: set = frozenset(), hidden_chars: set = frozenset(),
           source: tuple | None = None, details=None, char_boxes=None, safe_fonts=None, layout=None, text_clips=None) -> list:
    """The page's words (page_words). `source` (the file, the page's number) lets the characters PDFium reads as a
    space whose glyphs draw a letter be read (_spaced_text)."""
    lo_x, hi_x, lo_y, hi_y = clip
    rect = R.FS_RECTF()
    mtx = R.FS_MATRIX()
    ox, oy = ctypes.c_double(), ctypes.c_double()
    fs, asc, dsc = ctypes.c_float(), ctypes.c_float(), ctypes.c_float()
    boxing: dict = {}       # text object -> (descent, ascent, font size, font height) its characters are boxed by
    words: list = []
    cur: list = []
    base14_runs = {}
    glyph_advances = {}
    box = None
    current_indices = []
    prev = None   # (origin x, y, direction x, y, end along the direction, size)

    def boxed_by(obj):
        """A character's box across its line, as MuPDF's text device made it (measured on the 120 schedule pages,
        not read from its source): the font's ascent and descent, scaled to one em when they make less; PDFium's
        loose box is the same less that scaling (the font's height, kept for the advance of a turned character),
        widened by any glyph that overshoots it (a C or an S past the cap line), so the words of one line stood at
        different heights and a cell read them out of order."""
        key = _address(obj).value if obj else None
        if key not in boxing:
            got = None
            font = R.FPDFTextObj_GetFont(obj) if obj else None
            if font and R.FPDFTextObj_GetFontSize(obj, fs) and R.FPDFFont_GetAscent(font, 1.0, asc) \
                    and R.FPDFFont_GetDescent(font, 1.0, dsc):
                a, d = asc.value, dsc.value
                base14_name = None
                if layout is not None and not R.FPDFFont_GetIsEmbedded(font):
                    name = layout["font_name"](font)
                    if name in layout["boxes"]:
                        base14_name = name
                        a, d = layout["boxes"][name]
                if a - d > 0 and fs.value > 0:
                    height = a - d
                    if a - d < 1:
                        a, d = a / (a - d), d / (a - d)
                    got = (d, a, fs.value, height, base14_name, font, _address(font).value)
            boxing[key] = got
        return boxing[key]

    turn = 0      # the direction the word being read runs in, on the displayed page (page_words)

    def flush() -> None:
        nonlocal cur, box, current_indices
        if cur:
            words.append((box[0], box[1], box[2], box[3], "".join(cur), turn, 0, len(words)))
            if details is not None:
                details.append(current_indices)
        cur, box, current_indices = [], None, []

    # the characters in the order the page draws them; PDFium's own spaces and line ends (its guesses) are not text
    last = len(order)
    chars = []
    tight = [ctypes.c_double() for _ in range(4)]
    for i in range(R.FPDFText_CountChars(raw)):
        if R.FPDFText_IsGenerated(raw, i):
            continue
        obj = R.FPDFText_GetTextObject(raw, i)
        key = _address(obj).value if obj else None
        if hidden and obj and key in hidden or i in hidden_chars:
            continue        # a character the page never shows (page_visibility)
        region = text_clips.get(key) if text_clips else None
        if region is not None and R.FPDFText_GetCharBox(raw, i, *tight):
            left, right, bottom, top = (v.value for v in tight)
            if right <= region[0] or left >= region[2] or top <= region[1] or bottom >= region[3]:
                continue
        chars.append((order.get(key, last), i, obj, key))
    chars.sort(key=lambda c: (c[0], c[1]))
    unmapped = _unmapped_text(raw, [c[1] for c in chars])

    if layout is None and source is not None:
        unmapped.update(_spaced_text(source[0], source[1], raw, [c[1] for c in chars]))

    for _, i, obj, key in chars:
        u = R.FPDFText_GetUnicode(raw, i)
        ch = unmapped.get(i) or (chr(u) if u else "")
        if ch == "\x02":
            ch = "-"
        if not ch or ch in NOT_TEXT or ch.isspace():
            if ch == ' ' and key in base14_runs:
                run = base14_runs[key]
                run['next_raw_x'] = _float32(run['next_raw_x'] + run['space_advance'])
            flush()
            prev = None
            continue
        if not R.FPDFText_GetLooseCharBox(raw, i, rect):
            continue
        x0, x1, y0, y1 = rect.left, rect.right, rect.bottom, rect.top
        if not (lo_x <= (x0 + x1) / 2 <= hi_x and lo_y <= (y0 + y1) / 2 <= hi_y):
            continue
        R.FPDFText_GetCharOrigin(raw, i, ox, oy)
        R.FPDFText_GetMatrix(raw, i, mtx)
        o_x, o_y = ox.value, oy.value
        norm = math.hypot(mtx.a, mtx.b)
        ux, uy = (mtx.a / norm, mtx.b / norm) if norm > 0 else (1.0, 0.0)
        corners = ((x0, y0), (x1, y0), (x0, y1), (x1, y1))
        alongs = [(px - o_x) * ux + (py - o_y) * uy for px, py in corners]
        end = max(alongs)
        metrics = boxing[key] if key in boxing else boxed_by(obj)
        size = math.hypot(mtx.c, mtx.d) * metrics[2] if metrics else 0.0
        if size > 0 and abs(mtx.b) + abs(mtx.c) > 1e-6 and abs(mtx.a) + abs(mtx.d) > 1e-6:
            # turned neither upright nor a quarter turn: the loose box is the advance by the font's height through
            # the character's matrix, boxed square to the page, so the advance is solved from its width or height
            h = metrics[3] * metrics[2]
            if abs(mtx.a) >= abs(mtx.b):
                adv = ((x1 - x0) - abs(mtx.c) * h) / abs(mtx.a)
            else:
                adv = ((y1 - y0) - abs(mtx.d) * h) / abs(mtx.b)
            if adv > 0:
                end = adv * norm
                alongs = [0.0, end]
        if size > 0:
            # Along the line use the logical advance when available, with the
            # loose box as fallback; across it use the font's baseline metrics.
            vx, vy = mtx.c * metrics[2], mtx.d * metrics[2]
            s0, s1 = min(alongs), end
            # A loose glyph box may extend beyond the PDF's logical advance
            # (notably substituted Arial/Arial Narrow). Text evidence uses the
            # source font's advance, not that replacement glyph's ink extent.
            # Keep the existing spacing device separate: changing its inferred
            # word boundaries here would alter tool content as a side effect.
            if layout is not None and 0 < u <= 0xFFFF and ch == chr(u):
                glyph = (metrics[6], u, metrics[2])
                if glyph not in glyph_advances:
                    width = ctypes.c_float()
                    glyph_advances[glyph] = width.value if R.FPDFFont_GetGlyphWidth(metrics[5], u, metrics[2], width) else None
                advance = glyph_advances[glyph]
                if advance is not None and advance > 0:
                    s0, s1 = 0.0, advance * norm
            t0, t1 = metrics[0], metrics[1]
            corners = ((o_x + s0 * ux + t0 * vx, o_y + s0 * uy + t0 * vy), (o_x + s0 * ux + t1 * vx, o_y + s0 * uy + t1 * vy),
                       (o_x + s1 * ux + t0 * vx, o_y + s1 * uy + t0 * vy), (o_x + s1 * ux + t1 * vx, o_y + s1 * uy + t1 * vy))
        else:
            across = [-(px - o_x) * uy + (py - o_y) * ux for px, py in corners]
            size = max(max(across) - min(across), 0.1) / EM_PER_LOOSE
        if prev is not None:
            pox, poy, pux, puy, pend, psize = prev
            sz = max(size, psize)
            along = (o_x - pox) * pux + (o_y - poy) * puy
            perp = -(o_x - pox) * puy + (o_y - poy) * pux
            spacing = along - pend
            if (abs(ux * pux + uy * puy) < TURN_COS or abs(perp) > LINE_DIST * sz
                    or spacing < -LINE_DIST * sz or spacing > SPACE_DIST * sz):
                flush()
        prev = (o_x, o_y, ux, uy, end, size)
        if not cur:
            # The word's direction on the displayed page (y down there): counter-clockwise degrees.
            dx, dy = m[0] * ux + m[2] * uy, m[1] * ux + m[3] * uy
            turn = int(round(math.degrees(math.atan2(-dy, dx)))) % 360
        xs = [m[0] * px + m[2] * py + m[4] for px, py in corners]
        ys = [m[1] * px + m[3] * py + m[5] for px, py in corners]
        cb = (min(xs), min(ys), max(xs), max(ys))
        if layout is not None and metrics and metrics[4] and (safe_fonts is None or metrics[4] in safe_fonts) and metrics[4] not in {'Symbol', 'ZapfDingbats'} and ord(ch) <= 255 and abs(mtx.b) + abs(mtx.c) < 1e-6 and mtx.a > 0 and mtx.d > 0:
            # Base-14 positions advance in single precision in the legacy
            # device. Reconstruct those advances from AFM metrics, retaining
            # the source anchor whenever an explicit kern/position changes it.
            raw_x, raw_y = _float32(o_x), _float32(o_y)
            previous_run = base14_runs.get(key)
            if previous_run is not None and abs(previous_run['next_raw_x'] - raw_x) < .01 and abs(previous_run['raw_y'] - raw_y) < .01:
                raw_x = previous_run['next_raw_x']
            px, py = _apply(m, raw_x, raw_y)
            physical_size = _float32(size * abs(m[0]))
            horizontal_size = _float32(metrics[2] * mtx.a * abs(m[0]))
            widths = layout["widths"][metrics[4]]
            raw_size = _float32(metrics[2] * mtx.a)
            advance = _float32(_float32(widths[ord(ch)] / 1000) * raw_size)
            # Glyph quad multiplication and text-position advancement have
            # different rounding: the former contracts multiply/add, the
            # latter stores the advance before adding it to the cursor.
            right = _float32(px + _float32(widths[ord(ch)] / 1000) * horizontal_size)
            cb = (px, _float32(py - _float32(metrics[1] * physical_size)),
                  right, _float32(py - _float32(metrics[0] * physical_size)))
            base14_runs[key] = {'next_raw_x': _float32(raw_x + advance), 'raw_y': raw_y, 'space_advance': _float32(_float32(widths[32] / 1000) * raw_size)}
        box = cb if box is None else (min(box[0], cb[0]), min(box[1], cb[1]), max(box[2], cb[2]), max(box[3], cb[3]))
        if char_boxes is not None:
            char_boxes[i] = (ch, cb)
        cur.append(ch)
        current_indices.append(i)
    flush()
    return words


# --- page objects: pictures and paths ---------------------------------------------------------------------------

def _mul(m1: tuple, m2: tuple) -> tuple:
    """m1 then m2, PDF's row-vector convention (p' = p m1 m2)."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + b1 * c2, a1 * b2 + b1 * d2, c1 * a2 + d1 * c2, c1 * b2 + d1 * d2,
            e1 * a2 + f1 * c2 + e2, e1 * b2 + f1 * d2 + f2)


def _apply(m: tuple, x: float, y: float) -> tuple:
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


HIDDEN_MIN_FILL = 25.0   # square points: a fill smaller than this hides nothing
HIDDEN_EDGE = 0.01       # points: an object's box may touch the fill's edge
HIDDEN_MIN_STROKE = 6.0  # points: a pen narrower than a line of type masks nothing (_opaque_strokes)
HIDDEN_CHAR_SHOWN = 0.25  # a letter less of whose glyph's box than this the page shows is not shown (page_visibility)


class Masks:
    """Opaque fills by the order they are painted in, looked up by place: covers(order, box) says whether a fill
    painted after `order` holds the box whole (to HIDDEN_EDGE); covered_share(order, box) how much of it the later
    fills cover together. A fill holding a box holds its lower-left corner, so only the fills registered on that
    corner's cell are tried; a sheet of 741,000 strokes and hundreds of knockout boxes is checked in one pass."""
    CELL = 50.0

    def __init__(self, fills: list) -> None:
        self.cells: dict = {}
        c = self.CELL
        for order, (x0, y0, x1, y1) in fills:
            for i in range(int(x0 // c), int(x1 // c) + 1):
                for j in range(int(y0 // c), int(y1 // c) + 1):
                    self.cells.setdefault((i, j), []).append((order, x0, y0, x1, y1))

    def __bool__(self) -> bool:
        return bool(self.cells)

    def covers(self, order, box: tuple) -> bool:
        x0, y0, x1, y1 = box
        e = HIDDEN_EDGE
        c = self.CELL
        for j, fl, fb, fr, ft in self.cells.get((int(x0 // c), int(y0 // c)), ()):
            if j > order and fl <= x0 + e and fb <= y0 + e and fr >= x1 - e and ft >= y1 - e:
                return True
        return False

    def covered_share(self, order, box: tuple) -> float:
        """The share of the box's area under the fills painted after `order`, together."""
        x0, y0, x1, y1 = box
        if x1 <= x0 or y1 <= y0:
            return 0.0
        c = self.CELL
        near = set()
        for i in range(int(x0 // c), int(x1 // c) + 1):
            for k in range(int(y0 // c), int(y1 // c) + 1):
                for j, fl, fb, fr, ft in self.cells.get((i, k), ()):
                    if j > order and fl < x1 and fr > x0 and fb < y1 and ft > y0:
                        near.add((max(fl, x0), max(fb, y0), min(fr, x1), min(ft, y1)))
        if not near:
            return 0.0
        if len(near) == 1:
            (l, b, r, t), = near
            return (r - l) * (t - b) / ((x1 - x0) * (y1 - y0))
        from shapely.geometry import box as shapely_box
        from shapely.ops import unary_union
        return unary_union([shapely_box(*r) for r in near]).area / ((x1 - x0) * (y1 - y0))

    def touches(self, order, box: tuple) -> bool:
        """Whether any fill painted after `order` overlaps the box."""
        x0, y0, x1, y1 = box
        c = self.CELL
        for i in range(int(x0 // c), int(x1 // c) + 1):
            for k in range(int(y0 // c), int(y1 // c) + 1):
                for j, fl, fb, fr, ft in self.cells.get((i, k), ()):
                    if j > order and fl < x1 and fr > x0 and fb < y1 and ft > y0:
                        return True
        return False

    def shown_share(self, order, box: tuple, clips=()) -> float:
        """The share of the box's area the page shows: inside every clip Region in `clips` and under no fill
        painted after `order`."""
        x0, y0, x1, y1 = box
        area = (x1 - x0) * (y1 - y0)
        if area <= 0:
            return 0.0 if any(c.misses(box) for c in clips) or self.covers(order, box) else 1.0
        from shapely.geometry import box as shapely_box
        g = shapely_box(*box)
        for c in clips:
            if c.holds(box):
                continue
            g = c.cut(g)
            if g.is_empty:
                return 0.0
        c = self.CELL
        near = set()
        for i in range(int(x0 // c), int(x1 // c) + 1):
            for k in range(int(y0 // c), int(y1 // c) + 1):
                for j, fl, fb, fr, ft in self.cells.get((i, k), ()):
                    if j > order and fl < x1 and fr > x0 and fb < y1 and ft > y0:
                        near.add((max(fl, x0), max(fb, y0), min(fr, x1), min(ft, y1)))
        if near:
            from shapely.ops import unary_union
            g = g.difference(unary_union([shapely_box(*n) for n in near]))
        return g.area / area


def _opaque_rect(obj, outer: tuple | None) -> tuple | None:
    """The page-space rectangle an opaque, filled, four-cornered axis-aligned path covers, else None. A rectangle is at
    most six segments (a move, four lines, a close), so a longer path (a hatch, an outline) is not read point by point."""
    n = R.FPDFPath_CountSegments(obj)
    if n < 4 or n > 6:
        return None
    mode, stroke = ctypes.c_int(), ctypes.c_int()
    R.FPDFPath_GetDrawMode(obj, mode, stroke)
    if mode.value == R.FPDF_FILLMODE_NONE:
        return None
    r, g, b, a = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
    if not R.FPDFPageObj_GetFillColor(obj, r, g, b, a) or a.value != 255:
        return None
    pts = []
    x, y = ctypes.c_float(), ctypes.c_float()
    for i in range(n):
        seg = R.FPDFPath_GetPathSegment(obj, i)
        if R.FPDFPathSegment_GetType(seg) == R.FPDF_SEGMENT_BEZIERTO:
            return None
        R.FPDFPathSegment_GetPoint(seg, x, y)
        pts.append((x.value, y.value))
    if len(pts) > 1 and abs(pts[-1][0] - pts[0][0]) < 1e-3 and abs(pts[-1][1] - pts[0][1]) < 1e-3:
        pts = pts[:-1]
    if len(pts) != 4:
        return None
    fm = R.FS_MATRIX()
    R.FPDFPageObj_GetMatrix(obj, fm)
    for mm in [(fm.a, fm.b, fm.c, fm.d, fm.e, fm.f)] + ([outer] if outer else []):
        pts = [_apply(mm, px, py) for px, py in pts]
    xs = sorted({round(px, 2) for px, _ in pts})
    ys = sorted({round(py, 2) for _, py in pts})
    if len(xs) != 2 or len(ys) != 2:
        return None
    rect = (xs[0], ys[0], xs[1], ys[1])
    clip = _clip_box(obj, outer)
    if clip is False:
        return None
    if clip:
        rect = (max(rect[0], clip[0]), max(rect[1], clip[1]), min(rect[2], clip[2]), min(rect[3], clip[3]))
    if rect[2] <= rect[0] or rect[3] <= rect[1] or (rect[2] - rect[0]) * (rect[3] - rect[1]) <= HIDDEN_MIN_FILL:
        return None
    return rect


def _opaque_strokes(obj, outer: tuple | None) -> list:
    """The page-space rectangles a wide opaque pen covers: each straight, level or upright segment of a stroked path,
    as wide as its pen. AutoCAD exports a text mask or wipeout as such a line: 013_MO's cover sheet draws a white line
    300 units wide (72pt on the sheet) over each line of the drawing index it replaced, and prints the new index over
    them; read with the masked lines, the index was the old and new entries interleaved letter by letter. A curve, a
    slanted segment, a pen narrower than a line of type (HIDDEN_MIN_STROKE) or one not fully opaque covers nothing;
    past a segment's end a butt cap covers nothing, a square cap half the pen, and a round cap the square inside its
    circle (a second rectangle)."""
    # The pen's width on the page first: nearly every line a drawing holds is thin.
    width = ctypes.c_float()
    if not R.FPDFPageObj_GetStrokeWidth(obj, width) or width.value <= 0:
        return []
    fm = R.FS_MATRIX()
    m = (fm.a, fm.b, fm.c, fm.d, fm.e, fm.f) if R.FPDFPageObj_GetMatrix(obj, fm) else IDENTITY
    whole = _mul(m, outer) if outer else m
    pen = width.value * math.sqrt(abs(whole[0] * whole[3] - whole[1] * whole[2]))
    if pen < HIDDEN_MIN_STROKE:
        return []
    mode, stroke = ctypes.c_int(), ctypes.c_int()
    R.FPDFPath_GetDrawMode(obj, mode, stroke)
    if not stroke.value:
        return []
    r, g, b, a = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
    if not R.FPDFPageObj_GetStrokeColor(obj, r, g, b, a) or a.value != 255:
        return []
    cap = R.FPDFPageObj_GetLineCap(obj)
    ext = pen / 2 if cap == R.FPDF_LINECAP_PROJECTING_SQUARE else 0.0
    # A round cap covers past the end only within its circle: whole, the square inside it (half-width x 0.707).
    inset = pen / 2 * math.sqrt(0.5) if cap == R.FPDF_LINECAP_ROUND else 0.0
    x, y = ctypes.c_float(), ctypes.c_float()
    segments, start, prev = [], None, None
    for i in range(R.FPDFPath_CountSegments(obj)):
        seg = R.FPDFPath_GetPathSegment(obj, i)
        kind = R.FPDFPathSegment_GetType(seg)
        if kind == R.FPDF_SEGMENT_BEZIERTO:
            return []
        R.FPDFPathSegment_GetPoint(seg, x, y)
        pt = _apply(whole, x.value, y.value)
        if kind == R.FPDF_SEGMENT_MOVETO:
            start = prev = pt
            continue
        if prev is not None:
            segments.append((prev, pt))
        prev = pt
        if R.FPDFPathSegment_GetClose(seg) and start is not None and start != pt:
            segments.append((pt, start))
            prev = start
    clip = _clip_box(obj, outer)
    if clip is False:
        return []
    rects = []
    for (px, py), (qx, qy) in segments:
        if abs(py - qy) < 0.01:
            pieces = [(min(px, qx) - ext, py - pen / 2, max(px, qx) + ext, py + pen / 2)]
            if inset:
                pieces.append((min(px, qx) - inset, py - inset, max(px, qx) + inset, py + inset))
        elif abs(px - qx) < 0.01:
            pieces = [(px - pen / 2, min(py, qy) - ext, px + pen / 2, max(py, qy) + ext)]
            if inset:
                pieces.append((px - inset, min(py, qy) - inset, px + inset, max(py, qy) + inset))
        else:
            continue
        for rect in pieces:
            if clip:
                rect = (max(rect[0], clip[0]), max(rect[1], clip[1]), min(rect[2], clip[2]), min(rect[3], clip[3]))
            if rect[2] > rect[0] and rect[3] > rect[1] and (rect[2] - rect[0]) * (rect[3] - rect[1]) > HIDDEN_MIN_FILL:
                rects.append(rect)
    return rects


def _wipeout_rect(obj, outer: tuple | None, page) -> tuple | None:
    """The page-space rectangle a CAD wipeout drawn as a picture covers: an image placed square to the page whose every
    pixel is white and fully opaque (its mask included). 013_MO's cover sheet lays one such picture over the whole
    drawing index before printing the index anew, and the index copies painted before it are not seen. A picture with
    any other colour, or any transparency, masks nothing here. Its place and size are judged first, its pixels last:
    a sheet can hold thousands of small pictures (080_CA's 6,750 on one page)."""
    import numpy as np
    fm = R.FS_MATRIX()
    m = (fm.a, fm.b, fm.c, fm.d, fm.e, fm.f) if R.FPDFPageObj_GetMatrix(obj, fm) else IDENTITY
    whole = _mul(m, outer) if outer else m
    if abs(whole[1]) > 1e-6 or abs(whole[2]) > 1e-6:
        return None
    l, b, r, t = ctypes.c_float(), ctypes.c_float(), ctypes.c_float(), ctypes.c_float()
    if not R.FPDFPageObj_GetBounds(obj, l, b, r, t):
        return None
    pts = [(l.value, b.value), (r.value, t.value)]
    if outer:
        pts = [_apply(outer, px_, py_) for px_, py_ in pts]
    rect = (min(pts[0][0], pts[1][0]), min(pts[0][1], pts[1][1]), max(pts[0][0], pts[1][0]), max(pts[0][1], pts[1][1]))
    clip = _clip_box(obj, outer)
    if clip is False:
        return None
    if clip:
        rect = (max(rect[0], clip[0]), max(rect[1], clip[1]), min(rect[2], clip[2]), min(rect[3], clip[3]))
    if rect[2] <= rect[0] or rect[3] <= rect[1] or (rect[2] - rect[0]) * (rect[3] - rect[1]) <= HIDDEN_MIN_FILL:
        return None
    # A picture of one colour compresses to next to nothing under any filter: one whose stored data runs past 64 KB
    # and past a byte per hundred pixels (a scan, a photograph) is not decoded at all.
    pw, ph = ctypes.c_uint(), ctypes.c_uint()
    stored = R.FPDFImageObj_GetImageDataRaw(obj, None, 0)
    if R.FPDFImageObj_GetImagePixelSize(obj, pw, ph) and stored > 65536 and stored > pw.value * ph.value / 100:
        return None
    g, _w = image_gray(obj, 64)
    if g is None or not g.size or int(g.min()) < 250:
        return None
    bm = R.FPDFImageObj_GetRenderedBitmap(page.pdf.raw, page.raw, obj)
    if not bm:
        return None
    try:
        w, h = R.FPDFBitmap_GetWidth(bm), R.FPDFBitmap_GetHeight(bm)
        if R.FPDFBitmap_GetFormat(bm) != R.FPDFBitmap_BGRA or w <= 0 or h <= 0:
            return None
        raw = np.ctypeslib.as_array(ctypes.cast(R.FPDFBitmap_GetBuffer(bm), ctypes.POINTER(ctypes.c_uint8)),
                                    shape=(h, R.FPDFBitmap_GetStride(bm)))
        px = raw[:, :w * 4].reshape(h, w, 4)
        if int(px[:, :, 3].min()) < 255 or int(px[:, :, :3].min()) < 250:
            return None
    finally:
        R.FPDFBitmap_Destroy(bm)
    return rect


def _clip_box(obj, outer: tuple | None):
    """The page-space rectangle a fill's clip leaves of it: None when it has no clip; False when the clip is no plain
    rectangle (a frame with a hole, a curve, several shapes in one path), which leaves no fill a whole rectangle to mask
    with. 011_IL's sheet border is a black rectangle across the sheet, painted late, clipped to a 4.6pt frame (the
    clip's outer and inner rectangles): read as a fill over the whole sheet, it hid everything drawn before it, and its
    OCCUPANCY SENSOR AND SWITCH SCHEDULE's 49 rules with it. The clip is in the space of the object's parent, as PDFium
    reports it: the page's for a top-level object, a top-level form's (through `outer`) for its child."""
    clip = R.FPDFPageObj_GetClipPath(obj)
    if not clip:
        return None
    box = None
    x, y = ctypes.c_float(), ctypes.c_float()
    for k in range(R.FPDFClipPath_CountPaths(clip)):
        pts: list = []
        for j in range(R.FPDFClipPath_CountPathSegments(clip, k)):
            seg = R.FPDFClipPath_GetPathSegment(clip, k, j)
            kind = R.FPDFPathSegment_GetType(seg)
            if kind == R.FPDF_SEGMENT_BEZIERTO or (kind == R.FPDF_SEGMENT_MOVETO and pts):
                return False
            R.FPDFPathSegment_GetPoint(seg, x, y)
            pts.append((x.value, y.value))
        if len(pts) > 1 and abs(pts[-1][0] - pts[0][0]) < 1e-3 and abs(pts[-1][1] - pts[0][1]) < 1e-3:
            pts = pts[:-1]
        if len(pts) != 4:
            return False
        if outer:
            pts = [_apply(outer, px, py) for px, py in pts]
        xs = sorted({round(px, 2) for px, _ in pts})
        ys = sorted({round(py, 2) for _, py in pts})
        if len(xs) != 2 or len(ys) != 2:
            return False
        box = (xs[0], ys[0], xs[1], ys[1]) if box is None else \
            (max(box[0], xs[0]), max(box[1], ys[0]), min(box[2], xs[1]), min(box[3], ys[1]))
    return box


def hidden_objects(page) -> set:
    """The page's text, path and image objects (as their addresses) that the page never shows (page_visibility)."""
    return page_visibility(page).hidden


class Visibility:
    """What a page shows (page_visibility): `hidden`, the objects it never shows, as their addresses; `chars`, the
    text page's indices of the characters it never shows in a text object it shows in part."""
    __slots__ = ("hidden", "chars")

    def __init__(self, hidden: set, chars: set) -> None:
        self.hidden, self.chars = hidden, chars


def page_visibility(page, textpage=None) -> Visibility:
    """The page's objects and characters the page never shows.

    An object is not shown when it lies wholly outside a clip: its own, or that of any form it is drawn in, each in
    page space. A form clips what it draws to its box: 013_MO's revised DRAWING INDEX draws each entry as a small form
    whose box holds that entry alone, and the entry's earlier wording, kept beside it inside the form, is clipped
    away; a clip on a form's child is in the form's space and holds only that form's box, so every form round it
    clips it too. It is not shown either when a mask painted after it covers it: an opaque rectangular fill
    (_opaque_rect), a wide opaque pen (_opaque_strokes: AutoCAD's text masks) or a white wipeout picture
    (_wipeout_rect), at any depth, its own form included. A CAD export stacks a sheet's viewports and masks the
    earlier ones with white fills drawn over them (013_MO, ~8,000 masked objects on each of its 28 sheets), and a
    schedule interleaved with its masked copy reads twice ("VARIABLE VARIABLE FREQUENCY FREQUENCY DRIVE SCHEDULE").

    Text is judged a letter at a time: a letter is not shown when less than HIDDEN_CHAR_SHOWN of its glyph's box lies
    inside every clip round it and under no later mask, and a text object none of whose letters is shown is not
    shown. A revised index masks the old wording a word at a time and draws the new over it: 013_MO's "ME010 MEP
    GENERAL NOTES" is the letters "ME0" and "MEP" of the old "ME000 MEP SYMBOLS LEGEND", the rest of it masked, with
    "10" and "GENERAL NOTES" drawn after (checked on the render, each object turned invisible in turn). Text drawn
    invisibly and collapsed to a point (render mode 3, its box under COLLAPSED_PT both ways) is never shown either: a
    CAD export's leftover attribute, 28_WA's "AIR TERMINAL" sitting on the AIR TERMINAL SCHEDULE's column rule.
    Invisible text of any size is not hidden by that alone: CAD exports print a word drawn as strokes again as
    invisible text over it, to be searched (22_GA, 17,000 such objects), and a scan's OCR layer is invisible text
    too. Every reader of the page's content (words, paths, pictures; and the app's own text through the same report:
    sidecar/visible_pdf.py) skips them, and the file itself is read as it is. OPENTAKEOFF_HIDDEN=0 turns this off."""
    import os
    if os.environ.get("OTP_READ_VISIBLE", "off") != "on":
        return Visibility(set(), set())
    get_type, form, path, text_type = R.FPDFPageObj_GetType, R.FPDF_PAGEOBJ_FORM, R.FPDF_PAGEOBJ_PATH, R.FPDF_PAGEOBJ_TEXT
    image = R.FPDF_PAGEOBJ_IMAGE
    fm = R.FS_MATRIX()

    def matrix_of(obj) -> tuple:
        return (fm.a, fm.b, fm.c, fm.d, fm.e, fm.f) if R.FPDFPageObj_GetMatrix(obj, fm) else IDENTITY

    tops = [R.FPDFPage_GetObject(page.raw, i) for i in range(R.FPDFPage_CountObjects(page.raw))]
    regions: dict = {}

    def painted():
        """Every object but a form, in the order the page paints it, with the matrix from its parent's space to
        page space (None at the top level) and the clips of the forms it is drawn in (page space)."""
        for top in tops:
            stack = [(top, None, ())]
            while stack:
                obj, to_page, clips = stack.pop()
                if get_type(obj) == form:
                    inner = matrix_of(obj) if to_page is None else _mul(matrix_of(obj), to_page)
                    within = clips + _clip_region(obj, to_page, regions)
                    stack.extend((R.FPDFFormObj_GetObject(obj, j), inner, within)
                                 for j in reversed(range(R.FPDFFormObj_CountObjects(obj))))
                    continue
                yield obj, to_page, clips

    # Masks by the order they are painted in, at any depth: an opaque rectangular fill (_opaque_rect), a wide opaque
    # pen (_opaque_strokes) or a white wipeout picture (_wipeout_rect) hides what the page painted before it, inside
    # its own form too.
    # A mask covers no more than the clips of the forms it is drawn in leave of it (its own clip is applied as it
    # is read).
    fills = []    # (paint order, rect)

    def add_mask(order: int, rect: tuple, clips: tuple) -> None:
        x0, y0, x1, y1 = rect
        for c in clips:
            x0, y0, x1, y1 = max(x0, c.box[0]), max(y0, c.box[1]), min(x1, c.box[2]), min(y1, c.box[3])
        if x1 > x0 and y1 > y0:
            fills.append((order, (x0, y0, x1, y1)))

    for order, (obj, to_page, clips) in enumerate(painted()):
        kind = get_type(obj)
        if kind == path:
            rect = _opaque_rect(obj, to_page)
            if rect:
                add_mask(order, rect, clips)
            for rect in _opaque_strokes(obj, to_page):
                add_mask(order, rect, clips)
        elif kind == image:
            rect = _wipeout_rect(obj, to_page, page)
            if rect:
                add_mask(order, rect, clips)
    hidden: set = set()
    hidden_chars: set = set()
    l, b, r, t_ = ctypes.c_float(), ctypes.c_float(), ctypes.c_float(), ctypes.c_float()
    masks = Masks(fills)
    pending: dict = {}  # text object judged a letter at a time -> (paint order, clips, box)
    for order, (obj, to_page, clips) in enumerate(painted()):
        if not R.FPDFPageObj_GetBounds(obj, l, b, r, t_):
            continue
        addr = ctypes.cast(obj, ctypes.c_void_p).value
        pts = [(l.value, b.value), (r.value, b.value), (l.value, t_.value), (r.value, t_.value)]
        if to_page is not None:
            pts = [_apply(to_page, px, py) for px, py in pts]
        xs, ys = [px for px, _ in pts], [py for _, py in pts]
        box = (min(xs), min(ys), max(xs), max(ys))
        chain = clips + _clip_region(obj, to_page, regions)
        is_text = get_type(obj) == text_type
        if any(c.misses(box) for c in chain):
            hidden.add(addr)
            continue
        if is_text and box[2] - box[0] < COLLAPSED_PT and box[3] - box[1] < COLLAPSED_PT \
                and R.FPDFTextObj_GetTextRenderMode(obj) == R.FPDF_TEXTRENDERMODE_INVISIBLE:
            hidden.add(addr)
            continue
        if masks and masks.covers(order, box):
            hidden.add(addr)
            continue
        if not is_text or (all(c.holds(box) for c in chain) and not masks.touches(order, box)):
            continue
        pending[addr] = (order, chain, box)
    if pending:
        # The letters of the text objects a clip or a mask reaches, read from the text page in one pass: each by its
        # glyph's box.
        own_tp = page.get_textpage() if textpage is None else None
        try:
            raw = (textpage or own_tp).raw
            judged: dict = {}   # text object -> [letters, letters not shown]
            cl, cr, cb, ct = ctypes.c_double(), ctypes.c_double(), ctypes.c_double(), ctypes.c_double()
            for i in range(R.FPDFText_CountChars(raw)):
                o = R.FPDFText_GetTextObject(raw, i)
                if not o:
                    continue
                addr = ctypes.cast(o, ctypes.c_void_p).value
                p = pending.get(addr)
                if p is None or R.FPDFText_IsGenerated(raw, i):
                    continue
                u = R.FPDFText_GetUnicode(raw, i)
                if not u or chr(u).isspace() or not R.FPDFText_GetCharBox(raw, i, cl, cr, cb, ct):
                    continue
                if cr.value - cl.value <= 0 or ct.value - cb.value <= 0:
                    continue
                rec = judged.setdefault(addr, [0, []])
                rec[0] += 1
                if masks.shown_share(p[0], (cl.value, cb.value, cr.value, ct.value), p[1]) < HIDDEN_CHAR_SHOWN:
                    rec[1].append(i)
        finally:
            if own_tp is not None:
                own_tp.close()
        for addr, (order, chain, box) in pending.items():
            rec = judged.get(addr)
            if rec is None:
                if masks.shown_share(order, box, chain) < HIDDEN_CHAR_SHOWN:
                    hidden.add(addr)
            elif len(rec[1]) == rec[0]:
                hidden.add(addr)
            else:
                hidden_chars.update(rec[1])
    return Visibility(hidden, hidden_chars)


class Region:
    """One clip path in page space: its box, and the outlines of its shapes where it is no plain rectangle (None for a
    rectangle, and for a path with a curve, which is judged by its box). Several shapes are read as their union: a
    shape inside another (a frame's hole) is not cut out of it, so a clip is never read as holding less than it does
    and nothing it shows is taken for hidden. Each shape's outline is built only when a box meets its own box."""
    __slots__ = ("box", "parts", "_shapes", "_grown")

    def __init__(self, box: tuple, parts=None) -> None:
        self.box, self.parts, self._shapes, self._grown = box, parts, None, None

    def shapes(self) -> list:
        """[(shape's box, shapely polygon)]."""
        if self._shapes is None:
            from shapely.geometry import Polygon
            self._shapes = [(bb, Polygon(pts).buffer(0)) for bb, pts in self.parts]
        return self._shapes

    def misses(self, box: tuple) -> bool:
        """Whether the box lies wholly outside (to HIDDEN_EDGE)."""
        x0, y0, x1, y1 = box
        cx0, cy0, cx1, cy1 = self.box
        e = HIDDEN_EDGE
        if x1 < cx0 - e or x0 > cx1 + e or y1 < cy0 - e or y0 > cy1 + e:
            return True
        if self.parts is None:
            return False
        from shapely.geometry import box as shapely_box
        probe = None
        for bb, shape in self.shapes():
            if x1 < bb[0] - e or x0 > bb[2] + e or y1 < bb[1] - e or y0 > bb[3] + e:
                continue
            probe = probe or shapely_box(x0 - e, y0 - e, x1 + e, y1 + e)
            if not shape.is_empty and shape.intersects(probe):
                return False
        return True

    def holds(self, box: tuple) -> bool:
        """Whether the box lies wholly inside (to HIDDEN_EDGE): inside the box of a rectangle, inside one shape of an
        outline."""
        x0, y0, x1, y1 = box
        cx0, cy0, cx1, cy1 = self.box
        e = HIDDEN_EDGE
        if not (x0 >= cx0 - e and y0 >= cy0 - e and x1 <= cx1 + e and y1 <= cy1 + e):
            return False
        if self.parts is None:
            return True
        from shapely.geometry import box as shapely_box
        if self._grown is None:
            self._grown = [(bb, shape.buffer(e)) for bb, shape in self.shapes()]
        probe = None
        for bb, grown in self._grown:
            if not (x0 >= bb[0] - e and y0 >= bb[1] - e and x1 <= bb[2] + e and y1 <= bb[3] + e):
                continue
            probe = probe or shapely_box(*box)
            if grown.covers(probe):
                return True
        return False

    def cut(self, g):
        """The part of a shapely shape inside the clip."""
        from shapely.geometry import box as shapely_box
        if self.parts is None:
            return g.intersection(shapely_box(*self.box))
        gx0, gy0, gx1, gy1 = g.bounds
        pieces = [g.intersection(shape) for bb, shape in self.shapes()
                  if not (gx1 < bb[0] or gx0 > bb[2] or gy1 < bb[1] or gy0 > bb[3])]
        if not pieces:
            from shapely.geometry import Polygon
            return Polygon()
        if len(pieces) == 1:
            return pieces[0]
        from shapely.ops import unary_union
        return unary_union(pieces)


def _clip_region(obj, to_page: tuple | None, cache: dict) -> tuple:
    """The object's own clip as Regions in page space, one per clip path (it shows only where they all overlap), or
    () when it has none. PDFium reports a clip in the space of the object's parent: the page's for a top-level object,
    the form's for an object a form draws (where it holds the form's box and any clip the form sets), mapped to the
    page by `to_page`."""
    clip = R.FPDFPageObj_GetClipPath(obj)
    if not clip:
        return ()
    n = R.FPDFClipPath_CountPaths(clip)
    if n <= 0:
        return ()
    x, y = ctypes.c_float(), ctypes.c_float()
    paths = []
    for k in range(n):
        shapes, pts, curved = [], [], False
        for j in range(R.FPDFClipPath_CountPathSegments(clip, k)):
            seg = R.FPDFClipPath_GetPathSegment(clip, k, j)
            kind = R.FPDFPathSegment_GetType(seg)
            if kind == R.FPDF_SEGMENT_MOVETO and pts:
                shapes.append(tuple(pts))
                pts = []
            curved = curved or kind == R.FPDF_SEGMENT_BEZIERTO
            R.FPDFPathSegment_GetPoint(seg, x, y)
            px, py = (x.value, y.value) if to_page is None else _apply(to_page, x.value, y.value)
            pts.append((round(px, 3), round(py, 3)))
        if pts:
            shapes.append(tuple(pts))
        shapes = tuple(s for s in shapes if len(s) >= 3)
        if shapes:
            paths.append((shapes, curved))
    if not paths:
        return ()
    key = tuple(paths)
    if key in cache:
        return cache[key]
    regions = []
    for shapes, curved in paths:
        boxes = [(min(p[0] for p in s), min(p[1] for p in s), max(p[0] for p in s), max(p[1] for p in s)) for s in shapes]
        box = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
        if curved or (len(shapes) == 1 and _is_rectangle(shapes[0])):
            regions.append(Region(box))
        else:
            regions.append(Region(box, list(zip(boxes, shapes))))
    cache[key] = tuple(regions)
    return cache[key]


def _is_rectangle(pts: tuple) -> bool:
    """Whether a closed outline is an axis-aligned rectangle (its closing point repeated or not)."""
    if len(pts) > 1 and abs(pts[-1][0] - pts[0][0]) < 1e-3 and abs(pts[-1][1] - pts[0][1]) < 1e-3:
        pts = pts[:-1]
    if len(pts) != 4:
        return False
    return len({round(p[0], 2) for p in pts}) == 2 and len({round(p[1], 2) for p in pts}) == 2


def hidden_path_pieces(pdf: Path | str, page_no: int) -> dict:
    """{(x0, y0, x1, y1) to 0.1pt: how many} of the drawn pieces (each subpath of a path, as pdfminer lays a path
    out) that the page never shows (hidden_objects), in page space (PDF user space, y up). The table reader, which
    reads its rules through pdfminer, leaves out as many of its pieces with each box (vectorgrid.page_objects)."""
    import os
    from collections import Counter
    if os.environ.get("OTP_READ_VISIBLE", "off") != "on":
        return {}
    doc = pdfium.PdfDocument(str(pdf))
    try:
        page = doc[page_no - 1]
        hidden = hidden_objects(page)
        out: Counter = Counter()
        if not hidden:
            return out
        x, y = ctypes.c_float(), ctypes.c_float()
        for obj, to_page in walk_objects(page, (R.FPDF_PAGEOBJ_PATH,)):
            if ctypes.cast(obj, ctypes.c_void_p).value not in hidden:
                continue
            piece: list = []
            for j in range(R.FPDFPath_CountSegments(obj)):
                seg = R.FPDFPath_GetPathSegment(obj, j)
                if R.FPDFPathSegment_GetType(seg) == R.FPDF_SEGMENT_MOVETO and piece:
                    out[_piece_key(piece)] += 1
                    piece = []
                R.FPDFPathSegment_GetPoint(seg, x, y)
                piece.append(_apply(to_page, x.value, y.value))
            if piece:
                out[_piece_key(piece)] += 1
        return out
    finally:
        doc.close()


def _piece_key(pts: list) -> tuple:
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1))


def walk_objects(page, kinds: tuple):
    """(object, matrix from the object's own space to page space) for every page object of the given types
    (R.FPDF_PAGEOBJ_*), through form XObjects at any depth."""
    fm = R.FS_MATRIX()

    def matrix_of(obj) -> tuple:
        if not R.FPDFPageObj_GetMatrix(obj, fm):
            return IDENTITY
        return (fm.a, fm.b, fm.c, fm.d, fm.e, fm.f)

    get_type, form = R.FPDFPageObj_GetType, R.FPDF_PAGEOBJ_FORM
    stack = [(R.FPDFPage_CountObjects(page.raw), lambda k: R.FPDFPage_GetObject(page.raw, k), None)]
    while stack:
        count, get, to_page = stack.pop()
        for k in range(count):
            obj = get(k)
            t = get_type(obj)
            if t == form:
                inner = matrix_of(obj) if to_page is None else _mul(matrix_of(obj), to_page)
                stack.append((R.FPDFFormObj_CountObjects(obj), (lambda o: lambda j: R.FPDFFormObj_GetObject(o, j))(obj), inner))
            elif t in kinds:
                yield obj, (matrix_of(obj) if to_page is None else _mul(matrix_of(obj), to_page))


def image_signature(obj) -> tuple:
    """(pixel width, pixel height, stored length): one picture stored once, or the same picture stored again."""
    w, h = ctypes.c_uint(), ctypes.c_uint()
    R.FPDFImageObj_GetImagePixelSize(obj, w, h)
    return int(w.value), int(h.value), int(R.FPDFImageObj_GetImageDataRaw(obj, None, 0))


def image_placements(page, m: tuple) -> list:
    """[(signature, (x0, y0, x1, y1), object)]: where each picture is placed, in the displayed frame (its unit
    square through its matrices)."""
    out = []
    hidden = hidden_objects(page)
    for obj, to_page in walk_objects(page, (R.FPDF_PAGEOBJ_IMAGE,)):
        if hidden and ctypes.cast(obj, ctypes.c_void_p).value in hidden:
            continue
        pts = [_apply(to_page, x, y) for x, y in ((0, 0), (1, 0), (0, 1), (1, 1))]
        xs = [m[0] * x + m[2] * y + m[4] for x, y in pts]
        ys = [m[1] * x + m[3] * y + m[5] for x, y in pts]
        out.append((image_signature(obj), (min(xs), min(ys), max(xs), max(ys)), obj))
    return out


# Grey from colour as MuPDF's colour management made it (measured on 21,024 colours): the light each primary gives
# under D50 (the ICC sRGB profile's Y), in sRGB's tone curve. Within one level of MuPDF's on every colour, and the
# same on 95% of them. The plain 0.30 R + 0.59 G + 0.11 B is up to 37 levels off, which moves a pale line across
# the dark test (_image_is_a_table): 097_UT's sheet 3 scan read 0 rules for MuPDF's 28.
_GREY_WEIGHTS = (0.2224884, 0.7169037, 0.0606079)


def _srgb_to_light():
    import numpy as np
    v = np.arange(256) / 255.0
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def _light_to_srgb():
    import numpy as np
    y = np.arange(65536) / 65535.0
    v = np.where(y <= 0.0031308, 12.92 * y, 1.055 * y ** (1 / 2.4) - 0.055)
    return np.clip(np.floor(v * 255 + 0.5), 0, 255).astype(np.uint8)


_tables: list = []


def image_gray(obj, columns: int | None = None):
    """A picture's own pixels (no placement, no mask) in grey, as a 2-D uint8 numpy array, and its width in pixels;
    with columns, only every max(1, width // columns)-th column, from the first. (None, 0) where PDFium cannot
    decode it."""
    import numpy as np
    bm = R.FPDFImageObj_GetBitmap(obj)
    if not bm:
        return None, 0
    try:
        w, h = R.FPDFBitmap_GetWidth(bm), R.FPDFBitmap_GetHeight(bm)
        stride, fmt = R.FPDFBitmap_GetStride(bm), R.FPDFBitmap_GetFormat(bm)
        buf = R.FPDFBitmap_GetBuffer(bm)
        if not buf or w <= 0 or h <= 0:
            return None, 0
        raw = np.ctypeslib.as_array(ctypes.cast(buf, ctypes.POINTER(ctypes.c_uint8)), shape=(h, stride))
        step = max(1, w // columns) if columns else 1
        if fmt == R.FPDFBitmap_Gray:
            return raw[:, :w:step].copy(), w
        bpp = 3 if fmt == R.FPDFBitmap_BGR else 4
        return grey(raw[:, :w * bpp].reshape(h, w, bpp)[:, ::step, :3]), w
    finally:
        R.FPDFBitmap_Destroy(bm)


def grey(bgr):
    """A (h, w, 3) uint8 array of blue, green, red (PDFium's order) in grey, as MuPDF's colour management made it
    (_GREY_WEIGHTS)."""
    import numpy as np
    if not _tables:
        _tables.extend((_srgb_to_light(), _light_to_srgb()))
    light, back = _tables
    y = (_GREY_WEIGHTS[0] * light[bgr[:, :, 2]] + _GREY_WEIGHTS[1] * light[bgr[:, :, 1]]
         + _GREY_WEIGHTS[2] * light[bgr[:, :, 0]])
    return back[np.clip(np.rint(y * 65535), 0, 65535).astype(np.int64)]


def _inverse(m: tuple) -> tuple:
    a, b, c, d, e, f = m
    det = a * d - b * c
    return (d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det)


def path_figures(page, m: tuple, with_items: bool = True) -> list:
    """Every drawn path, one figure as MuPDF's drawing list (PyMuPDF's get_drawings) made one, in the displayed
    frame: rect (its box), width (its stroke's, in the frame; 0 for a path only filled), stroked, filled, and with
    with_items its pieces, named as that list named them. A stroke that repeats, point for point, the path filled just
    before it (no other path between) is that figure stroked too, as there. Annotations are drawn on the page only
    once flattened (open_page).

    The box is made of the path's first point and every point a line or a curve goes to (a curve's control points
    too), but not where a later subpath begins nor the line a close draws back to it (_boxed). Its numbers are
    MuPDF's: single precision, the path's points taken through its matrix to the page's box before its rotation
    (x right, y down from the top-left corner), and then turned to the displayed frame, each step rounded as there.
    A box that is exactly a threshold long (a letter's 12pt, a rule's 3pt; a CAD sheet's coordinates are a grid,
    so many are) falls on the side it fell before. MuPDF composed a path's matrix from the content's own steps,
    which PDFium does not keep: on a page turned a quarter, about one box in ten is a step or two of single
    precision off (008_MO's sheet 24: 942 of 1,045 the same, every one of 20,189 on 056_NY's unturned sheet 1).

    The pieces, as MuPDF named them (measured on hand-written paths, not read from its source):
      ("l", p, q)                a straight piece
      ("c", p, c1, c2, q)        a curve
      ("re", (x0, y0, x1, y1))   a subpath of four lines closed into an axis-aligned rectangle whose first line runs
                                 across, judged before the page's rotation
      ("qu", (p0, p3, p2, p1))   in a path only stroked, four lines in a row ending where the first began, not closed
                                 by a close (its corners in MuPDF's order: upper-left, upper-right, lower-right,
                                 lower-left as it labelled them)
    PDFium stores "x y w h re", "m l l l h" and "m l l l l h" alike; MuPDF made the third lines (a fill) or a quad
    (a stroke). Here all three read as the first two did: a stroke's walls are the same either way, and the table
    reader reads a filled rectangle as no rule (segments_from_page)."""
    paths = _read_paths(page, m)
    if paths is None:
        return []
    out: list = []
    sx, sy, ux, uy = paths["sx"].tolist(), paths["sy"].tolist(), paths["ux"].tolist(), paths["uy"].tolist()
    for i in paths["kept"].tolist():
        stroked, filled, width, kinds, closes, at, n = paths["figs"][i]
        x0, y0, x1, y1 = paths["rects"][i].tolist()
        fig = {"rect": (x0, y0, x1, y1), "width": width, "stroked": stroked, "filled": filled}
        if with_items:
            fig["items"] = _pieces(list(zip(ux[at:at + n], uy[at:at + n])), list(zip(sx[at:at + n], sy[at:at + n])),
                                   kinds, closes, stroked and not filled)
        out.append(fig)
    return out


def small_marks(page, m: tuple, side: float) -> list:
    """(x0, y0, x1, y1, filled) in the displayed frame for every path the page shows that is no more than `side` points
    across either way: the pieces a mark drawn in a cell is made of (a dot filled whole or in pieces, a ring of short
    strokes). Each path's bounds are asked first (PDFium's, in its parent's space, scaled to the page), and only a
    small one's points are read: a sheet's linework is passed over at the cost of one call a path. Its box is its
    points' (a curve's control points too), which for a dot drawn as four curves is its circle's box."""
    hidden = hidden_objects(page)
    mode, stroke = ctypes.c_int(), ctypes.c_int()
    px, py = ctypes.c_float(), ctypes.c_float()
    l, b, r, t = ctypes.c_float(), ctypes.c_float(), ctypes.c_float(), ctypes.c_float()
    fm = R.FS_MATRIX()
    get_mode, count, get_seg, seg_point = (R.FPDFPath_GetDrawMode, R.FPDFPath_CountSegments, R.FPDFPath_GetPathSegment,
                                           R.FPDFPathSegment_GetPoint)
    dev = math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
    out: list = []
    for obj, to_page in walk_objects(page, (R.FPDF_PAGEOBJ_PATH,)):
        if not R.FPDFPageObj_GetBounds(obj, l, b, r, t):
            continue
        own = abs(fm.a * fm.d - fm.b * fm.c) if R.FPDFPageObj_GetMatrix(obj, fm) else 1.0
        chain = math.sqrt(abs(to_page[0] * to_page[3] - to_page[1] * to_page[2]) / own) if own > 1e-12 else 1.0
        if max(r.value - l.value, t.value - b.value) * chain * dev > side * 1.5:
            continue
        get_mode(obj, mode, stroke)
        filled = mode.value != R.FPDF_FILLMODE_NONE
        if not filled and not stroke.value:
            continue
        if hidden and ctypes.cast(obj, ctypes.c_void_p).value in hidden:
            continue
        n = count(obj)
        if not n or n > 64:
            continue
        a, bb, c, d, e, f = _mul(to_page, m)
        xs, ys = [], []
        for k in range(n):
            seg_point(get_seg(obj, k), px, py)
            xs.append(a * px.value + c * py.value + e)
            ys.append(bb * px.value + d * py.value + f)
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        if x1 - x0 <= side and y1 - y0 <= side:
            out.append((x0, y0, x1, y1, filled))
    return out


def path_boxes(page, m: tuple):
    """Each drawn path's box alone (path_figures' rect), in order, as an (n, 4) numpy array of x0, y0, x1, y1."""
    import numpy as np
    paths = _read_paths(page, m)
    if paths is None:
        return np.zeros((0, 4))
    return paths["rects"][paths["kept"]]


def _read_paths(page, m: tuple) -> dict | None:
    """The page's paths for path_figures: each figure's [stroked, filled, width, kinds, closes, first point, points],
    every point before the page's rotation (ux, uy) and in the displayed frame (sx, sy), in single precision as MuPDF
    computed them, and each figure's box (rects) with the figures that have one (kept). None: no drawn path."""
    import numpy as np

    bx0, by0, bx1, by1 = page.get_bbox()
    unturned = (1.0, 0.0, 0.0, -1.0, -bx0, by1)       # page space -> the page's box before its rotation, y down
    turn = _mul(_inverse(unturned), m)                # -> the displayed frame
    mode, stroke = ctypes.c_int(), ctypes.c_int()
    px, py = ctypes.c_float(), ctypes.c_float()
    wd = ctypes.c_float()
    get_mode, count, get_seg = R.FPDFPath_GetDrawMode, R.FPDFPath_CountSegments, R.FPDFPath_GetPathSegment
    seg_point, seg_type, seg_close = R.FPDFPathSegment_GetPoint, R.FPDFPathSegment_GetType, R.FPDFPathSegment_GetClose
    figs: list = []       # [stroked, filled, width, kinds, closes, first point's index, number of points]
    mats: list = []       # each figure's matrix to the unturned box
    xs: list = []
    ys: list = []
    scale = math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))  # the displayed frame's (it turns and flips; 1 in points)
    last_fill = None      # (figure, its points, kinds, closes, matrix) of the last path, if only filled
    hidden = hidden_objects(page)
    for obj, to_page in walk_objects(page, (R.FPDF_PAGEOBJ_PATH,)):
        if hidden and ctypes.cast(obj, ctypes.c_void_p).value in hidden:
            continue        # a line the page never shows (hidden_objects)
        get_mode(obj, mode, stroke)
        stroked, filled = stroke.value != 0, mode.value != R.FPDF_FILLMODE_NONE
        if not stroked and not filled:
            continue
        fx, fy, kinds, closes = [], [], [], []
        for k in range(count(obj)):
            seg = get_seg(obj, k)
            seg_point(seg, px, py)
            fx.append(px.value)
            fy.append(py.value)
            kinds.append(seg_type(seg))
            closes.append(seg_close(seg))
        if not fx:
            continue
        a, b, c, d, e, f = to_page
        if stroked:
            R.FPDFPageObj_GetStrokeWidth(obj, wd)
            width = wd.value * math.sqrt(abs(a * d - b * c)) * scale
        else:
            width = 0.0
        if stroked and not filled and last_fill is not None and _same_path(last_fill[1:], (fx, fy, kinds, to_page)):
            last_fill[0][0], last_fill[0][2] = True, width
            last_fill = None
            continue
        fig = [stroked, filled, width, kinds, closes, len(xs), len(fx)]
        figs.append(fig)
        mats.append((a, -b, c, -d, e - bx0, by1 - f))     # to_page, then the unturned box's flip
        xs += fx
        ys += fy
        last_fill = (fig, fx, fy, kinds, to_page) if filled and not stroked else None
    if not figs:
        return None

    # Every point in single precision, as MuPDF computed it: through the figure's matrix to the unturned box,
    # then turned to the displayed frame.
    counts = np.array([f[6] for f in figs])
    owner = np.repeat(np.arange(len(figs)), counts)
    mat = np.array(mats, dtype=np.float32)[owner]
    x = np.array(xs, dtype=np.float32)
    y = np.array(ys, dtype=np.float32)
    ux = x * mat[:, 0] + y * mat[:, 2] + mat[:, 4]
    uy = x * mat[:, 1] + y * mat[:, 3] + mat[:, 5]
    t = np.array(turn, dtype=np.float32)
    sx = ux * t[0] + uy * t[2] + t[4]
    sy = ux * t[1] + uy * t[3] + t[5]

    # The points each box is made of, as MuPDF's drawing list made it (measured, path_figures): the path's first
    # point, and every point a line or a curve goes to (a curve's control points too), but not where a later
    # subpath begins nor the line a close draws back to it. PDFium stores a close that had to draw that line, and a
    # line drawn back to the start before a close, alike; both read as the first. The path's first point is its
    # first move closed on itself ("m h"), or else the last of the moves its first piece follows: MuPDF merged moves
    # one after another into the last, and a close kept them apart. A path whose only pieces are closes back onto
    # their own starts it drew nothing of.
    n = len(xs)
    kinds = np.fromiter((k for f in figs for k in f[3]), dtype=np.int8, count=n)
    closes = np.fromiter((c for f in figs for c in f[4]), dtype=bool, count=n)
    firsts = np.cumsum(counts) - counts                 # each figure's first point
    index = np.arange(n)
    move = kinds == R.FPDF_SEGMENT_MOVETO
    begun = np.where(move, index, -1)
    begun[firsts] = firsts                              # a figure's subpaths begin within it
    begun = np.maximum.accumulate(begun)                # where each point's subpath began
    boxed = ~move & ~((kinds == R.FPDF_SEGMENT_LINETO) & closes & (ux == ux[begun]) & (uy == uy[begun]))
    has = np.maximum.reduceat(boxed.astype(np.int8), firsts) > 0
    drawn = np.minimum.reduceat(np.where(move, n, index), firsts)[has]     # each figure's first piece
    shut = np.minimum.reduceat(np.where(move & closes, index, n), firsts)[has]
    boxed[np.where(shut < drawn, shut, begun[drawn])] = True
    big = np.float32(np.inf)
    rects = np.stack([np.minimum.reduceat(np.where(boxed, sx, big), firsts),
                      np.minimum.reduceat(np.where(boxed, sy, big), firsts),
                      np.maximum.reduceat(np.where(boxed, sx, -big), firsts),
                      np.maximum.reduceat(np.where(boxed, sy, -big), firsts)], axis=1).astype(np.float64)
    return {"figs": figs, "ux": ux, "uy": uy, "sx": sx, "sy": sy, "rects": rects,
            "kept": np.flatnonzero(has & np.isfinite(rects[:, 0]))}


def _same_path(a: tuple, b: tuple) -> bool:
    """Whether two paths (x's, y's, kinds, matrix) draw the same pieces on the page: the same points in the same
    order, whatever their matrices (a stroke of the fill just before it can be drawn under its own), and whether
    or not a close ends either where it began anyway (a fill drawn back to its start and stroked with a close
    after, as 011_IL draws its arrowheads; MuPDF made the two one figure)."""
    ax, ay, ak, am = a
    bx, by, bk, bm = b
    if ak != bk or len(ax) != len(bx):
        return False
    if am == bm:
        return ax == bx and ay == by
    return all(abs(p - q) <= 1e-4 for u, v in zip(zip(ax, ay), zip(bx, by))
               for p, q in zip(_apply(am, *u), _apply(bm, *v)))


def _pieces(pts: list, shown: list, kinds: list, closes: list, stroke_only: bool) -> list:
    """A path's pieces as MuPDF named them (path_figures): judged on its points before the page's rotation (pts),
    given in the displayed frame (shown)."""
    items: list = []
    n = len(pts)
    start = None          # the index of the subpath's first point
    run: list = []        # indexes of the points ending the lines in a row since the subpath began, a curve, a quad
    k = 0
    while k < n:
        kind = kinds[k]
        if kind == R.FPDF_SEGMENT_MOVETO or start is None:
            start, run = k, []
            k += 1
            continue
        if kind == R.FPDF_SEGMENT_BEZIERTO and k + 2 < n:
            items.append(("c", shown[k - 1], shown[k], shown[k + 1], shown[k + 2]))
            run = []
            k += 3
            continue
        if kind != R.FPDF_SEGMENT_LINETO:
            k += 1
            continue
        items.append(("l", shown[k - 1], shown[k]))
        run.append(k)
        if closes[k]:
            # Closed by its fourth line, the subpath four lines from its start: a rectangle whose first line runs
            # across is one piece. ll, lr, ur, ul are the corners as the lines reach them.
            if len(run) == 4 and run[0] == start + 1 and pts[k] == pts[start]:
                ll, lr, ur, ul = pts[start], pts[run[0]], pts[run[1]], pts[run[2]]
                if ll[1] == lr[1] and ll[0] == ul[0] and ur[1] == ul[1] and ur[0] == lr[0]:
                    del items[-4:]
                    q = [shown[start], shown[run[1]]]
                    items.append(("re", (min(q[0][0], q[1][0]), min(q[0][1], q[1][1]),
                                         max(q[0][0], q[1][0]), max(q[0][1], q[1][1]))))
            run = []
        elif stroke_only and len(run) == 4:
            first = run[0] - 1
            if pts[k] == pts[first]:
                del items[-4:]
                items.append(("qu", (shown[first], shown[run[2]], shown[run[1]], shown[run[0]])))
                run = []
        k += 1
    return items


def _float32(value):
    return ctypes.c_float(value).value


def _clip_box(obj, outer: tuple | None):
    """The page-space rectangle a fill's clip leaves of it: None when it has no clip; False when the clip is no plain
    rectangle (a frame with a hole, a curve, several shapes in one path), which leaves no fill a whole rectangle to mask
    with. 011_IL's sheet border is a black rectangle across the sheet, painted late, clipped to a 4.6pt frame (the
    clip's outer and inner rectangles): read as a fill over the whole sheet, it hid everything drawn before it, and its
    OCCUPANCY SENSOR AND SWITCH SCHEDULE's 49 rules with it. The clip is in the space of the object's parent, as PDFium
    reports it: the page's for a top-level object, a top-level form's (through `outer`) for its child."""
    clip = R.FPDFPageObj_GetClipPath(obj)
    if not clip:
        return None
    box = None
    x, y = ctypes.c_float(), ctypes.c_float()
    for k in range(R.FPDFClipPath_CountPaths(clip)):
        pts: list = []
        for j in range(R.FPDFClipPath_CountPathSegments(clip, k)):
            seg = R.FPDFClipPath_GetPathSegment(clip, k, j)
            kind = R.FPDFPathSegment_GetType(seg)
            if kind == R.FPDF_SEGMENT_BEZIERTO or (kind == R.FPDF_SEGMENT_MOVETO and pts):
                return False
            R.FPDFPathSegment_GetPoint(seg, x, y)
            pts.append((x.value, y.value))
        if len(pts) > 1 and abs(pts[-1][0] - pts[0][0]) < 1e-3 and abs(pts[-1][1] - pts[0][1]) < 1e-3:
            pts = pts[:-1]
        if len(pts) != 4:
            return False
        if outer:
            pts = [_apply(outer, px, py) for px, py in pts]
        xs = sorted({round(px, 2) for px, _ in pts})
        ys = sorted({round(py, 2) for _, py in pts})
        if len(xs) != 2 or len(ys) != 2:
            return False
        box = (xs[0], ys[0], xs[1], ys[1]) if box is None else \
            (max(box[0], xs[0]), max(box[1], ys[0]), min(box[2], xs[1]), min(box[3], ys[1]))
    return box
