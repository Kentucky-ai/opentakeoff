# Ported from Kentucky AI research opentakeoff/bakeoff/drawpdf.py @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
# Copyright 2026 Kentucky AI and contributors.
# Adapted from master-plan/opentakeoff/bakeoff/drawpdf.py under Apache-2.0.
# See docs/licenses/opentakeoff-APACHE-2.0.txt and THIRD-PARTY-NOTICES.md.
"""A small PDF writer for the table reader's tests and fixtures: lines, boxes, curves, Helvetica text, pictures and
other pages placed as forms, on pages of any size, box and rotation. It replaces PyMuPDF (AGPL-3.0), which drew
them before #382.

Coordinates are given as a page is read: points from the top-left corner of the page's box, y down, before the
page's rotation (a page turned with set_rotation is drawn as it stands unturned). Nothing but numpy is needed;
text drawn as outlines (text_as_paths) takes its letters' shapes from PDFium's Helvetica (pypdfium2), and a picture
given as a PNG file or bytes is decoded with OpenCV or Pillow, whichever is installed.

    doc = Document()
    page = doc.new_page(width=792, height=612)
    page.draw_line((40, 40), (400, 40), width=0.8)
    page.insert_text((44, 60), "EF-1", fontsize=9)
    doc.save(path)
"""
from __future__ import annotations

import zlib

_HELVETICA = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"


def _num(v: float) -> bytes:
    s = f"{float(v):.4f}".rstrip("0").rstrip(".")
    return (s if s not in ("-0", "") else "0").encode()


def _nums(*vs: float) -> bytes:
    return b" ".join(_num(v) for v in vs)


def _text(s: str) -> bytes:
    out = bytearray(b"(")
    for b in s.encode("cp1252", errors="replace"):
        if b in (0x28, 0x29, 0x5C):
            out += b"\\" + bytes([b])
        elif b < 0x20 or b > 0x7E:
            out += b"\\%03o" % b
        else:
            out.append(b)
    return bytes(out + b")")


def _color(c, stroke: bool) -> bytes:
    return _nums(*c) + (b" RG" if stroke else b" rg")


class Document:
    def __init__(self):
        self.pages: list = []
        self.text_as_paths = False      # every page's text drawn as its letters' outlines, no text left

    def new_page(self, width: float = 612.0, height: float = 792.0) -> "Page":
        page = Page(self, width, height)
        self.pages.append(page)
        return page

    def __getitem__(self, i: int) -> "Page":
        return self.pages[i]

    def __len__(self) -> int:
        return len(self.pages)

    def save(self, path) -> None:
        with __import__("builtins").open(path, "wb") as fh:
            fh.write(self.tobytes())

    def tobytes(self) -> bytes:
        w = _Writer()
        font = w.add(_HELVETICA)
        kids = [page._write(w, font, self.text_as_paths) for page in self.pages]
        pages = w.reserve()
        for kid in kids:
            w.objects[kid - 1] = w.objects[kid - 1].replace(b"/Parent 0 0 R", b"/Parent %d 0 R" % pages)
        w.objects[pages - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
            b" ".join(b"%d 0 R" % k for k in kids), len(kids))
        return w.finish(w.add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages))


class Page:
    def __init__(self, doc: Document, width: float, height: float):
        self.doc = doc
        self.mediabox = (0.0, 0.0, float(width), float(height))
        self.rotation = 0
        self._ops: list = []            # ("raw", bytes) | ("text", x, y, text, size, color) | ("image", name, cm)
        self._images: dict = {}         # name -> (pixels, width, height, colorspace)
        self._forms: dict = {}          # name -> (page, matrix)
        self._contents: bytes | None = None

    # -- the page ------------------------------------------------------------------------------------------------
    @property
    def width(self) -> float:
        return self.mediabox[2] - self.mediabox[0]

    @property
    def height(self) -> float:
        return self.mediabox[3] - self.mediabox[1]

    def set_mediabox(self, x0: float, y0: float, x1: float, y1: float) -> None:
        """The page's box in PDF space; drawing stays measured from its top-left corner."""
        self.mediabox = (float(x0), float(y0), float(x1), float(y1))

    def set_rotation(self, degrees: int) -> None:
        self.rotation = int(degrees) % 360

    def unturned(self, rect) -> tuple:
        """A box given as the turned page shows it (set_rotation, clockwise), in the unturned frame drawing uses."""
        w, h = self.width, self.height
        r = self.rotation

        def back(x, y):
            if r == 90:
                return y, h - x
            if r == 180:
                return w - x, h - y
            if r == 270:
                return w - y, x
            return x, y

        (ax, ay), (bx, by) = back(rect[0], rect[1]), back(rect[2], rect[3])
        return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)

    def set_contents(self, content: bytes) -> None:
        """The content stream exactly as given, in PDF space, in place of everything drawn; the resources registered
        so far (the font as /helv, pictures as /fzImg0..., placed pages as /fzFrm0...) stay named."""
        self._contents = bytes(content)

    def _pdf(self, x: float, y: float) -> tuple:
        return self.mediabox[0] + x, self.mediabox[3] - y

    # -- drawing -------------------------------------------------------------------------------------------------
    def draw_line(self, p, q, width: float = 1.0, color=(0, 0, 0), dashes: tuple | None = None) -> None:
        dash = b"[%s] 0 d " % _nums(*dashes) if dashes else b""
        self._ops.append(("raw", b"q %s w %s%s %s m %s l S Q" % (
            _num(width), dash, _color(color, True), _nums(*self._pdf(*p)), _nums(*self._pdf(*q)))))

    def draw_rect(self, rect, width: float = 1.0, color=(0, 0, 0), fill=None) -> None:
        x0, y0, x1, y1 = rect
        px, py = self._pdf(x0, y1)
        paint = (b"B" if color else b"f") if fill else b"S"
        fill_op = _color(fill, False) + b" " if fill else b""
        stroke_op = _color(color, True) + b" " if color else b""
        self._ops.append(("raw", b"q %s w %s%s%s re %s Q" % (
            _num(width), stroke_op, fill_op, _nums(px, py, x1 - x0, y1 - y0), paint)))

    def draw_bezier(self, p, c1, c2, q, width: float = 1.0, color=(0, 0, 0)) -> None:
        self._ops.append(("raw", b"q %s w %s %s m %s %s %s c S Q" % (
            _num(width), _color(color, True), _nums(*self._pdf(*p)),
            _nums(*self._pdf(*c1)), _nums(*self._pdf(*c2)), _nums(*self._pdf(*q)))))

    def insert_text(self, point, text: str, fontsize: float = 11.0, color=(0, 0, 0)) -> None:
        """Helvetica, its baseline starting at point."""
        x, y = self._pdf(*point)
        self._ops.append(("text", x, y, text, float(fontsize), color))

    def insert_image(self, rect, filename=None, stream: bytes | None = None, pixels=None,
                     keep_proportion: bool = True, rotate: int = 0) -> None:
        """A picture (a PNG file or its bytes, or a numpy array: grey (h, w) or RGB (h, w, 3)) placed in rect, turned
        anticlockwise by rotate degrees, and with keep_proportion fitted inside it at its own proportions, centred."""
        import numpy as np
        px = _decode(filename, stream) if pixels is None else np.asarray(pixels)
        if px.ndim == 3 and px.shape[2] == 4:
            px = px[:, :, :3]
        if px.ndim == 3 and px.shape[2] == 1:
            px = px[:, :, 0]
        px = np.ascontiguousarray(px, dtype=np.uint8)
        ih, iw = px.shape[:2]
        name = b"fzImg%d" % len(self._images)
        self._images[name] = (px, iw, ih, b"/DeviceGray" if px.ndim == 2 else b"/DeviceRGB")
        self._ops.append(("raw", b"q %s cm /%s Do Q" % (_nums(*self._placement(rect, iw, ih, keep_proportion, rotate)), name)))

    def show_page(self, rect, page: "Page", keep_proportion: bool = True, rotate: int = 0) -> bytes:
        """Another document's page placed in rect as a form (named /fzFrm0, /fzFrm1, ... in this page's resources),
        turned anticlockwise by rotate degrees (a quarter-turn), fitted at its own proportions, centred. Returns the
        name."""
        bw, bh = page.width, page.height
        bx0, by0 = page.mediabox[:2]
        if rotate % 360:
            # The unit square's placement (as a picture's), taken back to the form's own box.
            a, b, c, d, e, f = self._placement(rect, bw, bh, keep_proportion, rotate)
            m = (a / bw, b / bw, c / bh, d / bh, e - a * bx0 / bw - c * by0 / bh, f - b * bx0 / bw - d * by0 / bh)
        else:
            x0, y0, x1, y1 = rect
            sx, sy = (x1 - x0) / bw, (y1 - y0) / bh
            if keep_proportion:
                sx = sy = min(sx, sy)
            ox = x0 + ((x1 - x0) - bw * sx) / 2
            oy = y0 + ((y1 - y0) - bh * sy) / 2
            left, bottom = self._pdf(ox, oy + bh * sy)
            m = (sx, 0.0, 0.0, sy, left - bx0 * sx, bottom - by0 * sy)
        name = b"fzFrm%d" % len(self._forms)
        self._forms[name] = (page, m)
        self._ops.append(("raw", b"q /%s Do Q" % name))
        return name

    def _placement(self, rect, iw: int, ih: int, keep: bool, rotate: int) -> tuple:
        """The matrix taking a picture's unit square to rect (PDF space), turned and fitted as insert_image says."""
        x0, y0, x1, y1 = rect
        turned = rotate % 180 == 90
        w, h = (ih, iw) if turned else (iw, ih)
        rw, rh = x1 - x0, y1 - y0
        if keep:
            s = min(rw / w, rh / h)
            dw, dh = w * s, h * s
            x0, y0 = x0 + (rw - dw) / 2, y0 + (rh - dh) / 2
            x1, y1 = x0 + dw, y0 + dh
        # Where the picture's own corners land (top-left, top-right, bottom-left), seen on the page, y down.
        corners = {
            0: ((x0, y0), (x1, y0), (x0, y1)),
            90: ((x0, y1), (x0, y0), (x1, y1)),
            180: ((x1, y1), (x0, y1), (x1, y0)),
            270: ((x1, y0), (x1, y1), (x0, y0)),
        }[rotate % 360]
        tl, tr, bl = (self._pdf(*c) for c in corners)
        # The unit square's (0,0) is the picture's bottom-left, (1,0) its bottom-right, (0,1) its top-left.
        br = (tr[0] + bl[0] - tl[0], tr[1] + bl[1] - tl[1])
        return (br[0] - bl[0], br[1] - bl[1], tl[0] - bl[0], tl[1] - bl[1], bl[0], bl[1])

    # -- writing -------------------------------------------------------------------------------------------------
    def _content(self, as_paths: bool) -> bytes:
        if self._contents is not None:
            return self._contents
        out = []
        for op in self._ops:
            if op[0] == "raw":
                out.append(op[1])
            else:
                _, x, y, text, size, color = op
                if as_paths:
                    out.append(b"q %s %s Q" % (_color(color, False), _outline(text, x, y, size)))
                else:
                    out.append(b"q BT %s /helv %s Tf 1 0 0 1 %s Tm %s Tj ET Q" % (
                        _color(color, False), _num(size), _nums(x, y), _text(text)))
        return b"\n".join(out) + b"\n"

    def _resources(self, w: "_Writer", font: int, as_paths: bool) -> bytes:
        xobjects = []
        for name, (px, iw, ih, cs) in self._images.items():
            data = zlib.compress(px.tobytes())
            xobjects.append(b"/%s %d 0 R" % (name, w.add(
                b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace %s /BitsPerComponent 8 "
                b"/Filter /FlateDecode /Length %d >>\nstream\n" % (iw, ih, cs, len(data)) + data + b"\nendstream")))
        for name, (page, m) in self._forms.items():
            body = zlib.compress(page._content(as_paths))
            res = page._resources(w, font, as_paths)
            xobjects.append(b"/%s %d 0 R" % (name, w.add(
                b"<< /Type /XObject /Subtype /Form /BBox [%s] /Matrix [%s] /Resources %s /Filter /FlateDecode "
                b"/Length %d >>\nstream\n" % (_nums(*page.mediabox), _nums(*m), res, len(body)) + body + b"\nendstream")))
        return b"<< /Font << /helv %d 0 R >> /XObject << %s >> >>" % (font, b" ".join(xobjects))

    def _write(self, w: "_Writer", font: int, as_paths: bool) -> int:
        body = zlib.compress(self._content(as_paths))
        contents = w.add(b"<< /Filter /FlateDecode /Length %d >>\nstream\n" % len(body) + body + b"\nendstream")
        res = self._resources(w, font, as_paths)
        return w.add(b"<< /Type /Page /Parent 0 0 R /MediaBox [%s] /Rotate %d /Contents %d 0 R /Resources %s >>" % (
            _nums(*self.mediabox), self.rotation, contents, res))


class _Writer:
    def __init__(self):
        self.objects: list = []

    def add(self, body: bytes) -> int:
        self.objects.append(body)
        return len(self.objects)

    def reserve(self) -> int:
        return self.add(b"null")

    def finish(self, root: int) -> bytes:
        out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, body in enumerate(self.objects, 1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(self.objects) + 1)
        out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
        out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(self.objects) + 1, root, xref)
        return bytes(out)


def _decode(filename, stream):
    """A PNG (or any picture OpenCV or Pillow reads) as a numpy array: grey (h, w) or RGB (h, w, 3)."""
    import numpy as np
    data = __import__("builtins").open(filename, "rb").read() if filename is not None else stream
    try:
        import cv2
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
        if img is None:
            raise ValueError("not a picture")
        if img.dtype != np.uint8:
            img = (img / 257).astype(np.uint8)
        if img.ndim == 3:
            img = cv2.cvtColor(img, cv2.COLOR_BGRA2RGB if img.shape[2] == 4 else cv2.COLOR_BGR2RGB)
        return img
    except ImportError:
        import io
        from PIL import Image
        img = Image.open(io.BytesIO(data))
        return np.asarray(img.convert("L" if img.mode in ("1", "L", "LA", "I", "I;16") else "RGB"))


_font: list = []


def _outline(text: str, x: float, y: float, size: float) -> bytes:
    """text's letters as filled outlines, its baseline starting at (x, y) in PDF space, each letter a path of its
    own (as a sheet plotted with its letters as ink draws them): Helvetica's shapes as PDFium draws them."""
    import ctypes
    import pypdfium2 as pdfium
    import pypdfium2.raw as R
    if not _font:
        doc = pdfium.PdfDocument.new()
        _font.extend((doc, R.FPDFText_LoadStandardFont(doc.raw, b"Helvetica")))
    font = _font[1]
    px, py, adv = ctypes.c_float(), ctypes.c_float(), ctypes.c_float()
    letters = []
    for ch in text:
        gp = R.FPDFFont_GetGlyphPath(font, ord(ch), size)
        n = R.FPDFGlyphPath_CountGlyphSegments(gp) if gp else 0
        ops = []
        k = 0
        while k < n:
            seg = R.FPDFGlyphPath_GetGlyphPathSegment(gp, k)
            kind = R.FPDFPathSegment_GetType(seg)
            if kind == R.FPDF_SEGMENT_BEZIERTO and k + 2 < n:
                pts = []
                for j in range(3):
                    R.FPDFPathSegment_GetPoint(R.FPDFGlyphPath_GetGlyphPathSegment(gp, k + j), px, py)
                    pts.append((x + px.value * size, y + py.value * size))
                ops.append(b"%s c" % _nums(*pts[0], *pts[1], *pts[2]))
                closed = R.FPDFPathSegment_GetClose(R.FPDFGlyphPath_GetGlyphPathSegment(gp, k + 2))
                k += 3
            else:
                R.FPDFPathSegment_GetPoint(seg, px, py)
                ops.append(b"%s %s" % (_nums(x + px.value * size, y + py.value * size),
                                       b"m" if kind == R.FPDF_SEGMENT_MOVETO else b"l"))
                closed = R.FPDFPathSegment_GetClose(seg)
                k += 1
            if closed:
                ops.append(b"h")
        if ops:
            letters.append(b" ".join(ops) + b" f")
        R.FPDFFont_GetGlyphWidth(font, ord(ch), size, adv)
        x += adv.value
    return b" ".join(letters)


# Rich fixtures use the permissive production writer. Reads reopen a disposable
# reader per operation, so fixture objects never retain native handles or locks.
import io as _io
import sys as _sys
from pathlib import Path as _Path
# Stand-alone callers (eval scripts, the container self-test) put only backend/tests on the path.
_backend = str(_Path(__file__).resolve().parents[1])
if _backend not in _sys.path:
    _sys.path.insert(0, _backend)
import pdfdoc as _pdfdoc
from PIL import Image as _Image
from pypdf import PdfReader as _Reader, PdfWriter as _PdfWriter

Rect=_pdfdoc.Rect
IRect=Rect
Point=_pdfdoc.Point
Matrix=_pdfdoc.Matrix
csRGB='RGB'


class Pixmap(_pdfdoc.PixelImage):
    def __init__(self, source, rect=None, alpha=False):
        if source==csRGB:
            box=Rect(rect)
            image=_Image.new('RGBA' if alpha else 'RGB',(int(box.width),int(box.height)))
            dpi=(96,96)
        else:
            with _Image.open(_io.BytesIO(source)) as decoded:
                image=decoded.convert('RGB')
                dpi=decoded.info.get('dpi',(96,96))
        super().__init__(image)
        self.xres,self.yres=[int(round(v)) for v in dpi]

    def set_rect(self,rect,color):
        self.image.paste(tuple(color),tuple(map(int,rect)))
        self.samples=self.image.tobytes()

    def set_dpi(self,x,y):
        self.xres,self.yres=x,y

    def pixel(self,x,y):
        return self.image.getpixel((x,y))

    def tobytes(self,kind='png'):
        output=_io.BytesIO()
        self.image.save(output,format='JPEG' if kind.lower()=='jpg' else kind.upper(),dpi=(self.xres,self.yres))
        return output.getvalue()


class _FixturePage(_pdfdoc.Page):
    def _serve(self,tool,candidate,legacy,args=(),kwargs=None):
        kwargs=kwargs or {}
        with _pdfdoc.open_pdf(self.parent.tobytes(),engine=_pdfdoc.engine_name()) as doc:
            page=doc[self.number]
            if tool.startswith('text.'):
                return page.get_text(tool.split('.',1)[1],**kwargs)
            if tool=='search':
                return page.search_for(*args,**kwargs)
            if tool=='textbox':
                return page.get_textbox(*args)
            if tool=='render':
                return _pdfdoc.render(page,**kwargs)
            if tool=='drawings':
                return page.get_drawings(**kwargs)
            raise ValueError('Unsupported fixture read: '+tool)

    def get_images(self,**kwargs):
        self.parent._flush()
        return self.get_image_info()

    def get_pixmap(self,*args,**kwargs):
        kwargs.pop('alpha',None)
        pixels=super().get_pixmap(*args,**kwargs)
        pixels.pixel=lambda x,y:pixels.image.getpixel((x,y))
        return pixels


class FixtureDocument(_pdfdoc.WriterDocument):
    def __init__(self,data=None):
        super().__init__(engine='pdfium')
        # No PDFium document is opened by a fixture writer. Pure pypdf and
        # ReportLab output needs no native lock; temporary reads own theirs.
        _pdfdoc._NATIVE_LOCK.release()
        self._lock_owner=None
        if data is not None:
            self._editing=_PdfWriter(clone_from=_Reader(_io.BytesIO(data)))
            self.reader=self._editing

    def __getitem__(self,number):
        if number<0:number+=len(self)
        if number<0 or number>=len(self):raise IndexError('page outside fixture')
        if number not in self.pages:self.pages[number]=_FixturePage(self,number)
        return self.pages[number]

    def close(self):
        self.closed=True


def open(source=None,*,stream=None,filetype='pdf'):
    data=stream if stream is not None else _Path(source).read_bytes() if source is not None else None
    if filetype!='pdf':raise ValueError('Fixture input must be PDF')
    return FixtureDocument(data)


get_text_length=_pdfdoc.get_text_length


class _RectangleAnnotation:
    def __init__(self,page,rect):
        self.page,self.rect=page,Rect(rect)
        self.title,self.content,self.width='','',1

    def set_info(self,title='',content='',**kwargs):
        self.title,self.content=title,content

    def set_border(self,width=1,**kwargs):
        self.width=width

    def update(self):
        from pypdf.generic import DictionaryObject,NameObject,TextStringObject,NumberObject,ArrayObject,FloatObject,DecodedStreamObject
        writer=self.page.parent._editing
        original=self.rect*~self.page.to_unrotated
        outer=Rect(original.x0-1,original.y0-1,original.x1+1,original.y1+1)
        array=lambda vals:ArrayObject([FloatObject(v) for v in vals])
        appearance=DecodedStreamObject()
        appearance.update({NameObject('/Type'):NameObject('/XObject'),NameObject('/Subtype'):NameObject('/Form'),NameObject('/BBox'):array(outer)})
        appearance.set_data(f'q 1 0 0 RG {self.width} w {original.x0} {original.y0} {original.width} {original.height} re S Q'.encode())
        annot=DictionaryObject({NameObject('/Type'):NameObject('/Annot'),NameObject('/Subtype'):NameObject('/Square'),NameObject('/Rect'):array(outer),NameObject('/RD'):array([1,1,1,1]),NameObject('/F'):NumberObject(4),NameObject('/T'):TextStringObject(self.title),NameObject('/Contents'):TextStringObject(self.content),NameObject('/BS'):DictionaryObject({NameObject('/W'):FloatObject(self.width),NameObject('/S'):NameObject('/S')}),NameObject('/AP'):DictionaryObject({NameObject('/N'):writer._add_object(appearance)})})
        if '/Annots' not in self.page.spec:self.page.spec[NameObject('/Annots')]=ArrayObject()
        self.page.spec['/Annots'].append(writer._add_object(annot))


def _add_rect_annot(page,rect):
    return _RectangleAnnotation(page,rect)


_FixturePage.add_rect_annot=_add_rect_annot
Pixmap.clear_with=lambda self,value:self.set_rect(self.irect,(value,value,value))


def _draw_sector(page,center,start,angle,fullSector=True,**kwargs):
    import math
    c=Point(center);a=Point(start)
    radius=abs(a-c)
    theta=math.atan2(a.y-c.y,a.x-c.x)
    sweep=math.radians(angle)
    n=max(1,math.ceil(abs(sweep)/(math.pi/2)))
    shape=page.new_shape()
    for i in range(n):
        t0,t1=theta+sweep*i/n,theta+sweep*(i+1)/n
        k=4/3*math.tan((t1-t0)/4)
        p0=(c.x+radius*math.cos(t0),c.y+radius*math.sin(t0))
        p1=(c.x+radius*math.cos(t1),c.y+radius*math.sin(t1))
        control0=(p0[0]-radius*k*math.sin(t0),p0[1]+radius*k*math.cos(t0))
        control1=(p1[0]+radius*k*math.sin(t1),p1[1]-radius*k*math.cos(t1))
        shape.draw_bezier(p0,control0,control1,p1)
    if fullSector:
        shape.draw_line(p1,c);shape.draw_line(c,a)
    shape.finish(closePath=False,**kwargs);shape.commit()


_FixturePage.draw_sector=_draw_sector


def real_pdf(label: str = "sheet", pad: int = 0) -> bytes:
    """A real one-page PDF, the same bytes for the same label (uploads that must open take this, not stand-in bytes: a
    file PDFium cannot open is refused, sweep-04). ``pad`` adds that many bytes of comment, for a chunked upload."""
    label = str(label).replace("\\", "").replace("(", "").replace(")", "")
    stream = f"BT /F1 12 Tf 36 36 Td ({label}) Tj ET".encode("latin-1", "replace")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = bytearray(b"%PDF-1.4\n")
    if pad:
        out += b"%" + b"x" * (pad - 2) + b"\n"
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)
