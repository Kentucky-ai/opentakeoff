"""The HVAC model's two downloads made here from a finished job's kept answer (hvac_model.keep), for when the platform
has no artifact for the job (it answers 404 for jobs whose outputs it did not keep): the bid sheet CSV (one row per
condition the takeoff would make, with the model's own lengths and counts) and the overlay PDF (the one sheet with
every run drawn and every part boxed, coloured by system, the way the canvas draws them).

Both read only what the job sent (hvac_model.rows over the kept answer); nothing is guessed or re-measured.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path

import hvac_model

# colour per system, the canvas's HVAC palette in spirit (supply blue, return green, exhaust orange, outside air purple)
_COLOURS = {
    "supply_duct": (0.12, 0.42, 0.86), "return_duct": (0.10, 0.60, 0.32), "exhaust_duct": (0.90, 0.48, 0.08),
    "outside_air_duct": (0.55, 0.30, 0.80), "duct": (0.45, 0.47, 0.52), "flex_duct": (0.05, 0.62, 0.70),
    "pipe": (0.80, 0.18, 0.40), "grille": (0.12, 0.42, 0.86), "equipment": (0.75, 0.15, 0.15),
    "fitting": (0.35, 0.35, 0.35), "accessory": (0.60, 0.45, 0.10),
}


def bid_csv(result: dict, scale_note: str = "") -> bytes:
    """One row per takeoff condition (System x Size for duct and pipe, a count for each kind of part), with the model's
    length in LF, its sheet metal SF when it sent one, the item count and how many items want a look.

    ``scale_note``: the sheet's scale is not confirmed (or changed since the run): the lengths and sheet metal areas are
    held (left blank) and every row says why in a Scale column; counts do not depend on the scale and stay."""
    built = hvac_model.rows(result)
    groups: dict[tuple, dict] = {}
    for r in built["runs"] + built["markers"]:
        key = (r["condition_name"], r["measure_kind"])
        g = groups.setdefault(key, {"kind": r["condition"], "lf": 0.0, "sf": 0.0, "has_sf": False, "n": 0, "check": 0})
        g["n"] += 1
        g["check"] += 1 if r.get("review") else 0
        if r["measure_kind"] == "linear":
            g["lf"] += float(r.get("length_model_ft") or 0.0)
        if isinstance(r.get("sheet_metal_sf"), (int, float)):
            g["sf"] += float(r["sheet_metal_sf"])
            g["has_sf"] = True
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Condition", "System", "Quantity", "Unit", "Items", "Sheet metal SF", "To check"] + (["Scale"] if scale_note else []))
    for (name, measure), g in sorted(groups.items(), key=lambda kv: (list(hvac_model.CONDITIONS).index(kv[1]["kind"]), kv[0][0])):
        linear = measure == "linear"
        held = bool(scale_note) and linear
        w.writerow([name, hvac_model.CONDITIONS[g["kind"]][0], "" if held else (f"{g['lf']:.2f}" if linear else g["n"]),
                    "LF" if linear else "EA", g["n"], "" if held or not g["has_sf"] else f"{g['sf']:.2f}", g["check"]]
                   + ([scale_note if linear else "counts do not depend on the scale"] if scale_note else []))
    return ("﻿" + buf.getvalue()).encode("utf-8")      # a BOM so a spreadsheet opens the Ø in a size as written


def overlay_pdf(result: dict, source_pdf: Path, page: int, scale_note: str = "") -> bytes:
    """The one sheet with the job's runs drawn as lines and its parts as boxes, coloured by system, with a size tag on
    each sized run. ``scale_note``: the sheet's scale is not confirmed (or changed since the run), stamped on the sheet.
    Raises FileNotFoundError / IndexError when the source page is not there."""
    import pdfdoc as fitz
    from canvas_export import _PageCtx, _along
    built = hvac_model.rows(result)
    src = fitz.open(Path(source_pdf))
    out = fitz.open()
    try:
        if not 0 <= page < src.page_count:
            raise IndexError(f"page {page + 1} of {src.page_count}")
        out.insert_pdf(src, from_page=page, to_page=page)
        ctx = _PageCtx(out[0])
        for r in built["runs"]:
            pts = [(float(x) * ctx.W, float(y) * ctx.H) for x, y in r["points_norm"]]
            colour = _COLOURS.get(r["condition"], (0.4, 0.42, 0.47))
            sh = ctx.page.new_shape()
            sh.draw_polyline([ctx.pt(*p) for p in pts])
            sh.finish(color=colour, width=2.0, stroke_opacity=0.9, closePath=False,
                      dashes="[4 2] 0" if r.get("review") else None)
            sh.commit()
            if r.get("size"):
                mx, my = _along(pts, 0.5)
                ctx.label(mx, my - 8, str(r["size"]), size=6, border=colour, avoid=True)
        for r in built["markers"]:
            colour = _COLOURS.get(r["condition"], (0.4, 0.42, 0.47))
            box = r.get("box_norm")
            if box:
                x0, y0, x1, y1 = box[0] * ctx.W, box[1] * ctx.H, box[2] * ctx.W, box[3] * ctx.H
            else:
                cx, cy = r["center_norm"][0] * ctx.W, r["center_norm"][1] * ctx.H
                x0, y0, x1, y1 = cx - 4, cy - 4, cx + 4, cy + 4
            ring = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
            sh = ctx.page.new_shape()
            sh.draw_polyline([ctx.pt(*p) for p in ring])
            sh.finish(color=colour, fill=colour, fill_opacity=0.15, width=1.0, closePath=True)
            sh.commit()
        stamp = "HVAC model (Beta) overlay · suggested, not reviewed"
        sw = fitz.get_text_length(stamp, fontname="helv", fontsize=7)
        ctx.label(ctx.W - sw / 2 - 16, 14, stamp, size=7)
        if scale_note:
            warn = scale_note.upper()
            ww = fitz.get_text_length(warn, fontname="helv", fontsize=9)
            ctx.label(ctx.W - ww / 2 - 16, 30, warn, size=9, color=(0.75, 0.1, 0.1), border=(0.75, 0.1, 0.1))
        return out.tobytes(deflate=True, garbage=3)
    finally:
        out.close()
        src.close()
