"""Per-sheet reads for electrical_takeoff, cached by source file and read in parallel (2026-10-18).

Live dry run on the test workspace: Set G 140 s, Set R 169 s for one call — too slow for an assistant
turn. Profiled locally on PF: the page vector walk was 48 of 88 s (10 s of each page's 24 s was the placed-image
census, which this reader skips), text reads 7 s (the same page read 28 times through the 800-line window cap), and
matching 25 s. A sheet's linework, words and lines never change for a given file, so each is read once per file
(name, size, mtime) and kept on disk under the project's index folder; the first call reads the sheets in a small
process pool so a job's pages are walked side by side.
"""
from __future__ import annotations

import hashlib
import plan_reading
import logging
import json
import os
import threading
from pathlib import Path

CACHE_VERSION = "2026-10-28-ink-width-rgb-placeholder-key-6-userunit"  # both changes: ink gained width + rgb; placeholder key
_MEMO: dict = {}
_MEMO_MAX = 24
_LOCK = threading.Lock()


def _tag(source_dir: Path, sheet_key: str, kind: str) -> tuple[Path, str]:
    import sheet_image
    fname, page = sheet_image._parse_key(sheet_key)
    p = Path(source_dir) / Path(fname).name
    st = p.stat()
    h = hashlib.sha1(f"{p.name}|{st.st_size}|{st.st_mtime_ns}|{page}|{kind}|{CACHE_VERSION}".encode()).hexdigest()[:24]
    return Path(source_dir).parent / "index" / "electrical", h


def _memo_get(k):
    with _LOCK:
        return _MEMO.get(k)


def _memo_put(k, v):
    with _LOCK:
        if len(_MEMO) >= _MEMO_MAX:
            _MEMO.pop(next(iter(_MEMO)))
        _MEMO[k] = v


def _write(path: Path, data: bytes) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError:
        pass                          # a read-only workspace just reads afresh next time


# ── linework ─────────────────────────────────────────────────────────────────

def _read_ink(source_dir: Path, sheet_key: str) -> dict:
    """The page's linework in canvas px (electrical_symbols' frame), uncached: the fast PDFium reader below, else
    the shared page walk (sheet_image._page_vectors) when the engine is not PDFium or the fast read fails."""
    try:
        return _fast_ink(source_dir, sheet_key)
    except Exception:  # noqa: BLE001 — the shared walk is always right, only slower
        return _walk_ink(source_dir, sheet_key)


def _walk_ink(source_dir: Path, sheet_key: str) -> dict:
    import numpy as np
    import sheet_image
    from electrical_symbols import PX, _fills
    pv = sheet_image._page_vectors(source_dir, sheet_key, include_luminance=True, image_frac=False)
    W, H = float(pv["W"]), float(pv["H"])
    s = np.asarray(pv["segs"], dtype=np.float32).reshape(-1, 4)
    if len(s):
        s[:, (0, 2)] *= W * PX
        s[:, (1, 3)] *= H * PX
    lum = pv.get("lum")
    lum = np.asarray(lum, dtype=np.uint8) if lum is not None and len(lum) == len(s) else None
    flags = np.asarray(pv["flags"], dtype=np.uint8)
    keep = (flags & 2) == 0          # clip-path chords are not ink
    return {"segs": s[keep], "lum": lum[keep] if lum is not None else None, "page_pt": (W, H),
            "flags": flags[keep], "fills": _fills(s, flags, pv), "width": None, "rgb": None}


CURVE_STEPS = 8          # chords per bezier — sheet_image.CURVE_STEPS, the canvas constant


def _fast_ink(source_dir: Path, sheet_key: str) -> dict:
    """Every stroked or filled path's segments straight from PDFium's page objects, vectorised. The shared walk
    (get_drawings) builds a Python drawing per path — 724k of them on PF E201, 22 s — for layer and structure facts
    this reader does not need. Same frame (MuPDF's unrotated page, then the page's rotation), the same 8 chords
    per bezier, the same luminance rule (stroke RGB, a fill-only path's fill RGB, Rec. 709 weights), the same
    flags (1 curve chord, 4 fill-only). Clip paths are not page objects, so none are read. Each segment also
    carries its path's stroke width in points (the object's own width times its matrix scale; 0 for a fill-only
    path) and its colour as 0xRRGGBB (stroke, else fill), for the legend index's hatch and linetype signatures."""
    import ctypes
    import numpy as np
    import pdfdoc
    import sheet_image
    try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
    except ImportError: from backend import pdfium_guard  # noqa: F401
    import pypdfium2.raw as R
    from electrical_symbols import PX
    fname, page_no = sheet_image._parse_key(sheet_key)
    path = Path(source_dir) / Path(fname).name
    if pdfdoc.engine_name() != "pdfium":
        raise RuntimeError("fast reader is PDFium only")
    try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
    except ImportError: from backend import pdfium_guard  # noqa: F401
    import pypdfium2 as pdfium
    doc = pdfdoc.open_pdf(path)
    disposable = native = None
    try:
        page = doc[page_no]
        native = page.native
        if page.spec.get("/Annots"):
            # as the shared walk does: flatten a disposable copy so annotation appearances read as ink, the
            # source untouched
            disposable = pdfium.PdfDocument(page.parent.data)
            flat = disposable[page.number]
            try:
                R.FPDFPage_Flatten(flat.raw, R.FLAT_NORMALDISPLAY)
            finally:
                flat.close()
            native = disposable[page.number]
        W, H = page.rect.width, page.rect.height
        rot = page.rotation
        # PDFium's page objects are in unscaled user space; page.rect (W, H) and every other reader are in /UserUnit-scaled
        # points, so the ink is scaled to match (a UserUnit 2 sheet's ink sat at half size, in the top-left quarter of its page)
        unit = float(getattr(page, "unit", 1.0) or 1.0)
        bx0, by0, bx1, by1 = native.get_bbox()
        mode, stroke = ctypes.c_int(), ctypes.c_int()
        px, py = ctypes.c_float(), ctypes.c_float()
        ch = [ctypes.c_uint() for _ in range(4)]
        count, get_seg = R.FPDFPath_CountSegments, R.FPDFPath_GetPathSegment
        seg_point, seg_type, seg_close = R.FPDFPathSegment_GetPoint, R.FPDFPathSegment_GetType, R.FPDFPathSegment_GetClose
        MOVE, LINE, BEZ = R.FPDF_SEGMENT_MOVETO, R.FPDF_SEGMENT_LINETO, R.FPDF_SEGMENT_BEZIERTO
        segs, flags, lums, widths, rgbs, runs = [], [], [], [], [], []
        sw = ctypes.c_float()
        fill_rings = []
        for obj, (a, b, c, d, e, f) in pdfdoc._walk_objects(native, (R.FPDF_PAGEOBJ_PATH,)):
            R.FPDFPath_GetDrawMode(obj, mode, stroke)
            stroked, filled = stroke.value != 0, mode.value != R.FPDF_FILLMODE_NONE
            if not stroked and not filled:
                continue
            getter = R.FPDFPageObj_GetStrokeColor if stroked else R.FPDFPageObj_GetFillColor
            rgb = (ch[0].value / 255, ch[1].value / 255, ch[2].value / 255) if getter(obj, *ch) else None
            lum = max(0, min(255, int(255 * (rgb[0] * .2126 + rgb[1] * .7152 + rgb[2] * .0722) + .5))) if rgb else 255
            col = (ch[0].value << 16 | ch[1].value << 8 | ch[2].value) if rgb else 0xFFFFFF
            wpt = (float(sw.value) * abs(a * d - b * c) ** 0.5 * unit) if stroked and R.FPDFPageObj_GetStrokeWidth(obj, sw) else 0.0
            n = count(obj)
            xs, ys, kinds, closes = [], [], [], []
            for k in range(n):
                sg = get_seg(obj, k)
                seg_point(sg, px, py)
                xs.append(px.value)
                ys.append(py.value)
                kinds.append(seg_type(sg))
                closes.append(bool(seg_close(sg)))
            if not xs:
                continue
            # object -> page space -> MuPDF's unrotated frame (y down from the box's top); plain floats, the same
            # double arithmetic in the same order as numpy's, without numpy's per-call cost on a few points each
            ux = [a * x + c * y + e - bx0 for x, y in zip(xs, ys)]
            uy = [by1 - (b * x + d * y + f) for x, y in zip(xs, ys)]
            base = 0 if stroked else 4
            start = None
            k = 0
            pts = []
            before = len(segs)
            # a segment whose ends are the same point is dropped here, as the final filter below would drop it: a
            # sheet of 1.7 M dot-like paths built 4.8 M of them to keep 24 k (live 2026-10-29, Office Building p12: 46 s)
            while k < n:
                kind = kinds[k]
                if kind == MOVE:
                    if filled and len(pts) >= 3:
                        fill_rings.append((np.asarray(pts, np.float64), lum, stroked))
                    start = k
                    pts = [(ux[k], uy[k])]
                    k += 1
                    continue
                if start is None:
                    start = k
                    pts = [(ux[k], uy[k])]
                    k += 1
                    continue
                if kind == BEZ and k + 2 < n:
                    p0 = (ux[k - 1], uy[k - 1])
                    t = np.arange(1, CURVE_STEPS + 1) / CURVE_STEPS
                    u = 1 - t
                    qx = u ** 3 * p0[0] + 3 * u * u * t * ux[k] + 3 * u * t * t * ux[k + 1] + t ** 3 * ux[k + 2]
                    qy = u ** 3 * p0[1] + 3 * u * u * t * uy[k] + 3 * u * t * t * uy[k + 1] + t ** 3 * uy[k + 2]
                    prev = p0
                    for q in zip(qx, qy):
                        if prev[0] != q[0] or prev[1] != q[1]:
                            segs.append((prev[0], prev[1], q[0], q[1]))
                            flags.append(base | 1)
                        prev = q
                    pts.append((ux[k + 2], uy[k + 2]))
                    end = k + 2
                    k += 3
                else:
                    if ux[k - 1] != ux[k] or uy[k - 1] != uy[k]:
                        segs.append((ux[k - 1], uy[k - 1], ux[k], uy[k]))
                        flags.append(base)
                    pts.append((ux[k], uy[k]))
                    end = k
                    k += 1
                if closes[end] and (ux[end], uy[end]) != (ux[start], uy[start]):
                    segs.append((ux[end], uy[end], ux[start], uy[start]))
                    flags.append(base)
            if len(segs) > before:   # one run per path: its segments share the path's luminance, width and colour
                runs.append(len(segs) - before)
                lums.append(lum)
                widths.append(wpt)
                rgbs.append(col)
            if filled and len(pts) >= 3:
                fill_rings.append((np.asarray(pts, np.float64), lum, stroked))
    finally:
        if disposable is not None:
            native.close()
            disposable.close()
        doc.close()
    S = np.asarray(segs, np.float64).reshape(-1, 4)
    # MuPDF's unrotated frame -> the visual frame (sheet_image's rotation_matrix), then canvas px
    bx0, by0, bx1, by1 = (v * unit for v in (bx0, by0, bx1, by1))

    def turn(x, y):
        x, y = x * unit, y * unit
        if rot == 90:
            return (by1 - by0) - y, x
        if rot == 180:
            return (bx1 - bx0) - x, (by1 - by0) - y
        if rot == 270:
            return y, (bx1 - bx0) - x
        return x, y
    x0, y0 = turn(S[:, 0], S[:, 1])
    x1, y1 = turn(S[:, 2], S[:, 3])
    out = np.stack([x0, y0, x1, y1], axis=1)
    keep = ~((out[:, 0] == out[:, 2]) & (out[:, 1] == out[:, 3]))
    fl = np.asarray(flags, np.uint8)[keep]
    lm = np.repeat(np.asarray(lums, np.uint8), runs)[keep]
    wd = np.repeat(np.asarray(widths, np.float32), runs)[keep]
    cl = np.repeat(np.asarray(rgbs, np.uint32), runs)[keep]
    out = (out[keep] * PX).astype(np.float32)
    fills = []
    for ring, lum, _st in fill_rings:
        if lum >= 250:
            continue
        rx, ry = turn(ring[:, 0], ring[:, 1])
        fills.append(([np.stack([rx, ry], axis=1).astype(np.float32) * PX], lum))
    return {"segs": out, "lum": lm, "page_pt": (float(W), float(H)), "flags": fl, "fills": fills, "width": wd, "rgb": cl}


def _pack_ink(ink: dict) -> bytes:
    import io
    import numpy as np
    rings, ring_n, fill_n, fill_lum = [], [], [], []
    for rs, lum in ink["fills"]:
        fill_n.append(len(rs))
        fill_lum.append(lum)
        for r in rs:
            rings.append(np.asarray(r, dtype=np.float32))
            ring_n.append(len(r))
    buf = io.BytesIO()
    np.savez(buf, segs=ink["segs"], lum=ink["lum"] if ink["lum"] is not None else np.zeros(0, np.uint8),
             has_lum=np.array([ink["lum"] is not None]), flags=ink["flags"], page_pt=np.array(ink["page_pt"]),
             ring_pts=np.concatenate(rings) if rings else np.zeros((0, 2), np.float32),
             ring_n=np.array(ring_n, np.int64), fill_n=np.array(fill_n, np.int64), fill_lum=np.array(fill_lum, np.int64),
             width=ink["width"] if ink.get("width") is not None else np.zeros(0, np.float32),
             rgb=ink["rgb"] if ink.get("rgb") is not None else np.zeros(0, np.uint32),
             has_style=np.array([ink.get("width") is not None and ink.get("rgb") is not None]))
    return buf.getvalue()


def _unpack_ink(path: Path) -> dict:
    import numpy as np
    z = np.load(path)
    pts, ring_n, fill_n, fill_lum = z["ring_pts"], z["ring_n"], z["fill_n"], z["fill_lum"]
    rings, at = [], 0
    for n in ring_n:
        rings.append(pts[at:at + n])
        at += n
    fills, at = [], 0
    for n, lum in zip(fill_n, fill_lum):
        fills.append((rings[at:at + n], int(lum)))
        at += n
    styled = "has_style" in z.files and bool(z["has_style"][0])
    return {"segs": z["segs"], "lum": z["lum"] if bool(z["has_lum"][0]) else None, "page_pt": tuple(float(v) for v in z["page_pt"]),
            "flags": z["flags"], "fills": fills, "width": z["width"] if styled else None, "rgb": z["rgb"] if styled else None}


def sheet_ink(source_dir: Path, sheet_key: str) -> dict:
    folder, h = _tag(source_dir, sheet_key, "ink")
    k = ("ink", h)
    hit = _memo_get(k)
    if hit is not None:
        return dict(hit)
    path = folder / f"{h}.npz"
    if path.exists():
        try:
            ink = _unpack_ink(path)
            _memo_put(k, ink)
            return dict(ink)
        except Exception:   # noqa: BLE001 — a damaged cache file is read afresh
            pass
    ink = _read_ink(source_dir, sheet_key)
    _write(path, _pack_ink(ink))
    _memo_put(k, ink)
    return dict(ink)


# ── text ─────────────────────────────────────────────────────────────────────

def lines(source_dir: Path, sheet_key: str, split_columns: bool, reader, kind: str | None = None) -> list[dict]:
    """A sheet's text lines (or any JSON-able per-sheet read, by kind), read once per source file."""
    folder, h = _tag(source_dir, sheet_key, kind or f"lines-{int(split_columns)}")
    k = ("lines", h)
    hit = _memo_get(k)
    if hit is not None:
        return hit
    path = folder / f"{h}.json"
    if path.exists():
        try:
            out = json.loads(path.read_text())
            _memo_put(k, out)
            return out
        except (OSError, ValueError):
            pass
    out = reader()
    _write(path, json.dumps(out, separators=(",", ":")).encode())
    _memo_put(k, out)
    return out


# ── parallel first read ──────────────────────────────────────────────────────


def _prewarm_one(source_dir: str, sheet_key: str) -> None:
    try:
        sheet_ink(Path(source_dir), sheet_key)
    except Exception:  # noqa: BLE001 — whoever needs the sheet reads it then, and sees the failure
        logging.getLogger("spline").warning("ink prewarm failed for %s", sheet_key, exc_info=True)


def prewarm(source_dir: Path, sheet_keys: list[str], workers: int) -> None:
    """Every listed sheet's linework read into the cache by worker processes at low priority, ahead of the legend,
    room-label and floor steps that read it (live 2026-10-29, Office Building: one sheet's ink took 62 s inside the record)."""
    import page_workers
    page_workers.run("electrical_cache:_prewarm_one", [(str(source_dir), k) for k in sheet_keys], workers, nice=10)
