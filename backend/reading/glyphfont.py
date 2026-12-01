# Ported from Kentucky AI research opentakeoff/bakeoff/glyphfont.py @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
"""A test sheet whose figures print in a TrueType font embedded as AutoCAD embeds one (#574): Type0, Identity-H, a
CIDFontType2 written by glyph index (its glyphs at 02_UT's LucidaConsole's indices: hyphen 16, zero 19, four 23, B 37,
L 47, O 50, Y 60), a Macintosh cmap naming the space alone and a ToUnicode naming L and O alone, so PDFium and pdf.js
read the other codes themselves. The page: a FLOOR LOADING SCHEDULE, ROOM | LOAD, three rows, LOBBY and the loads in
that font. With permute, a CIDToGIDMap swaps the zero and the four, so a code is no longer its glyph's index.

    write(out_pdf, permute=False)
"""
import io

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables._c_m_a_p import cmap_format_0


def write(out: str, permute: bool = False) -> None:
    # Glyphs at 02_UT's indices (hyphen 16, zero 19, four 23, B 37, L 47, O 50, Y 60), each a box of its own.
    at = {16: ("hyphen", 0x2D, [(80, 300, 520, 380)]), 19: ("zero", 0x30, [(100, 0, 500, 700), (200, 100, 400, 600)]),
          23: ("four", 0x34, [(50, 0, 550, 600)]), 37: ("B", 0x42, [(90, 0, 520, 700)]), 47: ("L", 0x4C, [(110, 0, 480, 700)]),
          50: ("O", 0x4F, [(40, -10, 560, 710)]), 60: ("Y", 0x59, [(20, 0, 580, 700)]), 3: ("space", 0x20, [])}
    order = [".notdef"] + [at[i][0] if i in at else f"g{i:02d}" for i in range(1, 70)]
    glyphs = {}
    for name in order:
        pen = TTGlyphPen(None)
        for i, (n, _cp, boxes) in at.items():
            if n == name:
                for x0, y0, x1, y1 in boxes:
                    pen.moveTo((x0, y0)); pen.lineTo((x0, y1)); pen.lineTo((x1, y1)); pen.lineTo((x1, y0)); pen.closePath()
        glyphs[name] = pen.glyph()
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap({cp: n for n, cp, _b in at.values()})
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics({n: (600, 0) for n in order})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": "TestMono", "styleName": "Regular"})
    fb.setupOS2()
    fb.setupPost(keepGlyphNames=False)
    mac = cmap_format_0(0); mac.platformID, mac.platEncID, mac.language = 1, 0, 0
    mac.cmap = {32: "space"}
    fb.font["cmap"].tables.append(mac)
    buf = io.BytesIO(); fb.font.save(buf); ttf = buf.getvalue()

    def hexs(text):
        code = {"-": 16, "0": 19, "4": 23, "B": 37, "L": 47, "O": 50, "Y": 60}
        return "<" + "".join(f"{code[c]:04X}" for c in text) + ">"

    ops = []
    def line(x0, y0, x1, y1, w=0.5):
        ops.append(f"q {w} w {x0} {792 - y0} m {x1} {792 - y1} l S Q")
    def text(x, y, s, font, size=10):
        arg = hexs(s) if font == "F1" else "(" + s + ")"
        ops.append(f"BT /{font} {size} Tf {x} {792 - y} Td {arg} Tj ET")
    # FLOOR LOADING SCHEDULE: ROOM | LOAD, three rows; the values and one room in the embedded font.
    X0, X1, XM = 100, 400, 250
    ys = [100, 120, 140, 160, 180, 200]
    for y in ys: line(X0, y, X1, y)
    line(X0, ys[0], X0, ys[-1]); line(X1, ys[0], X1, ys[-1]); line(XM, ys[1], XM, ys[-1])
    text(160, 114, "FLOOR LOADING SCHEDULE", "F2")
    text(110, 134, "ROOM", "F2"); text(260, 134, "LOAD", "F2")
    text(110, 154, "LOBBY", "F1"); text(260, 154, "40", "F1")
    text(110, 174, "ROOF", "F2"); text(260, 174, "-", "F1")
    text(110, 194, "STAIR", "F2"); text(260, 194, "4", "F1")
    content = "\n".join(ops).encode()
    objs = []
    def add(body):
        objs.append(body); return len(objs)
    fontfile = add(b"<< /Length %d /Length1 %d >>\nstream\n" % (len(ttf), len(ttf)) + ttf + b"\nendstream")
    desc = add(b"<< /Type /FontDescriptor /FontName /TestMono /Flags 4 /FontBBox [0 -200 1000 800] /ItalicAngle 0 /Ascent 800 /Descent -200 /CapHeight 700 /StemV 80 /FontFile2 %d 0 R >>" % fontfile)
    # As AutoCAD writes a TrueType font: Type0, Identity-H, a CIDFontType2 whose codes are glyph indices, and a ToUnicode
    # that names some of its glyphs (L and O) and not others (B, Y, the digits, the hyphen).
    cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /T def /CMapType 2 def\n"
            b"1 begincodespacerange <0000> <FFFF> endcodespacerange\n2 beginbfchar\n<002F> <004C>\n<0032> <004F>\nendbfchar\n"
            b"endcmap CMapName currentdict /CMap defineresource pop end end")
    tounicode = add(b"<< /Length %d >>\nstream\n" % len(cmap) + cmap + b"\nendstream")
    # The control: a CIDToGIDMap that swaps the zero and the four, so a code is no longer its glyph's index.
    gidmap = b"/Identity"
    if permute:
        table = bytearray()
        for code in range(70):
            g = {19: 23, 23: 19}.get(code, code)
            table += bytes([g >> 8, g & 255])
        gidmap = b"%d 0 R" % add(b"<< /Length %d >>\nstream\n" % len(table) + bytes(table) + b"\nendstream")
    cid = add(b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /TestMono /CIDSystemInfo << /Registry (PDFAUTOCAD) /Ordering (Identity0) /Supplement 0 >> /DW 600 /CIDToGIDMap %s /FontDescriptor %d 0 R >>" % (gidmap, desc))
    f1 = add(b"<< /Type /Font /Subtype /Type0 /BaseFont /TestMono /Encoding /Identity-H /DescendantFonts [%d 0 R] /ToUnicode %d 0 R >>" % (cid, tounicode))
    f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    stream = add(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
    page = add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> /Contents %d 0 R >>" % (len(objs) + 2, f1, f2, stream))
    pages = add(b"<< /Type /Pages /Kids [%d 0 R] /Count 1 >>" % page)
    cat = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages)
    pdf = bytearray(b"%PDF-1.7\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(pdf)); pdf += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    pdf += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, cat, xref)
    with open(out, "wb") as f:
        f.write(pdf)


# The places of the standard Macintosh glyph order (fontTools.ttLib.standardGlyphOrder) of the glyphs write_spaced uses.
STANDARD_PLACES = {"space": 3, "hyphen": 16, "two": 21, "three": 22, "colon": 29, "A": 36, "C": 38, "E": 40, "L": 47,
                   "N": 49, "P": 51, "S": 54}


def write_spaced(out: str, shuffled: bool = False) -> None:
    """A panel schedule titled PANEL: A2-SEC2 and PANEL: A3-SEC2 in a TrueType font embedded as 074_CA's E002 embeds its
    ArialNarrow,Bold (#607): a simple font, symbolic, no /Encoding, its program a subset with symbol and Macintosh cmaps
    and no glyph names, its glyphs at the standard Macintosh order's places (STANDARD_PLACES), and a ToUnicode that names
    each code's character but sends the code of the 2 to a space, as it does the code of the space. The codes run in
    the order the letters are first drawn. With shuffled, the program puts its glyphs in the order of their codes (a
    subset renumbered), so their places name nothing. The rest of the sheet (a frame, a title band, CKT | LOAD and two
    circuits) is in Helvetica.

        write_spaced(out_pdf, shuffled=False)
    """
    chars = {"P": "P", "A": "A", "N": "N", "E": "E", "L": "L", "colon": ":", "space": " ", "two": "2", "hyphen": "-",
             "S": "S", "C": "C", "three": "3"}
    codes = {name: k for k, name in enumerate(chars, 1)}           # P 1, A 2, ... space 7, two 8, ... three 12
    shapes = {"P": [(90, 0, 520, 700)], "A": [(20, 0, 580, 700)], "N": [(80, 0, 520, 700)], "E": [(90, 0, 500, 700)],
              "L": [(100, 0, 480, 700)], "colon": [(120, 0, 220, 100), (120, 400, 220, 500)], "space": [],
              "two": [(60, 0, 540, 710)], "hyphen": [(60, 260, 340, 330)], "S": [(50, -10, 540, 710)],
              "C": [(50, -15, 550, 715)], "three": [(45, -10, 535, 705)]}
    if shuffled:
        place = {name: codes[name] for name in chars}
    else:
        place = dict(STANDARD_PLACES)
    size = max(place.values()) + 1
    order = [".notdef"] + [f"g{i:02d}" for i in range(1, size)]
    for name, k in place.items():
        order[k] = name
    glyphs = {}
    for name in order:
        pen = TTGlyphPen(None)
        for x0, y0, x1, y1 in shapes.get(name, []):
            pen.moveTo((x0, y0)); pen.lineTo((x0, y1)); pen.lineTo((x1, y1)); pen.lineTo((x1, y0)); pen.closePath()
        glyphs[name] = pen.glyph()
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap({0xF000 + codes[name]: name for name in chars})
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics({n: (300 if n == "space" else 600, 0) for n in order})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": "TestNarrow", "styleName": "Bold"})
    fb.setupOS2()
    fb.setupPost(keepGlyphNames=False)
    # Symbol cmaps alone, as the subset has them: (3, 0) at 0xF000 + code, and (1, 0) by code; no Unicode cmap.
    tables = []
    for t in fb.font["cmap"].tables:
        if t.platformID == 3:
            t.platEncID = 0
            tables.append(t)
    mac = cmap_format_0(0); mac.platformID, mac.platEncID, mac.language = 1, 0, 0
    mac.cmap = {codes[name]: name for name in chars}
    fb.font["cmap"].tables = tables + [mac]
    buf = io.BytesIO(); fb.font.save(buf); ttf = buf.getvalue()

    by_char = {c: codes[name] for name, c in chars.items()}
    ops = []
    def line(x0, y0, x1, y1, w=0.5):
        ops.append(f"q {w} w {x0} {612 - y0} m {x1} {612 - y1} l S Q")
    def text(x, y, s, font, size=10):
        arg = "<" + "".join(f"{by_char[c]:02X}" for c in s) + ">" if font == "F1" else "(" + s + ")"
        ops.append(f"BT /{font} {size} Tf {x} {612 - y} Td {arg} Tj ET")
    # Two panels side by side: a title band holding the panel's name, CKT | LOAD, two circuits.
    for x0, name in ((100, "PANEL: A2-SEC2"), (400, "PANEL: A3-SEC2")):
        x1, xm = x0 + 260, x0 + 80
        ys = [100, 130, 150, 170, 190]
        for y in ys: line(x0, y, x1, y)
        line(x0, ys[0], x0, ys[-1]); line(x1, ys[0], x1, ys[-1]); line(xm, ys[1], xm, ys[-1])
        text(x0 + 30, 121, name, "F1", 14)
        text(x0 + 10, 144, "CKT", "F2"); text(xm + 10, 144, "LOAD", "F2")
        text(x0 + 10, 164, "1", "F2"); text(xm + 10, 164, "LIGHTS", "F2")
        text(x0 + 10, 184, "2", "F2"); text(xm + 10, 184, "RECEPTACLES", "F2")
    content = "\n".join(ops).encode()
    objs = []
    def add(body):
        objs.append(body); return len(objs)
    fontfile = add(b"<< /Length %d /Length1 %d >>\nstream\n" % (len(ttf), len(ttf)) + ttf + b"\nendstream")
    desc = add(b"<< /Type /FontDescriptor /FontName /ABCDEF+TestNarrow,Bold /Flags 4 /FontBBox [0 -200 1000 800] /ItalicAngle 0 /Ascent 800 /Descent -200 /CapHeight 700 /StemV 80 /FontFile2 %d 0 R >>" % fontfile)
    bf = "".join(f"<{codes[name]:02X}> <{ord(' ' if name == 'two' else c):04X}>\n" for name, c in chars.items())
    cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /T def /CMapType 2 def\n"
            b"1 begincodespacerange <00> <FF> endcodespacerange\n%d beginbfchar\n" % len(chars) + bf.encode() +
            b"endbfchar\nendcmap CMapName currentdict /CMap defineresource pop end end")
    tounicode = add(b"<< /Length %d >>\nstream\n" % len(cmap) + cmap + b"\nendstream")
    widths = " ".join(str(300 if name == "space" else 600) for name in chars)
    f1 = add(b"<< /Type /Font /Subtype /TrueType /BaseFont /ABCDEF+TestNarrow,Bold /FirstChar 1 /LastChar %d /Widths [%s] /FontDescriptor %d 0 R /ToUnicode %d 0 R >>" % (len(chars), widths.encode(), desc, tounicode))
    f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    stream = add(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
    page = add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 792 612] /Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> /Contents %d 0 R >>" % (len(objs) + 2, f1, f2, stream))
    pages = add(b"<< /Type /Pages /Kids [%d 0 R] /Count 1 >>" % page)
    cat = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages)
    pdf = bytearray(b"%PDF-1.7\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(pdf)); pdf += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    pdf += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, cat, xref)
    with open(out, "wb") as f:
        f.write(pdf)
