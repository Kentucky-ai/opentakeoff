"""Revision overlay + slip-sheet routes (revisions P1). Geometry: revision_compare.py.
Design and verification: docs/design/REVISION_OVERLAY.md.

* GET  /canvas/sheet-compare      — changed regions between two sheets (vector, or raster for scans), the takeoff
                                    shapes on the base sheet each region hits, and (``segments=1``) the classified
                                    linework the canvas overlay draws. Read-only; the Assistant's compare_sheets.
* GET  /canvas/slip-sheet/plan    — incoming pages paired with the pages they re-issue: the addendum record's sheet
                                    link first, then the Plan Indexer's title-block numbers. Nothing is read here: a
                                    file the indexer has not read is paired by hand (no free indexing).
* POST /canvas/slip-sheet/apply   — a person's carry-forward. Kept shapes that cross no changed linework move to the
                                    new sheet; shapes that cross it become pencil suggestions naming the original
                                    (origin.replaces_shape_id), so nothing changes until the estimator keeps them.
"""
from __future__ import annotations

import io
import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

import revision_compare as rc
from deps import current_user, require_auth

router = APIRouter()

# Overlay payload cap per category (normalized floats, 4 per segment): a dense sheet stays a few MB
OVERLAY_SEG_CAP = 40000
RASTER_PX = 2000
INK_MAX_SHIFT_PX = 1.5        # the pixel supplement runs only on pages that lie on each other (canvas px)
INK_MAX_REGION_FRAC = 0.25   # a "change" over a quarter of the page is a re-plot, not an edit
INK_MAX_REGIONS = 12
SCALE_TOL = 0.005
TEXT_MAX_CHANGES = 40         # more retyped lines than this on one sheet is a re-typeset sheet (or a misalignment), not edits
TEXT_MAX_FRAC = 0.5
TEXT_MAX_LINES = 5000
# the carry reads each pair's text as the overlay did (a retyped tag flags the takeoff on it, re-split text does not)
# for a sheet or a few; a whole re-issued set carries on its linework and pixels alone (~0.4 s a page read otherwise)
CARRY_TEXT_MAX_PAIRS = 24
REGION_PRIVATE = ("segments", "cells")   # the ink a region's takeoff test reads: kept server-side, not sent


def _main():
    import main
    return main


def _source_dir(project_id: str) -> Path:
    import store
    return store.PROJECTS_DIR / project_id / "source"


def _require(project_id: str) -> dict:
    import store
    if not store.is_safe_id(project_id):
        raise HTTPException(404, "not found")
    rec = store.get_project(project_id)
    if rec is None:
        raise HTTPException(404, "project not found")
    return rec


def _page_px(src: Path, key: str) -> tuple[float, float]:
    import sheet_image
    try:
        w, h, _ = sheet_image.sheet_page_pt(src, key)
    except FileNotFoundError:
        raise HTTPException(404, f"{key}: source sheet not found")
    except IndexError:
        raise HTTPException(404, f"{key}: page out of range")
    return w * rc.PX_PER_PT, h * rc.PX_PER_PT


def _vectors(src: Path, key: str) -> tuple[list, dict]:
    import sheet_image
    try:
        v = sheet_image.page_segments(src, key)
    except FileNotFoundError:
        raise HTTPException(404, f"{key}: source sheet not found")
    except IndexError:
        raise HTTPException(404, f"{key}: page out of range")
    w, h = v["page_pt"][0] * rc.PX_PER_PT, v["page_pt"][1] * rc.PX_PER_PT
    return rc.to_px_segments(v["segs"], w, h), v


def _gray(src: Path, key: str, px: int):
    import sheet_image
    from PIL import Image
    png, meta = sheet_image.render_sheet_image(src, key, px=px)
    return Image.open(io.BytesIO(png)).convert("L"), meta


def _raster_diff(src: Path, base: str, incoming: str, al: dict, base_px, inc_px, auto: bool = False) -> dict:
    """Render both pages at ONE zoom (same points per pixel), resample the incoming page into the base frame through
    the alignment, and diff the grayscale pixels."""
    from PIL import Image
    zoom_px = RASTER_PX
    bimg, _ = _gray(src, base, zoom_px)
    k = base_px[0] / bimg.width                         # base canvas px per raster px
    inc_long = max(inc_px) / k
    iimg, _ = _gray(src, incoming, max(200, min(2000, int(round(inc_long)))))
    ki = inc_px[0] / iimg.width                          # incoming canvas px per raster px
    s, r = al.get("scale", 1.0), math.radians(al.get("rotation", 0.0))
    c, n = math.cos(-r) / s, math.sin(-r) / s
    tx, ty = al.get("dx", 0.0), al.get("dy", 0.0)
    # output pixel (base raster) → base canvas (×k) → incoming canvas (invert) → incoming raster (÷ki)
    a, b = c * k / ki, -n * k / ki
    d, e = n * k / ki, c * k / ki

    def warp(tx, ty):
        cc = (-c * tx + n * ty) / ki
        f = (-n * tx - c * ty) / ki
        return iimg.transform(bimg.size, Image.AFFINE, (a, b, cc, d, e, f), resample=Image.BILINEAR, fillcolor=255)
    warped = warp(tx, ty)
    shift = None
    if auto:   # no linework to align a scan on: lay its ink on the earlier page's by correlation, then compare
        sx, sy = rc.estimate_shift(bimg.tobytes(), warped.tobytes(), bimg.width, bimg.height)
        if sx or sy:
            tx, ty = tx + sx * k, ty + sy * k
            warped = warp(tx, ty)
            shift = {"dx": tx, "dy": ty, "details": f"scan: aligned by ink correlation (dx={tx:.1f}, dy={ty:.1f} px)"}
    out = rc.diff_raster(bimg.tobytes(), warped.tobytes(), bimg.width, bimg.height,
                         dpi=round(72 / (k / rc.PX_PER_PT), 1), to_canvas=k)
    out["raster_px"] = [bimg.width, bimg.height]
    if shift:
        out["alignment"] = shift
    return out


def _flat_norm(segs: list, w: float, h: float, cap: int) -> list:
    flat: list = []
    for s in segs[:cap]:
        flat.extend((round(s[0] / w, 5), round(s[1] / h, 5), round(s[2] / w, 5), round(s[3] / h, 5)))
    return flat


def _qty(shape: dict) -> dict:
    c = shape.get("computed") or {}
    if shape.get("measure_role") == "count":
        return {"qty": 1, "unit": "EA"}
    if c.get("area_sf") and shape.get("measure_role") != "linear":
        return {"qty": round(float(c["area_sf"]), 1), "unit": "SF"}
    if c.get("perimeter_lf") or c.get("length_lf"):
        return {"qty": round(float(c.get("length_lf") or c["perimeter_lf"]), 1), "unit": "LF"}
    return {"qty": None, "unit": ""}


def _same_drawing_scale(cmp: dict, al: dict) -> str:
    """Why the new sheet is at the earlier sheet's drawing scale, or "" when that is not shown: a vector compare
    at scale 1, on pages of the same size, with most of the earlier linework found again on the new sheet."""
    if cmp.get("method") != "vector" or abs(float(al.get("scale") or 1.0) - 1.0) > 0.002 or al.get("rotation"):
        return ""
    (bw, bh), (iw, ih) = cmp["page_px"]["base"], cmp["page_px"]["incoming"]
    if abs(bw - iw) > 0.005 * bw or abs(bh - ih) > 0.005 * bh:
        return ""
    st = cmp["stats"]
    if not st.get("base_count") or st["unchanged_count"] < 0.5 * st["base_count"]:
        return ""
    return f"its linework lies on {cmp['base']}'s at the same size"


def _carry_calibration(brec: dict, irec: dict | None, incoming: str, al: dict, bpx, ipx, ann: dict) -> str:
    """Confirmed calibration regions / axes of the earlier sheet go onto the new sheet, which lies on it at scale 1
    (the caller proved that): regions move through the alignment, axes are plain scales. Nothing unconfirmed is
    carried, and a sheet that already has its own calibration keeps it."""
    rec = irec if irec is not None else next((x for x in ann.get("sheets") or [] if isinstance(x, dict) and _same_key(x.get("sheet_id"), incoming)), None)
    if rec is not None and (rec.get("calibration_regions") or rec.get("calibration_axes")):
        return ""
    regions = brec.get("calibration_regions")
    axes = brec.get("calibration_axes")
    carried = []
    if isinstance(regions, list) and regions and all(isinstance(r, dict) and r.get("confirmed") is True for r in regions):
        out = []
        for r in regions:
            b = r.get("bounds_norm") or []
            if len(b) != 4:
                return ""
            (x0, y0), (x1, y1) = rc.carry_vertices([[b[0], b[1]], [b[2], b[3]]], al, bpx, ipx)
            out.append({**r, "bounds_norm": [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]})
        carried.append(("calibration_regions", out))
    if isinstance(axes, dict) and axes.get("confirmed") is True:
        carried.append(("calibration_axes", json.loads(json.dumps(axes))))
    if not carried:
        return ""
    if rec is None:
        rec = {"sheet_id": incoming}
        ann.setdefault("sheets", []).append(rec)
    for k, v in carried:
        rec[k] = v
    return "confirmed calibration " + " and ".join(k.split("_")[1] for k, _ in carried) + " carried with it"


def _same_key(a: str, b: str) -> bool:
    return str(a or "").removesuffix("#1") == str(b or "").removesuffix("#1")


def _boxes_touch(a, b, pad: float = 0.0) -> bool:
    return not (a[2] + pad < b[0] or b[2] + pad < a[0] or a[3] + pad < b[1] or b[3] + pad < a[1])


def _add_ink_regions(d: dict, src: Path, base: str, incoming: str, al: dict, base_px, inc_px, notes: list) -> None:
    """The vector compare sees drawn lines only: a note, a finish tag or a door number that was retyped on a re-issued
    sheet is text, and a carried takeoff sitting on it would move across with no flag (and price the old finish). The
    pixel diff of the two pages through the same alignment finds that ink for free (nothing is read: no text, no sheet
    number), so its regions that no vector region already covers join the list, marked ``ink: True``."""
    # a re-plot at another size, a rotation or a nudge turns every line into changed pixels: that is noise, not edits,
    # and the linework compare (which is exact through any alignment) stands alone there
    if abs(al.get("scale", 1.0) - 1.0) > 1e-3 or abs(al.get("rotation", 0.0)) > 1e-3 \
            or abs(al.get("dx", 0.0)) > INK_MAX_SHIFT_PX or abs(al.get("dy", 0.0)) > INK_MAX_SHIFT_PX:
        return
    try:
        r = _raster_diff(src, base, incoming, al, base_px, inc_px)
    except Exception:   # noqa: BLE001 — the supplement never costs the compare its linework answer
        notes.append("text and ink changes could not be checked on this pair (pixel compare failed); only linework was compared")
        return
    known = [reg["bounds"] for reg in d["regions"]]
    page_area = max(1.0, base_px[0] * base_px[1])
    extra = [dict(reg, ink=True) for reg in r["regions"] if not any(_boxes_touch(reg["bounds"], k) for k in known)
             and (reg["bounds"][2] - reg["bounds"][0]) * (reg["bounds"][3] - reg["bounds"][1]) < INK_MAX_REGION_FRAC * page_area]
    if len(extra) > INK_MAX_REGIONS:   # a speckled page (a re-plot, a re-render) is noise: say so, list nothing
        notes.append("the pages differ in many small places that are not linework (a re-plot or re-render): "
                     "only linework changes are listed — check the sheet by eye")
        return
    if extra:
        d["regions"] = list(d["regions"]) + extra
        d["stats"]["ink_regions"] = len(extra)
        notes.append(f"{len(extra)} change{'s' if len(extra) != 1 else ''} in text or shading that has no linework change "
                     "(a retyped tag, note or number): found by comparing the pages' pixels, check each on the sheet")


def _text_runs(project_id: str, src: Path, key: str, px) -> tuple[list, bool]:
    """A page's text runs in its canvas px → (runs, truncated). Without the Plan Indexer: the open-source reader on
    this computer (os_reading, free); with it: the Plan Indexer's page text, as every other text read of the app
    (sheet-lines) chooses. A scan has none: []."""
    import os_reading
    w, h = px
    if os_reading.use(project_id):
        p = os_reading.page_text_runs(project_id, key)
        if not p:
            return [], False
        pw, ph = float(p.get("width_px") or 0), float(p.get("height_px") or 0)
        if pw <= 0 or ph <= 0:
            return [], False
        return [{"str": r.get("str"), "x0": r["x0"] / pw * w, "y0": r["y0"] / ph * h, "x1": r["x1"] / pw * w,
                 "y1": r["y1"] / ph * h, "rot": r.get("rot") or 0}
                for r in p.get("spans") or [] if r.get("source", "text") == "text" and str(r.get("str") or "").strip()], False
    import sheet_image
    got = sheet_image.extract_sheet_text(src, key, max_lines=TEXT_MAX_LINES)
    runs = []
    for ln in got.get("lines") or []:
        b = ln.get("bbox") if isinstance(ln, dict) else None
        if isinstance(b, (list, tuple)) and len(b) == 4 and str(ln.get("text") or "").strip():
            runs.append({"str": ln["text"], "x0": b[0] * w, "y0": b[1] * h, "x1": b[2] * w, "y1": b[3] * h})
    return runs, bool(got.get("truncated"))


def _recount_ink(d: dict, notes: list) -> None:
    """The pixel supplement's note and count after the text left noise out or joined a retyped line's blobs."""
    left = sum(1 for r in d["regions"] if r.get("ink"))
    if "ink_regions" in d["stats"]:
        d["stats"]["ink_regions"] = left
    for i, n in enumerate(notes):
        if "in text or shading that has no linework change" in n:
            notes[i] = (f"{left} change{'s' if left != 1 else ''} in text or shading that has no linework change"
                        + n.split("has no linework change", 1)[1]) if left else ""
    notes[:] = [n for n in notes if n]


def _add_text_changes(d: dict, project_id: str, src: Path, base: str, incoming: str, al: dict, base_px, inc_px,
                      notes: list) -> None:
    """What the page TEXT says changed (OpenTakeoff #677): a retyped date, tag or note, before → after, joined to the
    region that shows it (or its own region when no linework or ink shows it). Text re-split into other runs by
    another PDF writer is no change. Never costs the compare its linework answer."""
    try:
        br, bt = _text_runs(project_id, src, base, base_px)
        ir, it = _text_runs(project_id, src, incoming, inc_px)
    except Exception:   # noqa: BLE001 — the text is a supplement: a reader that cannot run here leaves the linework answer
        notes.append("the sheets' text could not be compared here; only drawn changes are listed")
        return
    if not br or not ir:
        return          # a scan (or a page with no text layer): nothing to compare, the pixels already did
    t = rc.diff_text(br, ir, al)
    items = t["items"]
    d["regions"], quiet = rc.drop_text_noise(d["regions"], t["unchanged_boxes"]) if not items or len(items) <= TEXT_MAX_CHANGES else (d["regions"], 0)
    if quiet:
        _recount_ink(d, notes)
        notes.append(f"{quiet} pixel change{'s' if quiet != 1 else ''} on text that reads the same on both sheets "
                     "(re-split or re-rendered, not retyped) left out")
    if not items:
        return
    if len(items) > TEXT_MAX_CHANGES or len(items) > TEXT_MAX_FRAC * max(t["base_lines"], t["incoming_lines"], 1):
        notes.append("the sheets' text differs almost everywhere (re-typeset, or the sheets are misaligned): text "
                     "changes are not listed — check the sheet by eye")
        return
    d["regions"] = rc.attach_text_changes(d["regions"], items)
    d["stats"]["text_changes"] = len(items)
    _recount_ink(d, notes)
    if bt or it:
        notes.append("a sheet has more text than one read returns; text past the cap is not compared")
    notes.append(f"{len(items)} text change{'s' if len(items) != 1 else ''} (retyped, added or removed text) read from "
                 "the sheets' text: each is listed with its region")


def _scale_differs(ann: dict, base: str, incoming: str, al: dict) -> bool:
    brec, irec = _sheet_rec(ann, base), _sheet_rec(ann, incoming)
    bupp = float((brec or {}).get("units_per_px") or 0)
    iupp = float((irec or {}).get("units_per_px") or 0)
    expect = bupp * float(al.get("scale") or 1.0) if bupp else 0.0
    return bool(expect and iupp and abs(iupp - expect) / expect > SCALE_TOL)


def compare(project_id: str, base: str, incoming: str, alignment: dict | None = None, mode: str = "auto",
            segments: bool = False, ann: dict | None = None, ledger: bool = False, text: bool = True) -> dict:
    """The compare both the overlay and compare_sheets read. Regions and hits are in the BASE sheet's frame."""
    if _same_key(base, incoming):
        raise HTTPException(422, "pick two different sheets to compare")
    if mode not in ("auto", "vector", "raster"):
        raise HTTPException(422, "mode must be auto, vector or raster")
    src = _source_dir(project_id)
    base_px, inc_px = _page_px(src, base), _page_px(src, incoming)
    try:
        al = rc.normalize_alignment(alignment) if alignment else None
    except ValueError as e:
        raise HTTPException(422, str(e))
    bsegs, bmeta = _vectors(src, base)
    isegs, imeta = _vectors(src, incoming)
    scan = rc.is_scan(bmeta) or rc.is_scan(imeta)
    method = mode if mode != "auto" else ("raster" if scan else "vector")
    notes = []
    if bmeta.get("truncated") or imeta.get("truncated"):
        notes.append("a sheet has more linework than one read returns; its linework past the cap is not compared")
    user_aligned = al is not None
    if al is None:
        al = (rc.refine_alignment(bsegs, isegs, rc.auto_align(bsegs, isegs, *base_px)) if not scan
              else {**rc.identity(), "details": "scan: no linework to align on"})
        if not scan and al.get("method") != "auto_frame":
            # a re-issue plotted at another size: its frame is the earlier one's, scaled (OpenTakeoff #677)
            cand = rc.auto_align_rescaled(bsegs, isegs, al)
            if cand is not al:
                tight = rc.refine_similarity(bsegs, isegs, cand)
                al = {**tight, "details": cand["details"] + ("; settled on the linework" if tight.get("refined") else "")}
    if method == "vector" and user_aligned and al.get("method") == "manual_two_point" and not scan:
        al = rc.refine_similarity(bsegs, isegs, al)
    if method == "vector":
        if scan:
            notes.append("one sheet is a scan; vector compare there sees only its frame — raster is the fallback")
        d = rc.diff_vector(bsegs, isegs, al)
        if mode == "auto" and not scan:
            _add_ink_regions(d, src, base, incoming, al, base_px, inc_px, notes)
    else:
        d = _raster_diff(src, base, incoming, al, base_px, inc_px, auto=not user_aligned)
        if d.get("alignment"):
            al = {**al, **d["alignment"], "method": "auto_ink", "confidence": 0.6}
        notes.append(f"raster compare at {d['dpi']} dpi: changed pixels, not lines — scans and re-plots show noise; "
                     "check each region on the sheet")
    if text and mode == "auto":
        _add_text_changes(d, project_id, src, base, incoming, al, base_px, inc_px, notes)
    # most of one sheet's linework (or ink) unmatched is a misalignment until shown otherwise, whatever aligned it
    st = d["stats"]
    if method == "vector":
        lopsided = ((st.get("removed_count") or 0) > 0.6 * max(1, st["base_count"])
                    or (st.get("added_count") or 0) > 0.6 * max(1, st["incoming_count"]))
    else:
        lopsided = (st.get("changed_pixels") or 0) > 0.6 * max(1, st.get("ink_pixels") or 0) and (st.get("ink_pixels") or 0) > 0
    if lopsided:
        notes.append("most of the sheet differs: the sheets may be misaligned — align them by two points")
    if ann is None:
        ann = _main()._read_annotations(project_id)
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    hits, region_shapes = [], {}
    inks = rc.region_inks(d["regions"])
    for s in ann.get("shapes") or []:
        if not isinstance(s, dict) or not _same_key(s.get("sheet_id"), base) or not s.get("verts_norm"):
            continue
        hit = rc.regions_hit(s, d["regions"], *base_px, inks=inks)
        if not hit:
            continue
        c = conds.get(s.get("condition_id")) or {}
        hits.append({"shape_id": s.get("id"), "condition_id": s.get("condition_id"),
                     "condition": c.get("name") or c.get("finish_tag") or c.get("label") or s.get("condition_id"),
                     "label": s.get("label"), "measure_role": s.get("measure_role"), **_qty(s),
                     "pending": (s.get("origin") or {}).get("reviewed") is False,
                     "regions": [h["id"] for h in hit]})
        for h in hit:
            region_shapes.setdefault(h["id"], []).append(s.get("id"))
    on_base = sum(1 for s in ann.get("shapes") or [] if isinstance(s, dict) and _same_key(s.get("sheet_id"), base))
    bw, bh = base_px
    out = {"base": base, "incoming": incoming, "method": method,
           "alignment": {k: al.get(k) for k in ("dx", "dy", "scale", "rotation", "confidence", "method", "details")},
           "page_px": {"base": [round(bw, 2), round(bh, 2)], "incoming": [round(inc_px[0], 2), round(inc_px[1], 2)]},
           "regions": [{**{k: v for k, v in r.items() if k not in REGION_PRIVATE},
                        "bounds_norm": [round(r["bounds"][0] / bw, 5), round(r["bounds"][1] / bh, 5),
                                        round(r["bounds"][2] / bw, 5), round(r["bounds"][3] / bh, 5)],
                        "shape_ids": region_shapes.get(r["id"], [])} for r in d["regions"]],
           "stats": d["stats"], "shapes_on_base": on_base, "hits": hits, "notes": notes,
           # the carry reads the regions' own ink (apply); the route drops it (REGION_PRIVATE)
           "_regions": d["regions"]}
    if ledger:
        out["ledger"] = rc.build_ledger(d["regions"], ann.get("shapes") or [], ann.get("conditions") or [], base, incoming,
                                        al, base_px, inc_px, scale_differs=_scale_differs(ann, base, incoming, al))
    if method == "raster":
        out["dpi"] = d["dpi"]
    if segments and method == "vector":
        truncated = any(len(d[k]) > OVERLAY_SEG_CAP for k in ("unchanged", "removed", "added"))
        out["segments"] = {k: _flat_norm(d[k], bw, bh, OVERLAY_SEG_CAP) for k in ("unchanged", "removed", "added")}
        out["segments"]["truncated"] = truncated
    return out


@router.get("/api/projects/{project_id}/canvas/sheet-compare")
def sheet_compare(project_id: str, base: str, incoming: str, dx: float | None = None, dy: float | None = None,
                  scale: float | None = None, rotation: float | None = None, mode: str = "auto",
                  segments: bool = False, align_method: str = "manual", ledger: bool = True,
                  _: None = Depends(require_auth)) -> dict:
    """Visual revision compare of two sheets (base = the earlier issue). Alignment is in the base sheet's canvas
    pixels (2 per point) and maps incoming → base; omitted, the sheets are aligned by drawing frame."""
    _require(project_id)
    al = None
    if any(v is not None for v in (dx, dy, scale, rotation)):
        al = {"dx": dx or 0.0, "dy": dy or 0.0, "scale": scale or 1.0, "rotation": rotation or 0.0,
              "confidence": 1.0, "method": align_method if align_method in ("manual", "manual_two_point") else "manual"}
    out = compare(project_id, base, incoming, al, mode, segments, ledger=ledger)
    out.pop("_regions", None)
    return out


# ── slip-sheet ───────────────────────────────────────────────────────────────

def _sheet_files(record: dict) -> list[dict]:
    import addenda
    return [e for e in record.get("source_files") or [] if isinstance(e, dict) and addenda.is_sheet_file(e)]


def _pages(project_id: str, entry: dict) -> list[dict]:
    """The file's pages with the Plan Indexer's sheet numbers — never a fresh read."""
    import plan_index
    import sheet_index
    import store
    pdir = store.PROJECTS_DIR / project_id
    try:
        idx = plan_index.pages_for(pdir, entry.get("sha256", "")) or []
    except Exception:   # noqa: BLE001 — the index is an improvement, never a dependency
        idx = []
    nums = {int(p.get("page") or 0): p.get("sheet_no") for p in idx if isinstance(p, dict)}
    n = int(entry.get("pages") or 0) or (max(nums) if nums else 0)
    if not n:   # a page count is file metadata, not a read of the page (cached per hash)
        from modules.estimator_guide import pipeline
        n = max(0, int(pipeline._pdf_page_count(pdir / "source" / Path(entry["name"]).name, entry.get("sha256", "")) or 0))
    name = entry["name"]
    return [{"key": sheet_index.sheet_key(name, i), "file": name, "page": i, "sheet_no": nums.get(i),
             "indexed": bool(idx)} for i in range(1, n + 1)]


def plan(project_id: str, files: list[str]) -> dict:
    import addenda
    import sheet_index
    main = _main()
    record = _require(project_id)
    entries = {e["name"]: e for e in _sheet_files(record)}
    files = [Path(f).name for f in files if Path(f).name in entries]
    if not files:
        raise HTTPException(422, "name the uploaded plan file(s) that carry the new sheets")
    lin = addenda.lineage(record)
    # A same-name re-upload is a file-level revision (``revises`` on the new file, ``superseded_by`` on the old): its
    # pages re-issue the earlier file's pages one for one, as the canvas's Compare reads it (revisionView
    # withFileRevisions). An addendum's own page links win.
    for name, e in entries.items():
        prev = entries.get(e.get("revises") or "")
        if prev is None or name not in files:
            continue
        n = min(len(_pages(project_id, e)), len(_pages(project_id, prev)))
        for i in range(1, n + 1):
            k = sheet_index.sheet_key(name, i)
            if not (lin.get(k) or {}).get("revises"):
                lin[k] = {**(lin.get(k) or {}), "revises": sheet_index.sheet_key(prev["name"], i), "file_level": True}
    ann = main._read_annotations(project_id)
    count: dict[str, int] = {}
    for s in ann.get("shapes") or []:
        if isinstance(s, dict) and (s.get("origin") or {}).get("reviewed") is not False:
            k = str(s.get("sheet_id") or "").removesuffix("#1")
            count[k] = count.get(k, 0) + 1
    incoming = [p for f in files for p in _pages(project_id, entries[f])]
    inc_keys = {p["key"] for p in incoming}
    superseded_elsewhere = {k for k, node in lin.items() if node.get("superseded_by") and node["superseded_by"] not in inc_keys}
    base_pool = [p for name, e in entries.items() if name not in files and not e.get("superseded_by")
                 for p in _pages(project_id, e) if p["key"] not in superseded_elsewhere]
    pool_by_key = {p["key"]: p for p in base_pool}
    matched = rc.match_sheet_sets(base_pool, [p for p in incoming if not (lin.get(p["key"]) or {}).get("revises")])
    by_inc = {m["incoming"]["key"]: m for m in matched["matched"]}
    amb = {}
    for a in matched["ambiguous"]:
        for p in a["incoming"]:
            amb[p["key"]] = a
    rows = []
    for p in incoming:
        node = lin.get(p["key"]) or {}
        row = {"incoming": p["key"], "sheet_no": p["sheet_no"] or node.get("sheet_no"), "base": None, "source": None,
               "status": "unpaired", "candidates": []}
        if node.get("revises"):
            row.update(base=node["revises"], source="file_revision" if node.get("file_level") else "addendum", status="paired",
                       confirmed=bool(node.get("confirmed")), addendum=node.get("addendum_label"))
        elif node.get("status") in ("new", "unlinked"):
            # the estimator (or the Plan Indexer) already decided this page replaces nothing: do not ask again
            row.update(source="addendum", status="new",
                       reason="marked a new sheet" if node.get("status") == "new" else "unlinked: it replaces no earlier sheet")
        elif p["key"] in by_inc:
            row.update(base=by_inc[p["key"]]["base"]["key"], source="plan_index", status="paired")
        elif p["key"] in amb:
            row.update(status="ambiguous", candidates=[b["key"] for b in amb[p["key"]]["base"]],
                       reason=f"{len(amb[p['key']]['base'])} earlier pages / {len(amb[p['key']]['incoming'])} new pages "
                              f"carry {p['sheet_no']} — pick the page by hand")
        elif not p["indexed"]:
            row["reason"] = "the Plan Indexer has not read this file — pair it by hand"
        elif not p["sheet_no"]:
            row["reason"] = "no sheet number read in the title block — pair it by hand"
        else:
            row["status"] = "new"
            row["reason"] = f"no earlier sheet numbered {p['sheet_no']}"
        row["shapes_on_base"] = count.get(str(row["base"] or "").removesuffix("#1"), 0)
        rows.append(row)
    options = [{"key": p["key"], "sheet_no": p["sheet_no"], "shapes": count.get(p["key"].removesuffix("#1"), 0)}
               for p in base_pool]
    options += [{"key": k, "sheet_no": (lin.get(k) or {}).get("sheet_no"), "shapes": count.get(k.removesuffix("#1"), 0)}
                for k in {r["base"] for r in rows if r["base"]} if k not in pool_by_key]
    return {"files": files, "pairs": rows, "base_options": options,
            "indexed": all(p["indexed"] for p in incoming) if incoming else False}


@router.get("/api/projects/{project_id}/canvas/slip-sheet/plan")
def slip_sheet_plan(project_id: str, files: list[str] = Query(default=[]), _: None = Depends(require_auth)) -> dict:
    return plan(project_id, files)


class Alignment(BaseModel):
    dx: float = 0.0
    dy: float = 0.0
    scale: float = Field(default=1.0, gt=0)
    rotation: float = 0.0
    method: str = "manual"


class Pair(BaseModel):
    base: str = Field(min_length=1, max_length=600)
    incoming: str = Field(min_length=1, max_length=600)
    alignment: Alignment | None = None


class ApplyBody(BaseModel):
    pairs: list[Pair] = Field(min_length=1, max_length=200)
    base_rev: int | None = None


def _sheet_rec(ann: dict, key: str) -> dict | None:
    return next((s for s in ann.get("sheets") or [] if isinstance(s, dict) and _same_key(s.get("sheet_id"), key)), None)


def _b36(n: int) -> str:
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while n:
        n, r = divmod(n, 36)
        out = chars[r] + out
    return out or "0"


def _canon(key: str) -> str:
    return str(key).removesuffix("#1")


def _flag_cut_groups(items: list[dict]) -> None:
    """A cut-out (cuts_shape_id) and the shape it cuts land together: when either crosses changed linework both are
    suggestions, so a kept parent never loses its column cut-out to the old sheet (or the reverse)."""
    by_id = {it["shape"].get("id"): it for it in items}
    changed = True
    while changed:
        changed = False
        for it in items:
            parent = by_id.get(it["shape"].get("cuts_shape_id"))
            if parent is None:
                continue
            for a, b in ((it, parent), (parent, it)):
                if a["hits"] and not b["hits"]:
                    b["hits"] = [{"id": "linked", "type": "linked", "bounds": None,
                                  "note": "cut-out group: another shape of the group crosses changed linework"}]
                    changed = True


def apply(project_id: str, body: ApplyBody, user: dict) -> dict:
    main = _main()
    record = _require(project_id)
    if user.get("role") == "agent":
        raise HTTPException(403, "carrying takeoffs onto a new sheet is the estimator's call — "
                                 "use compare_sheets to report what changed")
    entries = {e["name"] for e in _sheet_files(record)}
    for p in body.pairs:
        p.base, p.incoming = _canon(p.base), _canon(p.incoming)
    actor = user.get("name") or "estimator"
    seen = set()
    for p in body.pairs:
        for k in (p.base, p.incoming):
            if k.split("#", 1)[0] not in entries:
                raise HTTPException(404, f"{k}: not a plan page of this project")
        if _same_key(p.base, p.incoming) or p.incoming in seen:
            raise HTTPException(422, f"{p.incoming}: each new sheet takes one earlier sheet, and never itself")
        seen.add(p.incoming)
    snapshot = main._read_annotations(project_id)
    # compute every compare OUTSIDE the write lock (vector reads take seconds on a dense sheet)
    runs, empty = [], []
    carryable = {_canon(s.get("sheet_id")) for s in snapshot.get("shapes") or []
                 if isinstance(s, dict) and s.get("verts_norm") and (s.get("origin") or {}).get("reviewed") is not False}
    carryable |= {_canon(m.get("sheet_id")) for m in snapshot.get("markups") or [] if isinstance(m, dict) and m.get("sheet_id")}
    for p in body.pairs:
        if p.base not in carryable:     # nothing to carry: no compare (seconds on a dense sheet)
            empty.append({"base": p.base, "incoming": p.incoming, "moved": [], "flagged": [], "skipped": [],
                          "note": "no takeoffs or markups on the earlier sheet"})
            continue
        cmp = compare(project_id, p.base, p.incoming, p.alignment.model_dump() if p.alignment else None, "auto",
                      ann=snapshot, text=len(body.pairs) <= CARRY_TEXT_MAX_PAIRS)
        runs.append((p, cmp))
    now = datetime.now(timezone.utc).isoformat()
    ts36 = _b36(int(datetime.now(timezone.utc).timestamp() * 1000))
    report = []
    with main.project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
        if body.base_rev is not None and int(ann.get("rev") or 0) != body.base_rev:
            raise HTTPException(409, "the takeoff changed since this was prepared — reopen the slip-sheet and try again")
        shapes = ann.setdefault("shapes", [])
        waiting = {(s.get("origin") or {}).get("replaces_shape_id") for s in shapes
                   if isinstance(s, dict) and (s.get("origin") or {}).get("reviewed") is False
                   and (s.get("origin") or {}).get("carried")}
        run_log = []
        for p, cmp in runs:
            al = cmp["alignment"]
            bpx, ipx = tuple(cmp["page_px"]["base"]), tuple(cmp["page_px"]["incoming"])
            base_key = next((s.get("sheet_id") for s in shapes if isinstance(s, dict) and _same_key(s.get("sheet_id"), p.base)), p.base)
            pool = [s for s in shapes if isinstance(s, dict) and s.get("id") not in waiting]
            carried = rc.carry_shapes(pool, base_key, p.incoming, cmp["_regions"], al, bpx, ipx)
            _flag_cut_groups(carried["carried"])
            run_id = f"slip-{ts36}-{uuid.uuid4().hex[:8]}"
            # scale: the new sheet measures at the base sheet's scale × the alignment's scale
            brec, irec = _sheet_rec(ann, p.base), _sheet_rec(ann, p.incoming)
            bupp = float((brec or {}).get("units_per_px") or 0)
            expect = bupp * float(al.get("scale") or 1.0) if bupp else 0.0
            iupp = float((irec or {}).get("units_per_px") or 0)
            scale_note = None
            scale_off = bool(expect and iupp and abs(iupp - expect) / expect > SCALE_TOL)
            if expect and not iupp and carried["carried"]:
                rec = irec if irec is not None else {"sheet_id": p.incoming}
                if irec is None:
                    ann.setdefault("sheets", []).append(rec)
                rec["units_per_px"] = expect
                origin = {"actor": actor, "ts": now, "method": "slip_sheet", "carried_from": p.base,
                          "selected_label": (brec or {}).get("scale_label")}
                same = _same_drawing_scale(cmp, al)
                base_origin = (brec or {}).get("scale_origin")
                if same and isinstance(base_origin, dict) and base_origin.get("confirmed") is True:
                    # The estimator's own slip-sheet carries a scale they confirmed, and the new sheet's linework lies
                    # on the earlier one's at scale 1: the drawing scale did not change. Unconfirmed here would drop
                    # every carried area and run out of the estimate until it was confirmed again (the server
                    # recomputes a sheet's quantities only on a confirmed scale).
                    origin.update(confirmed=True, evidence=same)
                    scale_note = f"scale carried from {p.base} — {same}, so the same scale holds"
                elif same and base_origin is None:
                    origin["evidence"] = same           # an unrecorded scale stays unrecorded: quantities still compute
                    scale_note = f"scale carried from {p.base} — {same}"
                else:
                    origin["confirmed"] = False
                    scale_note = f"scale carried from {p.base} — confirm it on the sheet"
                rec["scale_origin"] = origin
            elif scale_off:
                scale_note = f"{p.incoming} is calibrated differently from {p.base} — every carried shape needs a check"
            if carried["carried"] and brec and not iupp and _same_drawing_scale(cmp, al):
                cal_note = _carry_calibration(brec, irec, p.incoming, al, bpx, ipx, ann)
                if cal_note:
                    scale_note = (scale_note + "; " if scale_note else "") + cal_note
            moved, flagged = [], []
            for item in carried["carried"]:
                orig, cp, hits = item["shape"], item["copy"], item["hits"]
                trail = {"from_sheet": p.base, "to_sheet": p.incoming, "run_id": run_id, "ts": now, "by": actor,
                         "alignment": {k: al.get(k) for k in ("dx", "dy", "scale", "rotation", "method")},
                         "method": cmp["method"]}
                bq, bu = rc.shape_quantity(orig)
                trail["before"] = {"qty": None if bq is None else round(bq, 4), "unit": bu}   # the ledger's "before"
                if not hits and not scale_off:
                    # the same takeoff on the re-issued sheet: moved in place, its id, review state and seals kept
                    orig["sheet_id"] = p.incoming
                    orig["verts_norm"] = cp["verts_norm"]
                    if cp.get("verts_norm_holes"):
                        orig["verts_norm_holes"] = cp["verts_norm_holes"]
                    orig.setdefault("origin", {})["carried"] = trail
                    moved.append(orig["id"])
                    continue
                reason = rc.REVIEW_REASON if hits else "Check after revision: the new sheet's scale differs"
                sug = json.loads(json.dumps(cp))
                sug["id"] = f"shp-{ts36}-{uuid.uuid4().hex}"
                sug["gid"] = str(uuid.uuid4())
                kept = {k: v for k, v in (orig.get("origin") or {}).items()
                        if k not in ("reviewed", "accepted_ts", "carried", "replaces_shape_id")}
                sug["origin"] = {**kept, "reviewed": False, "proposed_ts": now, "carried": {**trail, "from_shape": orig["id"]},
                                 "replaces_shape_id": orig["id"], "flagged_for_revision": True,
                                 "review_reason": reason, "proposal_id": "revision-check",
                                 "intersected_change_regions": [h["id"] for h in hits],
                                 "intersected_change_details": hits,
                                 "proposed_verts_norm": sug["verts_norm"],
                                 "proposed_condition_id": orig.get("condition_id"),
                                 "method": (orig.get("origin") or {}).get("method") or "human",
                                 "actor": (orig.get("origin") or {}).get("actor") or actor}
                shapes.append(sug)
                flagged.append({"suggestion_id": sug["id"], "replaces": orig["id"], "regions": [h["id"] for h in hits],
                                "reason": reason, "condition_id": orig.get("condition_id"), **_qty(orig)})
            # markups never count: every one moves; one whose ink crosses changed linework carries the flag and waits
            # in Check after revision until the estimator marks it checked
            markups_moved, markups_flagged = [], []
            for m in ann.get("markups") or []:
                if not isinstance(m, dict) or not _same_key(m.get("sheet_id"), p.base):
                    continue
                hits = rc.markup_hits(m, cmp["regions"], *bpx)
                cp = rc.carry_markup(m, p.incoming, al, bpx, ipx)
                m.clear()
                m.update(cp)
                trail = {"from_sheet": p.base, "to_sheet": p.incoming, "run_id": run_id, "ts": now, "by": actor,
                         "alignment": {k: al.get(k) for k in ("dx", "dy", "scale", "rotation", "method")}, "method": cmp["method"]}
                if hits:
                    trail.update(flagged_for_revision=True, review_reason=rc.REVIEW_REASON,
                                 intersected_change_regions=[h["id"] for h in hits])
                    markups_flagged.append({"id": m.get("id"), "type": m.get("type"), "regions": [h["id"] for h in hits]})
                else:
                    markups_moved.append(m.get("id"))
                m["carried"] = trail
            remap = {f["replaces"]: f["suggestion_id"] for f in flagged}
            for s in shapes:   # a cut-out suggestion cuts its parent's suggestion, not the retiring original
                o = (s.get("origin") or {}) if isinstance(s, dict) else {}
                if (o.get("carried") or {}).get("run_id") == run_id and o.get("reviewed") is False and s.get("cuts_shape_id") in remap:
                    s["cuts_shape_id"] = remap[s["cuts_shape_id"]]
            run = {"id": run_id, "base": p.base, "incoming": p.incoming, "ts": now, "by": actor,
                   "method": cmp["method"], "alignment": cmp["alignment"], "regions": len(cmp["regions"]),
                   "moved": moved, "flagged": flagged, "skipped": carried["skipped"], "scale_note": scale_note,
                   "markups_moved": markups_moved, "markups_flagged": markups_flagged}
            run_log.append(run)
            report.append({**run, "notes": cmp["notes"]})
        ann["slip_sheets"] = (list(ann.get("slip_sheets") or []) + run_log)[-200:]
        rev = main._write_annotations(project_id, ann, server_state=True)
    return {"ok": True, "rev": rev, "runs": report, "empty": empty,
            "moved": sum(len(r["moved"]) for r in report), "flagged": sum(len(r["flagged"]) for r in report),
            "markups_moved": sum(len(r["markups_moved"]) for r in report),
            "markups_flagged": sum(len(r["markups_flagged"]) for r in report),
            "note": "Shapes that cross changed linework are suggestions: Keep one on the new sheet to retire the "
                    "original; until then the original keeps counting where it was."}


def undo_carries(project_id: str, page_keys: set[str]) -> dict:
    """Removing an addendum record takes its carry back: shapes and markups moved onto its pages return to the sheets
    they came from (through the inverse alignment), the "Check after revision" suggestions that run made are dropped,
    and its log entries go. A suggestion the estimator already KEPT stays where it is (the original it replaced was
    retired on purpose). Nothing is recomputed: a moved shape keeps its id, geometry and quantity. The carry's own
    trail (origin.carried / carried: from sheet, to sheet, run, alignment) is the record: the canvas's whole-document
    saves do not keep the separate run log, the shapes do."""
    if not page_keys:
        return {}
    main = _main()
    keys = {_canon(k) for k in page_keys}
    mine = lambda c: isinstance(c, dict) and _canon(c.get("to_sheet")) in keys
    with main.project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
        trails = [(s.get("origin") or {}).get("carried") for s in ann.get("shapes") or [] if isinstance(s, dict)]
        align = {c["run_id"]: c.get("alignment") for c in trails if mine(c) and c.get("run_id") and c.get("alignment")}
        src = _source_dir(project_id)
        px: dict = {}

        def page_px(key):
            if key not in px:
                px[key] = _page_px(src, key)
            return px[key]

        def al_of(c):
            return rc.normalize_alignment(c.get("alignment") or align.get(c.get("run_id")))

        moved, dropped, kept, markups = [], [], 0, []
        shapes = []
        for s in ann.get("shapes") or []:
            o = (s.get("origin") or {}) if isinstance(s, dict) else {}
            c = o.get("carried")
            if not mine(c):
                shapes.append(s)
                continue
            if o.get("reviewed") is False:
                dropped.append(s.get("id"))               # the suggestion this carry made: the original never left
                continue
            if o.get("replaces_shape_id") or o.get("flagged_for_revision"):
                kept += 1                                 # a kept suggestion: the person decided it
                shapes.append(s)
                continue
            bpx, ipx = page_px(c["from_sheet"]), page_px(c["to_sheet"])
            s["sheet_id"] = c["from_sheet"]
            s["verts_norm"] = rc.uncarry_vertices(s["verts_norm"], al_of(c), bpx, ipx)
            if s.get("verts_norm_holes"):
                s["verts_norm_holes"] = [rc.uncarry_vertices(h, al_of(c), bpx, ipx) for h in s["verts_norm_holes"]]
            s["origin"] = {k: v for k, v in o.items() if k != "carried"}
            moved.append(s.get("id"))
            shapes.append(s)
        ann["shapes"] = shapes
        for i, m in enumerate(ann.get("markups") or []):
            c = m.get("carried") if isinstance(m, dict) else None
            if not mine(c):
                continue
            ann["markups"][i] = rc.uncarry_markup(m, c["from_sheet"], al_of(c), page_px(c["from_sheet"]), page_px(c["to_sheet"]))
            markups.append(m.get("id"))
        if not (moved or dropped or markups):
            return {"kept_suggestions_left": kept} if kept else {}
        # the scale the carry wrote on a page that now holds nothing of the carry is taken back
        still = {_canon(s.get("sheet_id")) for s in shapes}
        ann["sheets"] = [r for r in ann.get("sheets") or []
                         if not (isinstance(r, dict) and (r.get("scale_origin") or {}).get("method") == "slip_sheet"
                                 and _canon(r.get("sheet_id")) in keys and _canon(r.get("sheet_id")) not in still)]
        ann["slip_sheets"] = [r for r in ann.get("slip_sheets") or [] if _canon(r.get("incoming")) not in keys]
        main._write_annotations(project_id, ann, server_state=True)
    return {"moved_back": len(moved), "suggestions_removed": len(dropped), "kept_suggestions_left": kept,
            "markups_moved_back": len(markups)}


@router.post("/api/projects/{project_id}/canvas/slip-sheet/apply")
def slip_sheet_apply(project_id: str, body: ApplyBody, request: Request, _: None = Depends(require_auth)) -> dict:
    return apply(project_id, body, current_user(request))
