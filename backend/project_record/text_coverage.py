"""Which sheets hold drawing text the index never read: raster (scanned or pasted-in) regions with no indexed text.

A sheet whose schedule, notes or details are a raster image (a scanned sheet, a 1-bit CCITT schedule pasted into a
CAD sheet, a run of scanned listing pages) carries text only as pixels. The index reads the PDF's text layer and its
stroked vector glyphs ("ink"), so neither the record nor the full-text search sees what such an image prints, and
"X is not printed anywhere in the set" cannot be established over it.

Measured deterministically from the source PDF with PDFium (pypdfium2), once per source sha256 and cached under the
project's index directory (index/text_coverage/<sha>.v<N>.json), then judged against the index's own items at record
build (cheap: no PDF is opened on a rebuild):

  per page (cached)  image_fraction: the share of the page under raster images (a 64x64 occupancy grid, so tiles and
                     overlaps count once); text_chars / text_objects: the PDF text layer; images: each raster image of
                     at least IMAGE_MIN_FRACTION of the page with its box in the displayed (rotated) frame, normalized
                     like the index's item boxes, and its bits per pixel, colour space and effective dpi.
  per sheet (build)  an image is a text-bearing candidate when it is bilevel (1 bit per pixel: a scan or a pasted
                     CCITT/JBIG2 schedule), or greyscale at DOC_MIN_DPI or more (a scanned document page), or it covers
                     WHOLE_PAGE_FRACTION of the page (a full-sheet scan in any colour). A candidate is unread when the
                     index holds fewer than READ_CHARS_PER_PAGE x its page share (and at most READ_CHARS_MIN) characters
                     inside it. Photos, renderings and logos (colour, or greyscale under DOC_MIN_DPI) are never
                     candidates, nor is an image the index read text over (OCR, or vector text drawn on top of it).
                     Images wholly inside the title-block strip (seals, logos, stamps) are not candidates either.
                     The sheet is "scanned" when its unread candidates cover UNREAD_MIN_FRACTION of the page or more.

Calibrated on real sets (2026-10-28): mo-carver E-601/P-601/M-601 (1-bit 400 dpi schedules, 4-19% of the page, 0
indexed chars inside) are scanned; office G020A (17 greyscale ~270 dpi UL listing pages, 60% of the page unread) and
A001A (a 187 dpi greyscale building-code excerpt, 2.9%) are scanned; office G000A (greyscale 78-130 dpi rendering and
map), colour photos and every vector sheet whose text is stroked glyphs (suny FA-001, usc A500: the index's ink reader
reads their notes) are not.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import threading
import time
from pathlib import Path

log = logging.getLogger("spline.project_record")

COVERAGE_VERSION = 1             # bump when the cached per-page measurement changes
GRID = 64                        # occupancy grid per page side for the image fraction
IMAGE_TINY_FRACTION = 1e-4       # images under this share of the page (hatch tiles, glyph bitmaps) are not gridded
IMAGE_MIN_FRACTION = 0.01        # images kept in the cache (a schedule or notes block is larger than 1% of a sheet)
MAX_IMAGES = 60                  # per page, largest first
DOC_MIN_DPI = 150                # greyscale images at or over this are document scans; under it, renderings and maps
WHOLE_PAGE_FRACTION = 0.5        # an image covering half the page is a sheet scan whatever its colour
READ_CHARS_PER_PAGE = 2000       # indexed characters a fully read sheet-sized region would hold, at the least
READ_CHARS_MIN = 40              # fewer indexed characters than this inside an image never make it "read"
UNREAD_MIN_FRACTION = 0.02       # unread text-bearing raster covering this share of the page marks the sheet scanned
TITLE_STRIP = (0.86, 0.88)       # an image wholly right of x / below y sits in the title block (seal, logo, stamp)
_IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def cache_path(project_dir: Path, sha: str) -> Path:
    return Path(project_dir) / "index" / "text_coverage" / f"{sha}.v{COVERAGE_VERSION}.json"










def source_measure(project_dir: Path, name: str, sha: str) -> tuple[dict[int, dict] | None, str]:
    """The per-page measure of one source PDF, as the Plan Indexer's result stored it (drawings.text_coverage).
    (None, why) when the set was not measured."""
    project_dir = Path(project_dir)
    if not re.fullmatch(r"[0-9a-f]{16,64}", sha or ""):
        return None, "no source sha256"
    path = cache_path(project_dir, sha)
    try:
        doc = json.loads(path.read_text())
        if doc.get("version") == COVERAGE_VERSION and isinstance(doc.get("pages"), dict):
            return {int(k): v for k, v in doc["pages"].items()}, "cached"
    except (OSError, ValueError):
        pass
    import index_cache
    if index_cache.recall(sha, str(name or ""), path):   # an earlier project's measure of these bytes
        try:
            doc = json.loads(path.read_text())
            if doc.get("version") == COVERAGE_VERSION and isinstance(doc.get("pages"), dict):
                return {int(k): v for k, v in doc["pages"].items()}, "cached"
        except (OSError, ValueError):
            pass
    # measured by the Plan Indexer (its result's drawings.text_coverage), never here
    return None, "not measured: index the set with the Plan Indexer"


def _chars_inside(page: dict | None, box) -> int:
    """Indexed characters (any reader: text layer, stroked glyphs, OCR) whose item centre lies inside `box`."""
    n = 0
    pad = 0.002
    for it in (page or {}).get("items") or []:
        if not isinstance(it, (list, tuple)) or len(it) < 5:
            continue
        try:
            cx, cy = (float(it[1]) + float(it[3])) / 2, (float(it[2]) + float(it[4])) / 2
        except (TypeError, ValueError):
            continue
        if box[0] - pad <= cx <= box[2] + pad and box[1] - pad <= cy <= box[3] + pad:
            n += len(str(it[0]).strip())
    return n


def _union_fraction(boxes) -> float:
    grid = bytearray(GRID * GRID)
    for b in boxes:
        gx0, gy0 = max(0, int(b[0] * GRID)), max(0, int(b[1] * GRID))
        gx1, gy1 = min(GRID, max(gx0 + 1, round(b[2] * GRID))), min(GRID, max(gy0 + 1, round(b[3] * GRID)))
        for gy in range(gy0, gy1):
            grid[gy * GRID + gx0:gy * GRID + gx1] = b"\x01" * (gx1 - gx0)
    return sum(grid) / (GRID * GRID)


def judge(measure: dict, page: dict | None) -> dict:
    """A sheet's text coverage from its page measure and its index page: {scanned, image_fraction, text_chars,
    text_objects, unread_fraction, unread_regions[bbox_norm], kind}. kind: "sheet" (a scan of the whole sheet),
    "regions" (raster blocks within a drawn sheet), or "" (nothing unread)."""
    out = {"scanned": False, "image_fraction": measure.get("image_fraction", 0.0),
           "text_chars": measure.get("text_chars", 0), "text_objects": measure.get("text_objects", 0)}
    unread = []
    for img in measure.get("images") or []:
        frac = float(img.get("fraction") or 0)
        doc_like = img.get("bpp") == 1 or (img.get("gray") and float(img.get("dpi") or 0) >= DOC_MIN_DPI)
        if not (doc_like or frac >= WHOLE_PAGE_FRACTION):
            continue
        box = img.get("bbox_norm") or []
        if len(box) != 4 or (frac < WHOLE_PAGE_FRACTION and (box[0] >= TITLE_STRIP[0] or box[1] >= TITLE_STRIP[1])):
            continue
        inside = _chars_inside(page, box)
        if inside >= max(READ_CHARS_MIN, READ_CHARS_PER_PAGE * frac):
            continue
        unread.append(box)
    frac = round(_union_fraction(unread), 4) if unread else 0.0
    out["unread_fraction"] = frac
    if unread and frac >= UNREAD_MIN_FRACTION:
        out["scanned"] = True
        out["kind"] = "sheet" if frac >= WHOLE_PAGE_FRACTION else "regions"
        out["unread_regions"] = unread[:12]
    return out


def read(project_dir: Path, files: list[dict], pages_by_sheet: dict, sheet_page) -> tuple[dict, dict]:
    """({sheet key: coverage}, block) for every sheet whose source PDF is in the project. block: {scanned: [sheet key],
    measured, unmeasured, status{file: how}, ms}."""
    t = time.monotonic()
    by_name = {f.get("name"): f for f in files if f.get("name") and not f.get("superseded_by")}
    measures, status = {}, {}
    if os.environ.get("OTP_RECORD_TEXT_COVERAGE", "on") == "off":
        return {}, {"scanned": [], "measured": 0, "unmeasured": len(pages_by_sheet), "status": {"*": "off"}, "ms": 0}
    out, unmeasured = {}, 0
    for key, page in pages_by_sheet.items():
        name, page_no = sheet_page(key)
        f = by_name.get(name)
        if f is None:
            unmeasured += 1
            continue
        if name not in measures:
            measures[name], status[name] = source_measure(project_dir, name, f.get("sha256") or "")
        m = (measures[name] or {}).get(page_no)
        if not m or m.get("failed"):
            unmeasured += 1
            continue
        out[key] = judge(m, page)
    block = {"scanned": sorted((k for k, v in out.items() if v["scanned"]), key=lambda k: (sheet_page(k)[0], sheet_page(k)[1])),
             "measured": len(out), "unmeasured": unmeasured, "status": status,
             "ms": int((time.monotonic() - t) * 1000)}
    return out, block
