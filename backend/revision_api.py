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
import os
import threading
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
REGION_PRIVATE = ("segments", "cells", "kinds", "_moves", "_tag_moves")   # the ink a region's takeoff test reads: kept server-side, not sent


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


_GRAY_CACHE: dict = {}
_GRAY_LOCK = threading.Lock()     # request threads share the cache


def _gray(src: Path, key: str, px: int):
    """One page rendered grey at ``px`` on its long edge, as render_sheet_image draws it, without the PNG round trip
    (encode + decode was a fifth of a compare), cached for the few pages a compare session re-reads (align, re-run)."""
    import sheet_image
    from PIL import Image
    fname, page_no = sheet_image._parse_key(key)
    path = src / Path(fname).name
    try:
        st = path.stat()
        ck = (str(path), page_no, st.st_mtime_ns, st.st_size, int(px))
    except OSError:
        ck = None
    if ck is not None:
        with _GRAY_LOCK:
            hit = _GRAY_CACHE.get(ck)
        if hit is not None:
            return hit
    got = None
    try:
        px_ = max(sheet_image.MIN_PX, min(sheet_image.MAX_PX, int(px)))
        doc = sheet_image.pdfdoc.open_pdf(path)
        try:
            page = doc[page_no]
            W, H = page.rect.width, page.rect.height
            zoom = px_ / max(W, H, 1.0)
            pix = page.get_pixmap(matrix=sheet_image.fitz.Matrix(zoom, zoom))
            img = getattr(pix, "image", None)
            if img is not None:
                got = (img.convert("L"), {"img_px": [pix.width, pix.height], "page_pt": [round(W, 2), round(H, 2)]})
        finally:
            doc.close()
    except (IndexError, FileNotFoundError):
        raise
    except Exception:   # noqa: BLE001 — the engine without a PIL pixmap: the PNG route below
        got = None
    if got is None:
        png, meta = sheet_image.render_sheet_image(src, key, px=px)
        got = (Image.open(io.BytesIO(png)).convert("L"), meta)
    if ck is not None:
        with _GRAY_LOCK:
            while len(_GRAY_CACHE) >= 8:
                _GRAY_CACHE.pop(next(iter(_GRAY_CACHE)))
            _GRAY_CACHE[ck] = got
    return got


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


def _estimate_cached(src: Path, base: str, incoming: str, M0, A, B) -> dict:
    """revision_raster.estimate_similarity, kept on disk beside the project for the same two page renders and start: the
    pre-carry check and the carry (and Compare reopened) align a scan pair once, not once each — the estimate is the
    slow part of a scan compare (H09 verify: a 15-scan carry ran every estimate twice). Deterministic, so a cached
    answer is the same answer. Any failure reads or writes nothing and estimates afresh."""
    import hashlib
    import numpy as np
    import revision_raster as rr
    import sheet_image
    key = None
    try:
        sig = []
        for k in (base, incoming):
            fname, page_no = sheet_image._parse_key(k)
            st = (src / Path(fname).name).stat()
            sig.append(f"{Path(fname).name}|{page_no}|{st.st_mtime_ns}|{st.st_size}")
        sig += [repr(A.shape), repr(B.shape), ",".join(f"{v:.6g}" for v in np.asarray(M0, dtype=float).ravel()), "v1"]
        key = src.parent / "compare_cache" / f"align-{hashlib.sha256('/'.join(sig).encode()).hexdigest()[:32]}.json"
        if key.exists():
            got = json.loads(key.read_text())
            if got.get("M") is not None:
                got["M"] = np.asarray(got["M"], dtype=float)
            return got
    except Exception:   # noqa: BLE001 — no cache: estimate
        key = None
    est = rr.estimate_similarity(A, B, init=M0)
    if key is not None:
        try:
            key.parent.mkdir(parents=True, exist_ok=True)
            doc = {k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in est.items()}
            tmp = key.with_name(f".{key.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(doc, default=float))
            tmp.replace(key)
        except Exception:   # noqa: BLE001 — the cache is an optimisation
            pass
    return est


def _raster_scan_diff(src: Path, base: str, incoming: str, al: dict, base_px, inc_px, *, auto: bool,
                      refine: bool) -> dict:
    """The raster compare of a scan pair (revisions 2.3): both pages rendered at one zoom, the alignment estimated with
    rotation and scale (revision_raster.estimate_similarity) when none was given — or the person's own settled on the
    ink — the ink of each page normalised, page edges where either page has no paper masked, specks under the
    resolution's size dropped, and the title-block strip's changes set apart as sheet issue info. A failed automatic
    alignment says so (``quality.warning`` "misaligned"), never passes for one."""
    import numpy as np
    import revision_raster as rr
    bimg, _ = _gray(src, base, RASTER_PX)
    k = base_px[0] / bimg.width                         # base canvas px per raster px
    inc_long = max(inc_px) / k
    iimg, _ = _gray(src, incoming, max(200, min(2400, int(round(inc_long)))))
    ki = inc_px[0] / iimg.width                          # incoming canvas px per raster px
    A = rr.normalise(np.asarray(bimg))
    B = rr.normalise(np.asarray(iimg))
    s0, r0 = float(al.get("scale") or 1.0), float(al.get("rotation") or 0.0)
    M0 = rr._to_affine(s0 * ki / k, r0, float(al.get("dx") or 0.0) / k, float(al.get("dy") or 0.0) / k)
    M, how, est = M0, None, None
    ov0 = rr.ink_overlap(A, rr.warp_ink(B, M0, A.shape), tol=2)
    if auto or refine:
        est = _estimate_cached(src, base, incoming, M0, A, B)
        if est.get("M") is not None and est["overlap"] > ov0 + (0.0 if auto else 0.02):
            M, how = est["M"], est["method"]
    s, rot, tx, ty = rr._similarity_of(M)
    alignment = {"dx": tx * k, "dy": ty * k, "scale": s * k / ki, "rotation": rot}
    Bw = rr.warp_ink(B, M, A.shape)
    cover = rr.warp_ink(np.ones_like(B), M, A.shape) > 0.99
    edge = 6
    valid = cover.copy()
    valid[:edge, :] = valid[-edge:, :] = False
    valid[:, :edge] = valid[:, -edge:] = False
    try:
        import cv2
        valid = cv2.erode(valid.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    except Exception:   # noqa: BLE001 — without OpenCV the page edge strip above is the mask
        pass
    band = rr.title_block_band(A) or rr.title_block_band(Bw)
    dpi = round(72 / (k / rc.PX_PER_PT), 1)
    out = rr.diff_ink(A, Bw, valid, dpi=dpi, tol=2, to_canvas=k, band=band)
    ov = rr.ink_overlap(A, Bw, tol=2, valid=valid)
    total = bimg.width * bimg.height
    res = {"method": "raster", "dpi": dpi, "regions": out["regions"], "raster_px": [bimg.width, bimg.height],
           "stats": {"total_pixels": total, "changed_pixels": out["changed_pixels"],
                     "change_ratio": out["changed_pixels"] / total if total else 0.0, "ink_pixels": out["ink_pixels"],
                     "ink_matched": round(ov, 3), "title_block_pixels": out["band_pixels"], "min_speck_px": out["min_area"]}}
    conf = round(max(0.05, min(0.98, (ov - 0.3) / 0.6)), 2)
    warning = None if ov >= rr.MIN_OVERLAP else "misaligned"
    res["quality"] = {"ink_overlap": round(ov, 3), "confidence": conf, "warning": warning,
                      "estimated": bool(how), "estimator": how}
    if auto or how:
        det = (f"scan: aligned by its ink — scale {alignment['scale']:.4f}, rotation {alignment['rotation']:.2f}°, "
               f"offset ({alignment['dx']:.0f}, {alignment['dy']:.0f}) px; {round(ov * 100)}% of the earlier sheet's ink found")
        res["alignment"] = {**alignment, "method": "auto_ink" if auto else al.get("method") or "manual_two_point",
                            "confidence": conf, "details": det}
    notes = []
    if warning and auto:
        notes.append(f"the scans could not be aligned automatically: only {round(ov * 100)}% of the earlier sheet's ink lies "
                     "on the new one — align them by two points")
    res["notes"] = notes
    if out["band_pixels"] and band is not None:
        bb = [band[0] * k, band[1] * k, band[2] * k, band[3] * k]
        res["issue"] = [{"kind": "pixels", "type": "modified", "count": out["band_pixels"], "bounds": bb}]
    return res


def _flat_norm(segs: list, w: float, h: float, cap: int) -> list:
    flat: list = []
    for s in segs[:cap]:
        flat.extend((round(s[0] / w, 5), round(s[1] / h, 5), round(s[2] / w, 5), round(s[3] / h, 5)))
    return flat


def _measured_quantity(shape: dict) -> dict | None:
    """The quantity a shape is drawn in (EA / SF / LF from its computed values), apart from its condition's priced unit:
    a wall run is drawn in LF and priced in SF, and a carried suggestion compares the drawn quantity (H01 verify)."""
    c = shape.get("computed") or {}
    try:
        if shape.get("measure_role") == "count":
            return {"qty": float(c.get("count") or 1), "unit": "EA"}
        if shape.get("measure_role") != "linear" and float(c.get("area_sf") or 0) > 0:
            return {"qty": round(float(c["area_sf"]), 4), "unit": "SF"}
        lf = float(c.get("length_lf") or c.get("perimeter_lf") or 0)
    except (TypeError, ValueError):
        return None
    return {"qty": round(lf, 4), "unit": "LF"} if lf > 0 else None


def _qty(shape: dict, cond: dict | None = None) -> dict:
    """The shape's quantity in its condition's priced unit (revision_quantity: the one quantity function)."""
    import revision_quantity as rq
    return rq.qty_row(shape, cond)


def _same_drawing_scale(cmp: dict, al: dict) -> str:
    """Why the new sheet is at the earlier sheet's drawing scale, or "" when that is not shown (plan 0.8): an alignment
    at scale 1 (no rotation) and either the drawing linework lying on the earlier sheet's (the matched LENGTH of the
    drawing, clouds and the title block left out: an earlier addendum's cloud no longer fails it), a person's own
    two-point alignment that settled on the linework, or a scan whose ink lies on the earlier one's."""
    if abs(float(al.get("scale") or 1.0) - 1.0) > 0.002 or abs(float(al.get("rotation") or 0.0)) > 0.05:
        return ""
    q = (cmp.get("alignment") or {}).get("quality") or {}
    if q.get("warning") == "misaligned":
        return ""
    if cmp.get("method") == "raster":
        ov = q.get("ink_overlap")
        return f"its ink lies on {cmp['base']}'s at the same size ({round(ov * 100)}% found)" if ov is not None and ov >= 0.55 else ""
    if cmp.get("method") != "vector":
        return ""
    if al.get("method") == "manual_two_point" and (cmp.get("alignment") or {}).get("refined"):
        return "you aligned it by two points and it settled on the linework at the same size"
    (bw, bh), (iw, ih) = cmp["page_px"]["base"], cmp["page_px"]["incoming"]
    if abs(bw - iw) > 0.005 * bw or abs(bh - ih) > 0.005 * bh:
        return ""
    frac = q.get("matched_length_fraction")
    st = cmp["stats"]
    if frac is not None:
        if frac < 0.35:
            return ""
    elif not st.get("base_count") or st["unchanged_count"] < 0.5 * st["base_count"]:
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


def _blank(v) -> bool:
    return v is None or not str(v).strip()


def presentable_issue(issue: list[dict]) -> list[dict]:
    """The title-block list as shown: a revision-table change with no row key (a column the reader could not name:
    "revision None column 5") and a text or cell change with nothing on either side are noise, not a change to read."""
    out = []
    for it in issue:
        if it.get("kind") == "revision_row":
            if _blank(it.get("key")):
                continue
            if it.get("type") == "cell" and _blank(it.get("before")) and _blank(it.get("after")):
                continue
        elif it.get("kind") == "text":
            t = it.get("type")
            if (t == "added" and _blank(it.get("after"))) or (t == "removed" and _blank(it.get("before"))) \
                    or (t == "modified" and (_blank(it.get("before")) or _blank(it.get("after")))):
                continue
        out.append(it)
    return out


def misaligned_q(quality: dict | None) -> bool:
    return bool(quality and quality.get("warning") == "misaligned")


def _refit(ann: dict, base: str, vc: dict, bl, il_base, upp, base_px, regions: list, hit_ids: set, *, shapes: bool,
           counts: bool, incoming: str | None = None, al: dict | None = None, inc_px=None) -> dict | None:
    """revision_refit on this pair: proposals for the counted takeoffs the compare found on changed ink (``shapes``),
    and the counted symbols the new sheet adds with no count on them (``counts``). Never costs the compare its answer."""
    if not (shapes or counts):
        return None
    import revision_refit
    on_base = [s for s in ann.get("shapes") or [] if isinstance(s, dict) and _same_key(s.get("sheet_id"), base)
               and s.get("verts_norm") and (s.get("origin") or {}).get("reviewed") is not False]
    todo = [s for s in on_base if s.get("id") in hit_ids] if shapes else []
    cnt = [s for s in on_base if s.get("measure_role") == "count"] if counts else []
    if counts and incoming and al is not None and inc_px:
        # counts already carried onto the new sheet (laid back on the earlier one): their symbols, and where they are
        for s in ann.get("shapes") or []:
            if isinstance(s, dict) and s.get("measure_role") == "count" and _same_key(s.get("sheet_id"), incoming) \
                    and s.get("verts_norm") and (s.get("origin") or {}).get("reviewed") is not False:
                cnt.append({**s, "verts_norm": rc.uncarry_vertices(s["verts_norm"], rc.normalize_alignment(al), base_px, inc_px)})
    if not todo and not cnt:
        return None
    try:
        return revision_refit.refit_sheet(todo, vc["b_lw"], vc["i_lw"], base_px, upp, bl, il_base,
                                          regions=[r for r in regions if r.get("bounds")], counts=cnt)
    except Exception:   # noqa: BLE001 — a re-fit is a proposal; the carry and the compare stand without it
        import logging
        logging.getLogger("spline").warning("revision re-fit failed", exc_info=True)
        return None


def carry_count(ann: dict, key: str) -> int:
    """How many takeoffs a carry from ``key`` moves: the counted (reviewed) shapes on it — the slip-sheet plan's own
    count, so Compare and the Slip-sheet say the same number (B52)."""
    return sum(1 for s in ann.get("shapes") or [] if isinstance(s, dict) and _same_key(s.get("sheet_id"), key)
               and s.get("verts_norm") and (s.get("origin") or {}).get("reviewed") is not False)


def _hits_after(out: dict, ann: dict, base: str, incoming: str) -> None:
    """Each hit's after: the suggestion that waits to replace it on the new sheet (its re-fitted quantity and fit
    state), or the takeoff it became there (B40)."""
    import revision_quantity as rq
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    on_inc = {}
    for s in ann.get("shapes") or []:
        o = (s.get("origin") or {}) if isinstance(s, dict) else {}
        if not _same_key(s.get("sheet_id"), incoming):
            continue
        src = o.get("replaces_shape_id") or ((o.get("carried") or {}).get("from_shape") if isinstance(o.get("carried"), dict) else None)
        if not src and isinstance(o.get("carried"), dict) and _same_key(o["carried"].get("from_sheet"), base):
            src = s.get("id")
        if src:
            on_inc[src] = s
    for h in out.get("hits") or []:
        s = on_inc.get(h.get("shape_id"))
        if s is None:
            h.setdefault("after", None)
            continue
        q, u = rq.priced_quantity(s, conds.get(s.get("condition_id")))
        o = s.get("origin") or {}
        h["after"] = None if q is None else round(q, 2)
        h["after_unit"] = u
        h["after_shape_id"] = s.get("id")
        h["state"] = (o.get("refit") or {}).get("state") or ("review" if o.get("reviewed") is False else "carried")
        if h["after"] is not None and h.get("qty") is not None:
            h["delta"] = round(h["after"] - float(h["qty"]), 2)


def _hits_proposed(out: dict, fits: dict, ann: dict, base_px, upp) -> None:
    """Before any carry, what each takeoff on changed ink would measure on the new sheet (the re-fit's proposal, the
    same one a carry would make): ``proposed`` / ``proposed_unit`` / ``proposed_state`` / ``proposed_delta``, so an
    agent can say "104: 320 → 416 SF" from the compare alone (H08-B8). An outline the re-fit cannot place is
    ``proposed: null`` with its state (re-measure); nothing is written."""
    import revision_quantity as rq
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    by_id = {s.get("id"): s for s in ann.get("shapes") or [] if isinstance(s, dict)}
    bw, bh = base_px
    for h in out.get("hits") or []:
        if h.get("after") is not None or h.get("after_shape_id"):
            continue
        fit, src = fits.get(h.get("shape_id")), by_id.get(h.get("shape_id"))
        if not isinstance(fit, dict) or src is None:
            continue
        state = fit.get("state")
        h["proposed_state"] = state
        q, unit = None, ""
        if state == "removed":
            q, unit = 0.0, h.get("unit") or "EA"
        elif state in ("moved", "refit", "uncertain"):
            pts = [(x * bw, y * bh) for x, y in (fit.get("verts") or src.get("verts_norm") or [])]
            if pts and upp:
                role = src.get("measure_role") or "floor_area"
                comp = dict(src.get("computed") or {})
                if role == "linear":
                    comp["length_lf"] = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1)) * upp
                    comp.pop("perimeter_lf", None)
                elif role in ("surface_area", "surface_deduct"):
                    # a wall surface is a run: its new length × its height (the shape's own, else the condition's),
                    # less the openings it subtracts; never the earlier sheet's wall SF (priced_quantity adds the sides)
                    for k in ("wall_sf", "wall_sf_net", "openings_sf", "area_sf", "length_lf"):
                        comp.pop(k, None)
                    run = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1)) * upp
                    cond = conds.get(src.get("condition_id")) or {}
                    try:
                        own = float(src.get("height_ft") or 0)
                    except (TypeError, ValueError):
                        own = 0.0
                    height = own if (src.get("height_override") is True or own > 0) else rq._param(cond, "height_ft")
                    comp["perimeter_lf"] = run
                    if height and math.isfinite(height) and height > 0:
                        try:
                            opening = float(((src.get("origin") or {}).get("derived") or {}).get("openings_sf") or 0)
                        except (TypeError, ValueError):
                            opening = 0.0
                        comp["area_sf"] = max(0.0, run * height - max(0.0, opening))
                elif role != "count" and len(pts) >= 3:
                    a = abs(sum(pts[i][0] * pts[i - 1][1] - pts[i - 1][0] * pts[i][1] for i in range(len(pts)))) / 2
                    comp["area_sf"] = a * upp * upp
                    comp["perimeter_lf"] = sum(math.dist(pts[i], pts[i - 1]) for i in range(len(pts))) * upp
                q, unit = rq.priced_quantity({**src, "computed": comp}, conds.get(src.get("condition_id")))
        if q is None:
            h["proposed"] = None
            continue
        h["proposed"], h["proposed_unit"] = round(q, 2), unit
        if h.get("qty") is not None:
            h["proposed_delta"] = round(q - float(h["qty"]), 2)


def _same_key(a: str, b: str) -> bool:
    return str(a or "").removesuffix("#1") == str(b or "").removesuffix("#1")


def _boxes_touch(a, b, pad: float = 0.0) -> bool:
    return not (a[2] + pad < b[0] or b[2] + pad < a[0] or a[3] + pad < b[1] or b[3] + pad < a[1])


def _add_ink_regions(d: dict, src: Path, base: str, incoming: str, al: dict, base_px, inc_px, notes: list,
                     vc: dict | None = None) -> None:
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
    if vc is not None:
        # the pixels of a revision cloud or a delta tag are annotation, and the title block is sheet issue info: neither
        # is a drawing change (the classes already said so for the linework)
        import revision_explain as rex
        extra = [reg for reg in extra if not rex.ink_is_annotation(reg, vc)]
    if len(extra) > INK_MAX_REGIONS:   # a speckled page (a re-plot, a re-render) is noise: say so, list nothing
        notes.append("the pages differ in many small places that are not linework (a re-plot or re-render): "
                     "only linework changes are listed — check the sheet by eye")
        return
    if extra:
        d["regions"] = list(d["regions"]) + extra
        d["stats"]["ink_regions"] = len(extra)
        notes.append(f"{len(extra)} change{'s' if len(extra) != 1 else ''} in text or shading that has no linework change "
                     "(a retyped tag, note or number): found by comparing the pages' pixels, check each on the sheet")


def _prefetch_text(project_id: str, keys: list[str]) -> dict:
    """The free reader's pages for several sheets in one reader run ({key: page}); {} on the Plan Indexer's path (it
    answers per page) or when the reader cannot run here (each page is then read on its own, as before)."""
    import os_reading
    try:
        if not keys or not os_reading.use(project_id):
            return {}
        return os_reading.page_text_runs_many(project_id, list(dict.fromkeys(keys)))
    except Exception:   # noqa: BLE001 — a prefetch is an optimisation, never a failure
        return {}


def _text_runs(project_id: str, src: Path, key: str, px, pages: dict | None = None) -> tuple[list, bool]:
    """A page's text runs in its canvas px → (runs, truncated). Without the Plan Indexer: the open-source reader on
    this computer (os_reading, free); with it: the Plan Indexer's page text, as every other text read of the app
    (sheet-lines) chooses. A scan has none: []. ``pages``: the free reader's pages already read (_prefetch_text)."""
    import os_reading
    w, h = px
    if os_reading.use(project_id):
        p = pages[key] if pages and key in pages else os_reading.page_text_runs(project_id, key)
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


def _sheet_upp(ann: dict, key: str, lines: list | None) -> float | None:
    """Feet (metres in a metric project) per canvas px of a sheet: its calibrated scale, else the scale printed on it
    (the free text: the most printed standard scale note). None: lengths are said on paper."""
    rec = _sheet_rec(ann, key)
    upp = float((rec or {}).get("units_per_px") or 0)
    if upp > 0:
        return upp
    if not lines:
        return None
    import scale_labels
    seen: dict = {}
    for ln in lines:
        for label in scale_labels.scales_in(ln.get("text") or ""):
            seen[label] = seen.get(label, 0) + 1
    for label, _ in sorted(seen.items(), key=lambda kv: -kv[1]):
        got = scale_labels.label_upp(label)
        if got:
            return got
    return None


def _hint_out(c: dict, regions_by_id: dict, bw: float, bh: float, upp, units) -> dict:
    b = c["bbox"]
    poly = c["polygon"]
    step = max(1, len(poly) // 64)
    regs = c.get("_regions") or []
    h = {"id": c["hint_id"], "kind": c.get("kind", "cloud"), "rev": c.get("rev"), "new": True,
         "bounds": [round(v, 3) for v in b],
         "bounds_norm": [round(b[0] / bw, 5), round(b[1] / bh, 5), round(b[2] / bw, 5), round(b[3] / bh, 5)],
         "polygon_norm": [[round(p[0] / bw, 5), round(p[1] / bh, 5)] for p in poly[::step]],
         "region_ids": regs, "empty": not regs}
    h["summary"] = ((f"revision cloud Δ{h['rev']}" if h["rev"] else "revision cloud") if h["kind"] == "cloud"
                    else f"delta Δ{h['rev']}") + (": no change found inside" if not regs else
                                                   f": {len(regs)} change{'s' if len(regs) != 1 else ''} inside")
    return h


def unchecked_hints(hints: list[dict]) -> list[dict]:
    """Sheets that do not lie on each other say nothing about what is inside a cloud: a cloud with nothing found inside
    is "not checked", never "no change found inside" (a misaligned pair)."""
    for h in hints:
        if h.get("kind") == "cloud" and h.get("empty"):
            h.update(empty=False, unchecked=True,
                     summary=(f"revision cloud Δ{h['rev']}" if h.get("rev") else "revision cloud")
                     + ": not checked — the sheets may be misaligned")
    return hints


def compare(project_id: str, base: str, incoming: str, alignment: dict | None = None, mode: str = "auto",
            segments: bool = False, ann: dict | None = None, ledger: bool = False, text: bool = True,
            text_pages: dict | None = None, refit: bool = False, numbers: dict | None = None) -> dict:
    """The compare both the overlay and compare_sheets read. Regions and hits are in the BASE sheet's frame.

    Vector sheets are read as objects before they are matched (revision_explain / revision_classify): revision clouds
    and delta tags are annotation (``hints``, never counted as lines), the title-block band is sheet issue info
    (``sheet_issue_changes``), schedules are diffed row by row, and every region says what changed in words
    (``words`` for the UI to translate, ``summary`` in English). The alignment carries a measured ``quality``."""
    import revision_classify as rcl
    import revision_explain as rex
    if _same_key(base, incoming):
        raise HTTPException(422, "pick two different sheets to compare")
    if mode not in ("auto", "vector", "raster"):
        raise HTTPException(422, "mode must be auto, vector or raster")
    src = _source_dir(project_id)
    base_px, inc_px = _page_px(src, base), _page_px(src, incoming)
    # a person's two-point alignment of this pair, kept with the project, unless one is given (plan 1.4, B13): Compare,
    # the ledger and the carry agree
    saved_al = None
    if alignment is None:
        import pair_alignment
        saved_al = pair_alignment.load(project_id, base, incoming)
        if saved_al:
            alignment = {**saved_al["alignment"], "confidence": 1.0}
    try:
        al = rc.normalize_alignment(alignment) if alignment else None
    except ValueError as e:
        raise HTTPException(422, str(e))
    if ann is None:
        ann = _main()._read_annotations(project_id)
    units = "metric" if str(ann.get("units") or "").lower().startswith("metric") else "imperial"
    bsegs, bmeta = _vectors(src, base)
    isegs, imeta = _vectors(src, incoming)
    scan = rc.is_scan(bmeta) or rc.is_scan(imeta)
    method = mode if mode != "auto" else ("raster" if scan else "vector")
    notes = []
    if bmeta.get("truncated") or imeta.get("truncated"):
        notes.append("a sheet has more linework than one read returns; its linework past the cap is not compared")
    user_aligned = al is not None
    # the text first: the classes read it (a delta's label, the title block's words) — never a cost to the linework
    bl = il = None
    text_truncated = False
    if text and mode == "auto" and not scan:
        try:
            if text_pages is None:
                text_pages = _prefetch_text(project_id, [base, incoming])     # both pages in one reader run
            br, bt = _text_runs(project_id, src, base, base_px, text_pages)
            ir, it = _text_runs(project_id, src, incoming, inc_px, text_pages)
            if br and ir:
                bl, il = rc.coalesce_text_lines(br), rc.coalesce_text_lines(ir)
            text_truncated = bool(bt or it)
        except Exception:   # noqa: BLE001 — the text is a supplement: a reader that cannot run here leaves the linework answer
            notes.append("the sheets' text could not be compared here; only drawn changes are listed")
    bcls = icls = None
    bdraw, idraw = bsegs, isegs
    if method == "vector" and not scan:
        bcls = rex.classify_sheet(bsegs, bmeta, bl, *base_px)
        icls = rex.classify_sheet(isegs, imeta, il, *inc_px)
        bdraw, idraw = rex.drawing_segs(bsegs, bcls), rex.drawing_segs(isegs, icls)
    if al is None:
        al = (rc.refine_alignment(bdraw, idraw, rc.auto_align(bdraw, idraw, *base_px)) if not scan
              else {**rc.identity(), "details": "scan: no linework to align on"})
        if not scan and al.get("method") != "auto_frame":
            # a re-issue plotted at another size: its frame is the earlier one's, scaled (OpenTakeoff #677)
            cand = rc.auto_align_rescaled(bdraw, idraw, al)
            if cand is not al:
                tight = rc.refine_similarity(bdraw, idraw, cand)
                al = {**tight, "details": cand["details"] + ("; settled on the linework" if tight.get("refined") else "")}
    if method == "vector" and user_aligned and al.get("method") == "manual_two_point" and not scan:
        al = rc.refine_similarity(bdraw, idraw, al)
    upp = _sheet_upp(ann, base, bl)
    vc = None
    quality = None
    hints: list = []
    issue: list = []
    minor: list = []
    extra_stats: dict = {}
    empty_cloud_regions: list = []
    if method == "vector":
        if scan:
            notes.append("one sheet is a scan; vector compare there sees only its frame — raster is the fallback")
        if bcls is not None:
            vc = rex.vector_compare(bsegs, bcls, isegs, icls, al, base_px, inc_px)
            d = vc["d"]
            d["regions"] = rex.read_regions(d["regions"])
            for k, c in enumerate(vc["clouds_new"], 1):
                c["hint_id"] = f"hint-{k}"
        else:
            d = rc.diff_vector(bsegs, isegs, al)
        if mode == "auto" and not scan:
            _add_ink_regions(d, src, base, incoming, al, base_px, inc_px, notes, vc=vc)
    else:
        d = _raster_scan_diff(src, base, incoming, al, base_px, inc_px, auto=not user_aligned, refine=user_aligned)
        if d.get("alignment"):
            al = {**al, **d["alignment"]}
        quality = d.get("quality")
        issue += d.get("issue") or []
        notes.append(f"raster compare at {d['dpi']} dpi: changed pixels, not lines — scans and re-plots show noise; "
                     "check each region on the sheet")
        for n in d.get("notes") or []:
            notes.append(n)
    # the text: delta labels, title block, schedules, dimensions, moved tags, minor text
    il_base = None
    if vc is not None and bl is not None and il is not None:
        il_base = rc.lines_to_base(il, al)
        tc = rex.text_compare(bl, il_base, vc["band"], d["regions"], deltas_base=bcls["deltas"], deltas_inc=vc["deltas_inc"])
        if tc["unchanged_boxes"]:
            d["regions"], quiet = rc.drop_text_noise(d["regions"], tc["unchanged_boxes"])
            if quiet:
                _recount_ink(d, notes)
                notes.append(f"{quiet} pixel change{'s' if quiet != 1 else ''} on text that reads the same on both sheets "
                             "(re-split or re-rendered, not retyped) left out")
        items = tc["items"]
        many = len(items) > TEXT_MAX_CHANGES and len(items) > TEXT_MAX_FRAC * max(tc["base_lines"], tc["incoming_lines"], 1)
        prelim = rcl.alignment_quality(
            base_len=rcl.total_len(vc["b_lw"]), inc_len=rcl.total_len(vc["i_lw"]), matched_len=rcl.total_len(d["unchanged"]),
            residual=None, anchors=0, refine_ratio=al.get("match_ratio"), user_aligned=user_aligned, refined=bool(al.get("refined")))
        if many and prelim["matched_length_fraction"] < 0.6:
            notes.append("the sheets' text differs almost everywhere (re-typeset, or the sheets are misaligned): text "
                         "changes are not listed — check the sheet by eye")
            items = []
        d["regions"], reflowed = rex.attach_text(d["regions"], items)
        d["regions"], absorbed = rex.schedule_regions(d["regions"], tc["schedule"], tc["tables_base"] + tc["tables_inc"])
        _recount_ink(d, notes)
        n_text = sum(len(r.get("text_changes") or []) for r in d["regions"])
        if n_text:
            d["stats"]["text_changes"] = n_text
            notes.append(f"{n_text} text change{'s' if n_text != 1 else ''} (retyped, moved, added or removed text) read "
                         "from the sheets' text: each is listed with its region")
        if tc["schedule"]:
            d["stats"]["schedule_changes"] = len(tc["schedule"])
            notes.append(f"{len(tc['schedule'])} schedule change{'s' if len(tc['schedule']) != 1 else ''} read row by row"
                         + (f" ({absorbed} redrawn table line group{'s' if absorbed != 1 else ''} belong to them)" if absorbed else ""))
        if text_truncated:
            notes.append("a sheet has more text than one read returns; text past the cap is not compared")
        issue += presentable_issue(tc["issue"])
        minor = [{"type": m["type"], "text": m.get("after") or m.get("before"), "bounds": m["bounds"]} for m in tc["minor"]]
        minor += [{"type": "moved", "text": m.get("after"), "bounds": m["bounds"], "reflow": True} for m in reflowed]
    elif vc is None and method == "vector" and text and mode == "auto" and not scan:
        pass
    if vc is not None:
        # the title block's own linework (a new revision row's rule) is sheet issue info, not a drawing change
        tbd = vc["tb"]
        if tbd and (tbd["removed"] or tbd["added"]):
            if not any(i.get("kind") == "revision_row" for i in issue):
                bb = rcl._segs_bbox(tbd["removed"] + tbd["added"])
                issue.append({"kind": "linework", "type": "modified", "count": len(tbd["removed"]) + len(tbd["added"]), "bounds": bb})
        rex.attach_clouds(d["regions"], vc["clouds_new"])
        any_cloud = bool(vc["clouds_new"] or vc["clouds_kept"] or icls["clouds"])
        d["regions"] = rex.rank(d["regions"], any_cloud)
        bw, bh = base_px
        by_id = {r["id"]: r for r in d["regions"]}
        for c in vc["clouds_new"]:
            hints.append(_hint_out(c, by_id, bw, bh, upp, units))
            if not c.get("_regions"):
                # a cloud with nothing found inside still marks where to look: a takeoff inside it is checked (private)
                empty_cloud_regions.append({"id": c["hint_id"], "type": "cloud", "cloud": True, "bounds": [round(v, 3) for v in c["bbox"]],
                                            "hull": [list(p) for p in c["polygon"]] if len(c["polygon"]) >= 3 else rc.bbox_polygon(c["bbox"]),
                                            "segment_count": 0})
        lone = [dt for dt in vc["deltas_new"] if not dt.get("cloud")]
        for k, dt in enumerate(lone, len(hints) + 1):
            b = dt["bbox"]
            hints.append({"id": f"hint-{k}", "kind": "delta", "rev": dt.get("label"), "new": True, "bounds": [round(v, 3) for v in b],
                          "bounds_norm": [round(b[0] / bw, 5), round(b[1] / bh, 5), round(b[2] / bw, 5), round(b[3] / bh, 5)],
                          "polygon_norm": [], "region_ids": [], "empty": True,
                          "summary": f"delta Δ{dt.get('label') or '?'} with no revision cloud"})
        # measured alignment confidence (D09 §3.6)
        b_anchor = rcl.anchor_lines(vc["base_draw"], *base_px)
        i_anchor = rcl.anchor_lines(vc["inc_draw"], *base_px)
        res, n_anch = rcl.anchor_residual(b_anchor, i_anchor)
        quality = rcl.alignment_quality(
            base_len=rcl.total_len(vc["b_lw"]), inc_len=rcl.total_len(vc["i_lw"]), matched_len=rcl.total_len(d["unchanged"]),
            residual=res, anchors=n_anch, refine_ratio=al.get("match_ratio"), user_aligned=user_aligned,
            refined=bool(al.get("refined")))
        st = d["stats"]
        lr, la = rcl.total_len(d["removed"]), rcl.total_len(d["added"])
        st.update(removed_len_px=round(lr, 1), added_len_px=round(la, 1), unchanged_len_px=round(rcl.total_len(d["unchanged"]), 1),
                  length_unit=("m" if units == "metric" else "ft") if upp else None,
                  # units_per_px is feet; a metric project reads metres
                  removed_len=round(lr * upp * (rcl.M_PER_FT if units == "metric" else 1.0), 2) if upp else None,
                  added_len=round(la * upp * (rcl.M_PER_FT if units == "metric" else 1.0), 2) if upp else None,
                  removed_length=rcl.fmt_length(lr, upp, units), added_length=rcl.fmt_length(la, upp, units),
                  clouds_new=len(vc["clouds_new"]), clouds_kept=len(vc["clouds_kept"]), clouds_removed=len(vc["clouds_removed"]),
                  delta_tags=len(icls["deltas"]), annotation_count=len(icls["annotation"]),
                  title_block_count=len([s for s in vc["inc_draw"] if rcl.in_band(vc["band"], s)]),
                  minor_text=len(minor), regions_outside_cloud=sum(1 for r in d["regions"] if r.get("outside_cloud")))
        if vc["clouds_new"]:
            revs = sorted({c.get("rev") for c in vc["clouds_new"] if c.get("rev")})
            outside = st["regions_outside_cloud"]
            notes.append(f"{len(vc['clouds_new'])} revision cloud{'s' if len(vc['clouds_new']) != 1 else ''}"
                         + (f" ({', '.join('Δ' + r for r in revs)})" if revs else "")
                         + (" shown as a hint" if len(vc["clouds_new"]) == 1 else " shown as hints") + ", not counted as changed lines"
                         + (f"; {outside} change{'s' if outside != 1 else ''} outside any cloud, listed first" if outside else ""))
    st = d["stats"]
    if quality is None and method == "vector":
        quality = rcl.alignment_quality(base_len=st.get("base_count") or 0, inc_len=st.get("incoming_count") or 0,
                                        matched_len=st.get("unchanged_count") or 0, residual=None, anchors=0,
                                        refine_ratio=al.get("match_ratio"), user_aligned=user_aligned, refined=bool(al.get("refined")))
    if quality is not None:
        if not user_aligned or al.get("method") not in ("manual", "manual_two_point") or quality.get("warning"):
            al = {**al, "confidence": quality["confidence"]}
        if quality.get("warning") == "misaligned":
            notes.append("most of the sheet differs: the sheets may be misaligned — align them by two points")
        elif quality.get("warning") == "redrawn":
            notes.append("most of this sheet was redrawn: little of the earlier linework is on the new sheet, but the frame "
                         "and the title block line up, so this is not an alignment fault")
    elif method == "raster":
        lopsided = (st.get("changed_pixels") or 0) > 0.6 * max(1, st.get("ink_pixels") or 0) and (st.get("ink_pixels") or 0) > 0
        if lopsided:
            notes.append("most of the sheet differs: the sheets may be misaligned — align them by two points")
    hits, region_shapes = [], {}
    test_regions = list(d["regions"]) + empty_cloud_regions
    inks = rc.region_inks(test_regions)
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    for s in ann.get("shapes") or []:
        if not isinstance(s, dict) or not _same_key(s.get("sheet_id"), base) or not s.get("verts_norm"):
            continue
        hit = rc.regions_hit(s, test_regions, *base_px, inks=inks)
        if not hit:
            continue
        c = conds.get(s.get("condition_id")) or {}
        hits.append({"shape_id": s.get("id"), "condition_id": s.get("condition_id"),
                     "condition": c.get("name") or c.get("finish_tag") or c.get("label") or s.get("condition_id"),
                     "label": s.get("label"), "measure_role": s.get("measure_role"), **_qty(s, c),
                     "pending": (s.get("origin") or {}).get("reviewed") is False,
                     "regions": [h["id"] for h in hit]})
        for h in hit:
            region_shapes.setdefault(h["id"], []).append(s.get("id"))
    for h in hints:
        h["shape_ids"] = region_shapes.get(h["id"], [])
    on_base = sum(1 for s in ann.get("shapes") or [] if isinstance(s, dict) and _same_key(s.get("sheet_id"), base))
    # re-fit proposals for the takeoffs on changed ink, and counted symbols the new sheet adds (plan 2.6; free geometry)
    fits = _refit(ann, base, vc, bl, il_base, upp, base_px, d["regions"], {h["shape_id"] for h in hits},
                  shapes=refit, counts=refit or ledger, incoming=incoming, al=al, inc_px=inc_px) \
        if vc is not None and not misaligned_q(quality) else None
    bw, bh = base_px
    misaligned = bool(quality and quality.get("warning") == "misaligned")
    if misaligned:
        unchecked_hints(hints)
    if misaligned and vc is not None:
        # nothing read off sheets that do not lie on each other: lengths only, and no title-block diff
        issue = [i for i in issue if i.get("kind") == "pixels"]
    for r in d["regions"]:
        words = rex.region_words(r, upp, units, method, curve_keys=vc["curve_keys"] if vc is not None else None,
                                 plain=misaligned)
        r["words"] = words
        r["summary"] = rex.summary_en(words)
        if r.get("segments"):
            rem, add = rex._split(r)
            r["length"] = {"removed": rcl.fmt_length(rcl.total_len(rem), upp, units),
                           "added": rcl.fmt_length(rcl.total_len(add), upp, units)}
    norm = lambda b: [round(b[0] / bw, 5), round(b[1] / bh, 5), round(b[2] / bw, 5), round(b[3] / bh, 5)]
    for i, it in enumerate(issue, 1):
        it["id"] = f"iss-{i}"
        it["summary"] = rex.issue_en(it)
        if it.get("bounds"):
            it["bounds_norm"] = norm(it["bounds"])
    al_out = {k: al.get(k) for k in ("dx", "dy", "scale", "rotation", "confidence", "method", "details")}
    if al.get("refined"):
        al_out["refined"] = True
    if quality is not None:
        al_out["quality"] = quality
        al_out["warning"] = quality.get("warning")
    if saved_al:
        al_out["saved"] = {"at": saved_al.get("at"), "by": saved_al.get("by")}
    out = {"base": base, "incoming": incoming, "method": method,
           "alignment": al_out,
           "page_px": {"base": [round(bw, 2), round(bh, 2)], "incoming": [round(inc_px[0], 2), round(inc_px[1], 2)]},
           "regions": [{**{k: v for k, v in r.items() if k not in REGION_PRIVATE},
                        "bounds_norm": norm(r["bounds"]),
                        "shape_ids": region_shapes.get(r["id"], [])} for r in d["regions"]],
           "stats": d["stats"], "shapes_on_base": on_base, "hits": hits, "notes": notes,
           "hints": hints, "sheet_issue_changes": issue,
           "minor_text": [{**m, "bounds_norm": norm(m["bounds"])} for m in minor][:200],
           "scale": {"units_per_px": upp, "units": units} if upp else None,
           # the carry reads the regions' own ink (apply), and a cloud with no change found inside still flags the
           # takeoff in it; the route drops it (REGION_PRIVATE)
           "_regions": list(d["regions"]) + empty_cloud_regions}
    out["shapes_to_carry"] = carry_count(ann, base)
    if fits is not None:
        out["_refit"] = fits["shapes"]
        if fits["possible_new"]:
            out["possible_new"] = fits["possible_new"]
    _hits_after(out, ann, base, incoming)
    if fits is not None and refit:
        _hits_proposed(out, fits.get("shapes") or {}, ann, base_px, upp)
    try:   # which sheets these are, and whether the pair is one sheet's lineage the right way round (plan 0.14, B63)
        import compare_pairs
        out["sheets"], out["warnings"] = compare_pairs.describe(project_id, base, incoming, numbers)
        notes[:0] = [w["message"] for w in out["warnings"]]
    except Exception:  # noqa: BLE001 - a supplement: the compare answers without it
        out.setdefault("warnings", [])
    if ledger:
        run = next((r for r in reversed(ann.get("slip_sheets") or []) if isinstance(r, dict)
                    and _same_key(r.get("base"), base) and _same_key(r.get("incoming"), incoming)), None)
        out["ledger"] = rc.build_ledger(d["regions"], ann.get("shapes") or [], ann.get("conditions") or [], base, incoming,
                                        al, base_px, inc_px, scale_differs=_scale_differs(ann, base, incoming, al),
                                        before_by_condition=(run or {}).get("before_by_condition"))
        by_id = {r["id"]: r for r in out["regions"]}
        new_by = {}
        for pn in out.get("possible_new") or []:
            new_by.setdefault(pn["region_id"], []).append(pn)
        cname = {c.get("id"): c.get("name") or c.get("finish_tag") or c.get("label") or c.get("id")
                 for c in ann.get("conditions") or [] if isinstance(c, dict)}
        for e in out["ledger"].get("entries") or []:
            r = by_id.get(e.get("id"))
            if r is not None:     # the ledger names each change as the region list does
                e.update(words=r.get("words"), summary=r.get("summary"), in_cloud=r.get("in_cloud"),
                         outside_cloud=r.get("outside_cloud"), method=method)
            pn = new_by.get(e.get("id"))
            if pn:                # counted symbols the new sheet adds here with no count on them (B15)
                e["possible_new"] = [{"condition_id": x["condition_id"], "condition": cname.get(x["condition_id"]),
                                      "n": x["n"], "at": x["at"]} for x in pn]
                if e.get("status") in ("unchanged", "no_takeoff"):
                    e["status"] = "possible_new"
        if out.get("possible_new"):
            out["ledger"]["possible_new"] = sum(x["n"] for x in out["possible_new"])
            per = {}
            for x in out["possible_new"]:
                per[x["condition_id"]] = per.get(x["condition_id"], 0) + x["n"]
            for r in out["ledger"].get("reconciliation") or []:
                if per.get(r.get("condition_id")):
                    # a count that does not see the new symbols is not complete: no check mark (B15)
                    r["possible_new"] = per[r["condition_id"]]
    if method == "raster":
        out["dpi"] = d["dpi"]
    if segments and method == "vector":
        cats = {k: list(d[k]) for k in ("unchanged", "removed", "added")}
        if vc is not None and vc["tb"]:
            for k in cats:
                cats[k] += vc["tb"][k]
        truncated = any(len(v) > OVERLAY_SEG_CAP for v in cats.values())
        out["segments"] = {k: _flat_norm(v, bw, bh, OVERLAY_SEG_CAP) for k, v in cats.items()}
        out["segments"]["annotation"] = _flat_norm(vc["annotation_segs"], bw, bh, OVERLAY_SEG_CAP) if vc is not None else []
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
    # refit: each takeoff on changed ink says what it would measure on the new sheet before any carry (H08-B8)
    out = compare(project_id, base, incoming, al, mode, segments, ledger=ledger, refit=True)
    out.pop("_regions", None)
    out.pop("_refit", None)
    try:   # takeoff still counting further back in the chain rides along with a carry from here (B05, B52)
        rec = store_record(project_id)
        chain = chain_sources(_file_lineage(project_id, rec), _main()._read_annotations(project_id), base, exclude={_canon(incoming)})
        if chain:
            out["chain"] = chain
            out["shapes_to_carry"] = out.get("shapes_to_carry", 0) + sum(c["shapes"] for c in chain)
    except Exception:   # noqa: BLE001 — a supplement
        pass
    return out


def store_record(project_id: str) -> dict:
    import store
    return store.get_project(project_id) or {}


# ── slip-sheet ───────────────────────────────────────────────────────────────

def _sheet_files(record: dict) -> list[dict]:
    import addenda
    return [e for e in record.get("source_files") or [] if isinstance(e, dict) and addenda.is_sheet_file(e)]


def _pages(project_id: str, entry: dict) -> list[dict]:
    """The file's pages with the Plan Indexer's sheet numbers — never a fresh read. Without the Plan Indexer: the numbers
    the free open-source reader read (sheet_identity, B02), flagged ``free_no``: shown, never used to pair by themselves
    (a person confirms a free pair in Documents › Addenda, or picks the earlier sheet here)."""
    import plan_index
    import sheet_identity
    import sheet_index
    import store
    pdir = store.PROJECTS_DIR / project_id
    if sheet_identity.free_path():
        free = sheet_identity.file_numbers(pdir, entry, read=True)
        n = int(entry.get("pages") or 0) or (max(free) if free else 0)
        if not n:
            from modules.estimator_guide import pipeline
            n = max(0, int(pipeline._pdf_page_count(pdir / "source" / Path(entry["name"]).name, entry.get("sha256", "")) or 0))
        return [{"key": sheet_index.sheet_key(entry["name"], i), "file": entry["name"], "page": i, "sheet_no": free.get(i),
                 "indexed": False, "free_no": bool(free.get(i))} for i in range(1, n + 1)]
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
    # a page the record classed as a document (the addendum's narrative, an ASI form) is no sheet: nothing is carried
    # onto it or from it (verify-a H02 / verify-b H04 replays: the narrative was a Slip-sheet row "the Plan Indexer has
    # not read this file", and other records' narratives were offered as earlier sheets)
    docs = addenda.document_pages(record)
    import sheet_identity
    free_path = sheet_identity.free_path()
    incoming = [p for f in files for p in _pages(project_id, entries[f]) if p["key"] not in docs]
    inc_keys = {p["key"] for p in incoming}
    superseded_elsewhere = {k for k, node in lin.items() if node.get("superseded_by") and node["superseded_by"] not in inc_keys}
    base_pool = [p for name, e in entries.items() if name not in files and not e.get("superseded_by")
                 for p in _pages(project_id, e) if p["key"] not in superseded_elsewhere and p["key"] not in docs]
    pool_by_key = {p["key"]: p for p in base_pool}
    def paid_no(p):     # a free number labels a page; only the Plan Indexer's numbers pair pages here by themselves
        return {**p, "sheet_no": None} if p.get("free_no") else p
    matched = rc.match_sheet_sets([paid_no(p) for p in base_pool],
                                  [paid_no(p) for p in incoming if not (lin.get(p["key"]) or {}).get("revises")])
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
        elif p.get("free_no"):
            row["reason"] = (f"read {p['sheet_no']} on this computer — confirm its pair in Documents › Addenda, "
                             "or pick the earlier sheet here")
        elif not p["indexed"] and free_path:
            row["reason"] = "no sheet number read on this computer (a scan, or no title block) — pair it by hand"
        elif not p["indexed"]:
            row["reason"] = "the Plan Indexer has not read this file — pair it by hand"
        elif not p["sheet_no"]:
            row["reason"] = "no sheet number read in the title block — pair it by hand"
        else:
            row["status"] = "new"
            row["reason"] = f"no earlier sheet numbered {p['sheet_no']}"
        row["shapes_on_base"] = count.get(str(row["base"] or "").removesuffix("#1"), 0)
        if row["base"]:
            # takeoff still counting further back in the chain (a sheet re-issued twice): carried too (B05)
            chain = chain_sources(lin, ann, row["base"], exclude=inc_keys)
            if chain:
                row["chain"] = chain
                row["shapes_on_base"] += sum(c["shapes"] for c in chain)
        rows.append(row)

    def with_chain(k):
        return count.get(k.removesuffix("#1"), 0) + sum(c["shapes"] for c in chain_sources(lin, ann, k, exclude=inc_keys))
    options = [{"key": p["key"], "sheet_no": p["sheet_no"], "shapes": with_chain(p["key"])} for p in base_pool]
    options += [{"key": k, "sheet_no": (lin.get(k) or {}).get("sheet_no"), "shapes": with_chain(k)}
                for k in {r["base"] for r in rows if r["base"]} if k not in pool_by_key]
    return {"files": files, "pairs": rows, "base_options": options, "rev": int(ann.get("rev") or 0),
            "indexed": all(p["indexed"] for p in incoming) if incoming else False,
            "free_numbers": any(p.get("free_no") for p in incoming + base_pool), "free": free_path}


@router.get("/api/projects/{project_id}/canvas/slip-sheet/plan")
def slip_sheet_plan(project_id: str, files: list[str] = Query(default=[]), _: None = Depends(require_auth)) -> dict:
    out = plan(project_id, files)
    # the person reads the pairs before carrying: start the compare workers now (B53)
    warm_pool(sum(1 for r in out.get("pairs") or [] if r.get("base") and r.get("shapes_on_base")))
    return out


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
    # the client's handle for GET .../slip-sheet/progress while the compares run (B53); optional
    progress_id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


# ── per-pair compares in worker processes, with progress (B53) ───────────────────────────────────────────
# A re-issued set compares sheet by sheet (~0.5-1 s a pair: a page walk, two text reads, the classes): 15 pairs in one
# request took 13 s with one "Carrying…" state. The compares are independent reads of the user's own files, so they run
# in worker processes (each has its own PDF engine; pdfdoc's native lock is per process) and the client polls progress.
APPLY_POOL_MIN_PAIRS = 4
_PROGRESS: dict[str, dict] = {}
_PROGRESS_LOCK = threading.Lock()
_PROGRESS_TTL_S = 600


def _progress(pid: str | None, project_id: str, **kw) -> None:
    if not pid:
        return
    import time
    now = time.time()
    with _PROGRESS_LOCK:
        for k in [k for k, v in _PROGRESS.items() if now - v.get("ts", now) > _PROGRESS_TTL_S]:
            _PROGRESS.pop(k, None)
        cur = _PROGRESS.setdefault(pid, {"project_id": project_id, "done": 0, "total": 0, "state": "running"})
        cur.update(kw, ts=now)


def _compare_job(projects_dir: str, project_id: str, base: str, incoming: str, alignment, text: bool, ann: dict,
                 text_pages: dict | None = None, refit: bool = False, ledger: bool = False,
                 numbers: dict | None = None) -> dict:
    """One pair's compare in a worker process: the project tree it reads is named, not inherited (spawn)."""
    import store
    store.PROJECTS_DIR = Path(projects_dir)
    try:
        out = compare(project_id, base, incoming, alignment, "auto", ann=ann, text=text, text_pages=text_pages, refit=refit,
                      ledger=ledger, numbers=numbers)
    except HTTPException as e:   # an HTTPException does not survive pickling: hand back its parts
        return {"_http_error": [e.status_code, e.detail]}
    return out


_POOL: dict = {"pool": None, "workers": 0, "timer": None}
_POOL_LOCK = __import__("threading").Lock()
POOL_IDLE_S = 300.0          # a warm pool is kept this long after its last use (a set is re-carried in a few minutes)


def _pool(workers: int):
    """The compare worker pool: started on first need (or by the slip-sheet plan, ahead of the carry it prepares) and
    kept warm for POOL_IDLE_S, so a carry does not pay the workers' start (about a second each)."""
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context
    import page_workers
    with _POOL_LOCK:
        if _POOL["timer"] is not None:
            _POOL["timer"].cancel()
            _POOL["timer"] = None
        pool = _POOL["pool"]
        if pool is not None and (_POOL["workers"] < workers or getattr(pool, "_broken", False)):
            pool.shutdown(wait=False, cancel_futures=True)
            pool = None
        if pool is None:
            pool = ProcessPoolExecutor(max_workers=workers, mp_context=get_context("spawn"),
                                       initializer=page_workers._init_worker, initargs=(0,))
            for _ in range(workers):
                pool.submit(_warm_worker)
            _POOL.update(pool=pool, workers=workers)
        return pool


def _pool_idle() -> None:
    import threading

    def stop():
        with _POOL_LOCK:
            pool, _POOL["pool"], _POOL["timer"] = _POOL["pool"], None, None
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)
    with _POOL_LOCK:
        if _POOL["timer"] is not None:
            _POOL["timer"].cancel()
        t = threading.Timer(POOL_IDLE_S, stop)
        t.daemon = True
        _POOL["timer"] = t
        t.start()


def warm_pool(pairs: int) -> None:
    """Start the workers for a carry of ``pairs`` pairs now (the dialog shows the pairs while they start)."""
    if pairs < APPLY_POOL_MIN_PAIRS or os.environ.get("OTP_COMPARE_POOL", "1") == "0":
        return
    import page_workers
    workers = page_workers.count(pairs, share=1.0)
    if workers > 1:
        try:
            _pool(workers)
            _pool_idle()
        except (OSError, ValueError):
            pass


def _warm_worker() -> bool:
    """A worker's imports, done while the parent reads the pages' text (a worker's start is about a second)."""
    import revision_classify    # noqa: F401
    import revision_explain     # noqa: F401
    import revision_raster      # noqa: F401
    import sheet_image          # noqa: F401
    try:
        import cv2                # noqa: F401
    except Exception:   # noqa: BLE001
        pass
    return True


def _run_compares(project_id: str, jobs: list[tuple], text: bool, ann: dict, progress_id: str | None,
                  refit: bool = False, ledger: bool = False) -> list[dict]:
    """compare() for each (base, incoming, alignment), in worker processes when there are enough pairs to pay for the
    workers' start, else here; progress after each pair. Results in the order given; a refusal (404, 422) is raised as
    the serial loop would."""
    import store
    total = len(jobs)
    _progress(progress_id, project_id, total=total, done=0, current=jobs[0][1] if jobs else None, state="reading")
    results: list = [None] * total
    workers = 1
    if total >= APPLY_POOL_MIN_PAIRS and os.environ.get("OTP_COMPARE_POOL", "1") != "0":
        import page_workers
        workers = page_workers.count(total, share=1.0)
    pool = None
    if workers > 1:
        try:
            pool = _pool(workers)                 # (warm, or starting while the text is read below)
        except (OSError, ValueError):
            pool = None
    # every page's text in one reader run (a reader start per page was most of a pair's time)
    pages = _prefetch_text(project_id, [k for b, i, _ in jobs for k in (b, i)]) if text and jobs else {}
    sub = lambda b, i: {k: pages[k] for k in (b, i) if k in pages} if pages else None
    nums = None
    if total > 1:     # the sheet numbers every pair's describe() names, read once for the request
        try:
            import compare_pairs
            nums = compare_pairs.numbers(project_id)
        except Exception:   # noqa: BLE001 — each pair reads its own then
            nums = None
    _progress(progress_id, project_id, state="running")

    def finish(i, out):
        if isinstance(out, dict) and out.get("_http_error"):
            code, detail = out["_http_error"]
            raise HTTPException(code, detail)
        results[i] = out
        done = sum(1 for r in results if r is not None)
        nxt = next((jobs[k][1] for k in range(total) if results[k] is None), None)
        _progress(progress_id, project_id, done=done, current=nxt, last=jobs[i][1])

    if pool is not None:
        from concurrent.futures import as_completed
        try:
            futs = {pool.submit(_compare_job, str(store.PROJECTS_DIR), project_id, b, i, al, text, ann, sub(b, i), refit, ledger, nums): k
                    for k, (b, i, al) in enumerate(jobs)}
            for f in as_completed(futs):
                finish(futs[f], f.result())
            return results
        except HTTPException:
            raise
        except Exception:   # noqa: BLE001 — a pool that cannot run here reads the pairs in this process instead
            import logging
            logging.getLogger("spline").warning("slip-sheet: worker pool failed; comparing in one process", exc_info=True)
            with _POOL_LOCK:
                if _POOL["pool"] is pool:
                    _POOL["pool"] = None
            pool.shutdown(wait=False, cancel_futures=True)
        finally:
            _pool_idle()
    for k, (b, i, al) in enumerate(jobs):
        if results[k] is None:
            finish(k, compare(project_id, b, i, al, "auto", ann=ann, text=text, text_pages=sub(b, i), refit=refit, ledger=ledger,
                                  numbers=nums))
    return results


@router.get("/api/projects/{project_id}/canvas/slip-sheet/progress")
def slip_sheet_progress(project_id: str, id: str = Query(..., max_length=64), _: None = Depends(require_auth)) -> dict:
    """How far a slip-sheet apply has got: {state, done, total, current (the sheet being compared), last}."""
    _require(project_id)
    with _PROGRESS_LOCK:
        cur = dict(_PROGRESS.get(id) or {})
    if not cur or cur.get("project_id") != project_id:
        return {"state": "unknown", "done": 0, "total": 0}
    return {k: v for k, v in cur.items() if k not in ("project_id", "ts")}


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


def _ancestors(lin: dict, key: str, limit: int = 20) -> list[str]:
    """The pages ``key`` re-issues, nearest first (an addendum's link, a same-name re-upload's page)."""
    out, cur, seen = [], _canon(key), {_canon(key)}
    for _ in range(limit):
        node = lin.get(cur) or lin.get(cur + "#1") or {}
        prev = node.get("revises")
        if not prev or _canon(prev) in seen:
            break
        cur = _canon(prev)
        seen.add(cur)
        out.append(cur)
    return out


def _file_lineage(project_id: str, record: dict) -> dict:
    """addenda.lineage plus the page links a same-name re-upload makes (plan() reads both)."""
    import addenda
    import sheet_index
    lin = addenda.lineage(record)
    entries = {e["name"]: e for e in _sheet_files(record)}
    for name, e in entries.items():
        prev = entries.get(e.get("revises") or "")
        if prev is None:
            continue
        try:
            n = min(len(_pages(project_id, e)), len(_pages(project_id, prev)))
        except Exception:   # noqa: BLE001 — a page count that cannot be read links nothing
            n = 0
        for i in range(1, n + 1):
            k = sheet_index.sheet_key(name, i)
            if not (lin.get(k) or {}).get("revises"):
                lin[k] = {**(lin.get(k) or {}), "revises": sheet_index.sheet_key(prev["name"], i), "file_level": True}
    return lin


def chain_sources(lin: dict, ann: dict, base: str, exclude: set | None = None) -> list[dict]:
    """Pages further back in ``base``'s lineage that still hold counted takeoff (a carry that never reached the tip,
    B05): the carry onto the new sheet offers them too. [{key, shapes}] nearest first."""
    out = []
    for k in _ancestors(lin, base):
        if exclude and k in exclude:
            continue
        n = carry_count(ann, k)
        if n:
            out.append({"key": k, "shapes": n})
    return out


def _recompute(project_id: str, ann: dict, shapes: list[dict]) -> str | None:
    """The shared ruler measures the carried shapes on their new sheet (never a copied quantity); a sheet it cannot
    measure leaves the shape unverified, with no number. → a note, or None."""
    if not shapes:
        return None
    try:
        from canvas_metrics import recompute
        recompute(project_id, {**ann, "shapes": shapes})
    except HTTPException as e:
        for s in shapes:
            if (s.get("origin") or {}).get("reviewed") is False:
                s.pop("computed", None)
                s["quantity_status"] = {"state": "unverified", "reason": str(e.detail)[:200]}
        return "the carried takeoffs could not be measured here (the shared ruler did not answer); they show no quantity until re-measured"
    return None


def _sheet_label(record: dict, key: str, numbers: dict | None = None) -> str:
    """"A2.1 · clinic_bid_set p.3": a page as the Addenda picker names it, for the carry's notes (never the raw key
    "clinic_bid_set.pdf#3"; verify-b H04/H05). The number is the record's lineage, else the free reader's cached read."""
    import addenda
    file, _, page = str(key or "").partition("#")
    name = f"{Path(file).stem} p.{page or 1}"
    no = (addenda.lineage(record).get(key) or {}).get("sheet_no") or (numbers or {}).get(key)
    return f"{no} · {name}" if no else name


def _fit_reason(fit: dict | None, hits: list) -> str:
    """The review reason the Check after revision list groups by (the fit state and its words ride in origin.refit)."""
    return rc.REVIEW_REASON if hits else "Check after revision: the new sheet's scale differs"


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
    lin = _file_lineage(project_id, record)
    incoming_keys = {p.incoming for p in body.pairs}
    # the pages this carry re-issues (each pair's earlier sheet and everything further back in its lineage): a suggestion
    # an earlier carry left waiting on one of them is re-based onto the new tip, never left on a superseded page (B05)
    superseded_now = set()
    for p in body.pairs:
        superseded_now |= {p.base, *_ancestors(lin, p.base)}
    # compute every compare OUTSIDE the write lock (vector reads take seconds on a dense sheet)
    empty = []
    carryable = {_canon(s.get("sheet_id")) for s in snapshot.get("shapes") or []
                 if isinstance(s, dict) and s.get("verts_norm") and (s.get("origin") or {}).get("reviewed") is not False}
    carryable |= {_canon(m.get("sheet_id")) for m in snapshot.get("markups") or [] if isinstance(m, dict) and m.get("sheet_id")}
    todo = []          # (pair, source page, alignment)
    claimed = set()
    for p in body.pairs:
        srcs = [p.base] + [k for k in _ancestors(lin, p.base) if k not in incoming_keys]
        any_job = False
        for k in srcs:
            if k in claimed or k not in carryable:
                continue
            claimed.add(k)
            todo.append((p, k, p.alignment.model_dump() if (p.alignment and k == p.base) else None))
            any_job = True
        if not any_job:     # nothing to carry: no compare (seconds on a dense sheet)
            empty.append({"base": p.base, "incoming": p.incoming, "moved": [], "flagged": [], "skipped": [],
                          "note": "no takeoffs or markups on the earlier sheet"})
    try:
        cmps = _run_compares(project_id, [(k, p.incoming, al) for p, k, al in todo],
                             len(todo) <= CARRY_TEXT_MAX_PAIRS, snapshot, body.progress_id, refit=True)
    except Exception:
        _progress(body.progress_id, project_id, state="failed")
        raise
    runs = list(zip(todo, cmps))
    try:
        import sheet_identity
        free_nos = sheet_identity.numbers(project_id, record, read=False)
    except Exception:   # noqa: BLE001 — a label without its number still names the page
        free_nos = {}
    _progress(body.progress_id, project_id, state="writing")
    now = datetime.now(timezone.utc).isoformat()
    ts36 = _b36(int(datetime.now(timezone.utc).timestamp() * 1000))
    report = []
    carry_id = f"carry-{ts36}-{uuid.uuid4().hex[:6]}"
    with main.project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
        if body.base_rev is not None and int(ann.get("rev") or 0) != body.base_rev:
            raise HTTPException(409, "the takeoff changed since this was prepared — reopen the slip-sheet and try again")
        conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
        import revision_quantity as rq
        # re-base: the stale suggestions go (their originals are carried again, from where they still count). Worked
        # out from the doc as it is now, under the lock: one reviewed, moved or deleted since the compares stays put
        stale = _stale_suggestions(ann, superseded_now, claimed)
        rebased = [s for s in ann.get("shapes") or [] if isinstance(s, dict) and s.get("id") in stale]
        shapes = [s for s in ann.get("shapes") or [] if not (isinstance(s, dict) and s.get("id") in stale)]
        ann["shapes"] = shapes
        waiting = {(s.get("origin") or {}).get("replaces_shape_id") for s in shapes
                   if isinstance(s, dict) and (s.get("origin") or {}).get("reviewed") is False
                   and (s.get("origin") or {}).get("carried")}
        run_log = []
        measure: list[dict] = []
        for (p, src, _al), cmp in runs:
            al = cmp["alignment"]
            bpx, ipx = tuple(cmp["page_px"]["base"]), tuple(cmp["page_px"]["incoming"])
            base_key = next((s.get("sheet_id") for s in shapes if isinstance(s, dict) and _same_key(s.get("sheet_id"), src)), src)
            pool = [s for s in shapes if isinstance(s, dict) and s.get("id") not in waiting]
            # the condition totals on the earlier sheet as they stand now: the ledger's "before", kept with the run so a
            # carried shape deleted later still has one (B32)
            before_by = {}
            for s in pool:
                if isinstance(s, dict) and _same_key(s.get("sheet_id"), src) and s.get("verts_norm"):
                    q, u = rq.priced_quantity(s, conds.get(s.get("condition_id")))
                    if q is not None:
                        row = before_by.setdefault(str(s.get("condition_id")), {"qty": 0.0, "unit": u})
                        if row["unit"] == u:
                            row["qty"] = round(row["qty"] + q, 4)
            carried = rc.carry_shapes(pool, base_key, p.incoming, cmp["_regions"], al, bpx, ipx)
            _flag_cut_groups(carried["carried"])
            fits = cmp.get("_refit") or {}
            run_id = f"slip-{ts36}-{uuid.uuid4().hex[:8]}"
            # scale: the new sheet measures at the base sheet's scale × the alignment's scale
            brec, irec = _sheet_rec(ann, src), _sheet_rec(ann, p.incoming)
            bupp = float((brec or {}).get("units_per_px") or 0)
            expect = bupp * float(al.get("scale") or 1.0) if bupp else 0.0
            iupp = float((irec or {}).get("units_per_px") or 0)
            scale_note = None
            src_l, inc_l = _sheet_label(record, src, free_nos), _sheet_label(record, p.incoming, free_nos)
            scale_off = bool(expect and iupp and abs(iupp - expect) / expect > SCALE_TOL)
            if expect and not iupp and carried["carried"]:
                rec = irec if irec is not None else {"sheet_id": p.incoming}
                if irec is None:
                    ann.setdefault("sheets", []).append(rec)
                rec["units_per_px"] = expect
                same_size = abs(float(al.get("scale") or 1.0) - 1.0) <= 0.002
                if (brec or {}).get("scale_label") and same_size:
                    rec["scale_label"] = brec["scale_label"]    # the same drawing at the same size: its scale's name too
                origin = {"actor": actor, "ts": now, "method": "slip_sheet", "carried_from": src,
                          # the scale's name as the earlier sheet has it (a canvas pick stores it on its origin only):
                          # the Plan set then says "1/8\" = 1'-0\"", not "calibrated" (verify-b H04)
                          "selected_label": ((brec or {}).get("scale_label")
                                             or ((brec or {}).get("scale_origin") or {}).get("selected_label")) if same_size else None}
                same = _same_drawing_scale(cmp, al).replace(f"{src}'s", f"{src_l}'s")
                base_origin = (brec or {}).get("scale_origin")
                if same and isinstance(base_origin, dict) and base_origin.get("confirmed") is True:
                    # a person's carry, onto a drawing at the earlier sheet's size (its linework, or their own two-point
                    # alignment, says so), of a scale they had confirmed: the same scale holds, and it is theirs (B03)
                    # who CONFIRMED the scale is kept through the carry, and who carried it is said beside it (#758,
                    # owner 2026-12-11: "we should always know who confirmed a scale"): an agent's confirmation stays
                    # the agent's (via mcp/agent, so Keep and send still name it), a person's stays that person's
                    by_agent = base_origin.get("via") == "mcp/agent" or base_origin.get("actor") == "agent"
                    confirmer = ("agent" if by_agent else
                                 base_origin.get("confirmed_by") if base_origin.get("confirmed_by") not in (None, "", "person")
                                 else base_origin.get("actor") or actor)
                    origin.update(confirmed=True, evidence=same, confirmed_by=confirmer, carried_by=actor)
                    if by_agent:
                        origin["via"] = "mcp/agent"
                        if base_origin.get("on_behalf_of"):
                            origin["on_behalf_of"] = base_origin["on_behalf_of"]
                    who = "an agent" if by_agent else confirmer
                    scale_note = (f"scale carried from {src_l} by {actor} (confirmed by {who}): {same}, "
                                  "so the same scale holds")
                elif same and base_origin is None:
                    origin["evidence"] = same           # an unrecorded scale stays unrecorded: quantities still compute
                    scale_note = f"scale carried from {src_l}: {same}"
                else:
                    origin["confirmed"] = False
                    pct = abs(float(al.get("scale") or 1.0) - 1.0) * 100
                    why = (f"the new sheet is drawn at {float(al.get('scale') or 1.0):.3f}× the earlier one"
                           if pct > 0.2 else "the two sheets do not line up closely enough to be sure")
                    if isinstance(base_origin, dict) and base_origin.get("confirmed") is False:
                        why = f"{src_l}'s own scale was never confirmed"
                    scale_note = f"scale carried from {src_l} — {why}: confirm it on the sheet"
                    origin["why"] = why          # the canvas refusal says why it asks, not a generic misalignment
                rec["scale_origin"] = origin
            elif scale_off:
                scale_note = f"{inc_l} is calibrated differently from {src_l} — every carried shape needs a check"
            if carried["carried"] and brec and not iupp and _same_drawing_scale(cmp, al):
                cal_note = _carry_calibration(brec, irec, p.incoming, al, bpx, ipx, ann)
                if cal_note:
                    scale_note = (scale_note + "; " if scale_note else "") + cal_note
            moved, flagged, fit_counts, new_ids = [], [], {}, []
            for item in carried["carried"]:
                orig, cp, hits = item["shape"], item["copy"], item["hits"]
                cond = conds.get(orig.get("condition_id"))
                trail = {"from_sheet": src, "to_sheet": p.incoming, "run_id": run_id, "carry_id": carry_id, "ts": now,
                         "by": actor, "alignment": {k: al.get(k) for k in ("dx", "dy", "scale", "rotation", "method")},
                         "method": cmp["method"]}
                if src != p.base:
                    trail["via"] = p.base          # carried from further back in the chain (B05)
                if (lin.get(src) or {}).get("sheet_no"):
                    trail["from_sheet_no"] = lin[src]["sheet_no"]   # "carried from A2.1 clinic_bid_set p.3"
                bq, bu = rq.priced_quantity(orig, cond)
                trail["before"] = {"qty": None if bq is None else round(bq, 4), "unit": bu}   # the ledger's "before"
                bm = _measured_quantity(orig)
                if bm and bm["unit"] != bu:
                    trail["before_measure"] = bm      # the drawn quantity (16 LF of a 144 SF wall): "16 LF (was 16)"
                if not hits and not scale_off:
                    # the same takeoff on the re-issued sheet: moved in place, its id, review state and seals kept; the
                    # earlier geometry rides in the trail so Undo puts it back exactly
                    trail["from_verts"] = orig.get("verts_norm")
                    if orig.get("verts_norm_holes"):
                        trail["from_holes"] = orig.get("verts_norm_holes")
                    if "computed" in orig:
                        trail["from_computed"] = orig.get("computed")
                    orig["sheet_id"] = p.incoming
                    orig["verts_norm"] = cp["verts_norm"]
                    if cp.get("verts_norm_holes"):
                        orig["verts_norm_holes"] = cp["verts_norm_holes"]
                    trail["to_hash"] = _geom_hash(_shape_geom(orig))
                    orig.setdefault("origin", {})["carried"] = trail
                    moved.append(orig["id"])
                    continue          # the same geometry at the same drawing scale: its measured quantity holds
                fit = fits.get(orig.get("id")) if hits else None
                if cmp["method"] != "vector" and hits:
                    fit = {"state": "remeasure", "why": "a scan has no linework to re-fit on: re-measure it"}
                elif hits and fit is None:
                    fit = {"state": "remeasure", "why": "not re-fitted: re-measure it on the new sheet"}
                reason = _fit_reason(fit, hits)
                sug = json.loads(json.dumps(cp))
                sug.pop("computed", None)          # never the earlier sheet's quantity: the ruler measures it below
                sug.pop("quantity_status", None)
                if fit and fit.get("verts") and fit.get("state") in ("refit", "uncertain"):
                    sug["verts_norm"] = rc.carry_vertices(fit["verts"], al, bpx, ipx)
                    if fit.get("holes"):
                        sug["verts_norm_holes"] = [rc.carry_vertices(h, al, bpx, ipx) for h in fit["holes"]]
                    else:
                        sug.pop("verts_norm_holes", None)
                sug["id"] = f"shp-{ts36}-{uuid.uuid4().hex}"
                sug["gid"] = str(uuid.uuid4())
                kept = {k: v for k, v in (orig.get("origin") or {}).items()
                        if k not in ("reviewed", "accepted_ts", "carried", "replaces_shape_id", "refit")}
                fit_out = {k: v for k, v in (fit or {}).items() if k in ("state", "why", "flood_iou", "after_cover", "area_ratio", "match")}
                if fit_out:
                    fit_out["old_verts_norm"] = cp["verts_norm"]       # the earlier outline, drawn beside the proposal
                    fit_out["before"] = trail["before"]
                    if trail.get("before_measure"):
                        fit_out["before_measure"] = trail["before_measure"]
                    fit_counts[fit_out["state"]] = fit_counts.get(fit_out["state"], 0) + 1
                sug["origin"] = {**kept, "reviewed": False, "proposed_ts": now, "carried": {**trail, "from_shape": orig["id"]},
                                 "replaces_shape_id": orig["id"], "flagged_for_revision": True,
                                 "review_reason": reason, "proposal_id": "revision-check",
                                 "intersected_change_regions": [h["id"] for h in hits],
                                 "intersected_change_details": hits,
                                 "proposed_verts_norm": sug["verts_norm"],
                                 "proposed_condition_id": orig.get("condition_id"),
                                 "method": (orig.get("origin") or {}).get("method") or "human",
                                 "actor": (orig.get("origin") or {}).get("actor") or actor,
                                 **({"refit": fit_out} if fit_out else {})}
                shapes.append(sug)
                measure.append(sug)
                flagged.append({"suggestion_id": sug["id"], "replaces": orig["id"], "regions": [h["id"] for h in hits],
                                "reason": reason, "condition_id": orig.get("condition_id"),
                                "state": (fit or {}).get("state"), **_qty(orig, cond)})
                # a new wall split the room: the other piece, under its own room number, is a NEW takeoff to keep (2.6)
                for piece in (fit or {}).get("new") or []:
                    if fit.get("state") not in ("refit", "uncertain"):
                        break
                    nw = json.loads(json.dumps(cp))
                    nw.pop("computed", None)
                    nw.pop("verts_norm_holes", None)
                    nw["verts_norm"] = rc.carry_vertices(piece["verts"], al, bpx, ipx)
                    nw["id"] = f"shp-{ts36}-{uuid.uuid4().hex}"
                    nw["gid"] = str(uuid.uuid4())
                    nw["label"] = piece.get("label") or ""
                    nw["origin"] = {**kept, "reviewed": False, "proposed_ts": now,
                                    "carried": {**trail, "from_shape": orig["id"], "split": True},
                                    "flagged_for_revision": True, "proposal_id": "revision-check",
                                    "review_reason": f"New room {piece.get('label') or ''} split off by a new wall: keep it to take it off".replace("  ", " "),
                                    "proposed_verts_norm": nw["verts_norm"], "proposed_condition_id": orig.get("condition_id"),
                                    "method": "human", "actor": actor,
                                    "refit": {"state": "new", "why": f"split off {orig.get('label') or 'the room'} by a new wall",
                                              "split_from": orig["id"]}}
                    shapes.append(nw)
                    measure.append(nw)
                    new_ids.append(nw["id"])
                    fit_counts["new"] = fit_counts.get("new", 0) + 1
            # markups never count: every one moves; one whose ink crosses changed linework carries the flag and waits
            # in Check after revision until the estimator marks it checked
            markups_moved, markups_flagged = [], []
            for m in ann.get("markups") or []:
                if not isinstance(m, dict) or not _same_key(m.get("sheet_id"), src):
                    continue
                hits = rc.markup_hits(m, cmp["regions"], *bpx)
                cp = rc.carry_markup(m, p.incoming, al, bpx, ipx)
                before_m = json.loads(json.dumps({k: v for k, v in m.items() if k != "carried"}))
                m.clear()
                m.update(cp)
                trail = {"from_sheet": src, "to_sheet": p.incoming, "run_id": run_id, "carry_id": carry_id, "ts": now, "by": actor,
                         "alignment": {k: al.get(k) for k in ("dx", "dy", "scale", "rotation", "method")}, "method": cmp["method"],
                         "from_markup": before_m, "to_hash": _geom_hash(_markup_geom(m))}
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
            run = {"id": run_id, "carry_id": carry_id, "base": src, "incoming": p.incoming, "ts": now, "by": actor,
                   "method": cmp["method"], "alignment": cmp["alignment"], "regions": len(cmp["regions"]),
                   "moved": moved, "flagged": flagged, "new": new_ids, "fit": fit_counts, "skipped": carried["skipped"],
                   "scale_note": scale_note, "markups_moved": markups_moved, "markups_flagged": markups_flagged,
                   "before_by_condition": before_by,
                   **({"via": p.base} if src != p.base else {}),
                   **({"possible_new": cmp["possible_new"]} if cmp.get("possible_new") else {})}
            run_log.append(run)
            report.append({**run, "notes": cmp["notes"]})
        note = _recompute(project_id, ann, measure)
        for s in measure:
            # the proposal's quantity in the same priced unit as its "before" (wall SF, CY, EA): "Keep 144 SF (was 144)",
            # never a run's LF beside the wall SF it is priced at, or a slab's SF beside its CY (verify-b, H05)
            fo = (s.get("origin") or {}).get("refit")
            if isinstance(fo, dict) and s.get("computed"):
                aq, au = rq.priced_quantity(s, conds.get(s.get("condition_id")))
                if aq is not None:
                    fo["after"] = {"qty": round(aq, 4), "unit": au}
        if rebased:
            ann["carry_rebased"] = (list(ann.get("carry_rebased") or []) + [
                {"carry_id": carry_id, "shape": s} for s in rebased])[-200:]
            _tombstone(ann, [s.get("id") for s in rebased], now, actor)
        ann["slip_sheets"] = (list(ann.get("slip_sheets") or []) + run_log)[-200:]
        rev = main._write_annotations(project_id, ann, server_state=True)
        # the estimate's conditions name the new sheet as their source, not the page it re-issues (tester W7); a
        # submitted bid's estimate never moves on its own (the next confirmed send re-points it)
        from modules.estimator_guide import pipeline
        model = None if pipeline.bid_is_locked(store_record(project_id)) else pipeline.load_model(project_id)
        if model is not None and repoint_sources(model, pairs=[(k, p.incoming) for p in body.pairs
                                                                for k in (p.base, *_ancestors(lin, p.base))]):
            pipeline.save_model(project_id, model, by=actor)
    _progress(body.progress_id, project_id, state="done")
    fit_total: dict = {}
    for r in report:
        for k, v in (r.get("fit") or {}).items():
            fit_total[k] = fit_total.get(k, 0) + v
    return {"ok": True, "rev": rev, "carry_id": carry_id, "runs": report, "empty": empty,
            "moved": sum(len(r["moved"]) for r in report), "flagged": sum(len(r["flagged"]) for r in report),
            "new": sum(len(r.get("new") or []) for r in report), "fit": fit_total, "rebased": len(rebased),
            "markups_moved": sum(len(r["markups_moved"]) for r in report),
            "markups_flagged": sum(len(r["markups_flagged"]) for r in report),
            "possible_new": sum(x["n"] for r in report for x in r.get("possible_new") or []),
            **({"measure_note": note} if note else {}),
            "note": "Shapes that cross changed linework are suggestions, re-fitted to the new linework where it is clear: "
                    "Keep one on the new sheet to retire the original; until then the original keeps counting where it was."}


def _split_key(key: str) -> tuple[str, int]:
    """A sheet key as (file, page): "set.pdf#3" -> ("set.pdf", 3), a bare file is its page 1."""
    f, _, pg = str(key).rpartition("#")
    return (f, int(pg)) if f and pg.isdigit() else (str(key), 1)


def _source_key(si) -> str:
    """The one sheet a scope item names as its source (lib/docSources.js scopeCiteSheet), or "" for none or several."""
    file = str(getattr(si, "source_file", "") or "").strip()
    if not file or "," in file or "(" in file:
        return ""
    page = getattr(si, "source_page", None)
    return _canon(f"{file}#{page if isinstance(page, int) and page > 1 else 1}")


def _reissue_map(pairs) -> dict[str, str]:
    """{earlier page: the page that re-issues it last}, the chain followed (A -> B, then B -> C: A -> C)."""
    step = {}
    for base, incoming in pairs:
        if base and incoming and not _same_key(base, incoming):
            step[_canon(base)] = _canon(incoming)
    out = {}
    for start in step:
        cur, seen = start, {start}
        while cur in step and step[cur] not in seen:
            cur = step[cur]
            seen.add(cur)
        out[start] = cur
    return out


def repoint_sources(model, ann: dict | None = None, pairs=None) -> int:
    """Scope items whose source is a page a carry re-issued name the page that re-issued it (tester W7: after a carry
    the Estimate said "measured on" the superseded sheet and Show on canvas opened it). ``pairs`` are (earlier, new)
    page keys; without them, the carries in the takeoff's run log (``ann["slip_sheets"]``), so a project carried
    before this reads the right sheet on its next send. Returns how many items changed."""
    if pairs is None:
        pairs = [(r.get("base"), r.get("incoming")) for r in (ann or {}).get("slip_sheets") or [] if isinstance(r, dict)]
    tips = _reissue_map(pairs)
    changed = 0
    for si in getattr(model, "scope_items", None) or []:
        tip = tips.get(_source_key(si))
        if tip:
            # the earlier page's printed number goes with it: the new page is named by the set's index, else its file
            si.source_file, si.source_page = _split_key(tip)
            si.source_sheet = ""
            changed += 1
    return changed


def _tombstone(ann: dict, ids: list, ts: str, by: str) -> None:
    """Shapes the server removed stay removed in every open canvas (lib/annReconcile.mergeServerDoc drops a local copy
    the server's removed_shapes names, instead of saving it back)."""
    import shape_review
    ids = [i for i in ids if i]
    if ids:
        ann[shape_review.TOMBS] = [*(ann.get(shape_review.TOMBS) or []),
                                   *({"shape_id": i, "removed_ts": ts, "by": by} for i in sorted(ids))][-2000:]


def _stale_suggestions(doc: dict, superseded: set, claimed: set) -> set:
    """Ids of an earlier carry's still-unreviewed suggestions left on a page this carry supersedes, whose original sits
    on a page this carry carries from (claimed): those are re-based, since the original is carried again. A suggestion
    whose original this carry does not carry (a hand-picked pair outside its lineage) stays, so no review item is lost."""
    shapes = [s for s in doc.get("shapes") or [] if isinstance(s, dict)]
    by_id = {s.get("id"): s for s in shapes}
    out = set()
    for s in shapes:
        o = s.get("origin") or {}
        if o.get("reviewed") is not False or not o.get("carried") or _canon(s.get("sheet_id")) not in superseded:
            continue
        orig = by_id.get(o.get("replaces_shape_id"))
        src = orig.get("sheet_id") if orig is not None else (o.get("carried") or {}).get("from_sheet")
        if src and _canon(src) in claimed:
            out.add(s.get("id"))
    return out


def _geom_hash(obj) -> str:
    """A stable digest of carried geometry: Undo restores the kept earlier geometry only while this still matches."""
    import hashlib
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _shape_geom(s: dict) -> dict:
    return {"v": s.get("verts_norm"), "h": s.get("verts_norm_holes") or None}


def _markup_geom(m: dict) -> dict:
    return {k: v for k, v in m.items() if k != "carried"}


def _undo_runs(project_id: str, *, page_keys: set[str] | None = None, carry_id: str | None = None) -> dict:
    """Take carries back: shapes and markups moved onto the new pages return to the sheets they came from (the geometry
    the trail kept, else through the inverse alignment), the "Check after revision" suggestions the carry made are
    dropped, suggestions it re-based come back, and its log entries go. A suggestion the estimator already KEPT stays
    where it is (the original it replaced was retired on purpose). Select by the pages (deleting an addendum record)
    or by one carry (Undo carry)."""
    main = _main()
    keys = {_canon(k) for k in page_keys or set()}

    def mine(c):
        if not isinstance(c, dict):
            return False
        if carry_id is not None:
            return c.get("carry_id") == carry_id
        return _canon(c.get("to_sheet")) in keys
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
        touched_pages = set()
        for s in ann.get("shapes") or []:
            o = (s.get("origin") or {}) if isinstance(s, dict) else {}
            c = o.get("carried")
            if not mine(c):
                shapes.append(s)
                continue
            touched_pages.add(_canon(c.get("to_sheet")))
            if o.get("reviewed") is False:
                dropped.append(s.get("id"))               # the suggestion this carry made: the original never left
                continue
            if o.get("replaces_shape_id") or o.get("flagged_for_revision"):
                kept += 1                                 # a kept suggestion: the person decided it
                shapes.append(s)
                continue
            # the kept earlier geometry only while the shape is still the carried copy; one edited on the new sheet
            # since goes back through the inverse alignment, edits and all
            same = isinstance(c.get("from_verts"), list) and c.get("to_hash") == _geom_hash(_shape_geom(s))
            s["sheet_id"] = c["from_sheet"]
            if same:
                s["verts_norm"] = c["from_verts"]
                if c.get("from_holes"):
                    s["verts_norm_holes"] = c["from_holes"]
                else:
                    s.pop("verts_norm_holes", None)
            else:
                bpx, ipx = page_px(c["from_sheet"]), page_px(c["to_sheet"])
                s["verts_norm"] = rc.uncarry_vertices(s["verts_norm"], al_of(c), bpx, ipx)
                if s.get("verts_norm_holes"):
                    s["verts_norm_holes"] = [rc.uncarry_vertices(h, al_of(c), bpx, ipx) for h in s["verts_norm_holes"]]
            if same and "from_computed" in c:
                s["computed"] = c["from_computed"]
                s.pop("quantity_status", None)
            s["origin"] = {k: v for k, v in o.items() if k != "carried"}
            moved.append(s.get("id"))
            shapes.append(s)
        # suggestions this carry re-based (an earlier carry's, left on a page it superseded) come back as they were
        back = []
        undone = {carry_id} if carry_id is not None else (
            {c.get("carry_id") for c in trails if mine(c) and c.get("carry_id")}
            | {(m.get("carried") or {}).get("carry_id") for m in ann.get("markups") or []
               if isinstance(m, dict) and mine(m.get("carried")) and (m.get("carried") or {}).get("carry_id")}
            | {r.get("carry_id") for r in ann.get("slip_sheets") or []
               if isinstance(r, dict) and r.get("carry_id") and _canon(r.get("incoming")) in keys})
        if undone:
            keep_rb = []
            for r in ann.get("carry_rebased") or []:
                if isinstance(r, dict) and r.get("carry_id") in undone and isinstance(r.get("shape"), dict):
                    back.append(r["shape"])
                else:
                    keep_rb.append(r)
            ann["carry_rebased"] = keep_rb
        shapes += back
        ann["shapes"] = shapes
        # an open canvas drops what the server took back (shape_review's tombstones), and keeps what came back
        import shape_review
        if back:
            again = {s.get("id") for s in back}
            ann[shape_review.TOMBS] = [t for t in ann.get(shape_review.TOMBS) or [] if t.get("shape_id") not in again]
        _tombstone(ann, dropped, datetime.now(timezone.utc).isoformat(), "Undo carry")
        for i, m in enumerate(ann.get("markups") or []):
            c = m.get("carried") if isinstance(m, dict) else None
            if not mine(c):
                continue
            touched_pages.add(_canon(c.get("to_sheet")))
            if isinstance(c.get("from_markup"), dict) and c.get("to_hash") == _geom_hash(_markup_geom(m)):
                ann["markups"][i] = c["from_markup"]
            else:
                ann["markups"][i] = rc.uncarry_markup(m, c["from_sheet"], al_of(c), page_px(c["from_sheet"]), page_px(c["to_sheet"]))
            markups.append(m.get("id"))
        if not (moved or dropped or markups or back):
            return {"kept_suggestions_left": kept} if kept else {}
        # the scale the carry wrote on a page that now holds nothing of the carry is taken back
        still = {_canon(s.get("sheet_id")) for s in shapes}
        pages = keys | touched_pages
        ann["sheets"] = [r for r in ann.get("sheets") or []
                         if not (isinstance(r, dict) and (r.get("scale_origin") or {}).get("method") == "slip_sheet"
                                 and _canon(r.get("sheet_id")) in pages and _canon(r.get("sheet_id")) not in still)]
        if carry_id is not None:
            ann["slip_sheets"] = [r for r in ann.get("slip_sheets") or [] if r.get("carry_id") != carry_id]
        else:
            ann["slip_sheets"] = [r for r in ann.get("slip_sheets") or [] if _canon(r.get("incoming")) not in keys]
        rev = main._write_annotations(project_id, ann, server_state=True)
    return {"moved_back": len(moved), "suggestions_removed": len(dropped), "kept_suggestions_left": kept,
            "markups_moved_back": len(markups), "suggestions_restored": len(back), "rev": rev}


def undo_carries(project_id: str, page_keys: set[str]) -> dict:
    """Removing an addendum record takes its carry back (see _undo_runs)."""
    if not page_keys:
        return {}
    out = _undo_runs(project_id, page_keys=page_keys)
    out.pop("rev", None)
    out.pop("suggestions_restored", None)
    return out


class UndoBody(BaseModel):
    carry_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


@router.post("/api/projects/{project_id}/canvas/slip-sheet/undo")
def slip_sheet_undo(project_id: str, body: UndoBody, request: Request, _: None = Depends(require_auth)) -> dict:
    """Undo one carry (plan 1.8, B30): what it moved goes back, its suggestions go, the addendum record and its pairing
    stay. The canvas's Ctrl+Z after a carry calls this."""
    _require(project_id)
    if current_user(request).get("role") == "agent":
        raise HTTPException(403, "undoing a carry is the estimator's call")
    out = _undo_runs(project_id, carry_id=body.carry_id)
    if not out or not any(out.get(k) for k in ("moved_back", "suggestions_removed", "markups_moved_back", "suggestions_restored")):
        raise HTTPException(409, "nothing of that carry is left to undo (its suggestions were kept, or it was undone already)")
    return {"ok": True, **out}


@router.post("/api/projects/{project_id}/canvas/slip-sheet/apply")
def slip_sheet_apply(project_id: str, body: ApplyBody, request: Request, _: None = Depends(require_auth)) -> dict:
    return apply(project_id, body, current_user(request))
