"""Sheet imagery for agents — render a source-PDF page (or a crop) to PNG.

Serves GET /api/projects/{id}/canvas/sheet-image (main.py): the vision half of
the MCP agent loop. get_annotations tells an agent WHAT is drawn and where;
this shows it the sheet itself, so it can read a plan the way an estimator
does — overview first, then tight crops to pull dimension strings — instead of
guessing geometry it cannot see. ANY page of ANY uploaded source renders,
including detail/enlarged-plan pages never calibrated as canvas sheets.

Coordinate contract (shared with the canvas): everything is VISUAL space.
``page.rect`` is rotation-aware in PyMuPDF and ``get_pixmap``'s clip lives in
the same visual space, so crop fractions, verts_norm, and rendered pixels all
agree — origin top-left, y down, fractions of visual width/height. A result's
meta echoes the crop so pixel positions map back to sheet verts_norm:

    x_norm = crop_x0 + (px_x / img_w) * (crop_x1 - crop_x0)
    y_norm = crop_y0 + (px_y / img_h) * (crop_y1 - crop_y0)

The optional overlay burns the sheet's existing shapes into the render —
accepted ink solid, unreviewed agent proposals dashed — which is how an agent
verifies a propose_takeoff landed where it intended.
"""
from __future__ import annotations

import re
from pathlib import Path

import contextvars
import functools
import math
import os
import threading

import pdfdoc as fitz
import pdfdoc

import shx_text
from canvas_export import _parse_key

# Long-side pixel budget: floors/caps chosen for legibility vs payload — a
# ~1400px overview reads; past 2000px the PNG outgrows what a tool reply wants.
MIN_PX = 200
MAX_PX = 2000
DEFAULT_PX = 1400

_INK = (0.85, 0.10, 0.10)       # accepted / human shapes — solid
_PENCIL = (0.15, 0.35, 0.90)    # unreviewed proposals — dashed
_GRID_MINOR = (0.72, 0.75, 0.85)
_GRID_MAJOR = (0.20, 0.42, 0.95)

# Canvas renders sheets at 2 px per PDF point (144 dpi), so a calibrated
# sheet's units_per_px (feet per canvas pixel) converts to points-per-foot as
# 1 / (2 * units_per_px) — e.g. 0.0555 ft/px ⇔ 9 pt/ft ⇔ 1/8" = 1'-0".
_CANVAS_PX_PER_PT = 2.0


def parse_grid(spec: str, ann: dict | None, sheet_key: str) -> float | None:
    """Grid spec → points-per-foot, or None when no grid was asked for.

    'auto' reads the sheet's calibrated canvas scale from the annotations;
    anything else is the DRAWING scale as inches-per-foot — '1/4' for a
    1/4"=1'-0" plan, '3/16', or a bare number like '0.25'. Raises ValueError
    on junk or an uncalibrated 'auto' (the endpoint maps it to a 400)."""
    s = (spec or "").strip().lower()
    if not s:
        return None
    if s == "auto":
        for sh in (ann or {}).get("sheets") or []:
            if sh.get("sheet_id") == sheet_key and sh.get("units_per_px"):
                try:
                    ppf = 1.0 / (_CANVAS_PX_PER_PT * float(sh["units_per_px"]))
                except (TypeError, ValueError, ZeroDivisionError, OverflowError):
                    ppf = float("nan")
                # The stored scale gets the explicit spec's range: a near-zero points-per-foot
                # drew millions of grid lines (the render never returned); NaN fails the test too.
                if not 0.01 * 72.0 <= ppf <= 12 * 72.0:
                    raise ValueError("the sheet's calibrated scale is out of range for a grid — "
                                     "pass the drawing scale instead (e.g. grid=1/4)")
                return ppf
        raise ValueError("grid=auto needs a canvas-calibrated sheet — pass the drawing scale instead (e.g. grid=1/4)")
    try:
        if "/" in s:
            num, den = s.split("/", 1)
            in_per_ft = float(num) / float(den)
        else:
            in_per_ft = float(s)
    except (ValueError, ZeroDivisionError):
        raise ValueError(f"bad grid scale {spec!r} — use inches-per-foot like 1/4, 3/16, or 0.25")
    if not 0.01 <= in_per_ft <= 12:
        raise ValueError(f"grid scale out of range: {spec!r}")
    return in_per_ft * 72.0


def _draw_grid(page, clip, ppf: float) -> None:
    """Calibrated measuring grid over the crop: thin lines every foot, heavy
    every 5 ft, foot labels along the crop edges (feet from the crop origin).
    This is what turns 'seeing' into 'measuring' — an agent counts cells
    between walls exactly like an estimator scaling a plan."""
    m = page.derotation_matrix if page.rotation else None

    def pt(x, y):
        p = fitz.Point(x, y)
        return p * m if m else p

    minor, major = page.new_shape(), page.new_shape()
    nx, ny = int(clip.width / ppf) + 1, int(clip.height / ppf) + 1
    for i in range(nx + 1):
        x = clip.x0 + i * ppf
        (major if i % 5 == 0 else minor).draw_line(pt(x, clip.y0), pt(x, clip.y1))
    for j in range(ny + 1):
        y = clip.y0 + j * ppf
        (major if j % 5 == 0 else minor).draw_line(pt(clip.x0, y), pt(clip.x1, y))
    minor.finish(color=_GRID_MINOR, width=0.3)
    minor.commit()
    major.finish(color=_GRID_MAJOR, width=0.8)
    major.commit()
    size = max(5.0, ppf * 0.38)   # tracks the grid so labels read at any scale
    for i in range(0, nx + 1, 5):
        page.insert_text(pt(clip.x0 + i * ppf + 1.5, clip.y0 + size + 1), str(i),
                         fontsize=size, color=_GRID_MAJOR, rotate=page.rotation)
    for j in range(5, ny + 1, 5):
        page.insert_text(pt(clip.x0 + 1.5, clip.y0 + j * ppf - 2), str(j),
                         fontsize=size, color=_GRID_MAJOR, rotate=page.rotation)


def _clamp_crop(crop) -> tuple[float, float, float, float]:
    """Normalized crop, clamped sane; degenerate rects fall back to full page."""
    x0, y0, x1, y1 = (crop or (0.0, 0.0, 1.0, 1.0))
    x0, y0 = max(0.0, min(1.0, float(x0))), max(0.0, min(1.0, float(y0)))
    x1, y1 = max(0.0, min(1.0, float(x1))), max(0.0, min(1.0, float(y1)))
    if x1 - x0 < 1e-4 or y1 - y0 < 1e-4:
        return 0.0, 0.0, 1.0, 1.0
    return x0, y0, x1, y1


@functools.lru_cache(maxsize=128)
def _curve_overlay_points(vertices, width, height):
    """Use the canvas spline, in its baseline pixel frame, for agent previews too."""
    import json
    import subprocess
    import main
    node=main._node_bin()
    if not node:
        raise ValueError("Spline preview requires the shared Node geometry engine")
    result=subprocess.run([node,str(main._ENGINE_CLI),'curve-points'],input=json.dumps({
        'points_norm':vertices,'dims':{'w':width*2,'h':height*2}}),text=True,capture_output=True,timeout=5)
    payload=json.loads(result.stdout)
    if result.returncode or not payload.get('ok') or not 2<=len(payload['points_norm'])<=600:
        raise ValueError('Shared spline preview did not complete')
    return payload['points_norm']


def _draw_overlay(page, ann: dict, sheet_key: str, clip_span_pt: float) -> None:
    """Burn this sheet's shapes onto the page before rasterizing.

    verts_norm are visual fractions; drawing happens in real page space, so
    each visual point goes through the derotation matrix (identity when the
    page is unrotated) — same seam canvas_export's _PageCtx uses.
    """
    W, H = page.rect.width, page.rect.height
    m = page.derotation_matrix if page.rotation else None

    def pt(v):
        p = fitz.Point(v[0] * W, v[1] * H)
        return p * m if m else p

    width = max(0.6, clip_span_pt / 700)  # visible at overview AND deep zoom
    for s in ann.get("shapes") or []:
        # "plan.pdf" and "plan.pdf#1" are the same page (trade round 2026-11-21: an agent's overlay with the "#1" key
        # drew none of the shapes stored under the bare name)
        if _parse_key(str(s.get("sheet_id") or "")) != _parse_key(sheet_key):
            continue
        verts = s.get("verts_norm") or []
        if s.get("curved"):
            verts=_curve_overlay_points(tuple(map(tuple,verts)),W,H)
        pending = (s.get("origin") or {}).get("reviewed") is False
        if len(verts) == 1 and s.get("overlay_marker"):
            # A numbered spot for the chat to look at (floor_takeoff's coverage view): red ring, white-haloed number.
            c = pt(verts[0])
            r = max(4.0, clip_span_pt / 90)
            sh = page.new_shape()
            sh.draw_circle(c, r)
            sh.finish(color=(0.9, 0.0, 0.15), width=width * 2.2)
            sh.commit()
            size = r * 1.6
            label = str(s["overlay_marker"])[:3]
            at = fitz.Point(c.x + r * 1.1, c.y - r * 0.6)
            for dx, dy in ((-.07, 0), (.07, 0), (0, -.07), (0, .07)):
                page.insert_text(fitz.Point(at.x + dx * size, at.y + dy * size), label, fontsize=size, fontname="hebo",
                                 color=(1, 1, 1), rotate=page.rotation)
            page.insert_text(at, label, fontsize=size, fontname="hebo", color=(0.9, 0.0, 0.15), rotate=page.rotation)
            continue
        if len(verts) < 2:
            # A count is ONE vertex — skipping it made a swept census invisible
            # in the very render an agent audits against the sheet (the OT #297
            # disease: the reply disclosed what the picture did not show).
            # Circle + center dot, the marked set's own marker, span-scaled.
            if verts and s.get("measure_role") == "count":
                c = pt(verts[0])
                r = max(2.5, clip_span_pt / 250)
                sh = page.new_shape()
                sh.draw_circle(c, r)
                sh.finish(color=_PENCIL if pending else _INK, width=width,
                          dashes=f"[{width * 4:.1f} {width * 3:.1f}] 0" if pending else None)
                sh.commit()
                sh = page.new_shape()
                sh.draw_circle(c, r * 0.22)
                sh.finish(color=None, fill=_PENCIL if pending else _INK)
                sh.commit()
            continue
        closed = s.get("measure_role") in (None, "floor_area", "deduct")
        rings = [verts, *(s.get("verts_norm_holes") or [])] if closed else [verts]
        if closed and s.get("overlay_fill") and len(verts) >= 3:
            # a filled area (coverage view): what is taken off reads at a glance, what is not stays white
            sh = page.new_shape()
            sh.draw_polyline([pt(v) for v in verts])
            sh.finish(color=None, fill=tuple(s.get("overlay_color") or _PENCIL), fill_opacity=0.32, closePath=True)
            sh.commit()
        for vertices in rings:
            if len(vertices) < 2:
                continue
            sh = page.new_shape()
            pts = [pt(v) for v in vertices]
            ring = pts + [pts[0]] if closed else pts
            for a, b in zip(ring, ring[1:]):
                sh.draw_line(a, b)
            # The compatible finish API defaults to closePath=True, adding a phantom
            # closing diagonal to open linear/surface runs. Areas are closed
            # explicitly above, with each cutout drawn as a separate boundary.
            color = tuple(s["overlay_color"]) if isinstance(s.get("overlay_color"), (list, tuple)) else (_PENCIL if pending else _INK)
            sh.finish(color=color, width=width * (1.6 if s.get("overlay_color") else 1), closePath=False,
                      dashes=f"[{width * 4:.1f} {width * 3:.1f}] 0" if pending and not s.get("overlay_color") else None)
            sh.commit()
        if s.get("overlay_label") and verts:
            # A short index at the ring's box centre (white halo, then the colour), so one picture of many candidates
            # maps each outline to its row in the legend.
            xs, ys = [v[0] for v in verts], [v[1] for v in verts]
            size = max(6.0, clip_span_pt / 45)
            label = str(s["overlay_label"])[:4]
            c = pt(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2))
            at = fitz.Point(c.x - size * 0.3 * len(label), c.y + size * 0.35)
            for dx, dy in ((-.06, 0), (.06, 0), (0, -.06), (0, .06)):
                page.insert_text(fitz.Point(at.x + dx * size, at.y + dy * size), label, fontsize=size, fontname="hebo",
                                 color=(1, 1, 1), rotate=page.rotation)
            page.insert_text(at, label, fontsize=size, fontname="hebo",
                             color=tuple(s["overlay_color"]) if isinstance(s.get("overlay_color"), (list, tuple)) else _INK,
                             rotate=page.rotation)


HIT_TEXT_HITS = 40      # hits that carry their text block
HIT_TEXT_CHARS = 240
NEAR_LINES = 3          # text-line heights from a hit that still print with it
NEAR_BLOCKS = 6


def _block_text(blocks, rect) -> str:
    """The text printed with a hit: its own block and the blocks within NEAR_LINES text-line heights of it, nearest first,
    joined with " / " (a room tag's name, finish and ceiling height; a label and the value beside or under it, whatever
    the page rotation). A hit was a bbox only, so the model located "MAIN OPERATIONS" on the RCP and never read the
    "ACT / 10'-0\" A.F.F." printed with it (held-out set 2, 2026-10-26: "not established on this set")."""
    import math
    line = max(1.0, min(rect.width, rect.height))
    near = []
    for b in blocks or ():
        if len(b) < 5 or not str(b[4]).strip():
            continue
        br = fitz.Rect(b[:4])
        gap = math.hypot(max(0.0, br.x0 - rect.x1, rect.x0 - br.x1), max(0.0, br.y0 - rect.y1, rect.y0 - br.y1))
        if gap <= NEAR_LINES * line:
            near.append((gap, br.y0, br.x0, " / ".join(ln.strip() for ln in str(b[4]).splitlines() if ln.strip())))
    text = " / ".join(t for *_k, t in sorted(near)[:NEAR_BLOCKS])
    return text if len(text) <= HIT_TEXT_CHARS else text[:HIT_TEXT_CHARS - 1].rstrip() + "…"


def search_sheet_text(source_dir: Path, sheet_key: str, q: str, limit: int = 200) -> dict:
    """Deterministic text-layer search, the locate half of AI-first takeoff: every match of ``q`` (text layer and SHX
    labels) with its normalized visual bbox and centre, ready to seed trace_room. The Plan Indexer's page-text
    search_sheet_text. Same key/visual-space contract as render_sheet_image."""
    import served_reading
    fname, page_no = _parse_key(sheet_key)
    path = source_dir / Path(fname).name
    if not path.exists():
        raise FileNotFoundError(f"source sheet missing: {fname}")
    needle = (q or "").strip()
    if not needle:
        raise ValueError("q required — search the text layer for a label, room number, or note")
    if page_no >= sheet_page_count(path):
        raise IndexError(f"page {page_no + 1} of {sheet_page_count(path)} in {fname}")
    got = served_reading.search_sheet_text(path, page_no, needle, limit)
    return {**got, "sheet": sheet_key}


_LEGEND_CODE = re.compile(r"[A-Z]{1,5}-?\d{1,4}[A-Z]?", re.I)

# A page's text blocks by file, full stat signature (any write changes ctime) and page: a query_table row resolved each of
# its finish codes against the legend by reopening and re-reading the page, ~0.5 s a code (benchmark 2026-10-26)
_BLOCKS: dict = {}
BLOCKS_CACHE_MAX = 256


def _blocks_file(path: Path) -> Path:
    st = path.stat()
    return path.parent.parent / "index" / "page_blocks" / f"{path.name}.{st.st_size}.{st.st_mtime_ns}.json"


def blocks_ready(path: Path, page_no: int) -> bool:
    """The page's blocks are at hand without opening the PDF (in memory or kept beside the index)."""
    try:
        st = path.stat()
        return (str(path), st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, page_no) in _BLOCKS \
            or _blocks_file(path).exists()
    except OSError:
        return False


def _page_blocks(path: Path, page_no: int):
    """The page's get_text("blocks") as a tuple of tuples (the Plan Indexer's page_blocks), or None past the last
    page."""
    import served_reading
    st = path.stat()
    key = (str(path), st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, page_no)
    hit = _BLOCKS.get(key)
    if hit is not None:
        return hit
    if page_no >= served_reading.page_count(path):
        return None
    blocks = tuple(served_reading.blocks(path, page_no))
    if len(_BLOCKS) >= BLOCKS_CACHE_MAX:
        _BLOCKS.clear()
    _BLOCKS[key] = blocks
    return blocks


def legend_entry(source_dir: Path, sheet_key: str, tag: str) -> str:
    """The words a legend prints under a finish code ("CPT-421" -> "MANUAL TRANSACTION AREA CARPET"): in a text block,
    the lines after the line that is the code alone, up to the next code; '' when none has words (a plan callout is the
    code alone, a room tag stack's next line is another code). The materials legend on the bank job's A-700 is blocks,
    not a grid, and the grid reader returned CPT-421's row with every cell from neighbouring columns (2026-10-22); the
    demo set's glass legend stacks GL-1..GL-5 in one block."""
    fname, page_no = _parse_key(sheet_key)
    path = source_dir / Path(fname).name
    want = (tag or "").strip().upper()
    if not want or not path.exists():
        return ""
    blocks = _page_blocks(path, page_no)
    if blocks is None:
        return ""
    if True:
        for block in blocks:
            lines = [ln.strip() for ln in str(block[4]).splitlines() if ln.strip()]
            for i, line in enumerate(lines):
                if line.upper() != want:
                    continue
                words = []
                for after in lines[i + 1:]:
                    if _LEGEND_CODE.fullmatch(after):
                        break
                    words.append(after)
                rest = " ".join(words)
                if re.search(r"[A-Za-z]{3,}", rest):
                    return rest[:200]
        return ""


def blocks_text(source_dir: Path, sheet_key: str, limit: int = 9000) -> str:
    """The page's text one block per line, top to bottom: a block legend's entry (code, manufacturer, colour, finish)
    stays on one line. Line-by-line text joins words across side-by-side legend columns, and the model gave PT-1 the
    carpet's colour next to it (live UI run 2026-10-25, demo A631)."""
    fname, page_no = _parse_key(sheet_key)
    path = source_dir / Path(fname).name
    if not path.exists():
        return ""
    blocks = _page_blocks(path, page_no)
    if blocks is None:
        return ""
    if True:
        out, used = [], 0
        for b in sorted(blocks, key=lambda b: (round(b[1], -1), b[0])):
            line = " ".join(ln.strip() for ln in str(b[4]).splitlines() if ln.strip())
            if not line:
                continue
            if used + len(line) > limit:
                break
            out.append(line)
            used += len(line) + 1
        return "\n".join(out)


def legend_properties(source_dir: Path, sheet_key: str, tag: str) -> list[dict]:
    """The labelled rows a block legend prints under a finish code, down to the next code in its column:
    [{"label": "GROUT", "value": "LATICRETE PERMACOLOR SELECT GROUT #24 \"NATURAL GREY\"", "bbox_norm": [...]}, ...].
    A materials legend lays each finish out as the code block (code, description) and then one text block per property
    (MFR., PRODUCT, COLOR, GROUT, ADHESIVE ...) indented under it (the bank job's A-700, 2026-10-23: its tiles' grout and
    the SDT adhesive are named only there, and the set had no AI document parse)."""
    fname, page_no = _parse_key(sheet_key)
    path = source_dir / Path(fname).name
    want = (tag or "").strip().upper()
    if not want or not path.exists():
        return []
    doc = pdfdoc.open_pdf(path)
    try:
        if page_no >= doc.page_count:
            return []
        page = doc[page_no]
        W, H = page.rect.width, page.rect.height
        blocks = []
        for b in _page_blocks(path, page_no) or ():
            lines = [ln.strip() for ln in str(b[4]).splitlines() if ln.strip()]
            if lines:
                blocks.append((b[0] / W, b[1] / H, b[2] / W, b[3] / H, lines))
        own = next((b for b in blocks if b[4][0].upper() == want and len(b[4]) > 1), None)
        if own is None:
            return []
        x0, y0 = own[0], own[1]
        edge = 0.008      # the next finish (code + description, letters-only codes like SC included) on the code's left edge
        below = [b[1] for b in blocks if b is not own and len(b[4]) > 1 and abs(b[0] - x0) < edge and b[1] > y0 + 0.002]
        y_end = min(below) if below else 1.0
        rows = []
        for b in sorted(blocks, key=lambda b: b[1]):
            # a property block: label + value, indented under the code (not on its edge), above the next finish
            if b is own or len(b[4]) < 2 or not (y0 < b[1] < y_end) or not (x0 + edge <= b[0] <= x0 + 0.06):
                continue
            rows.append({"label": b[4][0].rstrip(":").strip(), "value": " ".join(b[4][1:])[:240],
                         "bbox_norm": [round(v, 6) for v in b[:4]]})
        return rows
    finally:
        doc.close()


_TAG_STRIP = "()[]{},.;:*\"'"


def find_tags(source_dir: Path, sheet_key: str, marks: list[str], max_line_words: int = 3, linework: bool = True) -> dict:
    """Every place a schedule mark (P-1, P-1A, F3, A) is drawn as a TAG on one sheet: whole words only (P-1 never matches
    inside P-1A), on a line of at most ``max_line_words`` words (a mark mentioned in a note is not a tag); marks the text
    layer lacks fall back to the labels AutoCAD drew as linework. The Plan Indexer's page-text find_tags.
    -> {"marks": {mark: [{"center_norm", "bbox_norm", ...}]}, "in_notes": {mark: n}, "views": plan_views} in the
    visual frame."""
    import served_reading
    fname, page_no = _parse_key(sheet_key)
    path = source_dir / Path(fname).name
    if not path.exists():
        raise FileNotFoundError(f"source sheet missing: {fname}")
    got = served_reading.find_tags(path, page_no, marks, max_line_words=max_line_words, linework=linework)
    return {**got, "sheet": sheet_key}


# Text-layer cap: architectural sheets can carry thousands of lines; past this
# the reply stops being a tool result and starts being a dump. `truncated`
# tells the agent to crop tighter instead of silently losing the tail.
MAX_TEXT_LINES = 800


def extract_sheet_text(source_dir: Path, sheet_key: str, *, crop=None,
                       q: str = "", max_lines: int = MAX_TEXT_LINES, split_columns: bool = False) -> dict:
    """Text lines on one source page (the Plan Indexer's page-text extract_sheet_text): what a region says, schedule
    rows, notes, dimension strings. Same visual frame as render_sheet_image (origin top-left, y down, fractions of the
    visual width and height). ``crop`` keeps lines whose bbox centre falls inside it; ``q`` is a case-insensitive
    substring filter. A scanned sheet has no text layer: empty ``lines``, not an error. Raises FileNotFoundError /
    IndexError like render_sheet_image (-> 404s)."""
    import served_reading
    fname, page_no = _parse_key(sheet_key)
    path = source_dir / Path(fname).name
    if not path.exists():
        raise FileNotFoundError(f"source sheet missing: {fname}")
    if page_no >= sheet_page_count(path):
        raise IndexError(f"page {page_no + 1} of {sheet_page_count(path)} in {fname}")
    got = served_reading.extract_sheet_text(path, page_no, crop=list(crop) if crop is not None else None, q=q,
                                            max_lines=max_lines, split_columns=split_columns)
    return {**got, "sheet": sheet_key}


def sheet_page_count(path: Path) -> int:
    """Pages in the file (geometry, free)."""
    with pdfdoc.open_pdf(path) as doc:
        return doc.page_count


# Vector-layer caps. A dense equipment plan is genuinely enormous (the PF A1.0
# sheet: 59,813 paths → ~128k line segments + 15k curves), so a whole-sheet
# request is a multi-megabyte reply. The window is the real control — trace_room
# asks for ±25 ft, not the sheet — and `truncated` says so out loud rather than
# handing back a silently partial mask, which would trace a confident wrong room.
MAX_SEGS = 60000
CURVE_STEPS = 8          # chords per bezier — MUST match oneclick.js CURVE_STEPS
SEG_CURVE = 1            # meta bits, mirrored from lib/oneclick.js
SEG_CLIP = 2
SEG_FILLONLY = 4


def sheet_page_pt(source_dir: Path, sheet_key: str) -> tuple[float, float, int]:
    """Visual (rotation-aware) page size in points + rotation for one sheet key —
    the cheap metadata read derive-transitions needs (no text, no vectors).
    Raises FileNotFoundError / IndexError like render_sheet_image (→ 404s)."""
    fname, page_no = _parse_key(sheet_key)
    path = source_dir / Path(fname).name
    if not path.exists():
        raise FileNotFoundError(f"source sheet missing: {fname}")
    st = path.stat()
    return _sheet_page_pt_cached(str(path), page_no, st.st_mtime_ns, st.st_size)


@functools.lru_cache(maxsize=16)
def _file_page_pts(path_str: str, mtime_ns: int, size: int):
    # ONE parse of the file's xref and page tree gives every page's size: a 500-sheet takeoff saved a page at a time
    # parsed that tree 500 times on every save (the per-page cache held 256 entries, so a walk across 500 sheets never hit:
    # 37 s to save 3,000 shapes on a synthetic 500-page set, 2026-11-21).
    return tuple(pdfdoc.page_frames(Path(path_str)))


def _sheet_page_pt_cached(path_str: str, page_no: int, mtime_ns: int, size: int) -> tuple[float, float, int]:
    # Keyed on the file's mtime and size: every candidate snapshot reads this, and each uncached read parsed the whole
    # planset's xref and page tree (151 reads, 31 s of one 106 s floor takeoff on a 60-page bid set, 2026-10-26).
    try:
        frames = _file_page_pts(path_str, mtime_ns, size)
    except Exception:   # noqa: BLE001 - the whole-file pass failed: ask for this page alone, as before
        frames = ()
    if 0 <= page_no < len(frames) and frames[page_no] is not None:
        return frames[page_no]
    page = pdfdoc.page_metadata(Path(path_str), page_no)   # also raises the IndexError for a page outside the file
    return float(page.rect.width), float(page.rect.height), int(page.rotation or 0)


def _page_vectors(source_dir: Path, sheet_key: str, *, include_luminance: bool = False, image_frac: bool = True):
    """ONE full drawing+OCG walk per page, cached — every emitted-quality
    segment (rounded, zero-length dropped, all crops' superset) with flags,
    widths, per-seg layer index and the full layer table. Window requests used
    to re-walk get_drawings + the content streams per fetch (seconds on a dense
    sheet, times labels x ladder probes x retries — the arithmetic behind a
    live Cloudflare 524 on a detect_rooms chat turn); now they are a filter
    pass over this. Keyed on mtime so a re-uploaded sheet re-walks."""
    fname, page_no = _parse_key(sheet_key)
    path = source_dir / Path(fname).name
    if not path.exists():
        raise FileNotFoundError(f"source sheet missing: {fname}")
    key = (str(path), page_no, path.stat().st_mtime_ns, pdfdoc.engine_name())
    with _PARSE_LOCKS_GUARD:
        lock = _PARSE_LOCKS.setdefault(key, threading.Lock())
    with lock:      # one parse per page: a second caller (the floor takeoff's prewarm, then its cleanup) waits for it
        pv = _page_vectors_cached(*key)
        if "_seg_boxes" not in pv:
            # the window index on the CACHED walk, so every view below shares it: built on the per-call view it was
            # rebuilt by every window read (CLE 280, 406k lines: 628 room windows in one floor cleanup, 24 s of numpy)
            pv["_seg_boxes"] = _seg_boxes(pv)
    # Variants are views of the ONE parse: a dense sheet's get_drawings is 30+ s of pure Python (Set E A631: 152k
    # paths), and keying the parse on these flags re-parsed it per variant within a single floor takeoff (live
    # 2026-10-26, Office Building A161A: the scale check's luminance read re-walked the page the room pass had just read).
    view = {**pv, "image_frac": _image_frac_cached(*key) if image_frac else None}
    if not include_luminance:
        view.pop("lum")
    return view


_PARSE_LOCKS: dict = {}
_PARSE_LOCKS_GUARD = threading.Lock()


@functools.lru_cache(maxsize=8)
def _image_frac_cached(path_str: str, page_no: int, mtime_ns: int, engine: str) -> float:
    doc = pdfdoc.open_pdf(path_str, engine=engine)
    try:
        page = doc[page_no]
        return _placed_image_frac(page, page.rect.width, page.rect.height)
    finally:
        doc.close()


@functools.lru_cache(maxsize=4)
def _page_vectors_cached(path_str: str, page_no: int, mtime_ns: int, engine: str) -> dict:
    import ocwalk
    doc = pdfdoc.open_pdf(path_str, engine=engine)
    try:
        if page_no >= doc.page_count:
            raise IndexError(f"page {page_no + 1} of {doc.page_count} in {Path(path_str).name}")
        page = doc[page_no]
        W, H = page.rect.width, page.rect.height       # visual (rotation-aware)
        rm = page.rotation_matrix if page.rotation else None

        def pt(p):
            """unrotated page point → normalized visual fraction"""
            q = fitz.Point(p) * rm if rm else fitz.Point(p)
            return (q.x / W, q.y / H)

        segs: list[float] = []
        flags: list[int] = []
        widths: list[float] = []
        luminance: list[int] = []
        drawing_lum: dict[int, int] = {}
        seg_layers: list[int] = []
        seg_drawing: list[int] = []    # which drawing each seg came from (drop filter is per drawing)
        drawing_closed: dict[int, bool] = {}
        drawing_filled: dict[int, bool] = {}   # k → painted with a fill ("f" or "fs"; the wall-fills tier)
        drawing_fill: dict[int, dict] = {}

        # PDF layer (OCG) facts — the #85/#180 follow-up. NOT from get_drawings'
        # own `layer` field: on real AutoCAD exports its attribution diverges
        # from the canvas's marked-content rule (nested scopes and OCMD block
        # inserts come back as the outer wrapper or as nothing — measured on
        # the #180 proof planset, where the furniture ink layer-aware masking
        # exists to drop sat unattributed and the mask freed nothing). ocwalk
        # re-derives per-path attribution from the content streams with
        # pdf.js-parity rules, aligned to the extended drawing list, and
        # returns None the moment alignment cannot be trusted — in which case
        # NO layer facts ship (today's heuristics), never wrong ones. FACTS
        # only; classification stays in lib/layers.js, the one rulebook both
        # the canvas and the MCP tracer consume.
        # Fill color is source evidence even when per-segment luminance was not
        # requested: white room-label masks must not become painted walls.
        drawings = pdfdoc.shared_drawings(page, extended=True, styles=True)
        walk = ocwalk.drawing_layers(Path(path_str), page_no, drawings)
        layer_names: list[str] = []
        layer_idx: dict[str, int] = {}

        def _layer_of(k: int) -> int:
            nm = walk[k] if walk is not None else None
            if not nm or nm == ocwalk.UNCLAIMED:
                return -1
            li = layer_idx.get(nm)
            if li is None:
                li = layer_idx[nm] = len(layer_names)
                layer_names.append(nm)
            return li

        def emit(a, b, fl, w, li, k):
            if a == b:
                return                 # zero-length: contributes nothing to a mask
            segs.extend((round(a[0], 6), round(a[1], 6), round(b[0], 6), round(b[1], 6)))
            flags.append(fl)
            widths.append(w)
            seg_layers.append(li)
            seg_drawing.append(k)
            lum = drawing_lum.get(k)
            if lum is None:
                # Unknown paint cannot certify a dark leader. Filled-only
                # paths use their actual fill; stroked paths use stroke RGB.
                rgb = drawings[k].get("fill" if drawings[k].get("type") == "f" else "color")
                lum = drawing_lum[k] = max(0, min(255, int(255 * sum(c * w for c, w in zip(
                    rgb, (.2126, .7152, .0722))) + .5))) if rgb is not None else 255
            luminance.append(lum)

        # extended=True is what the walk aligns against — it ALSO surfaces
        # "clip"/"group" structural entries that plain get_drawings() never
        # returned. Those are skipped for EMISSION so the segment stream stays
        # byte-identical to the pre-layer contract (a viewport clip rect
        # plotted as ink would wall off the whole sheet).
        for k, d in enumerate(drawings):
            dtype = d.get("type", "")
            if dtype in ("clip", "group"):
                continue
            # "f" = filled, never stroked → its outline bounds solid poché
            base = SEG_FILLONLY if dtype == "f" else 0
            # a fill-only path has no stroke width; report 0 (hairline) so the
            # caller's width nibble matches what the canvas computes
            w = round(float(d.get("width") or 0.0), 3) if dtype != "f" else 0.0
            li = _layer_of(k)
            drawing_closed[k] = bool(d.get("closePath")) or any(it[0] in ("re", "qu") for it in d.get("items", []))
            # painted with a fill at all ("f" or "fs") — the wall-fills tier reads
            # poché through this; SEG_FILLONLY stays "filled, never stroked"
            drawing_filled[k] = "f" in dtype
            if "f" in dtype:
                drawing_fill[k] = {"fill_rgb": d.get("fill"), "fill_opacity": d.get("fill_opacity")}
            for it in d.get("items", []):
                op = it[0]
                if op == "l":
                    emit(pt(it[1]), pt(it[2]), base, w, li, k)
                elif op == "c":
                    p0, p1, p2, p3 = (pt(it[j]) for j in (1, 2, 3, 4))
                    prev = p0
                    for j in range(1, CURVE_STEPS + 1):
                        t = j / CURVE_STEPS
                        u = 1 - t
                        q = (u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
                             u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1])
                        emit(prev, q, base | SEG_CURVE, w, li, k)
                        prev = q
                elif op == "re":
                    r = fitz.Rect(it[1])
                    corners = [pt((r.x0, r.y0)), pt((r.x1, r.y0)), pt((r.x1, r.y1)), pt((r.x0, r.y1))]
                    for j in range(4):
                        emit(corners[j], corners[(j + 1) % 4], base, w, li, k)
                elif op == "qu":
                    q = it[1]
                    corners = [pt(q.ul), pt(q.ur), pt(q.lr), pt(q.ll)]
                    for j in range(4):
                        emit(corners[j], corners[(j + 1) % 4], base, w, li, k)

        return {"W": W, "H": H, "rotation": page.rotation, "pages": doc.page_count,
                "page": page_no + 1,
                "segs": segs, "flags": flags, "widths": widths, "lum": luminance,
                "seg_layers": seg_layers, "seg_drawing": seg_drawing,
                "drawing_closed": drawing_closed, "drawing_filled": drawing_filled,
                "drawing_fill": drawing_fill,
                "layer_names": layer_names, "walked": walk is not None,
                "drawing_layer": ([w for w in walk] if walk is not None else None)}
    finally:
        doc.close()


def extract_sheet_ink(source_dir: Path, sheet_key: str) -> dict:
    """The WHOLE sheet's ink for the net room engine (OT #330 port): every
    segment uncapped, plus the two facts the engine reads that the windowed
    ``extract_sheet_vectors`` never carried —

    ``subpaths``  the drawn FIGURE per segment as a contiguous index range
                  [i0, i1) into segs/flags, with its bbox (normalized), whether
                  it closes on itself, and its paint flags. The engine admits
                  walls ONLY through figures (a stroked figure's long collinear
                  runs, a filled sliver's long edges, a poché ring) — a sheet
                  handed no subpaths admits nothing. One figure = one PyMuPDF
                  drawing, the same grain the layer walk attributes on.
    ``texts``     every word as a placed rectangle, normalized, {x, y, w, h}
                  with (x, y) the baseline START — the label-box classifier's
                  evidence that a small closed box frames text.

    No crop and no cap on purpose: the network is a property of the sheet, not
    of a window — a wall's junction evidence lies wherever the wall goes, and a
    truncated stream silently loses walls. This is one JSON hop into a node
    process, not an MCP reply, so the size is the process's problem. Same
    visual frame as everything else here (origin top-left, fractions of W/H).
    Raises FileNotFoundError / IndexError like render_sheet_image (→ 404s)."""
    pv = _page_vectors(source_dir, sheet_key)
    psegs, pflags, pwidths, pdrw = pv["segs"], pv["flags"], pv["widths"], pv["seg_drawing"]
    closed = pv.get("drawing_closed") or {}
    filled = pv.get("drawing_filled") or {}
    fill = pv.get("drawing_fill") or {}
    subpaths: list[dict] = []
    cur = None
    for si in range(len(pflags)):
        k = pdrw[si]
        i = si * 4
        ax, ay, bx, by = psegs[i], psegs[i + 1], psegs[i + 2], psegs[i + 3]
        if cur is None or cur["k"] != k:
            if cur is not None:
                subpaths.append(cur)
            cur = {"k": k, "i0": si, "i1": si + 1, "x0": min(ax, bx), "y0": min(ay, by),
                   "x1": max(ax, bx), "y1": max(ay, by), "closed": bool(closed.get(k)),
                   "filled": bool(filled.get(k)),
                   **fill.get(k, {}),
                   "flags": int(pflags[si]) & ~SEG_CURVE}
        else:
            cur["i1"] = si + 1
            if ax < cur["x0"]: cur["x0"] = ax
            if bx < cur["x0"]: cur["x0"] = bx
            if ax > cur["x1"]: cur["x1"] = ax
            if bx > cur["x1"]: cur["x1"] = bx
            if ay < cur["y0"]: cur["y0"] = ay
            if by < cur["y0"]: cur["y0"] = by
            if ay > cur["y1"]: cur["y1"] = ay
            if by > cur["y1"]: cur["y1"] = by
    if cur is not None:
        subpaths.append(cur)
    for sp in subpaths:
        del sp["k"]
    # positioned text: the sheet's words (text layer and SHX labels) as the Plan Indexer reads them (page-text
    # sheet_words), kept at word grain (a room tag is one word; a schedule row is not). The ink itself is geometry.
    import served_reading
    fname, page_no = _parse_key(sheet_key)
    words, W, H = served_reading.sheet_words(source_dir / Path(fname).name, page_no)
    texts: list[dict] = []
    for x0, y0, x1, y1, word, *_ in words:
        if not str(word).strip():
            continue
        texts.append({"x": round(x0 / W, 6), "y": round(y1 / H, 6),
                      "w": round((x1 - x0) / W, 6), "h": round((y1 - y0) / H, 6)})
    return {"sheet": sheet_key, "page": pv["page"], "pages": pv["pages"],
            "page_pt": [round(pv["W"], 2), round(pv["H"], 2)], "rotation": pv["rotation"],
            "seg_count": len(pflags), "image_frac": pv["image_frac"],
            "segs": psegs, "flags": pflags, "widths": pwidths,
            "subpaths": subpaths, "texts": texts}


# A drawing drawn rotated on its sheet is read in its own square frame (framing_any's rotated pass): while this is set to
# (degrees, cx_pt, cy_pt), every point extract_sheet_vectors returns is turned that many degrees (y down: + turns x
# toward y) about that page point. Unset (the default), the sheet's own frame. A ContextVar: one request's frame never
# reaches another thread's reads.
VIEW_ROTATION: contextvars.ContextVar = contextvars.ContextVar("view_rotation", default=None)
_ROTATED: dict = {}


def _rotated_view(pv: dict, rot: tuple) -> dict:
    """the page walk ``pv`` with every segment turned by ``rot`` (VIEW_ROTATION), cached for the last two frames"""
    import numpy as np
    key = (id(pv), tuple(round(float(v), 6) for v in rot))
    hit = _ROTATED.get(key)
    if hit is not None and hit[0] is pv:
        return hit[1]
    deg, cx, cy = rot
    W, H = pv["W"], pv["H"]
    c, s_ = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    a = np.asarray(pv["segs"], dtype=float).reshape(-1, 2) * (W, H) - (cx, cy)
    a = np.column_stack((a[:, 0] * c - a[:, 1] * s_ + cx, a[:, 0] * s_ + a[:, 1] * c + cy)) / (W, H)
    out = {k: v for k, v in pv.items() if k != "_seg_boxes"}
    out["segs"] = a.reshape(-1).tolist()
    if len(_ROTATED) >= 2:
        _ROTATED.clear()
    _ROTATED[key] = (pv, out)
    return out


def extract_sheet_vectors(source_dir: Path, sheet_key: str, *, crop=None,
                          max_segs: int = MAX_SEGS,
                          drop_layers: set[str] | frozenset[str] | None = None,
                          include_luminance: bool = False,
                          min_width_pt: float = 0.0) -> dict:
    """The PDF's own linework as segments — the READ-THE-LINES half of agent
    takeoff, and the server-side twin of the canvas's ``extractVectorGeometry``.

    trace_room (#95) floods a RENDERED raster, so its vertex precision is
    render-resolution-bound (≈±1" at 1/8"). The canvas is more exact because it
    floods a mask built from the PDF's vector segments and snaps the traced
    corners onto real segment endpoints — CAD coordinates, not pixel centers.
    This endpoint is what lets the agent do the same thing: the lines as data,
    so precision stops depending on how big a picture we drew.

    Same visual frame as render_sheet_image / extract_sheet_text (origin
    top-left, y down, fractions of visual W/H). PyMuPDF reports drawings in
    UNROTATED page space while page.rect is rotation-aware, so every point goes
    through page.rotation_matrix first — the same frame-alignment law
    extract_sheet_text obeys, and the same one that silently shifts everything
    when skipped.

    Per segment we return the two meta channels the mask builder needs:

    ``flags``  curve / clip-only / filled-not-stroked bits. Curve chords are
               never classified as hatch (that is what keeps door swings
               closing gaps); a filled-not-stroked outline bounds opaque ink.
    ``widths`` the stroke width in POINTS, device-independent on purpose. The
               caller multiplies by its own px-per-point when it builds a mask,
               so one fetch serves any mask resolution. Width is what separates
               ~0.24pt equipment hairlines from 0.96pt walls (#98).

    Beziers are flattened to CURVE_STEPS chords, matching the canvas constant.
    A segment is kept when EITHER endpoint falls inside ``crop``. Scanned
    sheets have no vector layer — empty ``segs``, not an error.

    ``drop_layers``: consumer-driven seg reduction by stated layer NAME (the
    classification of WHICH layers are droppable stays with the caller —
    lib/layers.js, one rulebook). Honored only when the OCG walk was trusted.

    The page WALK (get_drawings + ocwalk) runs ONCE per page and is cached
    (see _page_vectors) — this function is a filter pass, so ladder retries
    and detect_rooms' many probes cost milliseconds, not seconds.
    Raises FileNotFoundError / IndexError like render_sheet_image (→ 404s)."""
    pv = _page_vectors(source_dir, sheet_key, include_luminance=include_luminance)
    if VIEW_ROTATION.get():
        pv = _rotated_view(pv, VIEW_ROTATION.get())
    cx0, cy0, cx1, cy1 = _clamp_crop(crop)
    cap = max(1, min(int(max_segs or MAX_SEGS), MAX_SEGS))
    drop = set(drop_layers or ()) if pv["walked"] else set()

    # dropped-drawing set (the filter is per DRAWING, matching the walk's
    # attribution grain) + the post-drop layer table with reindexing
    dl = pv["drawing_layer"]
    keep_layer = [nm for nm in pv["layer_names"] if nm not in drop]
    remap = {}
    j = 0
    for i, nm in enumerate(pv["layer_names"]):
        if nm not in drop:
            remap[i] = j
            j += 1

    segs: list[float] = []
    flags: list[int] = []
    widths: list[float] = []
    seg_layers: list[int] = []
    total = 0
    truncated = False
    luminance = []
    psegs, pflags, pwidths, plyr, pdrw = (pv["segs"], pv["flags"], pv["widths"],
                                          pv["seg_layers"], pv["seg_drawing"])
    min_w = max(0.0, float(min_width_pt or 0.0))
    for si in _window_candidates(pv, cx0, cy0, cx1, cy1):
        if drop:
            nm = dl[pdrw[si]] if dl is not None else None
            if nm in drop:
                continue
        if min_w > 0.0:
            fl = pflags[si]
            # Drop clip-only paths and thin stroked hatch lines BEFORE applying the segment cap
            # so dense carpet-dot hatch patterns don't trip MAX_SEGS before walls are collected.
            # Keep fill-only outlines so callers can still pair filled wall slivers.
            if (fl & SEG_CLIP) or (not (fl & SEG_FILLONLY) and pwidths[si] < min_w):
                continue
        i = si * 4
        ax, ay, bx, by = psegs[i], psegs[i + 1], psegs[i + 2], psegs[i + 3]
        if not _seg_in_box(ax, ay, bx, by, cx0, cy0, cx1, cy1):
            continue
        total += 1
        if len(flags) >= cap:
            truncated = True
            continue
        segs.extend((ax, ay, bx, by))
        flags.append(pflags[si])
        widths.append(pwidths[si])
        if include_luminance:
            luminance.append(pv["lum"][si])
        li = plyr[si]
        seg_layers.append(remap.get(li, -1) if li >= 0 else -1)

    out = {"sheet": sheet_key, "page": pv["page"], "pages": pv["pages"],
           "page_pt": [round(pv["W"], 2), round(pv["H"], 2)], "rotation": pv["rotation"],
           "crop": [cx0, cy0, cx1, cy1],
           "seg_count": len(flags), "seg_total": total, "truncated": truncated,
           # SHEET-level scan signal (whole page, never the crop): the fraction
           # of the page covered by placed raster images. The canvas's twin of
           # this is sheetStatsRef.imageFrac, and the tiering both sides run
           # reads it beside seg_total — a scan wrapper is "mostly picture,
           # almost no linework". Always present, 0.0 on a pure-vector sheet.
           "image_frac": pv["image_frac"],
           "segs": segs, "flags": flags, "widths": widths,
           **({"lum": luminance} if include_luminance else {})}
    # Layer facts ride ONLY when the sheet actually has them — an unlayered
    # (or walk-refused) sheet's payload is byte-identical to the pre-layer
    # contract, and every consumer gates on the keys' presence. `on` is always
    # True: hidden optional content never reaches the drawing walk (MuPDF
    # skips it during interpretation), so every attributed layer is by
    # construction a visible one — the flag exists for consumers that share
    # the canvas's layerRoleCodes contract.
    if keep_layer:
        out["layers"] = [{"name": n, "on": True} for n in keep_layer]
        out["seg_layers"] = seg_layers
    return out


def page_segments(source_dir: Path, sheet_key: str) -> dict:
    """EVERY segment of a page, uncapped, in the frame of extract_sheet_vectors (fractions of the visual page): the
    revision compare (revision_compare.py) must see the whole sheet — a capped read keeps a different first 60 000
    lines of two re-issues and calls the rest changed. Same cached walk as extract_sheet_vectors."""
    pv = _page_vectors(source_dir, sheet_key)
    if VIEW_ROTATION.get():
        pv = _rotated_view(pv, VIEW_ROTATION.get())
    return {"segs": pv["segs"], "flags": pv["flags"], "page_pt": [pv["W"], pv["H"]], "rotation": pv["rotation"],
            "seg_total": len(pv["flags"]), "image_frac": pv["image_frac"], "truncated": False,
            # which PDF path each segment came from: the compare keeps a revision cloud's arcs together (one path, or
            # a chain of arc paths) to classify them as annotation before matching
            "seg_drawing": pv["seg_drawing"]}


def _seg_boxes(pv: dict) -> tuple:
    """(min x, min y, max x, max y) arrays of every segment of a page walk, for _window_candidates"""
    import numpy as np
    a = np.asarray(pv["segs"], dtype=float).reshape(-1, 4)
    return (np.minimum(a[:, 0], a[:, 2]), np.minimum(a[:, 1], a[:, 3]),
            np.maximum(a[:, 0], a[:, 2]), np.maximum(a[:, 1], a[:, 3]))


def _window_candidates(pv: dict, x0: float, y0: float, x1: float, y1: float):
    """Indices, in page order, of the segments whose bounding box meets the window: every segment _seg_in_box keeps,
    found with one array test instead of a Python pass over the whole page. The exact test still runs on each. A dense
    sheet's floor-model click asked for ~100 small windows of a page this way, 28 s of a 44 s cleanup scanning ~600k
    segments per window (Delta #5, 2026-10-21). The arrays are built once per cached page walk."""
    import numpy as np
    box = pv.get("_seg_boxes")
    if box is None or len(box[0]) != len(pv["flags"]):
        box = pv["_seg_boxes"] = _seg_boxes(pv)
    lo_x, lo_y, hi_x, hi_y = box
    return np.flatnonzero((hi_x >= x0) & (lo_x <= x1) & (hi_y >= y0) & (lo_y <= y1)).tolist()


def _inbox(p, x0, y0, x1, y1) -> bool:
    return x0 <= p[0] <= x1 and y0 <= p[1] <= y1


def _seg_in_box(ax, ay, bx, by, x0, y0, x1, y1) -> bool:
    """Segment/AABB intersection — not endpoint containment. The old
    endpoint-only test silently dropped any line CROSSING the window with both
    ends outside it, and walls are exactly that: long runs whose endpoints sit
    far beyond a room-sized fetch window (whole demising
    faces missing from a tiled re-fetch that a wider first fetch had seen).
    Liang–Barsky style: trivial accept on an inside endpoint, trivial reject on
    a shared outside half-plane, else clip the parametric line to the box."""
    if _inbox((ax, ay), x0, y0, x1, y1) or _inbox((bx, by), x0, y0, x1, y1):
        return True
    if (ax < x0 and bx < x0) or (ax > x1 and bx > x1) \
            or (ay < y0 and by < y0) or (ay > y1 and by > y1):
        return False
    dx, dy = bx - ax, by - ay
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, ax - x0), (dx, x1 - ax), (-dy, ay - y0), (dy, y1 - ay)):
        if p == 0:
            if q < 0:
                return False
            continue
        r = q / p
        if p < 0:
            if r > t1:
                return False
            if r > t0:
                t0 = r
        else:
            if r < t0:
                return False
            if r < t1:
                t1 = r
    return t0 <= t1


def _placed_image_frac(page, W: float, H: float) -> float:
    """Fraction of the page covered by PLACED raster images, 0..1.

    The server-side twin of the canvas's ``imageArea / (w*h)``: it answers "is
    this sheet a picture?" so the tracer can go straight to pixels on a scan
    wrapper instead of tracing a title block's worth of vector linework and
    reporting a confident wrong verdict.

    Deliberately area-of-union-free: overlapping placements would double-count,
    so the sum is clamped at 1.0 rather than carrying a polygon union in here
    for a threshold test. Rotation is ignored on purpose — a rotated page has
    the same area either way, and this is a ratio. Best-effort: any PyMuPDF
    complaint means "no evidence of a scan" (0.0), never an exception out of a
    read endpoint."""
    try:
        area = 0.0
        page_area = float(W) * float(H)
        if page_area <= 0:
            return 0.0
        fast = pdfdoc.placed_image_area(page) if hasattr(page, "parent") else None
        if fast is not None:
            return round(min(1.0, fast / page_area), 4)
        for info in page.get_image_info():
            b = info.get("bbox")
            if not b:
                continue
            w = max(0.0, float(b[2]) - float(b[0]))
            h = max(0.0, float(b[3]) - float(b[1]))
            area += w * h
        return round(min(1.0, area / page_area), 4)
    except Exception:
        return 0.0


_ONE_PAGE: "dict[tuple, tuple[bytes, int]]" = {}
_ONE_PAGE_MAX = 8


def _one_page_pdf(path: Path, page_no: int) -> "tuple[bytes, int]":
    """(bytes of a one-page PDF holding only page_no, the source's page count). Drawing an overlay or grid edits the
    document, and editing clones and rewrites every page of it: 2.8 s per overlay check on a 41 MB, 56-page set (bench
    2026-11-07), against 0.09 s for a plain render. The page is copied once per file version and cached."""
    st = path.stat()
    key = (str(path.resolve()), st.st_size, st.st_mtime_ns, page_no)
    hit = _ONE_PAGE.get(key)
    if hit is not None:
        return hit
    import io
    try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
    except ImportError: from backend import pdfium_guard  # noqa: F401
    import pypdfium2 as pdfium
    with pdfdoc._NATIVE_LOCK:           # PDFium is process-global and not thread safe
        src = pdfium.PdfDocument(str(path))
        try:
            total = len(src)
            if page_no >= total:
                raise IndexError(f"page {page_no + 1} of {total} in {path.name}")
            one = pdfium.PdfDocument.new()
            try:
                one.import_pages(src, [page_no])
                buf = io.BytesIO()
                one.save(buf)
            finally:
                one.close()
        finally:
            src.close()
    if len(_ONE_PAGE) >= _ONE_PAGE_MAX:
        _ONE_PAGE.pop(next(iter(_ONE_PAGE)))
    _ONE_PAGE[key] = (buf.getvalue(), total)
    return _ONE_PAGE[key]


def render_sheet_image(source_dir: Path, sheet_key: str, *, crop=None,
                       px: int = DEFAULT_PX, ann: dict | None = None,
                       grid_ppf: float | None = None) -> tuple[bytes, dict]:
    """(png_bytes, meta) for one source page. Raises FileNotFoundError when the
    source PDF is missing and IndexError when the page is out of range — the
    endpoint maps both to 404s."""
    fname, page_no = _parse_key(sheet_key)
    path = source_dir / Path(fname).name
    if not path.exists():
        raise FileNotFoundError(f"source sheet missing: {fname}")
    px = max(MIN_PX, min(MAX_PX, int(px or DEFAULT_PX)))
    x0, y0, x1, y1 = _clamp_crop(crop)
    if ann is not None or grid_ppf:
        # drawn on: a one-page copy, so the edit rewrites one page, not the whole set
        data, total = _one_page_pdf(path, page_no)
        doc, idx = pdfdoc.open_pdf(data), 0
    else:
        doc = pdfdoc.open_pdf(path)
        total, idx = doc.page_count, page_no
    try:
        if page_no >= total:
            raise IndexError(f"page {page_no + 1} of {total} in {fname}")
        page = doc[idx]
        W, H = page.rect.width, page.rect.height  # visual (rotation-aware)
        clip = fitz.Rect(x0 * W, y0 * H, x1 * W, y1 * H)
        if grid_ppf:
            _draw_grid(page, clip, grid_ppf)   # under the shapes overlay
        if ann is not None:
            _draw_overlay(page, ann, sheet_key, max(clip.width, clip.height))
        zoom = px / max(clip.width, clip.height, 1.0)
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip)
        meta = {
            "sheet": sheet_key, "page": page_no + 1, "pages": total,
            "page_pt": [round(W, 2), round(H, 2)], "rotation": page.rotation,
            "crop": [x0, y0, x1, y1], "img_px": [pix.width, pix.height],
            "overlay": ann is not None, "grid_ppf": grid_ppf or 0,
            "text_legibility": {
                "reference_font_pt": 8,
                "reference_text_height_px": round(8*zoom,2),
                "small_text_risk": 8*zoom < 12,
                "instruction": "This reference-size estimate does not certify legibility. Prefer native text/cells. For raster dimensions use a tight crop, compare every digit and retain uncertainty if unclear; an overview is not verified dimension evidence.",
            },
        }
        return pix.tobytes("png"), meta
    finally:
        doc.close()
