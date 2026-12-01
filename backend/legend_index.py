"""The legend index: every legend on every sheet, read once at index time, for every trade.

Why (scratchpad hatch study, Office Building A161A, 2026-10-27): the sheet's FINISH PLAN LEGEND (five 72 pt hatch swatches,
bare codes centred beside them, descriptions on their own lines) was invisible to the only floor-hatch legend finder
the app had then (a "FLOOR ... LEGEND" title, one-line "CODE - description" entries, swatch tops aligned with the
code), the plan's own scope key ("CROSS HATCH INDICATES AREAS NOT PART OF SCOPE") was read by nothing, and each trade
kept its own narrower legend reader. This module is the one deterministic reader they share:

* TITLES: any "... LEGEND" / "... KEY" / "SYMBOLS" / "WALL TYPES" / "PARTITION TYPES" heading (KEY PLAN, KEY NOTES,
  KEYNOTE legends, ABBREVIATIONS and references such as "SEE FINISH LEGEND ON A-601" are not legends of graphics).
* ENTRIES: a graphic (hatch swatch, symbol drawing, line sample) paired with its text: code right, left or under the
  swatch, a bare code with description lines above/below it inside the swatch's height, descriptions over several
  lines. Symbol legends go through the canvas's own legend reader (legendlearn.ts via reading_cli, as
  electrical_symbols.legend_rows does); WALL TYPES through wall_types.legend; everything else through the swatch reader
  here. Scope keys ("X INDICATES ... NOT PART OF SCOPE", "SHADED AREA NOT IN CONTRACT") are read anywhere on a sheet.
* SIGNATURES, from the PDF's vectors (electrical_cache.sheet_ink, the fast PDFium reader), never a raster: a hatch
  swatch's stroke families (angle, spacing, continuity), angle histogram, stroke width, colour, ink density, curve and
  fill share; a symbol's normalised segments (electrical_symbols.build_template rebuilds a template from them); a line
  sample's dash pattern, width and colour.

Stored per plan file under ``index/legends.json.gz`` keyed by the file's sha256 and LEGEND_VERSION (bump it whenever
the reader changes: every file is re-read on the next index pass). A sheet that failed to read is recorded with its
error, never left silently empty.

Public API: read(project_dir) -> entries; for_sheet(project_dir, sheet_id); match_hatch(project_dir, sheet_id,
polygon_norm) -> [(code, score)]; build(project_dir, files) (the index step).
"""
from __future__ import annotations

import gzip
import json
import logging
import math
import os
import re
import time
from pathlib import Path


LEGEND_VERSION = "2026-10-27-1"
FILE_NAME = "legends.json.gz"
PX = 2.0                    # electrical_symbols.PX: sheet_ink is in canvas px, 2 per point

# ── titles ───────────────────────────────────────────────────────────────────


# ── scope keys ───────────────────────────────────────────────────────────────


# ── entries ──────────────────────────────────────────────────────────────────


# ── storage ──────────────────────────────────────────────────────────────────

def _path(project_dir: Path) -> Path:
    return Path(project_dir) / "index" / FILE_NAME


_LOADED: dict = {}          # path -> ((mtime_ns, size), doc): the summary and the readers ask often


def _load(project_dir: Path) -> dict:
    p = _path(project_dir)
    try:
        st = p.stat()
        sig = (st.st_mtime_ns, st.st_size)
        hit = _LOADED.get(str(p))
        if hit and hit[0] == sig:
            return hit[1]
        doc = json.loads(gzip.decompress(p.read_bytes()))
        doc = doc if isinstance(doc, dict) else {}
        if len(_LOADED) >= 8:
            _LOADED.pop(next(iter(_LOADED)))
        _LOADED[str(p)] = (sig, doc)
        return doc
    except (OSError, ValueError, EOFError):
        return {}


def _save(project_dir: Path, doc: dict) -> None:
    p = _path(project_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + f".{os.getpid()}.tmp")
    tmp.write_bytes(gzip.compress(json.dumps(doc, separators=(",", ":")).encode(), 6))
    os.replace(tmp, p)


def read(project_dir: Path) -> list[dict]:
    """Every legend entry of the project's current plan files (the stored index; nothing is read from the PDFs)."""
    import plan_reading
    plan_reading.require()   # reading results are the Plan Indexer (plan_reading.py)
    doc = _load(project_dir)
    out = []
    for f in (doc.get("files") or {}).values():
        if f.get("version") != LEGEND_VERSION:
            continue
        out.extend(f.get("entries") or [])
    return out


def for_sheet(project_dir: Path, sheet_id: str) -> list[dict]:
    import plan_reading
    plan_reading.require()   # reading results are the Plan Indexer (plan_reading.py)
    return [e for e in read(project_dir) if e.get("sheet_id") == sheet_id]


def indexed(project_dir: Path, sheet_id: str) -> bool:
    """True when the stored index has read the file this sheet belongs to at this LEGEND_VERSION (then an empty
    for_sheet means the sheet has no legend, not that it was never read)."""
    name = sheet_id.rsplit("#", 1)[0] if "#" in sheet_id and sheet_id.rsplit("#", 1)[1].isdigit() else sheet_id
    return any(f.get("name") == name and f.get("version") == LEGEND_VERSION
               for f in (_load(project_dir).get("files") or {}).values())


def stale(project_dir: Path, files: list[dict]) -> bool:
    """True when a current plan file has no legend read at this LEGEND_VERSION (the index pass reads it)."""
    have = _load(project_dir).get("files") or {}
    return any((have.get(f["sha256"]) or {}).get("version") != LEGEND_VERSION
               for f in files if f.get("sha256") and not f.get("superseded_by"))


def status(project_dir: Path) -> dict:
    """The summary plan_index.summary carries: per file legends/entries/kinds/failures."""
    doc = _load(project_dir)
    files = doc.get("files") or {}
    kinds: dict = {}
    legends = entries = 0
    failed = []
    stale = 0
    for sha, f in files.items():
        if f.get("version") != LEGEND_VERSION:
            stale += 1
            continue
        legends += len(f.get("legends") or [])
        for e in f.get("entries") or []:
            entries += 1
            kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
        for fl in f.get("failures") or []:
            failed.append({"file": f.get("name"), **fl})
    return {"version": LEGEND_VERSION, "files": len(files) - stale, "stale_files": stale, "legends": legends,
            "entries": entries, "kinds": kinds, "failures": failed[:50], "failures_total": len(failed)}


# ── text ─────────────────────────────────────────────────────────────────────

class _Line:
    __slots__ = ("text", "x0", "y0", "x1", "y1")

    def __init__(self, text, x0, y0, x1, y1):
        self.text, self.x0, self.y0, self.x1, self.y1 = text, x0, y0, x1, y1

    @property
    def h(self):
        return self.y1 - self.y0

    @property
    def cy(self):
        return (self.y0 + self.y1) / 2

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2

    def box(self):
        return [self.x0, self.y0, self.x1, self.y1]


def _sheet_lines(source_dir: Path, sheet_id: str, W: float, H: float) -> list[_Line]:
    """The sheet's text lines in page points (electrical_circuits.all_lines, cached per source file); split at wide
    gaps so a code and a column of descriptions are separate lines."""
    from electrical_circuits import all_lines
    out = []
    for ln in all_lines(source_dir, sheet_id, split_columns=True):
        t = str(ln.get("text") or "").strip()
        b = ln.get("bbox")
        if not (t and b and len(b) == 4):
            continue
        cur = _Line(t, b[0] * W, b[1] * H, b[2] * W, b[3] * H)
        prev = out[-1] if out else None
        # all_lines cuts a line at a gap over 0.3 of the text height, which splits ordinary word spaces in some
        # fonts ("SHEET NOTE | KEYS"): pieces of one row closer than a text height are one line again
        if (prev is not None and abs(prev.cy - cur.cy) <= 0.3 * max(prev.h, cur.h, 1.0)
                and -0.5 * cur.h <= cur.x0 - prev.x1 <= 1.0 * max(prev.h, cur.h)):
            out[-1] = _Line(prev.text + " " + cur.text, prev.x0, min(prev.y0, cur.y0), max(prev.x1, cur.x1),
                            max(prev.y1, cur.y1))
            continue
        out.append(cur)
    return out


# ── ink ──────────────────────────────────────────────────────────────────────

class _Ink:
    """A sheet's visible linework in page points with per-segment style (sheet_ink, fast PDFium reader)."""

    def __init__(self, ink: dict):
        import numpy as np
        self.W, self.H = ink["page_pt"]
        segs = np.asarray(ink["segs"], dtype=np.float32) / PX
        n = len(segs)
        lum = ink.get("lum")
        lum = np.asarray(lum, dtype=np.int16) if lum is not None and len(lum) == n else np.zeros(n, np.int16)
        vis = lum < 250
        self.segs = segs[vis]
        self.lum = lum[vis]
        fl = ink.get("flags")
        self.flags = (np.asarray(fl, dtype=np.uint8) if fl is not None and len(fl) == n else np.zeros(n, np.uint8))[vis]
        w = ink.get("width")
        self.width = (np.asarray(w, dtype=np.float32) if w is not None and len(w) == n else np.full(n, -1.0, np.float32))[vis]
        c = ink.get("rgb")
        self.rgb = (np.asarray(c, dtype=np.uint32) if c is not None and len(c) == n else np.zeros(n, np.uint32))[vis]
        self.fills = [([np.asarray(r, np.float32) / PX for r in rings], lum) for rings, lum in (ink.get("fills") or [])]
        self.mx = (self.segs[:, 0] + self.segs[:, 2]) / 2
        self.my = (self.segs[:, 1] + self.segs[:, 3]) / 2
        self.len = np.hypot(self.segs[:, 2] - self.segs[:, 0], self.segs[:, 3] - self.segs[:, 1])

    def within(self, x0, y0, x1, y1, pad=0.5):
        """Indices of segments with both ends inside the box."""
        import numpy as np
        s = self.segs
        m = ((np.minimum(s[:, 0], s[:, 2]) >= x0 - pad) & (np.maximum(s[:, 0], s[:, 2]) <= x1 + pad)
             & (np.minimum(s[:, 1], s[:, 3]) >= y0 - pad) & (np.maximum(s[:, 1], s[:, 3]) <= y1 + pad))
        return np.nonzero(m)[0]

    def fill_share(self, box) -> tuple[float, int | None]:
        """Share of the box covered by solid fills that lie inside it, and their median luminance."""
        x0, y0, x1, y1 = box
        area = max(1e-6, (x1 - x0) * (y1 - y0))
        tot, lums = 0.0, []
        for rings, lum in self.fills:
            for r in rings:
                if len(r) < 3:
                    continue
                if r[:, 0].min() < x0 - 1 or r[:, 0].max() > x1 + 1 or r[:, 1].min() < y0 - 1 or r[:, 1].max() > y1 + 1:
                    continue
                a = 0.5 * abs(float((r[:, 0] * (list(r[1:, 1]) + [r[0, 1]]) - r[:, 1] * (list(r[1:, 0]) + [r[0, 0]])).sum()))
                tot += a
                lums.append(lum)
        lums.sort()
        return min(1.0, tot / area), (lums[len(lums) // 2] if lums else None)


# ── signatures ───────────────────────────────────────────────────────────────

ANGLE_BINS = 12             # 15 degree bins, centred on 0, 15, ... 165
FAMILY_MIN_SHARE = 0.05
OFFSET_TOL = 0.35


def _angles(s):
    import numpy as np
    return np.degrees(np.arctan2(s[:, 3] - s[:, 1], s[:, 2] - s[:, 0])) % 180.0


def _border_mask(s, box, tol=1.0):
    """Segments lying on the box's edges (the swatch frame)."""
    import numpy as np
    x0, y0, x1, y1 = box
    horiz = np.abs(s[:, 1] - s[:, 3]) <= 0.3
    vert = np.abs(s[:, 0] - s[:, 2]) <= 0.3
    on_h = horiz & ((np.abs(s[:, 1] - y0) <= tol) | (np.abs(s[:, 1] - y1) <= tol))
    on_v = vert & ((np.abs(s[:, 0] - x0) <= tol) | (np.abs(s[:, 0] - x1) <= tol))
    return on_h | on_v


def _families(s, lengths, angles, straight):
    """Parallel stroke families: [{angle, share, spacing, regular, continuity, lines}]."""
    import numpy as np
    tot = float(lengths[straight].sum())
    if tot <= 0:
        return []
    fams = []
    used = np.zeros(len(s), bool)
    for _ in range(4):
        cand = straight & ~used
        if not cand.any():
            break
        hist, edges = np.histogram(angles[cand], bins=36, range=(0, 180), weights=lengths[cand])
        # circular: the 0 and 180 ends are one direction
        b = int(np.argmax(hist))
        centre = (edges[b] + edges[b + 1]) / 2
        diff = np.abs(((angles - centre + 90) % 180) - 90)
        member = cand & (diff <= 7.5)
        share = float(lengths[member].sum()) / tot
        if share < FAMILY_MIN_SHARE:
            break
        used |= member
        a = angles[member]
        ang = float(centre + np.median(((a - centre + 90) % 180) - 90)) % 180
        th = math.radians(ang)
        mx, my = (s[member, 0] + s[member, 2]) / 2, (s[member, 1] + s[member, 3]) / 2
        off = -math.sin(th) * mx + math.cos(th) * my
        along0 = math.cos(th) * s[member, 0] + math.sin(th) * s[member, 1]
        along1 = math.cos(th) * s[member, 2] + math.sin(th) * s[member, 3]
        order = np.argsort(off)
        o, lw = off[order], lengths[member][order]
        groups, weights = [[o[0]]], [float(lw[0])]
        for v, w in zip(o[1:], lw[1:]):
            if v - groups[-1][-1] <= OFFSET_TOL:
                groups[-1].append(v)
                weights[-1] += float(w)
            else:
                groups.append([v])
                weights.append(float(w))
        centres = np.array([np.mean(g) for g in groups])
        wts = np.array(weights)
        # the period from the strong lines: a room's furniture and tag edges add short parallel strokes between hatch
        # lines (Office Building A161A restrooms), which would halve a plain median spacing
        strong = wts >= 0.35 * float(np.quantile(wts, 0.8)) if len(wts) >= 3 else np.ones(len(wts), bool)
        d = np.diff(centres[strong])
        spacing = float(np.median(d)) if len(d) else None
        regular = float(np.mean(np.abs(d - spacing) <= 0.25 * spacing)) if len(d) and spacing > 0 else 0.0
        span_across = float(o[-1] - o[0]) if len(o) else 0.0
        # continuity: inked length per line over that line's span (1 = unbroken lines, low = ticks / dashes)
        lo, hi = np.minimum(along0, along1), np.maximum(along0, along1)
        lab = np.searchsorted(centres - OFFSET_TOL, off) - 1
        cont = []
        for g in range(len(centres)):
            m = lab == g
            if not m.any():
                continue
            span = float(hi[m].max() - lo[m].min())
            if span > 0:
                cont.append(min(1.0, float((hi[m] - lo[m]).sum()) / span))
        seg_med = float(np.median(lengths[member]))
        fams.append({"angle": round(ang, 1), "share": round(share, 3),
                     "spacing": round(spacing, 2) if spacing is not None else None, "span": round(span_across, 2),
                     "regular": round(regular, 2), "continuity": round(float(np.median(cont)) if cont else 0.0, 2),
                     "lines": len(centres), "strong_lines": int(strong.sum()), "seg_len": round(seg_med, 2)})
    return fams


def hatch_signature(ink: _Ink, idx, box, *, exclude_border: bool = True) -> dict:
    """The vector signature of the hatch inside ``box`` drawn by the segments ``idx``."""
    import numpy as np
    x0, y0, x1, y1 = box
    area = max(1e-6, (x1 - x0) * (y1 - y0))
    s = ink.segs[idx]
    keep = ~_border_mask(s, box) if exclude_border and len(s) else np.ones(len(s), bool)
    ii = np.asarray(idx)[keep]
    s = ink.segs[ii]
    L = ink.len[ii]
    fl = ink.flags[ii]
    curve = (fl & 1) == 1
    straight = ~curve & (L > 0.05)
    tot = float(L.sum())
    angles = _angles(s) if len(s) else np.zeros(0)
    hist = np.zeros(ANGLE_BINS)
    if straight.any():
        b = np.floor(((angles[straight] + 7.5) % 180) / (180 / ANGLE_BINS)).astype(int) % ANGLE_BINS
        np.add.at(hist, b, L[straight])
        hist = hist / max(1e-9, hist.sum())
    fams = _families(s, L, angles, straight) if len(s) else []
    for f in fams:                       # the box's extent across the family: a lone line's period is at least this
        th = math.radians(f["angle"])
        f["lines_extent"] = round(abs(math.sin(th)) * (x1 - x0) + abs(math.cos(th)) * (y1 - y0), 1)
        # how much of the box the family's lines cover across it: a hatch fills its area (1), a stair's handrails or a
        # counter's edges are a few parallel lines in one part of a room
        f["fill_across"] = round(min(1.0, f["strong_lines"] * f["spacing"] / f["lines_extent"]), 2) \
            if f.get("spacing") and f["lines_extent"] > 0 else None
    widths = ink.width[ii]
    widths = widths[widths >= 0]
    fill, fill_lum = ink.fill_share(box)
    rgb = None
    if len(ii):
        vals, counts = np.unique(ink.rgb[ii], return_counts=True)
        rgb = "#%06x" % int(vals[int(np.argmax(counts))])
    return {"type": "hatch", "segments": int(len(ii)), "density": round(tot / area, 4),
            "curve_share": round(float(L[curve].sum()) / tot, 3) if tot else 0.0,
            "angle_hist": [round(float(v), 3) for v in hist], "families": fams,
            "stroke_width": round(float(np.median(widths)), 3) if len(widths) else None,
            "lum": int(np.median(ink.lum[ii])) if len(ii) else None, "rgb": rgb,
            "fill_share": round(fill, 3), "fill_lum": fill_lum,
            "size_pt": [round(x1 - x0, 1), round(y1 - y0, 1)]}


def _spacing_distance(f: dict, g: dict) -> float:
    """0 (same period) .. 1 (twice or half as far apart, or worse). A family of one line (a 2x2 tile swatch) only
    says the period is at least the swatch's extent across it."""
    fs, gs = f.get("spacing"), g.get("spacing")
    if fs and gs:
        return min(1.0, abs(math.log(max(fs, 0.2) / max(gs, 0.2))) / math.log(2))
    if fs is None and gs is None:
        return 0.0
    known, lone = (fs, g) if fs else (gs, f)
    bound = max(lone.get("lines_extent") or 0.0, 1.0)
    return 0.0 if known >= 0.6 * bound else min(1.0, abs(math.log(max(known, 0.2) / bound)) / math.log(2))


ROTATED_PENALTY = 0.03


def _rotated(sig: dict, deg: int) -> dict:
    """The signature of the same hatch drawn turned by ``deg`` (a multiple of 15)."""
    out = dict(sig)
    k = (deg // (180 // ANGLE_BINS)) % ANGLE_BINS
    h = list(sig.get("angle_hist") or [0.0] * ANGLE_BINS)
    out["angle_hist"] = h[-k:] + h[:-k] if k else h
    out["families"] = [{**f, "angle": (f["angle"] + deg) % 180} for f in sig.get("families") or []]
    return out


def compare_hatch(a: dict, b: dict, *, rotations=(0, 90)) -> float:
    """Similarity in [0, 1] of two hatch signatures (a region's against a swatch's). A plan often turns a legend's
    hatch (A161A: the 2nd floor restrooms' brick runs vertical, the legend's horizontal), so the swatch is also tried
    turned 90 degrees, at a small cost."""
    if not a or not b:
        return 0.0
    best = 0.0
    for deg in rotations:
        v = _compare(a, _rotated(b, deg) if deg else b) - (ROTATED_PENALTY if deg else 0.0)
        best = max(best, v)
    return round(best, 4)


def _compare(a: dict, b: dict) -> float:
    import numpy as np
    da = 0.5 * float(np.abs(np.asarray(a["angle_hist"]) - np.asarray(b["angle_hist"])).sum())
    dc = abs(a["curve_share"] - b["curve_share"])
    ea, eb = a["density"], b["density"]
    dd = min(1.0, abs(math.log((ea + 0.005) / (eb + 0.005))) / math.log(4))
    dfill = abs(a["fill_share"] - b["fill_share"])
    # families: each family of b matched to the nearest-angle family of a
    fa, fb = a.get("families") or [], b.get("families") or []
    if not fa and not fb:
        dfam = 0.0
    elif not fa or not fb:
        dfam = 1.0
    else:
        tot, wsum, worst = 0.0, 0.0, 0.0
        for g in fb:
            best = None
            for f in fa:
                dang = abs(((f["angle"] - g["angle"]) + 90) % 180 - 90)
                if dang > 10:
                    continue
                sp = _spacing_distance(f, g)
                d = 0.6 * min(1.0, sp) + 0.4 * abs(f["continuity"] - g["continuity"])
                cov_a, cov_b = f.get("fill_across"), g.get("fill_across")
                if cov_a is not None and cov_b is not None and cov_b >= 0.7 and cov_a < 0.6:
                    d = min(1.0, d + (0.6 - cov_a))      # the swatch's family fills it; the region's does not
                best = d if best is None else min(best, d)
            tot += g["share"] * (1.0 if best is None else best)
            wsum += g["share"]
            if g["share"] >= 0.15:          # every substantial family of the swatch must be there, not just most ink
                worst = max(worst, 1.0 if best is None else best)
        unmatched_a = sum(f["share"] for f in fa if all(abs(((f["angle"] - g["angle"]) + 90) % 180 - 90) > 10 for g in fb))
        mean = tot / max(wsum, 1e-9)
        dfam = min(1.0, 0.75 * (0.5 * mean + 0.5 * worst) + 0.25 * unmatched_a)
    dw = 0.0
    if a.get("stroke_width") and b.get("stroke_width"):
        dw = min(1.0, abs(math.log(max(a["stroke_width"], 0.05) / max(b["stroke_width"], 0.05))) / math.log(4))
    d = 0.15 * da + 0.45 * dfam + 0.15 * dd + 0.1 * dc + 0.1 * dfill + 0.05 * dw
    return max(0.0, 1.0 - d)


# ── the swatch reader ────────────────────────────────────────────────────────


# ── scope keys ───────────────────────────────────────────────────────────────


# ── the sheet ────────────────────────────────────────────────────────────────


# ── symbol legends (legendlearn, the canvas's reader) ─────────────────────────


# ── wall types (wall_types.legend, the framing takeoff's reader) ─────────────


# ── the index step ───────────────────────────────────────────────────────────

CANDIDATE_RE = re.compile(r"LEGEND|\bKEY\b|SYMBOLS|WALL\s+TYPES?|PARTITION\s+TYPES?|INDICATES|NOT\s+IN\s+CONTRACT|"
                          r"NOT\s+PART\s+OF", re.I)


def candidate_pages(pages: list[dict]) -> list[int]:
    """Pages (1-based) whose indexed text holds a legend title or a scope key: only these are read."""
    out = []
    for p in pages or []:
        lines = p.get("lines") or []
        items = p.get("items") or []
        texts = [str(ln[0]) for ln in lines if isinstance(ln, list) and ln] or [str(it[0]) for it in items if isinstance(it, list) and it]
        if any(CANDIDATE_RE.search(t) for t in texts):
            out.append(int(p.get("page") or 0))
    return [n for n in out if n > 0]


def _page_count(path: Path) -> int:
    try:
        import pdfdoc
        with pdfdoc.open_pdf(path) as doc:
            return doc.page_count
    except Exception:  # noqa: BLE001
        return 0


# ── hatch matching ───────────────────────────────────────────────────────────

HATCH_KINDS = ("hatch", "ceiling", "scope")
BOOK_SCORE = 0.85           # a match a caller may propose (as pencil) without asking: score at least this ...
BOOK_MARGIN = 0.10          # ... and this far ahead of the runner-up; anything else is a review question
MIN_REGION_INK = 0.02       # ink density (pt per pt^2) under which a region is called unhatched


def _rings(polygon_norm) -> list:
    """[exterior, *holes] from a ring, a list of rings, or a shapely-like {"rings": ...}."""
    if isinstance(polygon_norm, dict):
        polygon_norm = polygon_norm.get("rings") or polygon_norm.get("verts") or []
    if polygon_norm and isinstance(polygon_norm[0][0], (int, float)):
        return [polygon_norm]
    return list(polygon_norm)


class _Sub:
    """A selection of a sheet's ink (clipped segments carry their source segment's style), shaped like _Ink for the
    signature functions."""

    def __init__(self, ink: _Ink, segs, src_idx):
        import numpy as np
        self.W, self.H, self.fills = ink.W, ink.H, ink.fills
        self.segs = np.asarray(segs, np.float32).reshape(-1, 4)
        src_idx = np.asarray(src_idx, int)
        self.lum, self.flags = ink.lum[src_idx], ink.flags[src_idx]
        self.width, self.rgb = ink.width[src_idx], ink.rgb[src_idx]
        self.mx = (self.segs[:, 0] + self.segs[:, 2]) / 2
        self.my = (self.segs[:, 1] + self.segs[:, 3]) / 2
        self.len = np.hypot(self.segs[:, 2] - self.segs[:, 0], self.segs[:, 3] - self.segs[:, 1])

    def fill_share(self, box):
        return _Ink.fill_share(self, box)


def clip_to(ink: _Ink, poly) -> _Sub:
    """The sheet's ink clipped to a polygon (page points): a hatch drawn as long lines across a whole floor is cut to
    the region, not dropped."""
    import numpy as np
    import shapely
    from shapely import contains_xy
    x0, y0, x1, y1 = poly.bounds
    s = ink.segs
    hit = np.nonzero((np.maximum(s[:, 0], s[:, 2]) >= x0) & (np.minimum(s[:, 0], s[:, 2]) <= x1)
                     & (np.maximum(s[:, 1], s[:, 3]) >= y0) & (np.minimum(s[:, 1], s[:, 3]) <= y1))[0]
    if not len(hit):
        return _Sub(ink, np.zeros((0, 4)), np.zeros(0, int))
    hs = s[hit]
    inside = contains_xy(poly, hs[:, 0], hs[:, 1]) & contains_xy(poly, hs[:, 2], hs[:, 3])
    segs = [hs[inside]]
    src = [hit[inside]]
    cross = np.nonzero(~inside)[0]
    if len(cross):
        lines = shapely.linestrings(hs[cross].reshape(-1, 2, 2).astype(np.float64))
        inter = shapely.intersection(lines, poly)
        parts, which = shapely.get_parts(inter, return_index=True)
        if len(parts):
            kinds = shapely.get_type_id(parts)
            ok = kinds == 1                                   # LineString pieces
            parts, which = parts[ok], which[ok]
            if len(parts):
                coords, owner = shapely.get_coordinates(parts, return_index=True)
                # a clipped straight segment is one straight piece: its first and last coordinates
                first = np.unique(owner, return_index=True)[1]
                last = np.r_[first[1:] - 1, len(owner) - 1]
                pieces = np.hstack([coords[first], coords[last]])
                segs.append(pieces)
                src.append(hit[cross[which]])
    allsegs = np.vstack([np.asarray(x, np.float64).reshape(-1, 4) for x in segs])
    allsrc = np.concatenate([np.asarray(x, int) for x in src])
    return _Sub(ink, allsegs, allsrc)


def region_signature(source_dir: Path, sheet_id: str, polygon_norm, *, ink: _Ink | None = None, lines=None,
                     inset_pt: float = 1.5) -> dict | None:
    """The hatch signature of a region of a sheet: its ink clipped to the polygon (shrunk off its walls), lettering
    left out."""
    import numpy as np
    from shapely.geometry import Polygon
    import electrical_cache
    if ink is None:
        ink = _Ink(electrical_cache.sheet_ink(Path(source_dir), sheet_id))
    W, H = ink.W, ink.H
    rings = _rings(polygon_norm)
    if not rings or len(rings[0]) < 3:
        return None
    poly = Polygon([(x * W, y * H) for x, y in rings[0]], [[(x * W, y * H) for x, y in r] for r in rings[1:] if len(r) >= 3]).buffer(0)
    inner = poly.buffer(-inset_pt)
    if inner.is_empty or inner.area < 25:
        return None
    x0, y0, x1, y1 = inner.bounds
    sub = clip_to(ink, inner)
    if lines is None:
        lines = _sheet_lines(Path(source_dir), sheet_id, W, H)
    keep = sub.len > 0.05
    if len(sub.segs) and lines:
        for ln in lines:
            if ln.x1 < x0 or ln.x0 > x1 or ln.y1 < y0 or ln.y0 > y1:
                continue
            keep &= ~((sub.mx >= ln.x0 - 1) & (sub.mx <= ln.x1 + 1) & (sub.my >= ln.y0 - 1) & (sub.my <= ln.y1 + 1))
    idx = np.nonzero(keep)[0]
    sig = hatch_signature(sub, idx, (x0, y0, x1, y1), exclude_border=False)
    # density over the polygon's own area, not its bounding box
    area = max(1e-6, inner.area)
    sig["density"] = round(float(sub.len[idx].sum()) / area, 4) if len(idx) else 0.0
    sig["fill_share"] = _poly_fill_share(ink, inner)
    sig["area_pt2"] = round(area, 1)
    return sig


def _poly_fill_share(ink: _Ink, poly) -> float:
    from shapely.geometry import Polygon
    tot = 0.0
    x0, y0, x1, y1 = poly.bounds
    for rings, _lum in ink.fills:
        for r in rings:
            if len(r) < 3 or r[:, 0].max() < x0 or r[:, 0].min() > x1 or r[:, 1].max() < y0 or r[:, 1].min() > y1:
                continue
            try:
                tot += Polygon(r.tolist()).buffer(0).intersection(poly).area
            except Exception:  # noqa: BLE001
                continue
    return round(min(1.0, tot / max(1e-6, poly.area)), 3)


def match_hatch(project_dir: Path, sheet_id: str, polygon_norm, *, entries: list[dict] | None = None,
                source_dir: Path | None = None) -> list[tuple[str, float]]:
    """[(code, score)] best first: the region's vector hatch against the sheet's legend swatches (hatch, ceiling and
    scope keys; a scope key without a code is named ``scope:<effect>``). [] when the sheet has no swatch legend; a
    region with almost no ink scores every swatch low and adds ("none", score)."""
    entries = for_sheet(project_dir, sheet_id) if entries is None else entries
    sw = [e for e in entries if e.get("kind") in HATCH_KINDS and (e.get("signature") or {}).get("type") == "hatch"]
    if not sw:
        return []
    src = Path(source_dir) if source_dir else Path(project_dir) / "source"
    sig = region_signature(src, sheet_id, polygon_norm)
    if sig is None:
        return []
    return rank(sig, sw)


SCOPE_FAMILY_ANGLE = 10.0      # degrees: a scope key's stroke family is present in a region only within this ...
SCOPE_FAMILY_SPACING = 0.25    # ... and with a period within this fraction of the swatch's
SCOPE_MISSING_PENALTY = 0.25   # per substantial swatch family the region lacks (a single hatch is no cross-hatch)


def scope_penalty(sig: dict, swatch: dict) -> float:
    """What a scope key's match loses for each substantial stroke family of its swatch (share >= 0.15: both diagonals
    of a "cross hatch indicates not in scope" key) that the region does not draw at the same angle and period. A plank
    or tile pattern shares one direction with a cross-hatch at most; the scope key excludes an area from the takeoff
    without asking, so it must find the whole crossing pattern."""
    fa = sig.get("families") or []
    pen = 0.0
    for g in swatch.get("families") or []:
        if g.get("share", 0) < 0.15:
            continue
        ok = False
        for f in fa:
            if abs(((f["angle"] - g["angle"]) + 90) % 180 - 90) > SCOPE_FAMILY_ANGLE or f.get("share", 0) < 0.1:
                continue
            fs, gs = f.get("spacing"), g.get("spacing")
            if fs and gs and abs(fs - gs) <= SCOPE_FAMILY_SPACING * gs:
                ok = True
                break
        if not ok:
            pen += SCOPE_MISSING_PENALTY
    return pen


def rank(sig: dict, swatches: list[dict]) -> list[tuple[str, float]]:
    out = []
    for e in swatches:
        name = e.get("code") or (f"scope:{e.get('effect') or 'other'}" if e.get("kind") == "scope" else
                                 (e.get("description") or "?")[:40])
        score = compare_hatch(sig, e["signature"])
        if e.get("kind") == "scope":
            score = max(0.0, round(score - scope_penalty(sig, e["signature"]), 4))
        out.append((name, score))
    blank = sig["density"] < MIN_REGION_INK and sig["fill_share"] < 0.2
    if blank:
        out.append(("none", round(1.0 - sig["density"] / MIN_REGION_INK * 0.5, 4)))
    best: dict = {}
    for k, v in out:
        best[k] = max(v, best.get(k, 0.0))
    return sorted(best.items(), key=lambda kv: -kv[1])


