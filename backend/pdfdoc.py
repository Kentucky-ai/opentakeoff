"""Backend PDF boundary. Geometry uses the saved, legacy top-left page frames.

The word-device helpers below are adapted from OpenTakeoff's pdfiumtext.py.
Copyright 2026 Kentucky AI and contributors. Licensed under Apache-2.0;
see docs/licenses/opentakeoff-APACHE-2.0.txt and THIRD-PARTY-NOTICES.md.
"""
from __future__ import annotations

import atexit
import ctypes
import gc
import base64
import re
import hashlib
import io
import itertools
import math
import os
import pickle
import threading
import time
import weakref
from concurrent.futures import ThreadPoolExecutor
import logging
from pathlib import Path
from types import SimpleNamespace

try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
except ImportError: from backend import pdfium_guard  # noqa: F401
import pypdfium2 as pdfium
import pypdfium2.raw as R
from pypdf import PdfReader
from pypdf.errors import LimitReachedError
from pypdf.generic import ContentStream, read_object
from PIL import Image
from reportlab.pdfbase import pdfmetrics

# Shared native text/glyph helpers; saved-frame metrics remain an explicit layout.
try:
    from reading import pdfiumtext as _shared_pdfiumtext
except ModuleNotFoundError as error:
    if error.name != "reading":
        raise
    from backend.reading import pdfiumtext as _shared_pdfiumtext
(_annot_string, _apply, _clip_box, _drawing_order, _font_data, _font_program, _glyph_box,
 _glyph_letters, _glyph_readings, _mul, _same_path, _unmapped_text, device_map,
 shx_comments, to_frame) = (getattr(_shared_pdfiumtext, name) for name in (
    "_annot_string", "_apply", "_clip_box", "_drawing_order", "_font_data", "_font_program",
    "_glyph_box", "_glyph_letters", "_glyph_readings", "_mul", "_same_path",
    "_unmapped_text", "device_map", "shx_comments", "to_frame"))
_native_text = _shared_pdfiumtext

SCALE = 100
SPACE_DIST = 0.15
LINE_DIST = 0.8
TURN_COS = 0.99905
EM_PER_LOOSE = 1.15
NOT_TEXT = {"\x00", "￾", "￿"}
GLYPH_BOX_PT = 0.15
GLYPH_BOX_SHARE = 0.04
SPACED_AGREE_MIN = 4
SHX_COMMENT_TITLE = "AutoCAD SHX Text"
IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)





# Rectangular clip reader adapted from OpenTakeoff pdfiumtext.py (Apache-2.0).

















_LOG = logging.getLogger(__name__)


class _NativeLock:
    """Re-entrant lock a document holds from open until close.

    Unlike threading.RLock it can be released for the owning thread from
    another one, so a document dropped without close() is closed by its
    finalizer and cannot block every other PDF reader in the process.
    A waiter that stalls collects garbage (freeing leaked documents) and
    logs who holds the lock, once per stall.
    """
    STALL_S = 15.0

    def __init__(self):
        self._cond = threading.Condition(threading.Lock())
        self._owner = None
        self._count = 0
        self._since = 0.0
        self._exiting = None     # the thread closing PDFium at exit: no other thread takes the lock afresh

    def acquire(self, blocking=True, timeout=-1):
        me = threading.current_thread()   # not get_ident(): a dead thread's id is reused
        deadline = None if timeout is None or timeout < 0 else time.monotonic() + timeout
        warned = False
        while True:
            with self._cond:
                if self._owner is me or (self._owner is None and self._exiting in (None, me)):
                    if self._owner is None:
                        self._owner, self._since = me, time.monotonic()
                    self._count += 1
                    return True
                if not blocking:
                    return False
                wait = self.STALL_S if deadline is None else min(self.STALL_S, deadline - time.monotonic())
                if wait > 0 and self._cond.wait(wait):
                    continue
                if deadline is not None and time.monotonic() >= deadline:
                    return False
                owner, held = self._owner, time.monotonic() - self._since
            if owner is None:
                continue
            # A leaked document in a reference cycle is freed only by gc;
            # its finalizer releases the lock for the thread that opened it.
            import gc
            gc.collect()
            if not warned:
                warned = True
                import sys
                import traceback
                frame = sys._current_frames().get(owner.ident)
                stack = ''.join(traceback.format_stack(frame, limit=8)) if frame else 'thread gone'
                _LOG.warning('pdf lock held by thread %s for %.0f s; waiting\n%s', owner.name, held, stack)

    def release(self, owner=None):
        with self._cond:
            owner = threading.current_thread() if owner is None else owner
            if self._owner != owner or self._count <= 0:
                raise RuntimeError('cannot release un-acquired lock')
            self._count -= 1
            if not self._count:
                self._owner = None
                self._cond.notify()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


# PDFium holds process-global native state and is not thread safe. A document
# owns this re-entrant lock until close, so no page/text/bitmap escapes its scope.
_NATIVE_LOCK = _NativeLock()


def _hold_native_lock_at_exit():
    """At exit weakref.finalize closes every live pypdfium2 object and pypdfium2 then destroys the library, both on
    the main thread; a daemon thread still inside PDFium (a background index) then segfaults. This runs before both:
    no other thread takes the lock afresh, it waits for the open document to close and keeps the lock."""
    with _NATIVE_LOCK._cond:
        _NATIVE_LOCK._exiting = threading.current_thread()
    _NATIVE_LOCK.acquire(timeout=30)


weakref.finalize(_NATIVE_LOCK, int)   # registers weakref's exit hook now, so the one below runs before it
atexit.register(_hold_native_lock_at_exit)


class Point:
    def __init__(self, x=0, y=None):
        self.x, self.y = (map(float, x) if y is None and not isinstance(x, (int, float)) else (float(x), float(y or 0)))

    def __iter__(self):
        return iter((self.x, self.y))

    def __len__(self):
        return 2

    def __getitem__(self, i):
        return (self.x, self.y)[i]

    def __mul__(self, matrix):
        coefficients = matrix._float_values if isinstance(matrix, Matrix) else tuple(_float32(v) for v in matrix)
        a, b, c, d, e, f = coefficients
        x, y = _float32(self.x), _float32(self.y)
        return Point(_float32(_float32(_float32(a * x) + _float32(c * y)) + e),
                     _float32(_float32(_float32(b * x) + _float32(d * y)) + f))

    def __add__(self, other):
        q = Point(other)
        return Point(self.x + q.x, self.y + q.y)

    def __sub__(self, other):
        q = Point(other)
        return Point(self.x - q.x, self.y - q.y)

    def __eq__(self, other):
        try:
            return tuple(self) == tuple(other)
        except TypeError:
            return False

    def __abs__(self):
        return math.hypot(self.x, self.y)


class Matrix:
    def __init__(self, *args):
        self.values = (args[0], 0, 0, args[1], 0, 0) if len(args) == 2 else tuple(args or (1, 0, 0, 1, 0, 0))
        self._float_values = tuple(_float32(v) for v in self.values)

    def __iter__(self):
        return iter(self.values)

    def __len__(self):
        return 6

    def __getitem__(self, i):
        return self.values[i]

    def __mul__(self, other):
        return Matrix(*_mul(self.values, tuple(other)))

    def __invert__(self):
        a, b, c, d, e, f = self.values
        det = a * d - b * c
        return Matrix(d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det)


class Rect:
    def __init__(self, *args):
        vals = tuple(args[0]) if len(args) == 1 else args
        if len(vals) == 2:
            vals = (*vals[0], *vals[1])
        self.x0, self.y0, self.x1, self.y1 = map(float, vals or (0, 0, 0, 0))

    def __iter__(self):
        return iter((self.x0, self.y0, self.x1, self.y1))

    def __len__(self):
        return 4

    def __getitem__(self, i):
        return tuple(self)[i]

    @property
    def width(self):
        return max(0, self.x1 - self.x0)

    @property
    def height(self):
        return max(0, self.y1 - self.y0)

    @property
    def is_empty(self):
        return self.width <= 0 or self.height <= 0

    @property
    def tl(self):
        return Point(self.x0, self.y0)

    @property
    def tr(self):
        return Point(self.x1,self.y0)

    @property
    def bl(self):
        return Point(self.x0,self.y1)

    @property
    def br(self):
        return Point(self.x1, self.y1)

    def normalize(self):
        self.x0, self.x1 = sorted((self.x0, self.x1))
        self.y0, self.y1 = sorted((self.y0, self.y1))
        return self

    def __mul__(self, matrix):
        corners = [Point(x, y) * matrix for x in (self.x0, self.x1) for y in (self.y0, self.y1)]
        return Rect(min(p.x for p in corners), min(p.y for p in corners), max(p.x for p in corners), max(p.y for p in corners))

    def __or__(self, other):
        q = Rect(other)
        return Rect(min(self.x0, q.x0), min(self.y0, q.y0), max(self.x1, q.x1), max(self.y1, q.y1))

    def __and__(self, other):
        q = Rect(other)
        return Rect(max(self.x0, q.x0), max(self.y0, q.y0), min(self.x1, q.x1), min(self.y1, q.y1))

    def intersects(self, other):
        return not (self & other).is_empty

    def contains(self, other):
        q = Rect(other)
        return self.x0 <= q.x0 <= q.x1 <= self.x1 and self.y0 <= q.y0 <= q.y1 <= self.y1


def _float32(value):
    return ctypes.c_float(value).value


class Document:
    def __init__(self, source, engine=None):
        self.engine = engine or engine_name()
        if self.engine not in {'pdfium', 'pymupdf', 'shadow'}:
            raise ValueError('OTP_PDF_ENGINE must be pdfium, pymupdf or shadow')
        self.source = source
        self.data = None
        self.closed = False
        self.pages = {}
        self.legacy = None
        self.native = None
        _NATIVE_LOCK.acquire()
        self._lock_owner = threading.current_thread()
        try:
            self._source_key = None
            if isinstance(source, (bytes, bytearray)):
                data = bytes(source)
            else:
                path = Path(source)
                before = path.stat()
                data = path.read_bytes()
                after = path.stat()
                same = (before.st_size, before.st_mtime_ns, before.st_ino) == (after.st_size, after.st_mtime_ns, after.st_ino)
                if same and after.st_size == len(data):    # unchanged while read: its stat names these bytes
                    self._source_key = ('file', str(path.resolve()), after.st_size, after.st_mtime_ns, after.st_ino)
            self.data = self._source_data = data
            self.reader = PdfReader(io.BytesIO(data))
            if self.engine == 'pdfium':
                self.native = pdfium.PdfDocument(data)
            if self.engine != 'pdfium':
                import fitz  # Removed only after PDF-6's rollback gate.
                self.legacy = fitz.open(stream=data, filetype='pdf')
        except BaseException:
            self.close()
            raise

    def __len__(self):
        return len(self.reader.pages)

    @property
    def page_count(self):
        return len(self)

    def __getitem__(self, number):
        if self.closed:
            raise ValueError('PDF document is closed')
        if number < 0:
            number += len(self)
        if number < 0 or number >= len(self):
            raise IndexError('page outside document')
        if number not in self.pages:
            self.pages[number] = Page(self, number)
            if getattr(self, '_editing', None) is not None:
                self.pages[number].spec = self._editing.pages[number]
        return self.pages[number]

    def __iter__(self):
        return (self[i] for i in range(len(self)))

    def release(self, number):
        """Forget page ``number``'s Page (its parse caches: path events, drawings) once a reader is done with it. A page read again
        is opened again, so output is unchanged; a set read page by page then holds one page's caches, not every page's (a 159-page
        set: 5.5 GB after 60 pages kept, 1.5 GB released)."""
        self.pages.pop(number, None)

    def tobytes(self, **kwargs):
        if self.engine!='pdfium':
            return self.legacy.tobytes(**kwargs)
        if getattr(self,'_editing',None) is not None:
            output=io.BytesIO()
            self._editing.write(output)
            return output.getvalue()
        return self.data

    def convert_to_pdf(self):
        return self.tobytes()

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            for page in self.pages.values():
                if page._native is not None:
                    page._native.close()
            if self.native is not None:
                self.native.close()
            if self.legacy is not None:
                self.legacy.close()
        finally:
            owner, self._lock_owner = getattr(self, '_lock_owner', None), None
            if owner is not None:
                _NATIVE_LOCK.release(owner)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __del__(self):
        # A document dropped without close() must not keep every other
        # reader in the process waiting on the native lock.
        if not getattr(self, 'closed', True) and getattr(self, '_lock_owner', None) is not None:
            try:
                _LOG.warning('pdf document %s was not closed; closing it', getattr(self, 'source', '?') if isinstance(getattr(self, 'source', None), (str, Path)) else 'from bytes')
                self.close()
            except Exception:
                pass


def _rotation_about(unrotated, rotation):
    """/Rotate turns the page about its UserUnit-scaled box: drawings and words are already in scaled units, so a
    turn about the unscaled box put rotated linework of a UserUnit != 1 page outside the visible sheet."""
    w, h = unrotated.width, unrotated.height
    return {0: Matrix(), 90: Matrix(0, 1, -1, 0, h, 0),
            180: Matrix(-1, 0, 0, -1, w, h), 270: Matrix(0, -1, 1, 0, 0, w)}[rotation]


class _PageFrame:
    """The existing visual frame from structural PDF metadata; no native calls."""
    def __init__(self, spec):
        self.unit = float(spec.get('/UserUnit', 1))
        self.rotation = int(spec.get('/Rotate', 0)) % 360
        # Media/Crop boxes and /Rotate are inherited by pypdf's page-tree walk.
        media, crop = Rect(spec.mediabox), Rect(spec.cropbox)
        self.box = (media & crop).normalize()
        w, h = _float32(self.box.width), _float32(self.box.height)
        self.unrotated = Rect(0, 0, _float32(w * self.unit), _float32(h * self.unit))
        self.rect = Rect(0, 0, self.unrotated.height, self.unrotated.width) if self.rotation in (90, 270) else Rect(self.unrotated)
        self.rotation_matrix = _rotation_about(self.unrotated, self.rotation)
        self.derotation_matrix = ~self.rotation_matrix
        self.to_unrotated = Matrix(self.unit, 0, 0, -self.unit, -self.box.x0 * self.unit, self.box.y1 * self.unit)


def page_metadata(source, number):
    """Read the same frame as Page without acquiring PDFium's document lock.

    Native text, vectors and rendering keep using PDFium. Scale/quantity saves
    need only these structural fields and must not wait on a dense index read.
    """
    if isinstance(source, (bytes, bytearray)):
        reader = PdfReader(io.BytesIO(bytes(source)))
        if number < 0 or number >= len(reader.pages):
            raise IndexError("page outside document")
        return _PageFrame(reader.pages[number])
    # The file is read where the page tree needs it, not whole: a 1 GB plan set is not copied into memory (and left
    # there until the garbage collector finds pypdf's reference cycles) for the size of one sheet.
    with Path(source).open('rb') as handle:
        reader = PdfReader(handle)
        if number < 0 or number >= len(reader.pages):
            raise IndexError("page outside document")
        return _PageFrame(reader.pages[number])


def page_frames(path):
    """The frame of EVERY page of a file in one pass, as a list of (width, height, rotation) in the same visual terms as
    page_metadata (None for a page whose frame cannot be read: ask page_metadata for that one). One parse of the xref and
    page tree for the whole file, where page_metadata pays it again for each page it is asked."""
    frames = []
    with Path(path).open('rb') as handle:
        reader = PdfReader(handle)
        for number in range(len(reader.pages)):
            try:
                frame = _PageFrame(reader.pages[number])
                frames.append((float(frame.rect.width), float(frame.rect.height), int(frame.rotation or 0)))
            except Exception:   # noqa: BLE001 - one unreadable page does not take the others with it
                frames.append(None)
    return frames


class Page(_PageFrame):
    def __init__(self, doc, number):
        self.parent, self.number = doc, number
        self._native = None       # PDFium's page, loaded on first use: a cached reading needs no content parse
        self.legacy = doc.legacy[number] if doc.legacy is not None else None
        self.spec = doc.reader.pages[number]
        super().__init__(self.spec)
        self._reading = None
        self.base14_safe = _standard_base14_fonts(self.spec)

    @property
    def native(self):
        if self._native is None and self.parent.native is not None and not self.parent.closed:
            self._native = self.parent.native[self.number]
        return self._native

    @native.setter
    def native(self, value):
        self._native = value

    def _reads_content(self):
        """Reading what a plan sheet or spec book SAYS (its text: tags, room numbers and names, notes, schedules,
        legends, titles, sheet numbers, printed scales, SHX labels) is the Plan Indexer (plan_reading.py). The gate keys
        on meaning: a project's plan and spec sources' text is gated; their vector linework and images are geometry and
        free (get_drawings and friends never call this); an export and a company's own estimating files (cost lists,
        price lists, labor rates, vendor quotes, material lists) read freely."""
        if not getattr(self.parent, '_is_writer', False) and _is_plan_source(getattr(self.parent, 'source', None)):
            _require_plan_reading()

    def _serve(self, tool, candidate, legacy, args=(), kwargs=None):
        if self.parent.closed:
            raise ValueError('PDF document is closed')
        if self.parent.engine == 'pdfium':
            if getattr(self.parent,'_is_writer',False) and (self.native is None or self.parent._dirty_native):
                self.parent._refresh()
            return candidate()
        result = legacy()
        if self.parent.engine == 'shadow':
            _queue_shadow(self, tool, args, kwargs or {}, result)
        return result

    def get_text(self, kind='text', **kwargs):
        self._reads_content()
        clip = kwargs.get('clip')
        return self._serve('text.' + kind, lambda: _read(self, kind, clip), lambda: self.legacy.get_text(kind, **_legacy_values(kwargs)), kwargs=kwargs)

    def search_for(self, needle, clip=None, **kwargs):
        self._reads_content()
        return self._serve('search', lambda: _search(self, needle, clip), lambda: self.legacy.search_for(needle, clip=tuple(clip) if clip is not None else None, **kwargs), args=(needle,), kwargs={'clip': clip})

    def get_textbox(self, rect):
        self._reads_content()
        return self._serve('textbox', lambda: _read(self, 'text', rect), lambda: self.legacy.get_textbox(tuple(rect)), args=(tuple(rect),))

    def annots(self):
        self._reads_content()
        if self.parent.engine != 'pdfium':
            return self.legacy.annots()
        return [SimpleNamespace(rect=Rect(a.get_object()['/Rect']) * self.to_unrotated,
                                info={'title': str(a.get_object().get('/T', '')), 'content': str(a.get_object().get('/Contents', ''))})
                for a in self.spec.get('/Annots', [])]

    def set_rotation(self, degrees):
        _record_write(self.parent,'page',self.number,'set_rotation',(degrees,),{})
        if self.parent.engine!='pdfium':
            self.legacy.set_rotation(degrees)
        else:
            from pypdf.generic import NameObject,NumberObject
            self.spec[NameObject('/Rotate')]=NumberObject(int(degrees)%360)
            if self.native is not None:
                R.FPDFPage_SetRotation(self.native.raw,(int(degrees)%360)//90)
        self.rotation=int(degrees)%360
        self.rect=Rect(0,0,self.unrotated.height,self.unrotated.width) if self.rotation in (90,270) else Rect(self.unrotated)
        self.rotation_matrix=_rotation_about(self.unrotated,self.rotation)
        self.derotation_matrix=~self.rotation_matrix

    def new_shape(self):
        return _new_shape(self)

    def insert_text(self, *args, **kwargs):
        return _insert_text(self, *args, **kwargs)

    def get_pixmap(self, *args, **kwargs):
        return _get_pixmap(self, *args, **kwargs)

    def get_drawings(self, extended=False, styles=True):
        # vector linework is geometry, not meaning: free for every manual tool (snapping, Symbol Sweep, counting)
        def legacy():
            rows = self.legacy.get_drawings(extended=extended)
            return rows if styles else [{k: row.get(k) for k in ('type','items','width','closePath')} for row in rows]
        return self._serve('drawings', lambda: _drawings(self, extended, styles), legacy,
                           kwargs={'extended': extended, 'styles': styles})

    def draw_line(self, *args, **kwargs):
        return _draw_direct(self,'draw_line',*args,**kwargs)

    def draw_rect(self, *args, **kwargs):
        return _draw_direct(self,'draw_rect',*args,**kwargs)

    def draw_circle(self, *args, **kwargs):
        return _draw_direct(self,'draw_circle',*args,**kwargs)

    def draw_polyline(self, *args, **kwargs):
        return _draw_direct(self,'draw_polyline',*args,**kwargs)

    def draw_bezier(self, *args, **kwargs):
        return _draw_direct(self,'draw_bezier',*args,**kwargs)

    def insert_image(self, *args, **kwargs):
        return _insert_image(self,*args,**kwargs)

    def show_pdf_page(self, *args, **kwargs):
        return _show_pdf_page(self,*args,**kwargs)

    def insert_textbox(self, *args, **kwargs):
        return _insert_textbox(self,*args,**kwargs)

    def get_images(self, **kwargs):
        return self._serve('images.resources',lambda:_resource_images(self),lambda:self.legacy.get_images(**kwargs))

    def get_image_info(self):
        if self.parent.engine != 'pdfium':
            return self.legacy.get_image_info()
        return _image_info(self)



def _count(value):
    return len(value) if hasattr(value, '__len__') else 1


def _summary(value):
    # Rounded geometry avoids logging benign native float noise in shadow.
    if isinstance(value, Image.Image):
        return {'size': value.size, 'hash': hashlib.sha256(value.tobytes()).hexdigest()}
    if isinstance(value, dict):
        return {k: _summary(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, Rect, Point, Matrix)):
        return [_summary(v) for v in value]
    if (hasattr(value, '__iter__') or (hasattr(value, '__getitem__') and hasattr(value, '__len__'))) and not isinstance(value, (str, bytes)):
        return [_summary(v) for v in value]
    return round(value, 6) if isinstance(value, float) else value


def _walk_objects(page, kinds, get=None, count=None, outer=IDENTITY):
    get = get or (lambda i: R.FPDFPage_GetObject(page.raw, i))
    count = R.FPDFPage_CountObjects(page.raw) if count is None else count
    matrix = R.FS_MATRIX()
    for i in range(count):
        obj = get(i)
        kind = R.FPDFPageObj_GetType(obj)
        if kind != R.FPDF_PAGEOBJ_FORM and kind not in kinds:
            continue                # never asked for (PDFium keeps no matrix for a shading object: Loussac Library A-sheets)
        if not R.FPDFPageObj_GetMatrix(obj, matrix):
            raise ValueError('unreadable PDF object matrix')
        m = _mul((matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f), outer)
        if kind == R.FPDF_PAGEOBJ_FORM:
            yield from _walk_objects(page, kinds, lambda j, obj=obj: R.FPDFFormObj_GetObject(obj, j), R.FPDFFormObj_CountObjects(obj), m)
        elif kind in kinds:
            yield obj, m


# Each page's reading (words, blocks, spans, glyph boxes), kept by the file's content and page across documents: the
# same sheet is read by the scale, base-note, wall-legend and floor tools, up to five times in one floor takeoff, and
# each read is ~0.4 s of PDFium calls. Pickled so no caller can change another's copy; bounded by bytes.
_READING_CACHE: dict = {}
_READING_CACHE_BYTES = 96 * 2 ** 20


def _reading_key(page):
    doc = page.parent
    if getattr(doc, '_is_writer', False) or getattr(doc, '_editing', None) is not None or doc.engine != 'pdfium':
        return None         # a document being drawn on reads what it is now, never a cached original
    if getattr(doc, '_content_of', None) is not doc.data:
        # a file read unchanged is keyed by its path, size, change time and inode (as the plan index keys its pages)
        key = getattr(doc, '_source_key', None) if doc.data is getattr(doc, '_source_data', None) else None
        doc._content_of = doc.data
        doc._content_key = key or ('bytes', hashlib.blake2b(doc.data, digest_size=16).digest())
    return doc._content_key, page.number


def _reading(page):
    if page._reading is not None:
        return page._reading
    key = _reading_key(page)
    hit = _READING_CACHE.pop(key, None) if key is not None else None
    if hit is not None:
        _READING_CACHE[key] = hit                                  # most recently used last
        *page._reading, page._characters = pickle.loads(hit)
        page._reading = tuple(page._reading)
        return page._reading
    tp = page.native.get_textpage()
    try:
        b = page.spec.mediabox
        details, char_boxes = [], {}
        text_clips = {}
        order = _drawing_order(page.native, text_clips)
        raw_words = _words(tp.raw, tuple(page.to_unrotated), (float(b.left), float(b.right), float(b.bottom), float(b.top)), order, details=details, char_boxes=char_boxes, safe_fonts=page.base14_safe, text_clips=text_clips)
        metadata, fonts, objects, last_objects, space_widths, word_spaces = [], {}, [], [], {}, []
        address = ctypes.c_void_p.from_buffer     # a handle's address, as ctypes.cast(..., c_void_p).value
        flip = Matrix(page.unit, 0, 0, -page.unit, 0, 0)
        for indices in details:
            i = indices[0]
            obj = R.FPDFText_GetTextObject(tp.raw, i)
            objects.append(obj)
            last_objects.append(obj if len(indices) == 1 else R.FPDFText_GetTextObject(tp.raw, indices[-1]))
            font = R.FPDFTextObj_GetFont(obj)
            font_key = address(font).value
            if font_key not in fonts:
                asc, desc = ctypes.c_float(), ctypes.c_float()
                R.FPDFFont_GetAscent(font, 1, asc)
                R.FPDFFont_GetDescent(font, 1, desc)
                name = _font_name(font)
                metrics = _BASE14_BOXES.get(name, (asc.value, desc.value)) if not R.FPDFFont_GetIsEmbedded(font) else (asc.value, desc.value)
                fonts[font_key] = name, metrics
            name, (a, d) = fonts[font_key]
            matrix = R.FS_MATRIX()
            R.FPDFText_GetMatrix(tp.raw, i, matrix)
            size = _float32(R.FPDFText_GetFontSize(tp.raw, i) * math.hypot(matrix.c, matrix.d) * page.unit)
            horizontal_size = _float32(R.FPDFText_GetFontSize(tp.raw, i) * math.hypot(matrix.a, matrix.b) * page.unit)
            space_key = (font_key, horizontal_size)
            if space_key not in space_widths:
                width = ctypes.c_float()
                space_widths[space_key] = width.value if R.FPDFFont_GetGlyphWidth(font, 32, horizontal_size, width) else 0
            word_spaces.append(space_widths[space_key])
            ox, oy = ctypes.c_double(), ctypes.c_double()
            R.FPDFText_GetCharOrigin(tp.raw, i, ox, oy)
            origin = Point(ox.value, oy.value) * page.to_unrotated
            rgba = [ctypes.c_uint() for _ in range(4)]
            R.FPDFPageObj_GetFillColor(obj, *rgba)
            direction = Point(matrix.a, matrix.b) * flip
            norm = abs(direction)
            direction = (direction.x / norm, direction.y / norm) if norm else (1, 0)
            flags = (16 if 'Bold' in name else 0) | (2 if 'Italic' in name or 'Oblique' in name else 0) | (8 if 'Courier' in name else 0) | (4 if 'Times' in name else 0)
            metadata.append({'size': size, 'font': name.split('+')[-1], 'flags': flags, 'ascender': a, 'descender': d,
                             'color': rgba[0].value << 16 | rgba[1].value << 8 | rgba[2].value,
                             'alpha': rgba[3].value, 'char_flags': 16, 'bidi': 0,
                             'origin': tuple(origin), 'direction': direction})
        separators, explicit_separators = [], []
        for index, indices in enumerate(details):
            if index == 0:
                separators.append('')
                explicit_separators.append(0)
                continue
            raw = ''.join(chr(R.FPDFText_GetUnicode(tp.raw, i)) for i in range(details[index - 1][-1] + 1, indices[0])
                          if not R.FPDFText_IsGenerated(tp.raw, i))
            sep = raw if raw and raw.isspace() else ' '
            prev_obj, obj = last_objects[index - 1], objects[index]
            if raw == ' ' and address(prev_obj).value == address(obj).value:
                width = ctypes.c_float()
                if R.FPDFFont_GetGlyphWidth(R.FPDFTextObj_GetFont(obj), 32, metadata[index]['size'], width) and width.value > 0:
                    # PDFium collapses repeated explicit spaces in its text
                    # page. Recover their count from the unchanged advances.
                    gap = raw_words[index][0] - raw_words[index - 1][2]
                    sep = ' ' * max(1, round(gap / width.value))
            separators.append(sep)
            explicit_separators.append(sep.count(' ') * word_spaces[index] if raw.isspace() else 0)
        groups, block_lines, current_line = [], [], []
        for index, (w, meta) in enumerate(zip(raw_words, metadata)):
            newline, paragraph = False, False
            if current_line:
                prev_index = current_line[-1]
                prev = metadata[prev_index]
                dx, dy = meta['origin'][0] - prev['origin'][0], meta['origin'][1] - prev['origin'][1]
                ux, uy = prev['direction']
                # The incoming font controls whether its baseline belongs to
                # the previous line. A small caption below a large heading
                # must not inherit the heading's larger vertical tolerance.
                size = max(meta['size'], .1)
                perpendicular = abs(-dx * uy + dy * ux) / size
                dot = ux * meta['direction'][0] + uy * meta['direction'][1]
                if dot < TURN_COS:
                    newline, paragraph = True, True
                elif perpendicular < LINE_DIST:
                    prev_box = raw_words[prev_index]
                    gap = min(x * ux + y * uy for x in (w[0], w[2]) for y in (w[1], w[3])) - max(
                        x * ux + y * uy for x in (prev_box[0], prev_box[2]) for y in (prev_box[1], prev_box[3]))
                    # Explicit spaces belong to the source line, including
                    # repeated spaces wider than the inferred-line gap limit.
                    newline = gap - explicit_separators[index] > LINE_DIST * size or (dx * ux + dy * uy) < -LINE_DIST * size
                else:
                    newline = True
                    first = metadata[current_line[0]]
                    indent = ((meta['origin'][0] - first['origin'][0]) * ux +
                              (meta['origin'][1] - first['origin'][1]) * uy)
                    paragraph = perpendicular > 1.5 or indent > .5
            if newline:
                block_lines.append(current_line)
                current_line = []
            if paragraph:
                groups.append(block_lines)
                block_lines = []
            current_line.append(index)
        if current_line:
            block_lines.append(current_line)
        if block_lines:
            groups.append(block_lines)
        result_words, result_blocks, result_spans = [], [], []
        for block_no, block_lines in enumerate(groups):
            block_box = None
            drawn_lines, block_text = [], []
            for line_no, indices in enumerate(block_lines):
                rect, runs, current_run, value = None, [], None, ''
                for word_no, index in enumerate(indices):
                    w, meta = raw_words[index], dict(metadata[index])
                    result_words.append((*w[:5], block_no, line_no, word_no))
                    rect = Rect(w[:4]) if rect is None else rect | w[:4]
                    direction = meta.pop('direction')
                    sep = separators[index] if word_no else ''
                    value += sep + w[4]
                    generated_space = word_no and any(R.FPDFText_IsGenerated(tp.raw, i) and R.FPDFText_GetUnicode(tp.raw, i) == 32
                                                       for i in range(details[index - 1][-1] + 1, details[index][0]))
                    previous_obj = last_objects[index - 1] if word_no else None
                    current_obj = objects[index]
                    same_object = previous_obj is not None and address(previous_obj).value == address(current_obj).value
                    space_advance = ctypes.c_float()
                    normal_space = (word_no and R.FPDFFont_GetGlyphWidth(R.FPDFTextObj_GetFont(current_obj), 32,
                                     meta['size'], space_advance) and
                                    abs(w[0] - raw_words[index - 1][2] - space_advance.value) <= .01)
                    if generated_space and not same_object and not normal_space:
                        previous = raw_words[index - 1]
                        space_meta = {**meta, 'origin': (previous[2], meta['origin'][1]), 'char_flags': 528,
                                      'text': ' ', 'bbox': (previous[2], w[1], w[0], w[3])}
                        runs.append(space_meta)
                        current_run = None
                    style = {k: v for k, v in meta.items() if k != 'origin'}
                    if current_run is not None and style == {k: v for k, v in current_run.items() if k not in {'origin', 'bbox', 'text'}}:
                        current_run['text'] += sep + w[4]
                        current_run['bbox'] = tuple(Rect(current_run['bbox']) | w[:4])
                    else:
                        current_run = {**meta, 'text': w[4], 'bbox': w[:4]}
                        runs.append(current_run)
                block_box = rect if block_box is None else block_box | rect
                block_text.append(value + '\n')
                drawn_lines.append({'spans': runs, 'wmode': 0, 'dir': direction, 'bbox': tuple(rect)})
            result_blocks.append((*block_box, ''.join(block_text), block_no, 0))
            result_spans.append({'number': block_no, 'type': 0, 'flags': 0, 'bbox': tuple(block_box), 'lines': drawn_lines})
        page._characters = [(tuple(char_boxes[i] for i in ids), word[5], word[6]) for ids, word in zip(details, result_words)]
        page._reading = result_words, result_blocks, {'width': page.box.width, 'height': page.box.height, 'blocks': result_spans}
        if key is not None:
            blob = pickle.dumps((*page._reading, page._characters), pickle.HIGHEST_PROTOCOL)
            _READING_CACHE[key] = blob
            total = sum(map(len, _READING_CACHE.values()))
            while total > _READING_CACHE_BYTES and len(_READING_CACHE) > 1:
                total -= len(_READING_CACHE.pop(next(iter(_READING_CACHE))))
        return page._reading
    finally:
        tp.close()

def _read(page, kind, clip=None):
    ws, bs, ss = _reading(page)
    if clip is not None:
        box = Rect(clip)
        ws = [w for w in ws if box.contains(w[:4])]
        # Clip before grouping: don't leak off-crop words into tools.
        bs = [b for b in bs if box.contains(b[:4])]
    if kind == 'words':
        return ws
    if kind == 'blocks':
        return bs
    if kind == 'dict':
        return ss
    if kind == 'text':
        return ''.join(b[4] for b in bs)
    raise ValueError('unsupported text representation')


def _search(page, needle, clip):
    import re
    if not needle:
        return []
    _reading(page)
    characters, positions, previous = [], [], None
    for glyphs, block, line in page._characters:
        if positions:
            characters.append('\n' if previous != (block, line) else ' ')
            positions.append(None)
        for char, box in glyphs:
            characters.append(char)
            positions.append((box, block, line))
        previous = block, line
    result = []
    pattern = re.escape(needle).replace(r'\ ', r'\s+')
    for hit in re.finditer(pattern, ''.join(characters), re.IGNORECASE):
        current, box = None, None
        for position in positions[hit.start():hit.end()]:
            if position is None:
                continue
            glyph_box, block, line = position
            if clip is not None and not Rect(clip).contains(glyph_box):
                continue
            if current is not None and current != (block, line):
                result.append(box)
                box = None
            current = block, line
            box = Rect(glyph_box) if box is None else box | glyph_box
        if box is not None:
            result.append(box)
    return result


def _render(page, zoom=1, clip=None):
    if zoom <= 0:
        raise ValueError('zoom must be positive')
    if getattr(page, '_overlay', None) is not None:
        page._overlay.finish()
    box = page.rect if clip is None else page.rect & Rect(clip)
    if box.is_empty:
        raise ValueError('empty render crop')
    # MuPDF rounds the transformed bounds outwards, including fractional
    # crop origins. pypdfium2.render rounds crop margins separately instead.
    x0, y0 = math.floor(box.x0 * zoom + 1e-6), math.floor(box.y0 * zoom + 1e-6)
    x1, y1 = math.ceil(box.x1 * zoom - 1e-6), math.ceil(box.y1 * zoom - 1e-6)
    bitmap = pdfium.PdfBitmap.new_native(x1 - x0, y1 - y0, format=R.FPDFBitmap_BGR)
    try:
        bitmap.fill_rect((255, 255, 255, 255), 0, 0, bitmap.width, bitmap.height)
        # Matrix renderer uses PDFium's intrinsic crop/rotation transform;
        # scale includes /UserUnit, which PDFium deliberately does not apply.
        matrix = R.FS_MATRIX(zoom * page.unit, 0, 0, zoom * page.unit, -x0, -y0)
        rect = R.FS_RECTF(0, 0, bitmap.width, bitmap.height)
        R.FPDF_RenderPageBitmapWithMatrix(bitmap.raw, page.native.raw, matrix, rect, R.FPDF_ANNOT)
        return bitmap.to_pil().convert('RGB').copy()
    finally:
        bitmap.close()


def open_pdf(source, *, engine=None):
    return Document(source, engine=engine)


def page_count(doc):
    return len(doc)


def page_rect(page):
    return page._serve('frame.rect', lambda: page.rect, lambda: page.legacy.rect)


def unrotated_rect(page):
    def legacy():
        old = page.legacy.rotation
        try:
            page.legacy.set_rotation(0)
            return Rect(page.legacy.rect)
        finally:
            page.legacy.set_rotation(old)
    return page._serve('frame.unrotated', lambda: page.unrotated, legacy)


def rotation(page):
    return page.rotation


# The turn is structural PDF metadata (/Rotate about the UserUnit-scaled box, _PageFrame), so every engine serves the
# same frame. PyMuPDF's own matrix turns about the unscaled box; serving it on the legacy engine made the two engines
# disagree on rotated UserUnit != 1 sheets while every reader already used the corrected page.rotation_matrix.
def rotation_matrix(page):
    return page._serve('frame.rotation_matrix', lambda: page.rotation_matrix, lambda: page.rotation_matrix)


def derotation_matrix(page):
    return page._serve('frame.derotation_matrix', lambda: page.derotation_matrix, lambda: page.derotation_matrix)


def _is_plan_source(source) -> bool:
    """A project's plan or spec source file (``<projects>/<project>/source/...``): the documents the Plan Indexer reads.
    Bytes, exports and estimating uploads are not plan sources."""
    if not isinstance(source, (str, Path)):
        return False
    try:
        import store
        rel = Path(source).resolve().relative_to(Path(store.PROJECTS_DIR).resolve())
    except (ValueError, OSError, ImportError):
        return False
    return len(rel.parts) >= 3 and rel.parts[1] == 'source'


def _require_plan_reading():
    """Free (owner 2026-11-21: "every MCP action is free through the person's own agent; a 402 on a manual action is a
    bug"). Reading a PDF's OWN text layer (words, lines, search) is local work on the person's computer, not the Plan
    Indexer: read_sheet_text, find_text, count_takeoff and the canvas text tools read it signed out, with the
    Marketplace closed and offline. The paid gate (plan_reading.require) stays on the Plan Indexer itself: the index
    pass and the results it stores (plan_index, sheet_index, legend_index, the project record) and the hosted
    reader (plan_indexer_client)."""
    return None


def words(page):
    return page.get_text('words')


def blocks(page):
    return page.get_text('blocks')


def spans(page):
    return page.get_text('dict', flags=0)


def text(page):
    return page.get_text('text')


def line_texts(page):
    """[(line, text)] for every text line of the page's 'dict' read, in reading order (line bboxes in the unrotated text
    frame). PDFium's spans drop the separator where the style changes ("TYPE:" bold, "VB" regular joins as "TYPE:VB");
    the block text keeps it, so the text comes from there. The legacy engine's spans carry their spaces."""
    spans = page.get_text('dict', flags=0)['blocks']
    if page.parent.engine != 'pdfium':
        return [(ln, ''.join(s['text'] for s in ln['spans'])) for b in spans for ln in b.get('lines', [])]
    out = []
    for b, block in zip(spans, page.get_text('blocks')):
        out += zip(b['lines'], block[4].split('\n'))
    return out


def search(page, needle, clip=None):
    return page.search_for(needle, clip=clip)


def render(page, zoom=1, clip=None):
    def legacy():
        import fitz
        pix = page.legacy.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=fitz.Rect(tuple(clip)) if clip is not None else None, alpha=False)
        return Image.frombytes('RGB', (pix.width, pix.height), pix.samples)
    return page._serve('render', lambda: _render(page, zoom, clip), legacy, kwargs={'zoom': zoom, 'clip': clip})

# Recorded from the legacy base-14 fonts in PDF-1; PDFium's substitute fonts
# have different ascent/descent even when their horizontal AFM advances agree.
_BASE14_BOXES = {
    'Helvetica': (1.0750000476837158, -.29899999499320984),
    'Helvetica-Bold': (1.0700000524520874, -.3070000112056732),
    'Helvetica-Oblique': (1.0700000524520874, -.2840000092983246),
    'Helvetica-BoldOblique': (1.0729999542236328, -.3089999854564667),
    'Times-Roman': (1.0529999732971191, -.2809999883174896),
    'Times-Bold': (1.0440000295639038, -.3409999907016754),
    'Times-Italic': (.9509999752044678, -.27000001072883606),
    'Times-BoldItalic': (.972000002861023, -.3240000009536743),
    'Courier': (.9319999814033508, -.31700000166893005),
    'Courier-Bold': (1.0069999694824219, -.3930000066757202),
    'Courier-Oblique': (.9200000166893005, -.31700000166893005),
    'Courier-BoldOblique': (.996999979019165, -.3930000066757202),
    'Symbol': (1.0099999904632568, -.2930000126361847),
    'ZapfDingbats': (.8190000057220459, -.14399999380111694),
}


_BASE14_WIDTHS = {name: pdfmetrics.getFont(name).widths for name in _BASE14_BOXES if name not in {'Symbol', 'ZapfDingbats'}}


def _font_name(font):
    n = R.FPDFFont_GetBaseFontName(font, None, 0)
    buf = ctypes.create_string_buffer(n)
    R.FPDFFont_GetBaseFontName(font, buf, n)
    return buf.value.decode('utf-8', 'replace')




def string_width(value, size=11, font='Helvetica'):
    """Legacy label widths using base-14 AFM metrics.

    The pinned legacy release advances its Unicode string index by UTF-8 byte
    length: non-ASCII glyphs skip following characters in the width calculation.
    PDF-1 recorded that behaviour. Preserve it for existing label wrapping;
    drawing itself still emits all characters. This is not a new wrap policy.
    """
    from reportlab.pdfbase import pdfmetrics
    chars, i = [], 0
    while i < len(value):
        ch = value[i]
        chars.append(ch if ord(ch) <= 255 else '\u00b7')
        i += len(ch.encode('utf-8'))
    return pdfmetrics.stringWidth(''.join(chars), font, size)


def get_text_length(value, fontname='helv', fontsize=11):
    if engine_name() != 'pdfium':
        # Served engine stays PyMuPDF: label positions derive from this width, and the AFM
        # calculation below differs from it in the 6th decimal (539.94406 vs 539.944), which
        # changes the bytes of every exported label.
        import fitz
        return fitz.get_text_length(value, fontname=fontname, fontsize=fontsize)
    return string_width(value, fontsize, {'helv': 'Helvetica', 'hebo': 'Helvetica-Bold'}.get(fontname, fontname))


_SHADOW_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix='pdf-shadow')
_SHADOW_SLOTS = threading.BoundedSemaphore(16)


SHADOW_TOLERANCE = 0.01  # points; PyMuPDF keeps float32 geometry and PDFium float64
_DROP_LOCK = threading.Lock()
_DROP_STATE = {'count': 0, 'last': 0.0}
DROP_LOG_SECONDS = 60.0


def _note_dropped(page, tool, now=None):
    """A full queue skips the comparison. One summary line per interval, not one per page:
    a 1,500-page set would otherwise write ~1,500 warnings."""
    now = time.monotonic() if now is None else now
    with _DROP_LOCK:
        _DROP_STATE['count'] += 1
        if now - _DROP_STATE['last'] < DROP_LOG_SECONDS and _DROP_STATE['last']:
            return
        count, _DROP_STATE['count'], _DROP_STATE['last'] = _DROP_STATE['count'], 0, now
    _LOG.warning('PDF shadow queue full; skipped %d comparison(s) since the last notice (page=%d tool=%s)',
                 count, page.number + 1, tool)


def _agree(a, b, tol=SHADOW_TOLERANCE):
    """Shadow equality: numbers within a hundredth of a point, everything else exact."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= tol
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_agree(a[k], b[k], tol) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_agree(x, y, tol) for x, y in zip(a, b))
    return a == b


def _queue_shadow(page, tool, args, kwargs, old):
    if not _SHADOW_SLOTS.acquire(blocking=False):
        _note_dropped(page, tool)
        return
    # Snapshot only values: native objects may be closed by the foreground
    # before this worker runs. The worker opens its own document under the lock.
    old = _summary(old)
    kwargs = {k: tuple(v) if isinstance(v, Rect) else v for k, v in kwargs.items()}
    try:
        source = page.parent.data
        if tool == 'render' and getattr(page.parent, '_shadow_dirty', False):
            source = page.parent.legacy.tobytes()
        _SHADOW_POOL.submit(_shadow_compare, source, page.number, tool, args, kwargs, old)
    except BaseException:
        _SHADOW_SLOTS.release()
        raise


def _shadow_compare(data, number, tool, args, kwargs, old):
    document_id = hashlib.sha256(data).hexdigest()[:16]
    try:
        with open_pdf(data, engine='pdfium') as doc:
            page = doc[number]
            if tool.startswith('text.'):
                result = page.get_text(tool.split('.', 1)[1], **kwargs)
            elif tool.startswith('frame.'):
                attr = {'rect': 'rect', 'unrotated': 'unrotated', 'rotation_matrix': 'rotation_matrix', 'derotation_matrix': 'derotation_matrix'}[tool.split('.', 1)[1]]
                result = getattr(page, attr)
            elif tool == 'search':
                result = page.search_for(*args, **kwargs)
            elif tool == 'textbox':
                result = page.get_textbox(*args)
            elif tool == 'images.resources':
                result = page.get_images()
            elif tool == 'drawings':
                result = page.get_drawings(**kwargs)
            elif tool == 'layers':
                result = drawing_layers(page, drawings(page))
            elif tool == 'render':
                result = render(page, **kwargs)
            else:
                raise ValueError('unsupported shadow operation')
            if not _agree(_summary(result), old):
                _LOG.warning('PDF shadow difference document_id=%s page=%d tool=%s legacy_count=%d pdfium_count=%d',
                             document_id, number + 1, tool, _count(old), _count(result))
    except Exception as exc:
        # Exception messages can contain document text or file names.
        _LOG.warning('PDF shadow error document_id=%s page=%d tool=%s error_type=%s',
                     document_id, number + 1, tool, type(exc).__name__)
    finally:
        _SHADOW_SLOTS.release()


class PixelImage:
    """Owned RGB pixels; no native bitmap survives the document lock."""
    def __init__(self, image):
        self.image = image.convert('RGB')
        self.width, self.height = self.image.size
        self.n = 3
        self.samples = self.image.tobytes()

    @property
    def irect(self):
        return Rect(0,0,self.width,self.height)

    def invert_irect(self, rect):
        from PIL import ImageOps
        box=tuple(map(int,rect))
        self.image.paste(ImageOps.invert(self.image.crop(box)),box)
        self.samples=self.image.tobytes()

    def tobytes(self, kind='png'):
        output = io.BytesIO()
        self.image.save(output, format=kind.upper())
        return output.getvalue()


class _Overlay:
    def __init__(self, page):
        from reportlab.pdfgen.canvas import Canvas
        self.page, self.output = page, io.BytesIO()
        self.marks={}
        self.canvas = Canvas(self.output, pagesize=(float(page.spec.mediabox.right), float(page.spec.mediabox.top)), pageCompression=1)

    def finish(self, refresh=True):
        from pypdf import PdfWriter, Transformation
        self.canvas.showPage()
        self.canvas.save()
        overlay = PdfReader(io.BytesIO(self.output.getvalue())).pages[0]
        if self.marks:
            from pypdf.generic import DictionaryObject,NameObject
            overlay['/Resources'][NameObject('/Properties')]=DictionaryObject({NameObject('/'+name):group for name,group in self.marks.items()})
        doc = self.page.parent
        if getattr(doc, '_editing', None) is None:
            doc._editing = PdfWriter(clone_from=doc.reader)
            for page in doc.pages.values():
                page.spec = doc._editing.pages[page.number]
        if not (getattr(doc,'_is_writer',False) and not refresh and _fast_merge(self.page,overlay)):
            self.page.spec.merge_transformed_page(overlay,Transformation())
            _remove_overlay_clip(self.page,overlay)
        self.page._overlay = None
        if getattr(doc,'_is_writer',False):
            doc._dirty_native = True
            if refresh:
                doc._refresh()
            return
        writer = doc._editing
        data = io.BytesIO()
        writer.write(data)
        for page in doc.pages.values():
            if page._native is not None:
                page._native.close()
        if doc.native is not None:
            doc.native.close()
        doc.data = data.getvalue()
        doc.native = pdfium.PdfDocument(doc.data)
        for page in doc.pages.values():
            page.native = doc.native[page.number]
            page._reading = None
            for key in ('_events', '_appearance_events', '_paint_events'):
                page.__dict__.pop(key, None)
        self.page._overlay = None


class _Shape:
    def __init__(self, page):
        self.page = page
        self.canvas = _overlay(page).canvas
        self.path = self.canvas.beginPath()
        self.current = None
        self.style = {}

    def _move(self, p):
        p = tuple(p)
        if p != self.current:
            self.path.moveTo(*(Point(p)*~_drawing_transform(self.page)))
        self.current = p

    def draw_line(self, a, b):
        self._move(a)
        self.path.lineTo(*(Point(b)*~_drawing_transform(self.page)))
        self.current = tuple(b)
        return Point(b)

    def draw_polyline(self, points):
        for a, b in zip(points, points[1:]):
            self.draw_line(a, b)

    def draw_rect(self, rect):
        r = Rect(rect)*~_drawing_transform(self.page)
        self.path.rect(r.x0, r.y0, r.width, r.height)
        self.current = None

    def draw_circle(self, center, radius):
        x,y=tuple(center)
        r,k=radius,radius*0.5522847498307936
        self.draw_bezier((x-r,y),(x-r,y+k),(x-k,y+r),(x,y+r))
        self.draw_bezier((x,y+r),(x+k,y+r),(x+r,y+k),(x+r,y))
        self.draw_bezier((x+r,y),(x+r,y-k),(x+k,y-r),(x,y-r))
        self.draw_bezier((x,y-r),(x-k,y-r),(x-r,y-k),(x-r,y))

    def draw_bezier(self, a, b, c, d):
        self._move(a)
        self.path.curveTo(*(Point(b)*~_drawing_transform(self.page)),*(Point(c)*~_drawing_transform(self.page)),*(Point(d)*~_drawing_transform(self.page)))
        self.current = tuple(d)

    def finish(self, **kwargs):
        self.style = kwargs
        self._paint()
        self.path=self.canvas.beginPath()
        self.current=None

    def commit(self, **kwargs):
        return None

    def _paint(self):
        import re
        style, canvas = self.style, self.canvas
        marked=_begin_optional_mark(self.page,canvas,style.get("oc"))
        canvas.saveState()
        try:
            color, fill = style.get('color', (0, 0, 0)), style.get('fill')
            if color is not None:
                canvas.setStrokeColorRGB(*color)
            if fill is not None:
                canvas.setFillColorRGB(*fill)
            canvas.setLineWidth(style.get('width', 1))
            canvas.setLineCap(style.get('lineCap', 0))
            canvas.setLineJoin(style.get('lineJoin', 0))
            if style.get('dashes'):
                match = re.fullmatch(r'\[([^]]*)\]\s*([0-9.+-]+)', style['dashes'])
                if not match:
                    raise ValueError('invalid PDF dash pattern')
                canvas.setDash([float(v) for v in match[1].split()], float(match[2]))
            if style.get('blend_mode'):
                canvas.setBlendMode(style['blend_mode'].title())
            canvas.setStrokeAlpha(style.get('stroke_opacity', 1))
            canvas.setFillAlpha(style.get('fill_opacity', 1))
            if style.get('closePath', True) and self.current is not None:
                self.path.close()
            canvas.drawPath(self.path, stroke=int(color is not None), fill=int(fill is not None),
                            fillMode=0 if style.get('even_odd', False) else 1)
        finally:
            canvas.restoreState()
            if marked:
                canvas._code.append("EMC")


def _overlay(page):
    if getattr(page, '_overlay', None) is None:
        page._overlay = _Overlay(page)
    if getattr(page.parent,'_is_writer',False):
        page.parent._dirty_native=True
    return page._overlay


def _new_shape(page):
    if page.parent.engine == 'shadow':
        page.parent._shadow_dirty = True
    if page.parent.engine=='pdfium':
        return _Shape(page)
    shape=_LegacyShape(page.legacy.new_shape())
    return _RecordedShape(page,shape) if getattr(page.parent,'_is_writer',False) and page.parent.engine=='shadow' else shape


def _insert_text(page, point, value, fontsize=11, fontname='helv', color=(0, 0, 0), rotate=0, **kwargs):
    if page.parent.engine != 'pdfium':
        if page.parent.engine == 'shadow':
            page.parent._shadow_dirty = True
        _record_write(page.parent,'page',page.number,'insert_text',(tuple(point),value),{'fontsize':fontsize,'fontname':fontname,'color':color,'rotate':rotate,**kwargs})
        return page.legacy.insert_text(tuple(point), value, fontsize=fontsize, fontname=fontname, color=color, rotate=rotate, **kwargs)
    canvas = _overlay(page).canvas
    canvas.saveState()
    try:
        text_to_pdf=Matrix(1,0,0,-1,page.box.x0,page.box.y1)
        at=Point(point)*text_to_pdf
        canvas.translate(*at)
        canvas.rotate(rotate)
        canvas.setFont({'helv': 'Helvetica', 'hebo': 'Helvetica-Bold'}.get(fontname, fontname), fontsize)
        canvas.setFillColorRGB(*color)
        canvas.setFillAlpha(kwargs.get('fill_opacity', 1))
        text = canvas.beginText(0, 0)
        text.setLeading(fontsize * kwargs.get('lineheight', 1.2))
        for line in str(value).split('\n'):
            text.textLine(''.join(c if ord(c) <= 255 else '\u00b7' for c in line))
        canvas.drawText(text)
    finally:
        canvas.restoreState()


def _get_pixmap(page, matrix=None, clip=None, **kwargs):
    if kwargs:
        raise ValueError('unsupported pixel render options')
    zoom = matrix[0] if matrix is not None else 1
    if page.parent.engine != 'pdfium':
        # PyMuPDF stays the served engine: hand back its own pixmap so the PNG bytes callers
        # write are exactly what they were before this boundary existed (a PIL re-encode is
        # pixel-identical but not byte-identical). Shadow still compares PDFium's render.
        import fitz
        if page.parent.closed:
            raise ValueError('PDF document is closed')
        pix = page.legacy.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=fitz.Rect(tuple(clip)) if clip is not None else None, alpha=False)
        if page.parent.engine == 'shadow':
            _queue_shadow(page, 'render', (), {'zoom': zoom, 'clip': clip}, Image.frombytes('RGB', (pix.width, pix.height), pix.samples))
        return pix
    return PixelImage(render(page, zoom=zoom, clip=clip))




def engine_name():
    # PDFium everywhere by default (PyMuPDF is AGPL); OTP_PDF_ENGINE=pymupdf/shadow is an explicit rollback only.
    return os.environ.get('OTP_PDF_ENGINE', 'pdfium')


def legacy_engine():
    """The rollback PyMuPDF module, for parity tests that must compare against it. Confined here (PDF-6 deletes it)."""
    import fitz
    return fitz


def open_legacy(source):
    """Temporary explicit vector/writer boundary while PDF-3/4 are pending."""
    import fitz
    return fitz.open(source)


def _legacy_values(value):
    if isinstance(value, (Point, Rect, Matrix)):
        return tuple(value)
    if isinstance(value, dict):
        return {k: _legacy_values(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return type(value)(_legacy_values(v) for v in value)
    return value


class _LegacyShape:
    def __init__(self, shape):
        self.shape = shape

    def finish(self, *args, **kwargs):
        self.blend_mode=kwargs.pop('blend_mode',None)
        return self.shape.finish(*args,**kwargs)

    def commit(self, **kwargs):
        result=self.shape.commit(**kwargs)
        if getattr(self,'blend_mode',None):
            _legacy_blend(self.shape.page,self.blend_mode.title())
        return result

    def __getattr__(self, name):
        method = getattr(self.shape, name)
        if name.startswith('draw_'):
            return lambda *args, **kwargs: method(*_legacy_values(args), **_legacy_values(kwargs))
        return method


def _standard_base14_fonts(spec):
    safe, unsafe, seen = set(), set(), set()
    def walk(resources):
        if resources is None:
            return
        resources = resources.get_object()
        if id(resources) in seen:
            return
        seen.add(id(resources))
        fonts = resources.get('/Font', {})
        fonts = fonts.get_object() if hasattr(fonts, 'get_object') else fonts
        for ref in fonts.values():
            font = ref.get_object()
            name = str(font.get('/BaseFont', '')).lstrip('/')
            if name in _BASE14_BOXES:
                (unsafe if '/Widths' in font else safe).add(name)
        objects = resources.get('/XObject', {})
        objects = objects.get_object() if hasattr(objects, 'get_object') else objects
        for ref in objects.values():
            obj = ref.get_object()
            if obj.get('/Subtype') == '/Form':
                walk(obj.get('/Resources'))
    walk(spec.get('/Resources'))
    return safe - unsafe


# Path segment device adapted from OpenTakeoff bakeoff/pdfiumtext.py (Apache-2.0).
_SMALL_PATH_POINTS = 128


def _small_path_coordinates(figs, mats, xs, ys, turn):
    """Keep short paths in Python, rounding each operation to the saved float32 frame.

    Large drawings still use the vectorized device. A short drawing or a text-only
    sheet should not load NumPy just to transform a handful of path points.
    """
    f32 = lambda value: ctypes.c_float(value).value

    def component(x, y, a, c, e):
        return f32(f32(f32(x * a) + f32(y * c)) + e)

    ux, uy, sx, sy, rects, kept = [], [], [], [], [], []
    ta, tb, tc, td, te, tf = map(f32, turn)
    for idx, (fig, matrix) in enumerate(zip(figs, mats)):
        _, _, _, kinds, closes, at, count = fig
        a, b, c, d, e, f = map(f32, matrix)
        for x, y in zip(xs[at:at + count], ys[at:at + count]):
            x, y = f32(x), f32(y)
            u, v = component(x, y, a, c, e), component(x, y, b, d, f)
            ux.append(u)
            uy.append(v)
            sx.append(component(u, v, ta, tc, te))
            sy.append(component(u, v, tb, td, tf))
        starts, boxed, first_closed_move = [], [], None
        start = at
        for offset, (kind, close) in enumerate(zip(kinds, closes)):
            i = at + offset
            if kind == R.FPDF_SEGMENT_MOVETO:
                start = i
                if close and first_closed_move is None:
                    first_closed_move = i
            elif not (kind == R.FPDF_SEGMENT_LINETO and close
                      and ux[i] == ux[start] and uy[i] == uy[start]):
                boxed.append(i)
            starts.append(start)
        if not boxed:
            rects.append((math.inf, math.inf, -math.inf, -math.inf))
            continue
        first = boxed[0]
        boxed.append(first_closed_move if first_closed_move is not None and first_closed_move < first
                     else starts[first - at])
        xx, yy = [sx[i] for i in boxed], [sy[i] for i in boxed]
        # NumPy's min/max propagate NaNs, independent of their position.
        xnan, ynan = any(math.isnan(v) for v in xx), any(math.isnan(v) for v in yy)
        rect = (math.nan if xnan else min(xx), math.nan if ynan else min(yy),
                math.nan if xnan else max(xx), math.nan if ynan else max(yy))
        rects.append(rect)
        if math.isfinite(rect[0]):
            kept.append(idx)
    return {"ux": ux, "uy": uy, "sx": sx, "sy": sy, "rects": rects, "kept": kept}


# PDFium keeps a path's segments as one array of CFX_Path::Point {float x, y; uint8 type; bool close} (12 bytes; the type
# 0 line, 1 curve, 2 move as FPDFPathSegment_GetType numbers them), and a segment handle points into it. Reading a long
# path's array in one copy instead of four calls a segment (a 1.4M-segment sheet: ~4 s of ctypes calls) needs that
# layout; it is learnt once per process from the API itself (a path's every segment read both ways, a move and a line
# among them) and never assumed: until then, or if it ever differs, or a path's segments are not one array, the API.
_SEGMENT_SIZE = 12
_SEGMENTS = {'stride': None}
_SEGMENT_STRUCTS: dict = {}


def _segment_struct(n):
    got = _SEGMENT_STRUCTS.get(n)
    if got is None:
        import struct
        got = _SEGMENT_STRUCTS[n] = struct.Struct('<' + 'ffbBxx' * n)
    return got


def _segment_address():
    """FPDFPath_GetPathSegment answering the segment's address (an int, or None) rather than a pointer object to cast:
    its own function object on PDFium's library, so pypdfium2's stays as it is."""
    fn = _SEGMENTS.get('address')
    if fn is None:
        try:
            from pypdfium2_raw import bindings
            fn = bindings._libs['pdfium']['FPDFPath_GetPathSegment']
            fn.argtypes = R.FPDFPath_GetPathSegment.argtypes
            fn.restype = ctypes.c_void_p
        except Exception:  # noqa: BLE001 - another packaging of pypdfium2: cast the pointer
            def fn(obj, k):
                return ctypes.cast(R.FPDFPath_GetPathSegment(obj, k), ctypes.c_void_p).value
        _SEGMENTS['address'] = fn
    return fn


def _learn_segment_layout(obj, n, fx, fy, kinds, closes):
    """Whether this path's segments, read through the API (fx, fy, kinds, closes), are the bytes its segment handles
    point at; settles _SEGMENTS['stride'] (the size, or 0: never read memory) once it can tell."""
    if not (R.FPDF_SEGMENT_MOVETO in kinds and R.FPDF_SEGMENT_LINETO in kinds):
        return
    import struct
    try:
        first = ctypes.cast(R.FPDFPath_GetPathSegment(obj, 0), ctypes.c_void_p).value
        second = ctypes.cast(R.FPDFPath_GetPathSegment(obj, 1), ctypes.c_void_p).value
        ok = bool(first) and _segment_address()(obj, 0) == first and second - first == _SEGMENT_SIZE
        if ok:
            got = list(struct.iter_unpack('<ffbBxx', ctypes.string_at(first, n * _SEGMENT_SIZE)))
            ok = all(struct.pack('<ff', x, y) == struct.pack('<ff', g[0], g[1]) and g[2] == kind and (g[3] != 0) == close
                     and g[3] in (0, 1) for x, y, kind, close, g in zip(fx, fy, kinds, closes, got))
    except Exception:  # noqa: BLE001 - any doubt: the API
        ok = False
    _SEGMENTS['stride'] = _SEGMENT_SIZE if ok else 0


def _read_paths(native, m: tuple, with_styles=True) -> dict | None:
    """The page's paths for path_figures: each figure's [stroked, filled, width, kinds, closes, first point, points],
    every point before the page's rotation (ux, uy) and in the displayed frame (sx, sy), in single precision as MuPDF
    computed them, and each figure's box (rects) with the figures that have one (kept). None: no drawn path."""
    bx0, by0, bx1, by1 = native.get_bbox()
    unturned = (1.0, 0.0, 0.0, -1.0, -bx0, by1)       # page space -> the page's box before its rotation, y down
    turn = _mul(_inverse(unturned), m)                # -> the displayed frame
    mode, stroke = ctypes.c_int(), ctypes.c_int()
    px, py = ctypes.c_float(), ctypes.c_float()
    bpx, bpy = ctypes.byref(px), ctypes.byref(py)
    buffers = _StyleBuffers() if with_styles else None
    wd = ctypes.c_float()
    get_mode, count, get_seg = R.FPDFPath_GetDrawMode, R.FPDFPath_CountSegments, R.FPDFPath_GetPathSegment
    seg_point, seg_type, seg_close = R.FPDFPathSegment_GetPoint, R.FPDFPathSegment_GetType, R.FPDFPathSegment_GetClose
    seg_at, string_at = _segment_address(), ctypes.string_at
    styles: list = []
    figs: list = []       # [stroked, filled, width, kinds, closes, first point's index, number of points]
    mats: list = []       # each figure's matrix to the unturned box
    chunks: list = []     # each figure's segments packed as PDFium holds them (_SEGMENT_SIZE bytes each)
    total = 0
    scale = math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))  # the displayed frame's (it turns and flips; 1 in points)

    for obj, to_page in _walk_objects(native, (R.FPDF_PAGEOBJ_PATH,)):
        get_mode(obj, mode, stroke)
        stroked, filled = stroke.value != 0, mode.value != R.FPDF_FILLMODE_NONE
        if not stroked and not filled:
            continue
        n = count(obj)
        if n <= 0:
            continue
        chunk = None
        if _SEGMENTS['stride'] == _SEGMENT_SIZE:
            first = seg_at(obj, 0)
            if first and (n == 1 or seg_at(obj, n - 1) == first + (n - 1) * _SEGMENT_SIZE):
                chunk = string_at(first, n * _SEGMENT_SIZE)
        if chunk is None:
            fx, fy, kinds, closes = [0.0] * n, [0.0] * n, [0] * n, [False] * n
            for k in range(n):
                seg = get_seg(obj, k)
                seg_point(seg, bpx, bpy)
                fx[k] = px.value
                fy[k] = py.value
                kinds[k] = seg_type(seg)
                closes[k] = bool(seg_close(seg))
            if _SEGMENTS['stride'] is None and n >= 2:
                _learn_segment_layout(obj, n, fx, fy, kinds, closes)
            chunk = _segment_struct(n).pack(*[v for k in range(n) for v in (fx[k], fy[k], kinds[k], closes[k])])
        a, b, c, d, e, f = to_page
        if stroked:
            R.FPDFPageObj_GetStrokeWidth(obj, wd)
            width = wd.value * math.sqrt(abs(a * d - b * c)) * scale
        else:
            width = 0.0
        fig = [stroked, filled, width, None, None, total, n]
        total += n
        figs.append(fig)
        chunks.append(chunk)
        styles.append(_path_style(obj, stroked, filled, buffers) if with_styles else {})
        mats.append((a, -b, c, -d, e - bx0, by1 - f))     # to_page, then the unturned box's flip

    if not figs:
        return None

    # Every figure's segments (x, y, kind, close), as PDFium holds them, read back in one go.
    packed = b''.join(chunks)
    if total <= _SMALL_PATH_POINTS:
        rows = list(_segment_struct(1).iter_unpack(packed))
        xs, ys = [r[0] for r in rows], [r[1] for r in rows]
        all_kinds, all_closes = [r[2] for r in rows], [r[3] != 0 for r in rows]
    else:
        import numpy as np
        rows = np.frombuffer(packed, dtype=np.dtype({'names': ['x', 'y', 'kind', 'close'], 'formats': ['<f4', '<f4', 'i1', 'u1'],
                                                      'offsets': [0, 4, 8, 9], 'itemsize': _SEGMENT_SIZE}))
        xs, ys = rows['x'].tolist(), rows['y'].tolist()
        all_kinds, all_closes = rows['kind'].tolist(), (rows['close'] != 0).tolist()
    for fig in figs:
        at, n = fig[5], fig[6]
        fig[3] = all_kinds[at:at + n]
        fig[4] = all_closes[at:at + n]

    if len(xs) <= _SMALL_PATH_POINTS:
        return {"figs": figs, "styles": styles,
                **_small_path_coordinates(figs, mats, xs, ys, turn)}

    import numpy as np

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
    return {"figs": figs, "styles": styles, "ux": ux.tolist(), "uy": uy.tolist(),
            "sx": sx.tolist(), "sy": sy.tolist(), "rects": rects.tolist(),
            "kept": np.flatnonzero(has & np.isfinite(rects[:, 0])).tolist()}


class _StyleBuffers:
    """The out-parameters _path_style reads through, made once per page read instead of once per path, and the styles
    already made from the same values (a sheet of 200k paths has a few dozen)."""
    def __init__(self):
        self.channels = [ctypes.c_uint() for _ in range(4)]
        self.refs = [ctypes.byref(v) for v in self.channels]
        self.phase = ctypes.c_float()
        self.phase_ref = ctypes.byref(self.phase)
        self.made = {}


def _path_style(obj, stroked, filled, buffers=None):
    """Extra inspection metrics for fixtures; the measurement reader omits them. Callers copy the dict (it may be the
    one an earlier path with the same values got)."""
    buffers = buffers or _StyleBuffers()
    channels, refs = buffers.channels, buffers.refs
    stroke_rgba = ((channels[0].value, channels[1].value, channels[2].value, channels[3].value)
                   if R.FPDFPageObj_GetStrokeColor(obj, *refs) else None)
    fill_rgba = ((channels[0].value, channels[1].value, channels[2].value, channels[3].value)
                 if R.FPDFPageObj_GetFillColor(obj, *refs) else None)
    cap = R.FPDFPageObj_GetLineCap(obj)
    dash_count = R.FPDFPageObj_GetDashCount(obj)
    if dash_count > 0:
        dash_array = (ctypes.c_float*dash_count)()
        R.FPDFPageObj_GetDashArray(obj, dash_array, dash_count)
        dash_values = tuple(dash_array)
    else:
        dash_values = ()
    phase = buffers.phase
    phase.value = 0.0
    R.FPDFPageObj_GetDashPhase(obj, buffers.phase_ref)
    join = R.FPDFPageObj_GetLineJoin(obj) if stroked else None
    # the floats by repr: -0.0 and 0.0 are one key but print apart
    key = (stroked, filled, stroke_rgba, fill_rgba, cap, repr(dash_values), repr(phase.value), join)
    made = buffers.made.get(key)
    if made is not None:
        return made

    def rgba(values):
        if values is None:
            return None, 1
        rr, gg, bb, aa = values
        return (rr/255, gg/255, bb/255), aa/255
    color, stroke_alpha = rgba(stroke_rgba)
    fill, fill_alpha = rgba(fill_rgba)
    dashes = '[' + ' '.join(format(v, '.8g') for v in dash_values) if dash_values else '['
    dashes += '] ' + format(phase.value, '.8g')
    made = buffers.made[key] = {
        'color': color if stroked else None, 'fill': fill if filled else None,
        'stroke_opacity': stroke_alpha if stroked else None, 'fill_opacity': fill_alpha if filled else None,
        'dashes': dashes if stroked else None, 'lineCap': (cap,cap,cap) if stroked else None,
        'lineJoin': join}
    return made




def _pieces(pts: list, shown: list, kinds: list, closes: list, stroke_only: bool) -> list:
    """A path's pieces as MuPDF named them (path_figures): judged on its points before the page's rotation (pts),
    given in the displayed frame (shown)."""
    # MuPDF discards segments that collapse in its float32 page frame.
    kept = []
    for i, kind in enumerate(kinds):
        if kept and kind == R.FPDF_SEGMENT_LINETO and pts[i] == pts[kept[-1]]:
            if closes[i]:
                closes[kept[-1]] = True
            continue
        kept.append(i)
    if any(kinds[i] != R.FPDF_SEGMENT_MOVETO for i in kept):
        pts, shown, kinds, closes = [[values[i] for i in kept] for values in (pts, shown, kinds, closes)]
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
            if not (pts[k - 1] == pts[k] == pts[k + 1] == pts[k + 2]):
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
                                         max(q[0][0], q[1][0]), max(q[0][1], q[1][1])),
                                         1 if (lr[0]-ll[0])*(ur[1]-lr[1]) < 0 else -1))
            run = []
        elif stroke_only and len(run) == 4:
            first = run[0] - 1
            if pts[k] == pts[first]:
                del items[-4:]
                items.append(("qu", (shown[first], shown[run[2]], shown[run[1]], shown[run[0]])))
                run = []
        k += 1
    return items


class Quad:
    def __init__(self, points):
        self.ul, self.ur, self.lr, self.ll = [Point(p) for p in points]

    def __iter__(self):
        return iter((self.ul, self.ur, self.ll, self.lr))


def _resolved(value):
    return value.get_object() if hasattr(value, 'get_object') else value


def _oc_groups(doc):
    if hasattr(doc, '_oc_group_cache'):
        return doc._oc_group_cache
    root=doc._editing._root_object if getattr(doc,'_editing',None) is not None else doc.reader.trailer['/Root']
    props = _resolved(root.get('/OCProperties', {}))
    config = _resolved(props.get('/D', {}))
    default = config.get('/BaseState', '/ON') != '/OFF'
    off = {getattr(v, 'idnum', None) for v in config.get('/OFF', [])}
    on = {getattr(v, 'idnum', None) for v in config.get('/ON', [])}
    out = {}
    for ref in props.get('/OCGs', []):
        key = getattr(ref, 'idnum', None)
        obj = _resolved(ref)
        out[key] = {'name': str(obj.get('/Name', '')), 'on': key in on or (default and key not in off)}
    doc._oc_group_cache = out
    return out


def _oc_scope(doc, value):
    key = getattr(value, 'idnum', None)
    obj = _resolved(value)
    if not isinstance(obj, dict):
        return ('\0unclaimed', True)
    groups = _oc_groups(doc)
    if obj.get('/Type') == '/OCG':
        return (str(obj.get('/Name', '')) or '\0unclaimed', groups.get(key, {}).get('on', True))
    if obj.get('/Type') == '/OCMD':
        refs = obj.get('/OCGs', [])
        if not isinstance(refs, list):
            refs = [refs]
        states = [groups.get(getattr(r, 'idnum', None), {}).get('on', True) for r in refs]
        policy = obj.get('/P', '/AnyOn')
        visible = {'/AllOn': all(states), '/AnyOn': any(states),
                   '/AllOff': not any(states), '/AnyOff': not all(states)}.get(policy, True) if refs else True
        if len(refs) == 1 and _resolved(refs[0]).get('/Type') == '/OCG':
            return (str(_resolved(refs[0]).get('/Name', '')) or '\0unclaimed', visible)
        return ('\0unclaimed', visible)
    return ('\0unclaimed', True)


_CONTENT_TOKEN = re.compile(rb'[^\x00\t\n\f\r ()<>\[\]{}/%]+')
_CONTENT_SPACE = re.compile(rb'[\x00\t\n\f\r ]+|%[^\r\n]*')
_CONTENT_NEXT = re.compile(rb'(?:[\x00\t\n\f\r ]+|%[^\r\n]*)*(?:(/[^\x00\t\n\f\r ()<>\[\]{}/%]*)|([^\x00\t\n\f\r ()<>\[\]{}/%]+))?')
_INLINE_IMAGE = re.compile(rb'(?<![A-Za-z0-9])BI(?![A-Za-z0-9])')


def _structural_operations(stream, reader):
    """Read coordinates directly; leave composite syntax and images to pypdf.

    The structural walk does not interpret text strings or text arrays. Avoid
    allocating a pypdf NumberObject for every path coordinate, while retaining
    its parser for nested dictionaries, escaped strings and inline-image data.
    Names remain decoded PDF names so resource lookup is unchanged.

    A stream with inline images used to go to pypdf's operation list whole (a
    third of the parse of a heavy sheet with a few stamped logos). It is now
    tokenized the same way, each inline image read by pypdf's own reader, and
    pypdf's work budget for one stream kept: a stream past it, or any syntax
    this reading does not take, gets pypdf's operation list as before (the
    same operations, or the same error).
    """
    content = ContentStream(stream, reader)
    data = content.get_data()
    if _INLINE_IMAGE.search(data):
        try:
            operations = list(_tokens(data, reader, content))
        except Exception:  # noqa: BLE001 - pypdf's own answer (or error) for what this reading does not take
            operations = None
        yield from content.operations if operations is None else operations
        return
    if b'%' in data or b'\x00' in data or b'\x0b' in data:
        yield from _tokens(data, reader)
    else:
        yield from _split_tokens(data, reader)


_CONTENT_DELIMITER = re.compile(rb'[()<>\[\]{}]')
_NAME_PARTS = re.compile(rb'/[^/]*|[^/]+')


def _split_tokens(data, reader):
    """_tokens for a stream without comments, NULs or vertical tabs (the bytes where bytes.split() and PDF disagree on
    space): the runs between delimiters split by bytes.split() in C instead of one regex match per token, the same
    tokens in the same order; a delimiter is read where _tokens reads it."""
    source = io.BytesIO(data)
    args, at, end = [], 0, len(data)
    numeric = frozenset(b'+-.0123456789')
    find = _CONTENT_DELIMITER.search
    while at < end:
        found = find(data, at)
        stop = end if found is None else found.start()
        for token in data[at:stop].split():
            if b'/' in token and (token[0] != 47 or b'/' in token[1:]):
                parts = _NAME_PARTS.findall(token)        # names run into each other or into a bare token: "/A/B", "1/A"
            else:
                parts = (token,)
            for token in parts:
                if token[0] == 47:
                    if b'#' in token or not token.isascii():
                        args.append(read_object(io.BytesIO(token), reader))
                    else:
                        args.append(token.decode('ascii'))
                elif token[0] in numeric:
                    args.append(float(token))
                else:
                    yield args, token
                    args = []
        if found is None:
            break
        if data[stop] in b'(<[':  # escaped/nested PDF objects
            source.seek(stop)
            args.append(read_object(source, reader))
            at = source.tell()
        else:
            raise ValueError('unsupported PDF content token')


def _read_inline_image(content_stream, source, budget, data=b""):
    """pypdf's inline-image reader, at the place each version keeps it: ContentStream._read_inline_image (6.x) or
    pypdf.generic._image_inline.read_inline_image (7.x, which requirements.txt's pypdf>=6.21 also installs). Both return
    {"settings", "data"}. On 7.x the old method is gone: every stream with an inline image raised, and _content_operations
    fell back to pypdf's whole operation list, the slow parse this reading exists to avoid."""
    legacy = getattr(content_stream, "_read_inline_image", None)
    if legacy is not None:
        return legacy(source, parsing_budget=budget)
    from pypdf.generic._image_inline import read_inline_image
    # 7.x sizes an unfiltered image from the content stream's own bytes (len(content_stream._data)); a stream built only
    # to answer BI holds none, so it gets the bytes being read (pypdf's own parse reads its _data, the same bytes)
    if not getattr(content_stream, "_data", None) and data:
        content_stream._data = data
    return read_inline_image(content_stream=content_stream, stream=source, parsing_budget=budget)


class _OverBudget(Exception):
    """The stream needs more parsing work than pypdf allows one stream."""


def _read_inline_image(content_stream, source, budget, data):
    """pypdf's inline-image reader, the one its own ContentStream parse uses: a ContentStream method through pypdf 6,
    a module function (generic._image_inline.read_inline_image) from pypdf 7. pypdf 7 bounds an unfiltered image by the
    content stream's own bytes (content_stream._data), so the stream being tokenized is handed to it as those bytes."""
    legacy = getattr(content_stream, '_read_inline_image', None)
    if legacy is not None:
        return legacy(source, parsing_budget=budget)
    from pypdf.generic._image_inline import read_inline_image
    if getattr(content_stream, '_data', None) is not data:
        content_stream._data = data
    return read_inline_image(content_stream=content_stream, stream=source, parsing_budget=budget)


def _tokens(data, reader, images=None):
    """(operands, operator) per operation of a content stream's bytes; images: the ContentStream whose inline-image
    reader answers BI (and whose work budget is counted, as pypdf counts it), or None for a stream without any."""
    source = io.BytesIO(data)
    args, at, end = [], 0, len(data)
    step = _CONTENT_NEXT.match
    numeric = frozenset(b'+-.0123456789')
    budget = None
    if images is not None:
        from pypdf._configuration import get_configuration
        from pypdf.generic._utils import StreamParsingBudget
        budget = StreamParsingBudget(remaining_budget=get_configuration().stream_parsing_work_maximum_count)
    work = 0
    while at < end:
        # one match per token: the space and comments before it, then a name (/...) or a bare token
        m = step(data, at)
        which = m.lastindex             # 2: a bare token, 1: a name, None: neither (the two are alternatives)
        if which == 2:
            token = m.group(2)
            at = m.end()
            if token[0] in numeric:
                args.append(float(token))
                work += 1
            elif budget is not None and (token == b'BI' or len(token) > 128):
                if args or token != b'BI':
                    raise ValueError('operands before an inline image, or an operator past pypdf\'s length')
                budget.remaining_budget -= work + 2
                work = 0
                source.seek(at)
                image = _read_inline_image(images, source, budget, data)
                if budget.remaining_budget < 0:
                    raise _OverBudget
                at = source.tell()
                yield image, b'INLINE IMAGE'
            else:
                work += 1
                yield args, token
                args = []
            continue
        if which == 1:
            name = m.group(1)
            work += 1
            if b'#' in name or not name.isascii():
                source.seek(m.start(1))
                args.append(read_object(source, reader))
                at = source.tell()
            else:
                args.append(name.decode('ascii'))
                at = m.end()
            continue
        start = m.end()
        if start >= end:
            break
        elif data[start] in b'(<[':  # escaped/nested PDF objects
            source.seek(start)
            work += 1
            if budget is not None:
                budget.remaining_budget -= work
                work = 0
                args.append(read_object(source, reader, parsing_budget=budget))
            else:
                args.append(read_object(source, reader))
            at = source.tell()
        else:
            # Malformed or unsupported syntax must not silently shift paint
            # alignment and therefore attribute a CAD layer to the wrong path.
            raise ValueError('unsupported PDF content token')
        if budget is not None and budget.remaining_budget - work < 0:
            raise _OverBudget
    if budget is not None and budget.remaining_budget - work < 0:
        raise _OverBudget


SAME_POINT_FAR_PT = 0.05    # two points this far apart before rounding to float32 are never one point after it
FORM_DEPTH_MAX = 64     # forms nested this deep in one another (a CAD export nests 13); a form inside itself is skipped, not counted


def _xobject_ref(resources, name):
    """The resources' XObject entry as stored (its indirect reference when it has one, so a form's object number is known)."""
    xobjects = _resolved(resources.get('/XObject', {}))
    if hasattr(xobjects, 'raw_get'):
        try:
            return xobjects.raw_get(name)
        except KeyError:
            return None
    return xobjects.get(name)


def _mapped_point(x, y, coefficients):
    a, b, c, d, e, f = coefficients
    x, y = _float32(x), _float32(y)
    return (_float32(_float32(_float32(a*x) + _float32(c*y)) + e),
            _float32(_float32(_float32(b*x) + _float32(d*y)) + f))




_FAST_TOKEN = None
_FAST_STRING = None


class _NeedsFullParse(Exception):
    """The fast optional-content scan met syntax it does not model; use the full parser."""


def _fast_layer_events(page):
    """(kind, layer, visible) per paint/clip event, found by scanning only names and operators.

    Same attribution as the full walk in _path_events(layers_only=True), at roughly a third of its
    cost: it never builds an object per operand. Anything it does not model (inline dictionaries or
    images, nested string parentheses) raises _NeedsFullParse so the full parser answers instead.
    """
    import re
    global _FAST_TOKEN, _FAST_STRING
    if _FAST_TOKEN is None:
        _FAST_STRING = re.compile(rb'\((?:[^()\\]|\\.)*\)', re.S)
        _FAST_TOKEN = re.compile(rb'\((?:[^()\\]|\\.)*\)|<[0-9A-Fa-f\s]*>|%[^\r\n]*|(/[^\s/<>\[\]()%{}]*)|([A-Za-z\'"][A-Za-z0-9*\'"]*)', re.S)
    events = []

    def data_of(obj):
        obj = _resolved(obj)
        if isinstance(obj, list):
            return b'\n'.join(data_of(part) for part in obj)
        return obj.get_data()

    def name_of(raw):
        return '/' + re.sub(rb'#([0-9A-Fa-f]{2})', lambda m: bytes([int(m[1], 16)]), raw[1:]).decode('latin-1')

    active = set()      # the forms being walked: a form that draws itself is drawn once (as PDFium draws it)

    def walk(data, resources, scopes, depth):
        if depth > FORM_DEPTH_MAX or len(events) > 2_000_000:
            raise ValueError('runaway PDF content structure')
        if b'<<' in data or _FAST_STRING.sub(b'', data).count(b'(') or _FAST_STRING.sub(b'', data).count(b')'):
            raise _NeedsFullParse
        resources = _resolved(resources)
        cursor = start = clip = False
        count = 0
        names = []

        def emit(kind):
            if all(s is None or s[1] for s in scopes):
                name = next((s[0] for s in reversed(scopes) if s is not None), None)
                events.append((kind, name))

        for m in _FAST_TOKEN.finditer(data):
            raw = m.group(1)
            if raw is not None:
                names.append(raw)
                continue
            op = m.group(2)
            if op is None:
                continue
            if op in (b'true', b'false', b'null'):
                continue
            if op == b'BI':
                raise _NeedsFullParse
            if op == b'BDC':
                if len(names) < 2:
                    raise _NeedsFullParse
                if name_of(names[-2]) == '/OC':
                    value = _resolved(resources.get('/Properties', {})).get(name_of(names[-1]))
                    scopes.append(_oc_scope(page.parent, value))
                else:
                    scopes.append(None)
            elif op == b'BMC':
                scopes.append(None)
            elif op == b'EMC':
                if scopes:
                    scopes.pop()
            elif op == b'm':
                cursor = start = True
            elif op in (b'l', b'c', b'v', b'y'):
                if cursor:
                    count += 1
            elif op == b're':
                count += 1
                cursor = start = True
            elif op == b'h':
                cursor = start
            elif op in (b'W', b'W*'):
                clip = True
            elif op in (b'S', b's', b'f', b'F', b'f*', b'B', b'B*', b'b', b'b*', b'n'):
                if op != b'n' and count:
                    emit('paint')
                elif clip and count:
                    emit('clip')
                count, clip, cursor, start = 0, False, False, False
            elif op == b'Do' and names:
                raw = _xobject_ref(resources, name_of(names[-1]))
                obj = _resolved(raw)
                ref = getattr(raw, 'idnum', None)
                if isinstance(obj, dict) and obj.get('/Subtype') == '/Form' and (ref is None or ref not in active):
                    inner = list(scopes)
                    if obj.get('/OC') is not None:
                        inner.append(_oc_scope(page.parent, obj['/OC']))
                    active.add(ref)
                    try:
                        walk(data_of(obj), obj.get('/Resources', resources), inner, depth + 1)
                    finally:
                        active.discard(ref)
            names = []

    resources = _resolved(page.spec.get('/Resources', {}))
    walk(data_of(page.spec.get('/Contents')), resources, [], 0)
    return events


def _path_events(page, include_annots=False, layers_only=False, paints_only=False):
    """Content order, clips and OC scopes; all PDF objects stay inside this boundary.

    PDFium folds marked-content nesting and discards clip-only path objects.
    Read structural events from permissive pypdf, matching native ink by order.
    A mismatch withholds all layer facts rather than guessing an attribution.
    layers_only keeps just (kind, layer, visible) per event and skips every coordinate, matrix
    and Rect: the optional-content alignment never reads geometry, and building a Python
    object per path operator made the cold vector read ~1.8x slower than the walker it replaced.
    paints_only (with include_annots) keeps only the paint events, each with what _drawings reads
    of it: layer, visibility, pattern, closed, the explicit closing points and its path's first
    and last items. Every other point stays unmapped (the walk maps two points per operator, about
    half its time on a large sheet); a point is mapped exactly as the full walk maps it, the
    moment it is compared or kept.
    """
    if paints_only and hasattr(page, '_appearance_events'):
        return page._appearance_events          # the full walk holds every paint event as this one would
    cache_key = '_layer_events' if layers_only else '_paint_events' if paints_only else '_appearance_events' if include_annots else '_events'
    if hasattr(page, cache_key):
        return getattr(page, cache_key)
    light = paints_only and not layers_only
    if layers_only and not include_annots:
        try:
            events = [{'kind': k, 'layer': n, 'visible': True} for k, n in _fast_layer_events(page)]
            setattr(page, cache_key, events)
            return events
        except _NeedsFullParse:
            pass
    events = []

    active = set()      # the forms being walked: a form that draws itself is drawn once (as PDFium draws it)

    def walk(stream, resources, ctm=IDENTITY, scopes=None, depth=0, blend='/Normal', bounds=None):
        if depth > FORM_DEPTH_MAX or len(events) > 2_000_000:
            raise ValueError('runaway PDF content structure')
        scopes = list(scopes or [])
        resources = _resolved(resources)
        saved, path, clip, closed = [], [], False, False
        pattern = None
        bounds = Rect(page.unrotated if bounds is None else bounds)
        cursor = start = None
        subpoints, explicit = [], []
        frame = tuple(_float32(v) for v in page.to_unrotated)
        coefficients = tuple(_float32(v) for v in ctm)
        def mapped(x, y):
            if layers_only:
                return (0.0, 0.0)
            if light:
                return (float(x), float(y), coefficients)     # mapped when compared or kept (real)
            return Point(_mapped_point(*_mapped_point(float(x), float(y), coefficients), frame))
        def real(p):
            return Point(_mapped_point(*_mapped_point(p[0], p[1], p[2]), frame)) if type(p) is tuple else p
        def same(p, q):
            if type(p) is tuple and type(q) is tuple:
                if p == q:
                    return True
                if p[2] == q[2]:                # one matrix: points far apart in the page stay apart through float32 rounding
                    a, b, c, d = p[2][:4]
                    dx, dy = p[0] - q[0], p[1] - q[1]
                    if abs(a * dx + c * dy) + abs(b * dx + d * dy) > SAME_POINT_FAR_PT:
                        return False
            return real(p) == real(q)
        def append(kind):
            visible = all(s is None or s[1] for s in scopes)
            name = next((s[0] for s in reversed(scopes) if s is not None), None)
            if layers_only:
                events.append({'kind': kind, 'layer': name, 'visible': visible})
                return
            if light:
                if kind == 'paint':
                    first, last = path[0], path[-1]
                    loop = real(first[1]) if first[0] == 'l' and last[0] == 'l' and same(last[2], first[1]) else None
                    events.append({'kind': kind, 'layer': name, 'visible': visible, 'items': [(first[0],), (last[0],)], 'loop': loop,
                                   'closed': closed, 'explicit': [real(p) for p in explicit], 'pattern': pattern})
                return
            if include_annots and kind == 'paint' and blend != '/Normal':
                events.append({'kind':'group','layer':name,'visible':visible,'items':None,'closed':None})
            events.append({'kind': kind, 'layer': name, 'visible': visible,
                           'items': list(path), 'closed': closed, 'explicit':list(explicit), 'pattern':pattern, 'ctm':ctm, 'clip_box':Rect(bounds)})
        for args, op in _structural_operations(stream, page.parent.reader):
            if op == b'q':
                # coefficients is always ctm in float32 (as set at the start, on cm and here), so it is kept, not made
                # again; the paint-only walk never changes bounds in place nor keeps it, so it is kept as it is
                saved.append((ctm, blend, pattern, bounds if layers_only or light else Rect(bounds), coefficients))
            elif op == b'Q':
                if saved:
                    ctm, blend, pattern, bounds, coefficients = saved.pop()
            elif op == b'cm':
                if layers_only:
                    continue
                ctm = tuple(_float32(v) for v in _mul(tuple(float(v) for v in args), ctm))
                coefficients = ctm
            elif op in (b'g', b'rg', b'k'):
                pattern = None
            elif op == b'scn':
                pattern = _resolved(_resolved(resources.get('/Pattern', {})).get(args[-1])) if args else None
            elif include_annots and not light and op in (b'Tj',b'TJ',b"'",b'"') and blend != '/Normal':
                events.append({'kind':'group','layer':None,
                               'visible':all(scope is None or scope[1] for scope in scopes),'items':None,'closed':None})
            elif op == b'gs':
                state = _resolved(_resolved(resources.get('/ExtGState', {})).get(args[0], {}))
                blend = state.get('/BM', blend)
            elif op == b'BDC':
                if str(args[0]) == '/OC':
                    value = args[1]
                    if str(value).startswith('/'):
                        value = _resolved(resources.get('/Properties', {})).get(value)
                    scopes.append(_oc_scope(page.parent, value))
                else:
                    scopes.append(None)
            elif op == b'BMC':
                scopes.append(None)
            elif op == b'EMC':
                if scopes:
                    scopes.pop()
            elif op == b'm':
                cursor = start = mapped(*args)
                subpoints = [cursor]
            elif op == b'l':
                target = mapped(*args)
                if cursor is not None:
                    path.append(('l', cursor, target))
                cursor = target
                subpoints.append(cursor)
            elif op in (b'c', b'v', b'y'):
                points = [mapped(*args[i:i+2]) for i in range(0, len(args), 2)]
                if cursor is not None:
                    if op == b'v':
                        points.insert(0, cursor)
                    elif op == b'y':
                        points.append(points[-1])
                    path.append(('c', cursor, *points))
                cursor = points[-1]
                subpoints.append(cursor)
            elif op == b're':
                if layers_only:
                    path.append(('re',))
                    cursor = start = (0.0, 0.0)
                    subpoints = []
                    continue
                x, y, w, h = map(float, args)
                corners = [real(mapped(x,y)), real(mapped(x+w,y)), real(mapped(x+w,y+h)), real(mapped(x,y+h))]
                if corners[0].y == corners[1].y and corners[0].x == corners[3].x:
                    path.append(('re', Rect(min(p.x for p in corners), min(p.y for p in corners),
                                           max(p.x for p in corners), max(p.y for p in corners)), 1 if w*h >= 0 else -1))
                else:
                    path.extend(('l', corners[i], corners[(i+1)%4]) for i in range(4))
                cursor = start = corners[0]
                subpoints = []
            elif op == b'h':
                if cursor is not None and (same(cursor, start) if light else cursor == start) and subpoints:
                    explicit.append(start)
                closed = True
                cursor = start
            elif op in (b'W', b'W*'):
                clip = True
            elif op in (b'S', b's', b'f', b'F', b'f*', b'B', b'B*', b'b', b'b*', b'n'):
                if op != b'n' and path:
                    if op in (b's', b'b', b'b*'):
                        closed = True
                    append('paint')
                elif clip and path:
                    append('clip')
                if clip and path and not layers_only and not light:
                    points = [point for item in path for point in ([item[1].tl,item[1].br] if item[0]=='re' else item[1:])]
                    bounds = bounds & Rect(min(p.x for p in points),min(p.y for p in points),max(p.x for p in points),max(p.y for p in points))
                path, clip, closed, cursor, start = [], False, False, None, None
                subpoints, explicit = [], []
            elif op == b'Do':
                raw = _xobject_ref(resources, args[0])
                obj = _resolved(raw)
                ref = getattr(raw, 'idnum', None)
                if isinstance(obj, dict) and obj.get('/Subtype') == '/Form' and (ref is None or ref not in active):
                    inner = list(scopes)
                    if obj.get('/OC') is not None:
                        inner.append(_oc_scope(page.parent, obj['/OC']))
                    transform = ctm if layers_only else _mul(tuple(obj.get('/Matrix', IDENTITY)), ctm)
                    active.add(ref)
                    try:
                        if layers_only:
                            walk(obj, obj.get('/Resources', resources), transform, inner, depth+1, blend, bounds)
                            continue
                        if include_annots and not light and obj.get('/BBox'):
                            box = Rect(obj['/BBox']) * Matrix(*transform) * page.to_unrotated
                            visible = all(scope is None or scope[1] for scope in inner)
                            events.append({'kind':'clip','layer':None,'visible':visible,
                                           'items':[('re',box,1)],'closed':False})
                        form_bounds = Rect(obj['/BBox']) * Matrix(*transform) * page.to_unrotated if obj.get('/BBox') else bounds
                        walk(obj, obj.get('/Resources', resources), transform, inner, depth+1, blend, bounds & form_bounds)
                    finally:
                        active.discard(ref)
    resources = _resolved(page.spec.get('/Resources', {}))
    states = _resolved(resources.get('/ExtGState', {})).values()
    if include_annots and not light and (page.spec.get('/Group') or any(_resolved(state).get('/BM','/Normal') != '/Normal' for state in states)):
        events.append({'kind':'group','layer':None,'visible':True,'items':None,'closed':None})
    walk(page.spec.get('/Contents'), resources)
    if include_annots:
        for ref in page.spec.get('/Annots', []):
            annot = _resolved(ref)
            if int(annot.get('/F', 0)) & (1 | 2 | 32):
                continue
            appearance = _resolved(_resolved(annot.get('/AP', {})).get('/N'))
            if not hasattr(appearance, 'get_data'):
                continue
            try:
                am = Matrix(*appearance.get('/Matrix', IDENTITY))
                box = Rect(appearance.get('/BBox', annot['/Rect'])) * am
                target = Rect(annot['/Rect'])
            except (TypeError, ValueError, KeyError):   # a malformed annotation (null or extra numbers in /BBox, no /Rect): skipped,
                continue                                 # never the page (e_slz_bay p80 read nothing before)
            if box.is_empty:
                continue
            fit = Matrix(target.width/box.width, 0, 0, target.height/box.height,
                         target.x0-box.x0*target.width/box.width, target.y0-box.y0*target.height/box.height)
            transform = am * fit
            clip_rect = target * page.to_unrotated
            if not light:
                events.append({'kind':'clip','layer':None,'visible':True,
                               'items':[('re',clip_rect,1)],'closed':False})
            walk(appearance, appearance.get('/Resources', {}), tuple(transform))
    setattr(page, cache_key, events)
    return events


def _xy_point(p, new=object.__new__):
    """Point(p) for an (x, y) pair: a page's drawings make millions, and Point() spends most of its time choosing its form."""
    q = new(Point)
    q.x, q.y = float(p[0]), float(p[1])
    return q


def _drawing_items(items):
    return [(item[0], Rect(item[1]), item[2] if len(item)>2 else 1) if item[0] == 're' else
            (item[0], Quad(item[1])) if item[0] == 'qu' else
            (item[0], *[_xy_point(p) for p in item[1:]]) for item in items]


# One parse of a page's drawings per file version, shared by the readers of that page. Framing read A101's drawings four
# times on one call, once each in wall_types, framing_any's fills, sheet_image's vectors and linear_networks (live
# 2026-10-29, Set E demo: ~1.2-2.2 s a parse). Callers only read the result; none may change it.
_SHARED_DRAWINGS: dict = {}
_SHARED_DRAWINGS_LOCK = threading.Lock()
SHARED_DRAWINGS_KEPT = 4


def shared_drawings(page, *, extended=False, styles=True):
    """``page.get_drawings(extended, styles)``, parsed once per (file version, page, variant) and shared read-only. A
    document opened from bytes, or one being written, is read as before."""
    doc = page.parent
    source = getattr(doc, '_source_key', None) if doc.data is getattr(doc, '_source_data', None) else None
    if source is None or getattr(doc, '_is_writer', False):
        return page.get_drawings(extended=extended, styles=styles)
    key = (source, page.number, bool(extended), bool(styles))
    with _SHARED_DRAWINGS_LOCK:
        hit = _SHARED_DRAWINGS.pop(key, None)
        if hit is not None:
            _SHARED_DRAWINGS[key] = hit        # most recent last
            return hit
    got = page.get_drawings(extended=extended, styles=styles)
    with _SHARED_DRAWINGS_LOCK:
        _SHARED_DRAWINGS[key] = got
        while len(_SHARED_DRAWINGS) > SHARED_DRAWINGS_KEPT:
            _SHARED_DRAWINGS.pop(next(iter(_SHARED_DRAWINGS)))
    return got


_GC_PAUSE_LOCK = threading.Lock()
_GC_PAUSE = {'depth': 0, 'was_enabled': False}


class _GcPaused:
    """The cyclic garbage collector held off while a page's drawings are built. A dense sheet makes millions of tuples,
    Points and dicts, none of them in cycles; every few thousand the collector walked them all again (18 full
    collections, 30% of a 186k-path parse). Nested and concurrent parses share one pause; the last out restores it."""

    def __enter__(self):
        with _GC_PAUSE_LOCK:
            if _GC_PAUSE['depth'] == 0:
                _GC_PAUSE['was_enabled'] = gc.isenabled()
                gc.disable()
            _GC_PAUSE['depth'] += 1

    def __exit__(self, *exc):
        with _GC_PAUSE_LOCK:
            _GC_PAUSE['depth'] -= 1
            if _GC_PAUSE['depth'] == 0 and _GC_PAUSE['was_enabled']:
                gc.enable()


def _drawings(page, extended, styles=True):
    with _GcPaused():
        return _drawings_built(page, extended, styles)


def _drawings_built(page, extended, styles=True):
    if page.spec.get('/Annots'):
        # Flatten only a disposable native copy; text/SHX annotations on the
        # original page remain readable and the customer's PDF is untouched.
        with pdfium.PdfDocument(page.parent.data) as disposable:
            native = disposable[page.number]
            try:
                R.FPDFPage_Flatten(native.raw, R.FLAT_NORMALDISPLAY)
            finally:
                native.close()
            native = disposable[page.number]
            try:
                raw = _read_paths(native, tuple(page.to_unrotated), with_styles=styles)
            finally:
                native.close()
    else:
        raw = _read_paths(page.native, tuple(page.to_unrotated), with_styles=styles)
    rows = []
    if raw is not None:
        ux, uy, sx, sy = [raw[k] for k in ('ux','uy','sx','sy')]
        for idx in raw['kept']:
            stroke, fill, width, kinds, closes, at, n = raw['figs'][idx]
            pts, shown = list(zip(ux[at:at+n],uy[at:at+n])), list(zip(sx[at:at+n],sy[at:at+n]))    # read, never changed
            items = _pieces(pts, shown, kinds, closes, stroke and not fill)
            rows.append({'type': 'fs' if stroke and fill else 's' if stroke else 'f',
                         'items': _drawing_items(items), 'width': width if stroke else None,
                         'rect': Rect(raw['rects'][idx]), 'closePath': False if stroke else None,
                         '_parts': (pts, shown, kinds, list(closes)),**raw['styles'][idx]})
    try:
        events = _path_events(page, include_annots=True, paints_only=not extended)
    except LimitReachedError:
        # pypdf's token budget per content stream ran out (a stream of inline images and millions of operators): no layer
        # facts for the page, as when the paint counts disagree, rather than no drawings at all.
        events = []
    paints = [e for e in events if e['kind'] == 'paint']
    # PDFium retains OFF-layer objects in its object tree on some exports.
    alignment = len(paints) == len(rows)
    if not alignment:
        visible = [e for e in paints if e['visible']]
        if len(visible) == len(rows):
            paints, alignment = visible, True
    if alignment:
        for row, event in zip(rows, paints):
            # A rectangle's close is represented by the rectangle item itself.
            row['closePath'] = False if 's' in row['type'] else None
            row['_event'] = event
            original = event['items']
            explicit = event.get('explicit', [])
            if 'loop' in event:                 # the paint-only walk: whether the path's last line came back to its first point
                if event['loop'] is not None:
                    explicit = [*explicit, event['loop']]
            elif original and original[0][0] == 'l' and original[-1][0] == 'l' and original[-1][2] == original[0][1]:
                explicit = [*explicit, original[0][1]]
            if explicit:
                pts, shown, kinds, closes = row['_parts']
                closes = [close and not any(abs(Point(p)-start)<.001 for start in explicit)
                          for p, close in zip(shown, closes)]
                row['items'] = _drawing_items(_pieces(pts, shown, kinds, closes, row['type']=='s'))
                row['closePath'] = False if 's' in row['type'] else None
                if row['type'] == 'fs':
                    stroke_items = _drawing_items(_pieces(pts, shown, kinds, closes, True))
                    if _summary(stroke_items) != _summary(row['items']):
                        row['_split_stroke'] = stroke_items
    out, iterator = [], iter(rows)
    if extended and tuple(page.spec.mediabox) != tuple(page.spec.cropbox):
        r = page.unrotated
        out.append({'type':'clip','items':[('re',Rect(r),1)],'width':None,'closePath':False})
    if alignment:
        all_native = len(rows) == len([e for e in events if e['kind']=='paint'])
        for event in events:
            if event['kind'] == 'paint':
                row = next(iterator) if all_native or event['visible'] else None
                if row is not None and event['visible']:
                    if event.get('pattern'):
                        # MuPDF sends patterned fills to its image/shading
                        # device; they are not wall paths in get_drawings.
                        if row['type'] == 'f':
                            if extended:
                                out.append(dict(row,type='clip',width=None,closePath=False))
                            continue
                        if row['type'] == 'fs':
                            row['type'] = 's'
                            row['items'] = _drawing_items(_pieces(*row['_parts'], True))
                    out.append(row)
            elif extended and event['visible']:
                if event['kind'] == 'group':
                    out.append({'type':'group','items':None,'width':None,'closePath':None})
                else:
                    out.append({'type':'clip','items':_clip_items(event['items'],event['closed']),'width':None,'closePath':False})
    else:
        out.extend(rows)
    expanded = []
    for row in out:
        stroke_items = row.pop('_split_stroke', None)
        row.pop('_parts', None)
        if stroke_items is not None:
            filled = dict(row, type='f', width=None, closePath=False,color=None,stroke_opacity=None,lineCap=None,lineJoin=None)
            expanded.append(filled)
            row.update(type='s', items=stroke_items, closePath=False,fill=None,fill_opacity=None)
        expanded.append(row)
    # MuPDF coalesces consecutive identical fill and stroke paths.
    merged = []
    for row in expanded:
        if merged and row['type']=='s' and merged[-1]['type']=='f' and _summary(row['items']) == _summary(merged[-1]['items']):
            previous = merged[-1]
            previous.update(type='fs',width=row['width'],closePath=row['closePath'],color=row.get('color'),stroke_opacity=row.get('stroke_opacity'),lineCap=row.get('lineCap'),lineJoin=row.get('lineJoin'))
        else:
            merged.append(row)
    for row in merged:
        row.pop('_event', None)
    return merged if styles else [{k: row.get(k) for k in ('type','items','width','closePath')} for row in merged]


def drawings(page):
    return page.get_drawings(extended=True, styles=False)


def drawing_layers(page, drawing_list):
    events = [(e['kind'], e['layer']) for e in _path_events(page) if e['visible']]
    kinds = ['clip' if d.get('type')=='clip' else 'paint' for d in drawing_list if d.get('type')!='group']
    if len(events) != len(kinds) or any(a[0] != b for a,b in zip(events,kinds)):
        return None
    it = iter(events)
    return [None if d.get('type')=='group' else next(it)[1] for d in drawing_list]


def _inverse(m):
    return tuple(~Matrix(*m))



def _content_images(page, stream, resources, outer=IDENTITY, depth=0, scopes=None):
    if depth > 8:
        raise ValueError('runaway image structure')
    resources = _resolved(resources)
    ctm, saved, images = outer, [], []
    scopes = list(scopes or [])
    for args, op in _structural_operations(stream, page.parent.reader):
        if op == b'q':
            saved.append(ctm)
        elif op == b'Q' and saved:
            ctm = saved.pop()
        elif op == b'cm':
            ctm = tuple(_float32(v) for v in _mul(tuple(map(float,args)),ctm))
        elif op == b'BDC':
            if str(args[0])=='/OC':
                value=args[1]
                if str(value).startswith('/'):
                    value=_resolved(resources.get('/Properties',{})).get(value)
                scopes.append(_oc_scope(page.parent,value))
            else:
                scopes.append(None)
        elif op == b'BMC':
            scopes.append(None)
        elif op == b'EMC' and scopes:
            scopes.pop()
        elif op == b'Do':
            obj = _resolved(_resolved(resources.get('/XObject',{})).get(args[0]))
            if not isinstance(obj,dict):
                continue
            if obj.get('/Subtype') == '/Image' and all(s is None or s[1] for s in scopes):
                images.append({'bbox':tuple(Rect(0,0,1,1)*Matrix(*ctm)*page.to_unrotated)})
            elif obj.get('/Subtype') == '/Form':
                transform = _mul(tuple(obj.get('/Matrix',IDENTITY)),ctm)
                inner = [*scopes, _oc_scope(page.parent,obj['/OC'])] if '/OC' in obj else scopes
                images.extend(_content_images(page,obj,obj.get('/Resources',resources),transform,depth+1,inner))
        elif op == b'INLINE IMAGE' and all(s is None or s[1] for s in scopes):
            images.append({'bbox':tuple(Rect(0,0,1,1)*Matrix(*ctm)*page.to_unrotated)})
    return images


def placed_image_area(page):
    """Total page area (pt², overlaps counted twice) covered by PLACED raster images: image objects,
    in form XObjects too. Read from PDFium's object list alone, so it costs microseconds where
    get_image_info() decodes every vector path in Python first (2-4 s on a dense 36x24 CAD sheet,
    ~5 minutes over a 36-page set in the title read). None off the pdfium engine."""
    page = adapt_page(page)
    if page.parent.engine != 'pdfium' or page.native is None:
        return None
    area = 0.0
    for _obj, m in _walk_objects(page.native, (R.FPDF_PAGEOBJ_IMAGE,)):
        # an image fills its unit square; the matrix maps it onto the page
        area += (abs(m[0]) + abs(m[2])) * (abs(m[1]) + abs(m[3]))
    return area


def _image_info(page):
    images = _content_images(page,page.spec.get('/Contents'),page.spec.get('/Resources',{}))
    for event in _path_events(page,include_annots=True):
        pattern = event.get('pattern')
        if not pattern or event['kind'] != 'paint' or not event['visible']:
            continue
        if pattern.get('/PatternType') == 1:
            transform = _mul(tuple(pattern.get('/Matrix',IDENTITY)), event['ctm'])
            images.extend(_content_images(page,pattern,pattern.get('/Resources',{}),transform))
        elif pattern.get('/PatternType') == 2:
            points = []
            for item in event['items']:
                if item[0]=='re':
                    points.extend([item[1].tl,item[1].br])
                elif item[0] in ('l','c'):
                    points.extend(item[1:])
            if points:
                clipped = Rect(min(p.x for p in points),min(p.y for p in points),max(p.x for p in points),max(p.y for p in points)) & event['clip_box']
                box = (math.floor(clipped.x0),math.floor(clipped.y0), math.ceil(clipped.x1),math.ceil(clipped.y1))
                if box[0] < box[2] and box[1] < box[3]:
                    images.append({'bbox':box})
    return images



def _clip_items(items, closed):
    if len(items)==4 and all(item[0]=='l' for item in items):
        if items[-1][2] == items[0][1] and all(a[2]==b[1] for a,b in zip(items,items[1:])):
            return [('qu',Quad([items[0][1],items[2][2],items[1][2],items[0][2]]))]
    if len(items)==3 and closed and all(item[0]=='l' for item in items):
        corners=[items[0][1],*[item[2] for item in items]]
        a,b,c,d=corners
        if a.y==b.y and b.x==c.x and c.y==d.y and d.x==a.x:
            return [('re',Rect(min(p.x for p in corners),min(p.y for p in corners),max(p.x for p in corners),max(p.y for p in corners)),
                     1 if (b.x-a.x)*(c.y-b.y)<0 else -1)]
    return items


class WriterDocument(Document):
    """A page-copy/overlay writer; no PDF library objects leave this boundary."""
    def __init__(self, engine=None):
        from pypdf import PdfWriter
        self.engine = engine or engine_name()
        if self.engine not in {'pdfium','pymupdf','shadow'}:
            raise ValueError('OTP_PDF_ENGINE must be pdfium, pymupdf or shadow')
        self.closed, self.pages, self.native, self.legacy = False, {}, None, None
        self.source, self.data = None, b''
        self._is_writer, self._dirty_native = True, True
        self._write_events=[]
        _NATIVE_LOCK.acquire()
        self._lock_owner = threading.current_thread()
        try:
            self._editing = PdfWriter() if self.engine=='pdfium' else None
            self.reader = self._editing
            if self.engine != 'pdfium':
                import fitz
                self.legacy = fitz.open()
        except BaseException:
            self.close()
            raise

    def __len__(self):
        return len(self.reader.pages) if self._editing is not None else self.legacy.page_count

    def add_ocg(self, name, on=True):
        key=add_optional_content(self,name,on)
        _record_write(self,'group',name,on,key)
        return key

    def get_ocgs(self):
        return self.legacy.get_ocgs() if self.engine!='pdfium' else _oc_groups(self)

    def _sync_legacy(self):
        self.reader = PdfReader(io.BytesIO(self.legacy.tobytes()))
        for number,page in self.pages.items():
            page.spec = self.reader.pages[number]
            page.legacy = self.legacy[number]

    def new_page(self, width=595, height=842):
        _record_write(self,'new_page',{'width':width,'height':height})
        if self._editing is not None:
            self._editing.add_blank_page(width=width,height=height)
            self._dirty_native = True
        else:
            self.legacy.new_page(width=width,height=height)
            self._sync_legacy()
        return self[len(self)-1]

    def insert_pdf(self, source, from_page=0, to_page=None):
        to_page = len(source)-1 if to_page is None else to_page
        if self.engine=='shadow':
            _record_write(self,'insert_pdf',source.tobytes(),{'from_page':from_page,'to_page':to_page})
        if self._editing is None:
            self.legacy.insert_pdf(source.legacy,from_page=from_page,to_page=to_page)
            self._sync_legacy()
        else:
            for number in range(from_page,to_page+1):
                self._editing.add_page(source[number].spec)
            self._dirty_native = True

    def _flush(self):
        for page in list(self.pages.values()):
            if getattr(page,'_overlay',None) is not None:
                page._overlay.finish(refresh=False)

    def _refresh(self):
        if self.engine != 'pdfium':
            return
        self._flush()
        output = io.BytesIO()
        self._editing.write(output)
        self.data = output.getvalue()
        for page in self.pages.values():
            if page._native is not None:
                page._native.close()
        if self.native is not None:
            self.native.close()
        self.native = pdfium.PdfDocument(self.data)
        for page in self.pages.values():
            page.native = self.native[page.number]
            page._reading = None
            page.base14_safe=_standard_base14_fonts(page.spec)
            for key in ('_events','_appearance_events','_paint_events'):
                page.__dict__.pop(key,None)
        self._dirty_native = False

    def tobytes(self, **kwargs):
        if self.engine != 'pdfium':
            data=self.legacy.tobytes(**kwargs)
            if self.engine=='shadow':
                _queue_shadow_writer(self,data)
            return data
        self._flush()
        if kwargs.get('deflate'):
            for page in self._editing.pages:
                if getattr(page,'_otp_fast_merged',False):
                    _deflate_plain_streams(page,self._editing)   # its streams are not re-read; only a plain one is compressed
                else:
                    page.compress_content_streams()
        output = io.BytesIO()
        self._editing.write(output)
        return output.getvalue()

    def save(self, path, **kwargs):
        Path(path).write_bytes(self.tobytes(**kwargs))


def new_pdf(*, engine=None):
    return WriterDocument(engine=engine)


def open(source=None, *, stream=None, filetype='pdf', engine=None):
    if source is None and stream is None:
        return new_pdf(engine=engine)
    data = stream if stream is not None else source
    if filetype=='svg':
        data = svg_to_pdf(data,engine=engine)
    elif filetype!='pdf':
        raise ValueError('unsupported PDF input type')
    return open_pdf(data,engine=engine)


def _draw_direct(page, name, *args, **kwargs):
    if page.parent.engine!='pdfium':
        _record_write(page.parent,'page',page.number,name,_legacy_values(args),_legacy_values(kwargs))
        return getattr(page.legacy,name)(*_legacy_values(args),**_legacy_values(kwargs))
    shape = page.new_shape()
    getattr(shape,name)(*args)
    kwargs.setdefault('closePath',name not in ('draw_line','draw_polyline'))
    shape.finish(**kwargs)
    shape.commit()


def _insert_image(page, rect, stream=None, pixmap=None, filename=None, rotate=0, keep_proportion=True, **kwargs):
    if page.parent.engine!='pdfium':
        if isinstance(pixmap,PixelImage):
            stream,pixmap=pixmap.tobytes(),None
        raw=stream if stream is not None else Path(filename).read_bytes() if filename else pixmap.tobytes('png')
        _record_write(page.parent,'page',page.number,'insert_image',(tuple(rect),),{'stream':raw,'rotate':rotate,'keep_proportion':keep_proportion,**kwargs})
        return page.legacy.insert_image(tuple(rect),stream=stream,pixmap=pixmap,filename=filename,
                                        rotate=rotate,keep_proportion=keep_proportion,**kwargs)
    from reportlab.lib.utils import ImageReader
    raw = stream if stream is not None else Path(filename).read_bytes() if filename else pixmap.tobytes()
    image = Image.open(io.BytesIO(raw))
    try:
        image.load()
        # Rotate source pixels to match insert_image's counterrotation.
        if rotate:
            image = image.rotate(rotate,expand=True)
        target = Rect(rect)
        if keep_proportion:
            factor=min(target.width/image.width,target.height/image.height)
            w,h=image.width*factor,image.height*factor
            target=Rect(target.x0+(target.width-w)/2,target.y0+(target.height-h)/2,
                        target.x0+(target.width+w)/2,target.y0+(target.height+h)/2)
        canvas = _overlay(page).canvas
        canvas.saveState()
        box=target*~_drawing_transform(page)
        canvas.translate(box.x0,box.y0)
        canvas.drawImage(ImageReader(image),0,0,width=box.width,height=box.height,mask='auto')
        canvas.restoreState()
        page.parent._dirty_native=True
    finally:
        image.close()


def _show_pdf_page(page, rect, source, number=0, clip=None, keep_proportion=True, **kwargs):
    if page.parent.engine!='pdfium':
        _record_write(page.parent,'inset',page.number,tuple(rect),source.tobytes(),number,{'clip':tuple(clip) if clip is not None else None,'keep_proportion':keep_proportion,**kwargs})
        import fitz
        return page.legacy.show_pdf_page(fitz.Rect(tuple(rect)),source.legacy,number,
                                         clip=fitz.Rect(tuple(clip)) if clip is not None else None,
                                         keep_proportion=keep_proportion,**kwargs)
    from pypdf import Transformation
    from pypdf.generic import RectangleObject
    if getattr(page,'_overlay',None) is not None:
        page._overlay.finish(refresh=False)
    original=source[number]
    visual=original.to_unrotated*original.rotation_matrix
    crop=original.rect if clip is None else original.rect & Rect(clip)
    target=Rect(rect)
    if crop.is_empty or target.is_empty:
        return
    sx,sy=target.width/crop.width,target.height/crop.height
    if keep_proportion:
        sx=sy=min(sx,sy)
    placement=Matrix(sx,0,0,sy,target.x0+(target.width-crop.width*sx)/2-crop.x0*sx,
                     target.y0+(target.height-crop.height*sy)/2-crop.y0*sy)
    to_pdf=~page.to_unrotated
    matrix=visual*placement*to_pdf
    copied=original.spec.clone(page.parent._editing,force_duplicate=True)
    copied.cropbox=RectangleObject(tuple(crop*~visual))
    page.spec.merge_transformed_page(copied,Transformation(tuple(matrix)))
    page.parent._dirty_native=True


def _insert_textbox(page, rect, value, fontsize=11, align=0, fontname='helv', color=(0,0,0), **kwargs):
    if page.parent.engine!='pdfium':
        _record_write(page.parent,'page',page.number,'insert_textbox',(tuple(rect),value),{'fontsize':fontsize,'align':align,'fontname':fontname,'color':color,**kwargs})
        return page.legacy.insert_textbox(tuple(rect),value,fontsize=fontsize,align=align,
                                         fontname=fontname,color=color,**kwargs)
    box=Rect(rect)
    font={'helv':'Helvetica','hebo':'Helvetica-Bold'}.get(fontname,fontname)
    asc,desc=_BASE14_BOXES.get(font,(1.075,-.299))
    leading=(asc-desc)*fontsize*kwargs.get('lineheight',1)
    lines=[]
    for paragraph in str(value).split('\n'):
        current=''
        for word in paragraph.split():
            trial=(current+' '+word).strip()
            if current and string_width(trial,fontsize,font)>box.width:
                lines.append(current);current=word
            else:
                current=trial
        lines.append(current)
    spare=box.height-(asc*fontsize+leading*(len(lines)-1)-desc*fontsize)
    if spare<0:
        return spare
    for i,line in enumerate(lines):
        width=string_width(line,fontsize,font)
        x=box.x0+(box.width-width)/2 if align==1 else box.x1-width if align==2 else box.x0
        _insert_text(page,(x,box.y0+asc*fontsize+leading*i),line,fontsize=fontsize,fontname=fontname,color=color,**kwargs)
    return spare


def svg_to_pdf(data, *, engine=None):
    engine=engine or engine_name()
    if engine!='pdfium':
        import fitz
        with fitz.open(stream=data,filetype='svg') as doc:
            return doc.convert_to_pdf()
    import base64
    import xml.etree.ElementTree as ET
    from weasyprint import HTML
    root=ET.fromstring(data)
    viewbox=root.get('viewBox','0 0 600 100').replace(',',' ').split()
    width,height=map(float,viewbox[2:])
    uri='data:image/svg+xml;base64,'+base64.b64encode(data).decode()
    return html_bytes_to_pdf(f'<style>@page{{size:{width}pt {height}pt;margin:0}}body{{margin:0}}img{{width:100%;height:100%}}</style><img src="{uri}">')


def _legacy_blend(page, mode):
    doc=page.parent
    xref=doc.get_new_xref()
    doc.update_object(xref,f'<< /Type /ExtGState /BM /{mode} >>')
    name=f'AnnotationMultiply{xref}'
    owner,prefix=page.xref,[]
    for part in ('Resources','ExtGState'):
        prefix.append(part)
        kind,value=doc.xref_get_key(owner,'/'.join(prefix))
        if kind=='xref':
            owner,prefix=int(value.split()[0]),[]
        elif kind=='null':
            doc.xref_set_key(owner,'/'.join(prefix),'<< >>')
    doc.xref_set_key(owner,'/'.join(prefix+[name]),f'{xref} 0 R')
    stream=page.get_contents()[-1]
    doc.update_stream(stream,f'q /{name} gs\n'.encode()+doc.xref_stream(stream)+b'\nQ')


def image_to_pdf(data, plausible_dpi):
    with Image.open(io.BytesIO(data)) as image:
        dpi=image.info.get('dpi',(96,96))
        if image.format=='TIFF' and image.tag_v2.get(296,1)==1:
            dpi=(96,96)
        w=image.width/plausible_dpi(int(round(dpi[0])))*72
        h=image.height/plausible_dpi(int(round(dpi[1])))*72
    with new_pdf() as doc:
        doc.new_page(width=w,height=h).insert_image(Rect(0,0,w,h),stream=data)
        return doc.tobytes()


class _LegacyPageProxy:
    """Compatibility for older in-memory fixtures until PDF-5 ports them."""
    def __init__(self,page):
        self.legacy=page

    def new_shape(self):
        return _LegacyShape(self.legacy.new_shape())

    def __getattr__(self,name):
        value=getattr(self.legacy,name)
        if name in ('rect',):
            return Rect(value)
        if name in ('rotation_matrix','derotation_matrix'):
            return Matrix(*value)
        if callable(value):
            return lambda *args,**kwargs:value(*_legacy_values(args),**_legacy_values(kwargs))
        return value


def adapt_page(page):
    return page if isinstance(page,Page) else _LegacyPageProxy(page)


# pypdf operations stay in the existing timeout-killed worker.
def _op_pdf_page_count(job: dict) -> dict:
    from pypdf import PdfReader

    # Accept either a file path or an in-memory base64 PDF (the extraction path holds
    # uploaded PDFs as b64, not paths — the page-count triage trigger counts those).
    if job.get("b64"):
        import base64, io
        rdr = PdfReader(io.BytesIO(base64.b64decode(job["b64"])), strict=False)
    else:
        rdr = PdfReader(job["path"], strict=False)
    return {"n": len(rdr.pages)}




def _op_pdf_curate(job: dict, page_is_flooring) -> dict:
    """Keep only Division-9-relevant pages (when a text layer exists), skipping
    pages whose text hash is in ``seen`` (a COMBINED set duplicating the ARCH
    set). Returns keep_all, or the curated b64 + the hashes it claimed."""
    import pypdf

    seen = set(job.get("seen") or [])
    reader = pypdf.PdfReader(io.BytesIO(base64.standard_b64decode(job["b64"])))
    n = len(reader.pages)
    texts: list[str] = []
    has_text = False
    for pg in reader.pages:
        try:
            t = pg.extract_text() or ""
            # pypdf can emit lone surrogates for some CID/embedded fonts; strip
            # them so downstream .encode("utf-8") (hashing) doesn't blow up.
            t = t.encode("utf-8", "ignore").decode("utf-8")
        except Exception:  # noqa: BLE001
            t = ""
        texts.append(t)
        if len(t.strip()) > 40:
            has_text = True
    if not has_text:
        return {"keep_all": True, "total": n}  # scanned / no text layer — can't triage
    selected: list[int] = []
    hashes: list[str] = []
    for i, t in enumerate(texts):
        if not page_is_flooring(t):
            continue
        h = hashlib.sha1(re.sub(r"\s+", "", t.lower()).encode(), usedforsecurity=False).hexdigest()
        if h in seen:
            continue  # same sheet already taken from another file
        seen.add(h)
        hashes.append(h)
        selected.append(i)
    if not selected:
        return {"keep_all": False, "pdf_b64": None, "total": n, "selected": 0,
                "selected_indices": [], "hashes": hashes}
    w = pypdf.PdfWriter()
    for i in selected:
        w.add_page(reader.pages[i])
    buf = io.BytesIO()
    w.write(buf)
    return {"keep_all": False, "pdf_b64": base64.standard_b64encode(buf.getvalue()).decode(),
            "total": n, "selected": len(selected), "selected_indices": selected, "hashes": hashes}


def _op_pdf_subset(job: dict) -> dict:
    """Build a curated PDF from an explicit list of 0-indexed pages (order preserved,
    out-of-range dropped). Used by the scan-triage lane: a vision model picks the
    Division-9 pages of an image-only plan, and this assembles just those pages."""
    import pypdf

    reader = pypdf.PdfReader(io.BytesIO(base64.standard_b64decode(job["b64"])))
    n = len(reader.pages)
    pages = [i for i in job.get("pages", []) if isinstance(i, int) and 0 <= i < n]
    if not pages:
        return {"pdf_b64": None, "total": n, "selected": 0}
    w = pypdf.PdfWriter()
    for i in pages:
        w.add_page(reader.pages[i])
    buf = io.BytesIO()
    w.write(buf)
    return {"pdf_b64": base64.standard_b64encode(buf.getvalue()).decode(),
            "total": n, "selected": len(pages)}


def _op_pdf_split(job: dict) -> dict:
    """Page-split one PDF so each chunk fits the request cap AND a page-count cap.
    Logic moved from pipeline._split_pdf; `max_pages` added so a dense finish INDEX
    (small bytes, many pages) is split too — a whole 34-page hotel index in ONE
    extraction call comes back empty (overwhelm/truncation); ~15-page chunks each
    extract cleanly. max_pages<=0 disables the page cap (byte-only, old behavior)."""
    import pypdf

    name, max_b64 = job["name"], int(job["max_b64"])
    max_pages = int(job.get("max_pages", 0) or 0)
    reader = pypdf.PdfReader(io.BytesIO(base64.standard_b64decode(job["b64"])))
    n = len(reader.pages)
    if n <= 1:
        return {"parts": [{"name": name, "b64": job["b64"], "pages": n}]}
    per = max(1, int(n * (max_b64 / max(1, len(job["b64"]))) * 0.7))
    if max_pages > 0:
        per = min(per, max_pages)
    parts: list[dict] = []
    start = 0
    while start < n:
        end = min(start + per, n)
        w = pypdf.PdfWriter()
        for pg in reader.pages[start:end]:
            w.add_page(pg)
        buf = io.BytesIO()
        w.write(buf)
        b64 = base64.standard_b64encode(buf.getvalue()).decode()
        if len(b64) > max_b64 and end - start > 1:
            per = max(1, (end - start) // 2)
            continue
        parts.append({"name": f"{name} (p{start + 1}-{end})", "b64": b64, "pages": end - start})
        start = end
    return {"parts": parts}


def _op_pdf_text_blob(job: dict) -> dict:
    """Whole-document text layer for the sanity product check. Raw text out;
    the caller normalizes."""
    import pypdf

    reader = pypdf.PdfReader(io.BytesIO(base64.standard_b64decode(job["b64"])))
    parts: list[str] = []
    for pg in reader.pages:
        try:
            parts.append(pg.extract_text() or "")
        except Exception:  # noqa: BLE001
            continue
    return {"text": " ".join(parts)}




def raw_text_pages(path, limit=None):
    if _is_plan_source(path):
        _require_plan_reading()
    reader=PdfReader(str(path))
    pages=reader.pages if limit is None else reader.pages[:limit]
    return [page.extract_text() or "" for page in pages]


def asset_fetcher():
    from urllib.parse import urlsplit
    from weasyprint import URLFetcher
    class DataOnlyFetcher(URLFetcher):
        def fetch(self,url,*args,**kwargs):
            if urlsplit(url).scheme.lower()!='data':
                raise ValueError('PDF assets must use data: URIs')
            return super().fetch(url,*args,**kwargs)
        __call__=fetch
    return DataOnlyFetcher()


def html_bytes_to_pdf(text, output=None):
    from weasyprint import HTML
    return HTML(string=text,url_fetcher=asset_fetcher()).write_pdf(output)



def _drawing_transform(page):
    # Legacy shape coordinates and style metrics use different units. A
    # rotated page's API matrix also drops CropBox origins and /UserUnit.
    # Preserve those observed quirks so downloaded overlays do not move.
    return Matrix(1,0,0,-1,0,page.box.height) if page.rotation else page.to_unrotated



def _deflate_plain_streams(spec, writer) -> None:
    """Compress the page's content streams that carry no filter (the others are already compressed) without parsing them."""
    from pypdf.generic import ArrayObject, NameObject
    contents = spec.get('/Contents')
    contents = contents.get_object() if contents is not None else None
    if not isinstance(contents, ArrayObject):
        return
    for index, ref in enumerate(contents):
        stream = ref.get_object() if hasattr(ref, 'get_object') else ref
        if hasattr(stream, 'flate_encode') and '/Filter' not in stream and hasattr(ref, 'idnum'):
            writer._replace_object(ref, stream.flate_encode())


def _fast_merge(page, overlay) -> bool:
    """Lay the overlay over the page the way ``merge_transformed_page(overlay, identity)`` plus ``_remove_overlay_clip`` do,
    without reading the page's own content: the original streams stay as they are, wrapped in q ... Q by two tiny streams, and
    the overlay (small) follows. pypdf's merge parsed every operator of every page twice and re-encoded the content (a
    105-sheet marked set: 13.7 s, of which this was most). Returns False, having changed nothing, when it cannot; the caller
    then runs the pypdf merge as before."""
    try:
        from pypdf import PageObject
        from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject
        from pypdf.constants import Resources
        spec = page.spec
        writer = page.parent._editing
        if writer is None or getattr(spec, 'indirect_reference', None) is None:
            return False
        resources = spec.get('/Resources')
        resources = resources.get_object() if resources is not None else None
        if not isinstance(resources, DictionaryObject):
            return False
        over_resources = overlay.get('/Resources')
        over_resources = over_resources.get_object() if over_resources is not None else DictionaryObject()
        contents = spec.get('/Contents')
        contents = contents.get_object() if contents is not None else None
        if contents is None:
            parts = []
        elif isinstance(contents, ArrayObject):
            parts = list(contents)
        else:
            parts = [spec.raw_get('/Contents')]
        if any(not hasattr(part, 'idnum') for part in parts):
            return False   # direct stream objects in the array: leave to pypdf
        over_content = overlay.get_contents()
        # work on copies; nothing on the page changes until everything has worked
        merged = DictionaryObject({NameObject(key): value for key, value in resources.items()})
        rename = {}
        for kind in (Resources.EXT_G_STATE, Resources.COLOR_SPACE, Resources.PATTERN, Resources.SHADING, Resources.XOBJECT,
                     Resources.FONT, Resources.PROPERTIES):
            if kind in over_resources:
                if kind in merged:
                    merged[NameObject(kind)] = DictionaryObject({NameObject(k): v for k, v in merged[kind].get_object().items()})
                else:
                    merged[NameObject(kind)] = DictionaryObject()
                _, names = spec._merge_resources(merged, over_resources, kind, False)
                rename.update(names)
        if Resources.PROC_SET in over_resources:
            procs = ArrayObject(merged[Resources.PROC_SET].get_object()) if Resources.PROC_SET in merged else ArrayObject()
            for item in over_resources[Resources.PROC_SET]:
                if item not in procs:
                    procs.append(item)
            procs.sort()
            merged[NameObject(Resources.PROC_SET)] = procs
        over_content = PageObject._content_stream_rename(over_content, rename, writer)
        over_content.isolate_graphics_state()
        pieces = []
        for data in (b'q\n',):
            head = DecodedStreamObject(); head.set_data(data); pieces.append(writer._add_object(head))
        pieces.extend(parts)
        tail = DecodedStreamObject(); tail.set_data(b'\n' + b'Q\n' * 32); pieces.append(writer._add_object(tail))   # 32 Q: also pops any q the page left open; a Q with nothing to pop is ignored
        flat = DecodedStreamObject(); flat.set_data(over_content.get_data())   # a plain stream, not pypdf's operator list
        pieces.append(writer._add_object(flat.flate_encode()))
        spec[NameObject('/Resources')] = merged
        spec[NameObject('/Contents')] = ArrayObject(pieces)
        spec._content_stream_images = None
        spec._otp_fast_merged = True
        return True
    except Exception:   # noqa: BLE001 - any surprise: the pypdf merge does it, as before
        if os.environ.get('OTP_DEBUG_FASTMERGE'):
            raise
        return False


def _remove_overlay_clip(page,overlay):
    """Remove only pypdf's synthetic full-overlay clip; source clips stay intact.

    The merge leaves /Contents as [source, overlay], so only the overlay's own stream is parsed: a
    dense CAD sheet (a plumbing plan) runs past pypdf's per-stream parsing budget, and parsing the
    whole page to find a clip in its last few operators crashed the marked-set export with a 500.
    """
    from pypdf.errors import LimitReachedError
    from pypdf.generic import ArrayObject
    target=[float(v) for v in overlay.cropbox]
    rectangle=[target[0],target[1],target[2]-target[0],target[3]-target[1]]

    def without_clip(ops):
        for i in range(len(ops)-3,-1,-1):
            if ops[i][1]==b're' and ops[i+1][1]==b'W' and ops[i+2][1]==b'n' and i>=2 and ops[i-1][1]==b'cm' and ops[i-2][1]==b'q':
                if [float(v) for v in ops[i][0]]==rectangle:
                    return ops[:i]+ops[i+3:]
        return None

    writer=page.parent._editing
    parts=page.spec.get('/Contents')
    parts=parts.get_object() if parts is not None else None
    if isinstance(parts,ArrayObject) and len(parts)>1:
        tail=ContentStream(parts[-1].get_object(),writer)
        kept=without_clip(tail.operations)
        if kept is not None:
            tail.operations=kept
            parts[-1]=writer._add_object(tail)
            return
    contents=page.spec.get_contents()
    try:
        kept=without_clip(contents.operations)
    except LimitReachedError:
        # a single huge stream: the overlay keeps pypdf's page-box clip (it draws inside the page anyway)
        return
    if kept is None:
        raise ValueError('pypdf overlay clip structure changed')
    contents.operations=kept
    page.spec.replace_contents(contents)


def add_optional_content(doc, name, on=True):
    if doc.engine!='pdfium':
        return doc.legacy.add_ocg(name,on=on)
    from pypdf.generic import DictionaryObject, NameObject, TextStringObject, ArrayObject
    writer=doc._editing
    group=writer._add_object(DictionaryObject({NameObject('/Type'):NameObject('/OCG'),NameObject('/Name'):TextStringObject(name)}))
    root=writer._root_object
    if '/OCProperties' not in root:
        root[NameObject('/OCProperties')]=DictionaryObject({NameObject('/OCGs'):ArrayObject(),NameObject('/D'):DictionaryObject({NameObject('/Order'):ArrayObject(),NameObject('/ON'):ArrayObject(),NameObject('/OFF'):ArrayObject()})})
    props=_resolved(root['/OCProperties']);config=_resolved(props['/D'])
    props['/OCGs'].append(group);config['/Order'].append(group)
    config['/ON' if on else '/OFF'].append(group)
    doc.__dict__.pop('_oc_group_cache',None)
    doc._dirty_native=True
    return group.idnum


def _begin_optional_mark(page, canvas, key):
    if not key:
        return False
    from pypdf.generic import IndirectObject
    doc=page.parent
    group=IndirectObject(int(key),0,doc._editing)
    name=f'Layer{key}'
    _overlay(page).marks[name]=group
    canvas._code.append(f'/OC /{name} BDC')
    return True


def _record_write(doc, kind, *values):
    if getattr(doc,'_is_writer',False) and doc.engine=='shadow':
        doc._write_events.append((kind,*values))


class _RecordedShape:
    def __init__(self,page,shape):
        self.page,self.shape=page,shape
        self.key=len(page.parent._write_events)
        _record_write(page.parent,'shape',page.number,self.key)

    def __getattr__(self,name):
        method=getattr(self.shape,name)
        if name.startswith('draw_') or name in ('finish','commit'):
            def call(*args,**kwargs):
                _record_write(self.page.parent,'shape_call',self.key,name,_legacy_values(args),_legacy_values(kwargs))
                return method(*args,**kwargs)
            return call
        return method


def _queue_shadow_writer(doc, data):
    if not _SHADOW_SLOTS.acquire(blocking=False):
        _note_dropped(SimpleNamespace(number=0),'writer')
        return
    try:
        _SHADOW_POOL.submit(_shadow_writer_compare,list(doc._write_events),data)
    except BaseException:
        _SHADOW_SLOTS.release()
        raise


def _shadow_writer_compare(events, old_data):
    document_id=hashlib.sha256(old_data).hexdigest()[:16]
    sources,shapes,groups=[],{},{}
    try:
        with new_pdf(engine='pdfium') as out:
            for event in events:
                kind,*values=event
                if kind=='new_page':
                    out.new_page(**values[0])
                elif kind=='insert_pdf':
                    source=open_pdf(values[0],engine='pdfium');sources.append(source)
                    out.insert_pdf(source,**values[1])
                elif kind=='group':
                    name,on,old_key=values
                    groups[old_key]=out.add_ocg(name,on=on)
                elif kind=='shape':
                    number,key=values;shapes[key]=out[number].new_shape()
                elif kind=='shape_call':
                    key,method,args,kwargs=values
                    if kwargs.get('oc'):
                        kwargs={**kwargs,'oc':groups[kwargs['oc']]}
                    getattr(shapes[key],method)(*args,**kwargs)
                elif kind=='page':
                    number,method,args,kwargs=values
                    if kwargs.get('oc'):
                        kwargs={**kwargs,'oc':groups[kwargs['oc']]}
                    getattr(out[number],method)(*args,**kwargs)
                elif kind=='inset':
                    number,rect,data,source_number,kwargs=values
                    source=open_pdf(data,engine='pdfium');sources.append(source)
                    out[number].show_pdf_page(rect,source,source_number,**kwargs)
                else:
                    raise ValueError('unknown writer replay operation')
            native_data=out.tobytes()
        with open_pdf(old_data,engine='pdfium') as old,open_pdf(native_data,engine='pdfium') as new:
            if len(old)!=len(new):
                _LOG.warning('PDF shadow difference document_id=%s page=0 tool=writer.page_count legacy_count=%d pdfium_count=%d',document_id,len(old),len(new))
                return
            import numpy as np
            for number in range(len(old)):
                a,b=old[number],new[number]
                if not _agree(_summary((a.rect,text(a))),_summary((b.rect,text(b)))):
                    _LOG.warning('PDF shadow difference document_id=%s page=%d tool=writer.frame_text',document_id,number+1)
                x,y=render(a),render(b)
                if x.size!=y.size:
                    _LOG.warning('PDF shadow difference document_id=%s page=%d tool=writer.render_size',document_id,number+1)
                else:
                    delta=np.abs(np.asarray(x,dtype=np.int16)-np.asarray(y,dtype=np.int16))
                    if float(delta.mean())>2 or float((delta.max(axis=2)>8).mean())>.005:
                        _LOG.warning('PDF shadow difference document_id=%s page=%d tool=writer.render mean_pixel_difference=%.4f',document_id,number+1,float(delta.mean()))
    except Exception as exc:
        _LOG.warning('PDF shadow error document_id=%s page=0 tool=writer error_type=%s',document_id,type(exc).__name__)
    finally:
        for source in reversed(sources):
            source.close()
        _SHADOW_SLOTS.release()


def require_legacy_engine():
    """Temporary baseline preflight; removed with the final dependency cutover."""
    import fitz


def engine_version(engine):
    from importlib.metadata import version
    return version('pymupdf' if engine in ('pymupdf','shadow') else 'pypdfium2')


def optional_content_groups(doc):
    return doc.legacy.get_ocgs() if doc.engine!='pdfium' else _oc_groups(doc)


def _resource_images(page):
    rows=[]
    def walk(resources,depth=0):
        if depth>8:raise ValueError('runaway image resources')
        resources=_resolved(resources)
        for name,ref in _resolved(resources.get('/XObject',{})).items():
            obj=_resolved(ref)
            if obj.get('/Subtype')=='/Image':
                rows.append((getattr(ref,'idnum',0),0,int(obj.get('/Width',0)),int(obj.get('/Height',0)),int(obj.get('/BitsPerComponent',0)),str(obj.get('/ColorSpace','')),name))
            elif obj.get('/Subtype')=='/Form':
                walk(obj.get('/Resources',{}),depth+1)
    walk(page.spec.get('/Resources',{}))
    return rows


def legacy_point(point):
    """Bridge older fixture code that directly draws on a legacy page."""
    import fitz
    return fitz.Point(tuple(point))


from contextlib import contextmanager
@contextmanager
def open_document(path: str | Path):
    try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
    except ImportError: from backend import pdfium_guard  # noqa: F401
    import pypdfium2
    document = pypdfium2.PdfDocument(str(path))
    try:
        yield document
    finally:
        document.close()



def page_words(path: str | Path, page: int = 1, *, ink: bool = False, force_ink: bool = False) -> list:
    if _is_plan_source(path):
        _require_plan_reading()
    try:
        from reading import pdfiumtext
    except ModuleNotFoundError as error:
        if error.name != "reading":
            raise
        from backend.reading import pdfiumtext
    return pdfiumtext.page_words(path, page, ink=ink, force_ink=force_ink)



def page_size(path: str | Path, page: int = 1) -> tuple[float, float]:
    with open_document(path) as doc:
        pg = doc[page - 1]
        try:
            return pg.get_size()
        finally:
            pg.close()



def render_png(path: str | Path, page: int = 1, *, scale: float = 1) -> bytes:
    import io
    import math
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("render scale must be positive and finite")
    with open_document(path) as doc:
        pg = doc[page - 1]
        bitmap = None
        try:
            bitmap = pg.render(scale=scale)
            image = bitmap.to_pil()
            output = io.BytesIO()
            image.save(output, format="PNG")
            return output.getvalue()
        finally:
            if bitmap is not None:
                bitmap.close()
            pg.close()



def _words(raw, m, clip, order, hidden=frozenset(), hidden_chars=frozenset(), source=None, details=None, char_boxes=None, safe_fonts=None, text_clips=None):
    return _native_text._words(raw, m, clip, order, hidden, hidden_chars, source,
        details=details, char_boxes=char_boxes, safe_fonts=safe_fonts, text_clips=text_clips,
        layout={"font_name":_font_name,"boxes":_BASE14_BOXES,"widths":_BASE14_WIDTHS})
