"""Scans in the revision compare: real alignment and clean pixel diffs (revisions 2.3; B12, B19, B54).

docs/research/REVISIONS_ADDENDA_RESEARCH.md §4.3 and §6 item 2.3. A scanned re-issue is rarely at the earlier scan's
offset, rotation or size: a re-scan turns a few tenths of a degree and a re-plot changes the size by a percent or two,
and compared through a translation alone every line of the sheet is a change (H03: one region over the whole page).
Here:

* ``estimate_similarity`` finds the rotation, the uniform scale and the offset that lay one page's ink on the other's:
  feature matches restricted to a similarity model (ORB + RANSAC on a coarse level of the pyramid), refined by ECC
  (Evangelidis & Psarakis 2008) on the finer level, and scored by how much of the earlier page's ink the later page
  covers. A score too low to trust is reported as a failure, never as an alignment;
* ``diff_ink`` compares INK, not grey levels: each page's paper and ink are normalised (a grey scan against a crisp
  vector render is not a change everywhere), ink present on one page and absent within a tolerance on the other is a
  change, specks under a size set by the resolution are noise, and where either page has no paper (the margin a
  rotation or an offset leaves) nothing is compared;
* ``title_block_band`` finds the title-block strip on a scan (a long divider near the right or bottom edge) so its
  changes are "sheet issue info", not drawing changes.

OpenCV (Apache-2.0) is already in the backend's runtime (the on-device text reader's dependency, THIRD-PARTY-NOTICES.md);
when it cannot be imported the alignment falls back to the whole-pixel phase correlation and says so.
"""
from __future__ import annotations

import math

PAPER_PCT = 90.0      # the paper level: most of a drawing is paper
INK_PCT = 0.5         # the ink level
COARSE_PX = 1000      # feature matching runs on this long edge
MIN_OVERLAP = 0.55    # less of the earlier page's ink found on the later one than this: the alignment is not trusted


def _cv():
    try:
        import cv2
        return cv2
    except Exception:   # noqa: BLE001 — optional: the fallback is the translation search
        return None


def normalise(a):
    """Grey page → 0..1 ink map: paper 0, full ink 1, by the page's own paper and ink levels."""
    import numpy as np
    a = a.astype(np.float32)
    paper = float(np.percentile(a, PAPER_PCT))
    ink = float(np.percentile(a, INK_PCT))
    if paper - ink < 20:
        ink = paper - 20
    return np.clip((paper - a) / (paper - ink), 0.0, 1.0)


def _to_affine(scale, rot_deg, tx, ty):
    import numpy as np
    r = math.radians(rot_deg)
    c, s = math.cos(r) * scale, math.sin(r) * scale
    return np.array([[c, -s, tx], [s, c, ty]], dtype=np.float64)


def _similarity_of(M):
    """The similarity closest to an affine (2x3): (scale, rotation degrees, tx, ty)."""
    a, b, tx = M[0]
    c, d, ty = M[1]
    sc = (a + d) / 2.0
    sn = (c - b) / 2.0
    return math.hypot(sc, sn), math.degrees(math.atan2(sn, sc)), float(tx), float(ty)


def _invert(M):
    import numpy as np
    A = np.vstack([M, [0, 0, 1]])
    return np.linalg.inv(A)[:2]


def ink_overlap(A, B, tol: int = 2, valid=None) -> float:
    """Share of A's ink with B's ink within ``tol`` px (both 0..1 maps, ink > 0.35), inside ``valid``."""
    import numpy as np
    a = A > 0.35
    b = B > 0.35
    if valid is not None:
        a &= valid
    n = int(a.sum())
    if n == 0:
        return 0.0
    cv2 = _cv()
    if cv2 is not None and tol > 0:
        bd = cv2.dilate(b.astype(np.uint8), np.ones((2 * tol + 1, 2 * tol + 1), np.uint8)) > 0
    else:
        bd = b
    return float((a & bd).sum()) / n


def warp_ink(B, M, shape, border=0.0):
    """Ink map B (incoming raster) warped into the base raster by M (incoming → base, 2x3)."""
    cv2 = _cv()
    import numpy as np
    h, w = shape
    if cv2 is not None:
        return cv2.warpAffine(B.astype(np.float32), M.astype(np.float32), (w, h), flags=cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_CONSTANT, borderValue=border)
    from PIL import Image
    Mi = _invert(M)
    img = Image.fromarray((B * 255).astype("uint8"))
    out = img.transform((w, h), Image.AFFINE, tuple(Mi.reshape(-1)), resample=Image.BILINEAR, fillcolor=int(border * 255))
    return np.asarray(out, dtype=np.float32) / 255.0


def estimate_similarity(A, B, init=None) -> dict:
    """The similarity (incoming raster px → base raster px) laying B's ink on A's. A, B: 0..1 ink maps. ``init``: a
    2x3 start (a person's two points, or a translation). → {M, scale, rotation, tx, ty, overlap, method, ok}."""
    import numpy as np
    cv2 = _cv()
    h, w = A.shape
    out = {"ok": False, "method": "none"}
    if cv2 is None:
        return out
    cands = []
    if init is not None:
        cands.append(("given", np.asarray(init, dtype=np.float64)))
    # coarse level: features restricted to a similarity model
    f = COARSE_PX / max(h, w)
    if f < 1:
        As = cv2.resize(A, (max(8, int(w * f)), max(8, int(h * f))), interpolation=cv2.INTER_AREA)
        Bs = cv2.resize(B, (max(8, int(B.shape[1] * f)), max(8, int(B.shape[0] * f))), interpolation=cv2.INTER_AREA)
    else:
        f, As, Bs = 1.0, A, B
    a8 = (np.clip(As, 0, 1) * 255).astype(np.uint8)
    b8 = (np.clip(Bs, 0, 1) * 255).astype(np.uint8)
    try:
        orb = cv2.ORB_create(nfeatures=5000, scaleFactor=1.2, nlevels=6, edgeThreshold=15, patchSize=21, fastThreshold=10)
        ka, da = orb.detectAndCompute(a8, None)
        kb, db = orb.detectAndCompute(b8, None)
        if da is not None and db is not None and len(ka) >= 8 and len(kb) >= 8:
            bf = cv2.BFMatcher(cv2.NORM_HAMMING)
            good = []
            for m in bf.knnMatch(db, da, k=2):
                if len(m) == 2 and m[0].distance < 0.8 * m[1].distance:
                    good.append(m[0])
            if len(good) >= 8:
                src = np.float32([kb[m.queryIdx].pt for m in good])
                dst = np.float32([ka[m.trainIdx].pt for m in good])
                Ms, inl = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=2.5,
                                                      maxIters=4000, confidence=0.995)
                if Ms is not None and inl is not None and int(inl.sum()) >= 8:
                    M = Ms.astype(np.float64).copy()
                    M[:, 2] /= f                      # coarse → full: translation scales, the linear part does not
                    cands.append(("features", M))
    except cv2.error:
        pass
    # always a plain translation candidate too (phase correlation of the ink)
    try:
        (sx, sy), _ = cv2.phaseCorrelate(np.float32(As), np.float32(cv2.resize(Bs, (As.shape[1], As.shape[0])) if Bs.shape != As.shape else Bs))
        cands.append(("phase", np.array([[1, 0, -sx / f], [0, 1, -sy / f]], dtype=np.float64)))
    except cv2.error:
        pass
    cands.append(("identity", np.array([[1, 0, 0], [0, 1, 0]], dtype=np.float64)))
    best = None
    for name, M in cands:
        s, r, _, _ = _similarity_of(M)
        if not (0.8 <= s <= 1.25) or abs(r) > 10:
            continue
        ov = ink_overlap(A, warp_ink(B, M, A.shape), tol=2)
        if best is None or ov > best[2]:
            best = (name, M, ov)
    if best is None:
        return out
    name, M, ov = best
    # fine level: ECC (enhanced correlation) for the affine, projected back to a similarity
    try:
        Ab = cv2.GaussianBlur(A.astype(np.float32), (0, 0), 1.2)
        Bb = cv2.GaussianBlur(B.astype(np.float32), (0, 0), 1.2)
        warp = _invert(M).astype(np.float32)        # ECC's warp maps the template (base) into the input (incoming)
        crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-5)
        _, warp = cv2.findTransformECC(Ab, Bb, warp, cv2.MOTION_AFFINE, crit, None, 5)
        Me = _invert(warp.astype(np.float64))
        s, r, tx, ty = _similarity_of(Me)
        Msim = _to_affine(s, r, tx, ty)
        ov2 = ink_overlap(A, warp_ink(B, Msim, A.shape), tol=2)
        if ov2 >= ov - 0.005:
            M, ov, name = Msim, ov2, name + "+ecc"
    except cv2.error:
        pass
    s, r, tx, ty = _similarity_of(M)
    return {"ok": ov >= MIN_OVERLAP, "M": M, "scale": s, "rotation": r, "tx": tx, "ty": ty, "overlap": ov, "method": name}


def title_block_band(A, min_span: float = 0.6, max_strip: float = 0.3):
    """The title-block strip of a scan (raster px) → [x0, y0, x1, y1] or None: a long vertical (or horizontal) line in
    the outer ``max_strip`` of the page that is not the page's own border."""
    import numpy as np
    h, w = A.shape
    ink = A > 0.4
    cols = ink.mean(axis=0)
    rows = ink.mean(axis=1)
    edge = max(4, int(0.015 * w))
    xs = [x for x in range(int((1 - max_strip) * w), w - edge) if cols[x] >= min_span]
    if xs:
        right_border = max([x for x in range(w - edge, w) if cols[x] >= min_span] or [w - 1])
        x = min(xs)
        if right_border - x > 0.03 * w:
            return [x, 0, w, h]
    ys = [y for y in range(int((1 - max_strip * 0.75) * h), h - edge) if rows[y] >= min_span]
    if ys:
        return [0, min(ys), w, h]
    return None


def diff_ink(A, Bw, valid, *, dpi: float, tol: int = 2, to_canvas: float = 1.0, bin_size: int = 32,
             band=None) -> dict:
    """Changed ink between two aligned 0..1 ink maps → {regions, changed_pixels, ink_pixels, band_pixels, band_box}.
    A change is ink on one page with none within ``tol`` px on the other; specks smaller than the resolution's
    ``min_area`` and anything outside ``valid`` (where both pages have paper) are dropped."""
    import numpy as np
    cv2 = _cv()
    a = A > 0.4
    b = Bw > 0.4
    k = np.ones((2 * tol + 1, 2 * tol + 1), np.uint8)
    if cv2 is not None:
        ad = cv2.dilate(a.astype(np.uint8), k) > 0
        bd = cv2.dilate(b.astype(np.uint8), k) > 0
    else:
        from revision_compare import _dilate_dark
        ad = _dilate_dark((255 - a * 255).astype(np.int16), tol) < 128
        bd = _dilate_dark((255 - b * 255).astype(np.int16), tol) < 128
    mask = ((a & ~bd) | (b & ~ad)) & valid
    # specks: a change smaller than a few points across at this resolution is scanner noise
    min_area = max(6, int(round((dpi / 50.0) ** 2 * 6)))
    if cv2 is not None:
        mask8 = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        n, lab, stats, _ = cv2.connectedComponentsWithStats(mask8, connectivity=8)
        keep = np.zeros(n, dtype=bool)
        # a speck is small AND compact (a dot of dirt); a thin changed line of the same area is long and stays
        dot = max(4, int(round(dpi / 12.0)))
        side = np.maximum(stats[1:, cv2.CC_STAT_WIDTH], stats[1:, cv2.CC_STAT_HEIGHT])
        keep[1:] = (stats[1:, cv2.CC_STAT_AREA] >= min_area) & ~((side <= dot) & (stats[1:, cv2.CC_STAT_AREA] <= dot * dot))
        mask = keep[lab]
    changed = int(mask.sum())
    ink_px = int((a | b).sum())
    band_px = 0
    if band is not None:
        x0, y0, x1, y1 = band
        sub = mask[y0:y1, x0:x1]
        band_px = int(sub.sum())
        mask = mask.copy()
        mask[y0:y1, x0:x1] = False
    h, w = mask.shape
    rows, cols = -(-h // bin_size), -(-w // bin_size)
    padded = np.zeros((rows * bin_size, cols * bin_size), dtype=np.int32)
    padded[:h, :w] = mask
    counts = padded.reshape(rows, bin_size, cols, bin_size).sum(axis=(1, 3))
    min_blob = max(4, min_area)
    hot = counts >= min_blob
    regions = cells_to_regions(hot, counts, bin_size, w, h, to_canvas, flood=False)
    regions = [r for r in regions if r["segment_count"] >= 2 * min_area]    # a lone speck cluster is noise
    for i, r in enumerate(regions, 1):
        r["id"] = f"crg-r-{i}"
    return {"regions": regions, "changed_pixels": changed, "ink_pixels": ink_px, "band_pixels": band_px, "min_area": min_area}


def cells_to_regions(hot, counts, bin_size: int, w: int, h: int, to_canvas: float, prefix: str = "crg-r",
                     flood: bool = True) -> list[dict]:
    """Hot bins → regions: touching bins (8-connected) are one region, and (``flood``) regions whose boxes touch merge.
    Linear in the number of bins (the generic cluster's group flood was quadratic on a noisy page). A scan's changes do
    not flood: one cloud's box would swallow the change beside it."""
    import numpy as np
    rows, cols = hot.shape
    lab = -np.ones((rows, cols), dtype=np.int64)
    comps = []
    for r0 in range(rows):
        for c0 in range(cols):
            if not hot[r0, c0] or lab[r0, c0] >= 0:
                continue
            k = len(comps)
            stack = [(r0, c0)]
            lab[r0, c0] = k
            cells = []
            reach = (-1, 0, 1) if flood else (-2, -1, 0, 1, 2)    # a scan's change may skip one quiet bin
            while stack:
                r, c = stack.pop()
                cells.append((r, c))
                for dr in reach:
                    for dc in reach:
                        rr, cc = r + dr, c + dc
                        if 0 <= rr < rows and 0 <= cc < cols and hot[rr, cc] and lab[rr, cc] < 0:
                            lab[rr, cc] = k
                            stack.append((rr, cc))
            rs = [x[0] for x in cells]
            cs = [x[1] for x in cells]
            comps.append({"box": [min(cs), min(rs), max(cs) + 1, max(rs) + 1], "cells": cells})
    changed = flood
    while changed:
        changed = False
        out = []
        for g in comps:
            for o in out:
                b, ob = g["box"], o["box"]
                if not (b[0] > ob[2] or ob[0] > b[2] or b[1] > ob[3] or ob[1] > b[3]):
                    o["box"] = [min(b[0], ob[0]), min(b[1], ob[1]), max(b[2], ob[2]), max(b[3], ob[3])]
                    o["cells"] += g["cells"]
                    changed = True
                    break
            else:
                out.append(g)
        comps = out
    regions = []
    pad = 2.0 * to_canvas
    for i, g in enumerate(comps, 1):
        c0, r0, c1, r1 = g["box"]
        box = [round(c0 * bin_size * to_canvas, 3), round(r0 * bin_size * to_canvas, 3),
               round(min(w, c1 * bin_size) * to_canvas, 3), round(min(h, r1 * bin_size) * to_canvas, 3)]
        cells = [(c * bin_size * to_canvas, r * bin_size * to_canvas, min(w, (c + 1) * bin_size) * to_canvas,
                  min(h, (r + 1) * bin_size) * to_canvas) for r, c in g["cells"]]
        regions.append({"id": f"{prefix}-{i}", "type": "modified", "bounds": box,
                        "hull": [[box[0] - pad, box[1] - pad], [box[2] + pad, box[1] - pad], [box[2] + pad, box[3] + pad],
                                 [box[0] - pad, box[3] + pad]],
                        "segment_count": int(sum(int(counts[r, c]) for r, c in g["cells"])), "cells": cells})
    return regions
