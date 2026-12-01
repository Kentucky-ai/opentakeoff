"""Seed sweep: count a repeated plan symbol, any trade, from ONE example (2026-10-22).

owner: "make sure all these fixes work for every symbol sweep across every trade, not just a small electrical
symbol". The legend matcher in electrical_symbols is not electrical: a template is a glyph's own vectors, scored
tessellation-invariantly on the sheet's linework with the messy-plan rules every trade needs —

- LOCAL INK: only strokes no longer than the symbol count as its ink (a wall through a receptacle, a duct line
  through a diffuser, a pipe into a valve, the end of a strip fixture or a wire is not the symbol);
- SHEET-SIDE FIT: the share of the spot's local ink the template explains (a symbol inside a bigger or different
  mark is withheld, and rows / ratios are arbitrated by explained ink minus leftovers);
- TEXT IS NOT A SYMBOL: a placement inside a text line is lettering (filled glyph outlines, a stroked "C" of a tag);
- RATIO: a seed drawn at another size than the plan's instances (an enlarged plan, a legend glyph) is re-fitted.

This module turns a marquee (rect) or a click (point) into that template and sweeps it over the target sheets.
The reply has the shape of the canvas sweep engine's (symbols.js sweepSheets) so symbol_sweep and
propose_symbol_count read it unchanged. Zero model calls.
"""
from __future__ import annotations

import math
from pathlib import Path

import electrical_symbols as es

POINT_WINDOW_PX = 90.0      # a clicked symbol lies within this of the click (canvas px)
POINT_MAX_STROKE_PX = 120.0  # strokes longer than this are walls / runs, never part of a clicked symbol
SEED_PAD_PX = 1.5
MIN_FILL_THICK_PX = 2.0     # a filled path thinner than this (canvas px) is a line the CAD drew as a polygon, not a fill


def _lines(source_dir: Path, key: str) -> list[dict]:
    from electrical_circuits import all_lines
    try:
        return all_lines(source_dir, key)
    except (FileNotFoundError, IndexError, OSError):
        return []


def seed_template(source_dir: Path, seed_key: str, seed: dict) -> dict:
    """The template of the marquee'd (rect, page fractions) or clicked (point) symbol:
    {segs (canvas px), pen, fills, inner_text, center_norm, rect_norm, segments, length_px, thin, why}."""
    np = es._np()
    ink = es.sheet_ink(source_dir, seed_key)
    W, H = ink["page_pt"]
    sx, sy = W * es.PX, H * es.PX
    segs = ink["segs"]
    vis = es.pen_mask(ink, None)
    rect = seed.get("rect")
    if not (isinstance(rect, (list, tuple)) and len(rect) == 4):
        rect = _rect_at_point(ink, seed["point"], vis)
    x0, y0, x1, y1 = rect[0] * sx - SEED_PAD_PX, rect[1] * sy - SEED_PAD_PX, rect[2] * sx + SEED_PAD_PX, rect[3] * sy + SEED_PAD_PX
    inside = vis & (np.minimum(segs[:, 0], segs[:, 2]) >= x0) & (np.maximum(segs[:, 0], segs[:, 2]) <= x1) \
        & (np.minimum(segs[:, 1], segs[:, 3]) >= y0) & (np.maximum(segs[:, 1], segs[:, 3]) <= y1)
    ts = segs[inside]
    lum = ink["lum"]
    pen = int(np.median(lum[inside])) if lum is not None and inside.any() else None
    if pen is not None and _mixed_pens(ts, lum[inside]):
        pen = None       # a symbol drawn in two pens (a green curb in its black box) is all of its ink, not the median's
    fills = [rings for rings, fl in ink.get("fills") or []
             if (pen is None or abs(fl - pen) <= es.PEN_TOL)
             and any(min(np.ptp(rg[:, 0]), np.ptp(rg[:, 1])) >= MIN_FILL_THICK_PX for rg in rings)   # a hairline drawn as a filled sliver is a stroke
             and all(x0 <= rg[:, 0].min() and rg[:, 0].max() <= x1 and y0 <= rg[:, 1].min() and rg[:, 1].max() <= y1
                     for rg in rings)]
    inner = [ln["text"] for ln in _lines(source_dir, seed_key)
             if x0 <= (ln["bbox"][0] + ln["bbox"][2]) / 2 * sx <= x1 and y0 <= (ln["bbox"][1] + ln["bbox"][3]) / 2 * sy <= y1
             and es._letters(ln["text"])]
    length = float(np.hypot(ts[:, 2] - ts[:, 0], ts[:, 3] - ts[:, 1]).sum()) if len(ts) else 0.0
    why = None
    if not len(ts):
        why = "no linework inside the seed — marquee the symbol itself"
    elif length < es.MIN_TEMPLATE_PX or len(ts) < 3:
        why = f"the seed is {len(ts)} segment(s) / {length:.0f} px of ink — a tick or a text stroke, not a symbol"
    else:
        why = es.distinctive(ts)
    cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    return {"segs": ts, "pen": pen, "fills": fills, "inner_text": " ".join(inner)[:12] or None,
            "center_norm": [round(cx, 6), round(cy, 6)], "rect_norm": [round(v, 6) for v in rect],
            "segments": int(len(ts)), "length_px": round(length, 1), "thin": why is not None, "why": why}


MIXED_PEN_SHARE = 0.15   # a second pen carrying at least this share of the symbol's ink makes it a multi-pen symbol


def _mixed_pens(ts, lum) -> bool:
    """True when the seed's ink is drawn in more than one pen: some of its ink (by length) lies outside the median
    pen's tolerance and is at least MIXED_PEN_SHARE of the whole. The sweep reads the sheet through ONE pen mask, so a
    template taken as the median pen would never be covered by the part of the symbol drawn in the other pen
    (USDA AE121: the roof curbs are green equipment in a black outline box: the seed scored 0.88 against itself and
    every other curb was withheld)."""
    np = es._np()
    ln = np.hypot(ts[:, 2] - ts[:, 0], ts[:, 3] - ts[:, 1])
    tot = float(ln.sum())
    if tot <= 0:
        return False
    med = float(np.median(lum))
    return float(ln[np.abs(lum.astype(np.float64) - med) > es.PEN_TOL].sum()) / tot >= MIXED_PEN_SHARE


def _rect_at_point(ink: dict, point, vis) -> list[float]:
    """The symbol under a click: the connected local linework (strokes no longer than POINT_MAX_STROKE_PX) touching
    the click, within POINT_WINDOW_PX — its bounding box, page fractions."""
    np, cv2 = es._np(), es._cv()
    W, H = ink["page_pt"]
    sx, sy = W * es.PX, H * es.PX
    px, py = point[0] * sx, point[1] * sy
    r = POINT_WINDOW_PX
    segs = ink["segs"]
    ext = ink.get("ext")
    if ext is None or len(ext) != len(segs):
        ext = ink["ext"] = es.stroke_extent(segs)
    m = vis & (ext <= POINT_MAX_STROKE_PX) & (np.maximum(segs[:, 0], segs[:, 2]) >= px - r) \
        & (np.minimum(segs[:, 0], segs[:, 2]) <= px + r) & (np.maximum(segs[:, 1], segs[:, 3]) >= py - r) \
        & (np.minimum(segs[:, 1], segs[:, 3]) <= py + r)
    local = segs[m]
    size = int(2 * r) + 3
    img = es._raster(local, size, size, 1.0, px - r - 1, py - r - 1)
    img = cv2.dilate(img, np.ones((3, 3), np.uint8))
    _n, lab = cv2.connectedComponents(img, connectivity=8)
    c = int(r) + 1
    # the component under the click, else the nearest one
    ys, xs = np.nonzero(lab)
    if not len(xs):
        return [point[0] - 0.002, point[1] - 0.002, point[0] + 0.002, point[1] + 0.002]
    k = lab[c, c] if lab[c, c] else lab[ys[np.argmin((xs - c) ** 2 + (ys - c) ** 2)], xs[np.argmin((xs - c) ** 2 + (ys - c) ** 2)]]
    yy, xx = np.nonzero(lab == k)
    gx0, gx1 = xx.min() + px - r - 1, xx.max() + px - r - 1
    gy0, gy1 = yy.min() + py - r - 1, yy.max() + py - r - 1
    return [gx0 / sx, gy0 / sy, gx1 / sx, gy1 / sy]


def sweep(source_dir: Path, seed_key: str, seed: dict, targets: list[str], *, zones: dict | None = None,
          exclude: list | None = None) -> dict:
    """The seed's template over every target sheet -> the canvas engine's reply shape:
    {seed:{segments,length_px,thin,center_norm,rect_norm}, sheets:[{sheet_id, source?, matches, withheld}], totals}."""
    t = seed_template(source_dir, seed_key, seed)
    seed_out = {k: t[k] for k in ("segments", "length_px", "thin", "center_norm", "rect_norm", "inner_text")}
    seed_out["engine"] = "local-ink v3"
    if t["why"]:
        seed_out["why"] = t["why"]
    rows, totals = [], {"matches": 0, "withheld": 0, "dropped": 0}
    if t["thin"]:
        return {"seed": seed_out, "sheets": [], "totals": totals}
    tpl = {"row": 0, "caption": "seed", "segs": t["segs"], "pen": t["pen"], "fills": t["fills"],
           "inner_text": t["inner_text"], "length_px": t["length_px"], "segments": t["segments"],
           "fill_paths_only": True}
    for key in dict.fromkeys([seed_key, *targets]):
        try:
            ink = es.sheet_ink(source_dir, key)
        except (FileNotFoundError, IndexError, OSError) as e:
            rows.append({"sheet_id": key, "matches": [], "withheld": [], "note": f"not searched — {e}"})
            continue
        ink["text"] = es.sheet_words(source_dir, key)
        ink["lines"] = _lines(source_dir, key)
        z = list((zones or {}).get(key) or [])
        if key == seed_key:
            z += [[*r, "excluded"] for r in exclude or []]
        r = _sweep_sizes(ink, tpl, z, str(seed.get("sizes") or "auto"))
        matches = [m for m in r["matches"]
                   if not (key == seed_key and _same_spot(m["at_norm"], t["center_norm"], t["rect_norm"]))]
        row = {"sheet_id": key, "matches": [_shape(m) for m in matches],
               "withheld": [{**_shape(w), "reason": w.get("reason", "")} for w in r["withheld"]
                            if not (key == seed_key and _same_spot(w["at_norm"], t["center_norm"], t["rect_norm"]))],
               "scale_ratio": r.get("scale")}
        if key == seed_key:
            row["source"] = True
        if r.get("capped_rows"):
            row["note"] = "a work cap was reached on this sheet — the count may be partial"
            totals["dropped"] += 1
        totals["matches"] += len(row["matches"])
        totals["withheld"] += len(row["withheld"])
        rows.append(row)
    return {"seed": seed_out, "sheets": rows, "totals": totals}


SIZE_LADDER = (0.85, 0.9, 1.1, 1.15)   # the same symbol drawn a little smaller / larger (four ratios in one pool)
SIZES_MIN_SEGMENTS = 24     # a box outline is not a symbol: every similar rectangle a size off would be a variant (canvasSweep.ts)
SIZES_MIN_FOOTPRINT = 60.0   # canvas px: below this a 10% step moves the far edge less than twice the tolerance (frontend/src/lib/canvasSweep.ts)
SIZE_LADDER_ALL = (0.8, 0.85, 0.9, 0.95, 1.05, 1.1, 1.15, 1.2, 1.25)   # "find other sizes"


def _sweep_sizes(ink: dict, tpl: dict, zones: list, sizes: str = "auto") -> dict:
    """The seed at 1:1 and at the sizes a plan draws one symbol at. A roof curb, a floor drain or a cabinet is drawn to
    the unit's own size (USDA AE121: curbs at 3'-1", 2'-9" and 2'-9": the first is 1.12x the others), so a marquee on one
    finds only itself at 1:1, and the sweep's own ratio re-fit wants three clean placements at one ratio to learn from.
    ``sizes``: "off" (the sweep's own 1:1 + ratio re-fit); "auto" (default: 1:1 and the short ladder in ONE pool, ~1.8 s
    on AE121, no slower than the re-fit it replaces); "all" (the long ladder: the user asked for other sizes).
    Every ratio runs with every gate (ink, pen, fills, lettering, edge run-on, zones). A placement at another size
    counts only as a full match with 90% of its local ink explained; near-misses are reported at 1:1 only. A plain circle
    is swept at 1:1 only (at another size it is every bubble on the sheet). When nothing at all is found, the sweep's own
    ratio ladder takes over."""
    footprint = (es._template_cached(tpl, 1.0) or {}).get("footprint", 0.0)
    if sizes == "off" or footprint < SIZES_MIN_FOOTPRINT or len(tpl["segs"]) < SIZES_MIN_SEGMENTS or es.plain_circle(tpl["segs"]):
        return es.sweep_sheet(ink, [tpl], zones)
    r = dict(es.sweep_sheet(ink, [tpl], zones, scale=(1.0, *(SIZE_LADDER_ALL if sizes == "all" else SIZE_LADDER))))
    r["matches"] = [m for m in r["matches"]
                    if (m.get("scale") or 1.0) == 1.0 or m.get("precision", 0) >= es.PROBE_PRECISION]
    r["withheld"] = [w for w in r["withheld"] if (w.get("scale") or 1.0) == 1.0]
    if not r["matches"] and not r["withheld"]:
        return es.sweep_sheet(ink, [tpl], zones)
    return r


def _same_spot(at, center, rect) -> bool:
    return abs(at[0] - center[0]) <= max(0.002, (rect[2] - rect[0]) / 2) and \
        abs(at[1] - center[1]) <= max(0.002, (rect[3] - rect[1]) / 2)


def _shape(m: dict) -> dict:
    return {"at_norm": m["at_norm"], "score": round(float(m.get("coverage", 0)), 3),
            "precision": round(float(m.get("precision", 0)), 3), "rotation": int(m.get("rotation") or 0),
            "mirrored": bool(m.get("mirrored")), **({"scale": m["scale"]} if m.get("scale") not in (None, 1.0) else {})}
