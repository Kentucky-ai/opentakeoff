"""Slab, footing and pad outlines from the page's own vectors, aware of hatching and dashes: no model, no flood fill.

Concrete had no detector: its "AI takeoff" only totalled drawn shapes, and the room tools land on the slab hatch (a room
tool walks wall faces; a slab has none). An estimator outlines a pour from its edge line. This module does that from the
linework the page draws and PROPOSES the outlines (Keep / Dismiss); nothing here writes a shape or a quantity.

  ink classes   the page's segments grouped by (PDF layer name when the page has layers, stroke width). One drawn line style
                is one class, so a slab edge, a dashed foundation line and a grid line never mix into one ring.
  dashes        a class whose short pieces lie ON the same few lines is a dashed edge: its gaps are bridged (square caps,
                half the gap each side) and the ring is read from the bridged chain. A hidden line closes like a solid one.
  hatch         a class of many short parallel pieces on MANY lines (a few pieces per line) is a hatch: it never closes a
                ring (its pieces would cut a slab into hundreds of cells), it reports where it lies, and a ring with hatch
                inside is "hatched". A hatch field with no outline around it (a flattened sheet) is proposed from its extent,
                at a lower score.
  fills         closed painted figures that are not white, black text or arrowheads (a poche: shear walls, a pit wall) are
                outlines too, per paint colour.
  kinds         a layer name (FNDN, FTG, PAD, SLAB, OTLN ...) hints; else the shape: a large ring is a slab, a small near-
                rectangular ring a pad, a poche a wall. A ring drawn inside a bigger ring of the same family, a footing's
                width away, is also proposed as the footing STRIP between them (outer minus inner).
Everything is reported with why, never hidden: a ring skipped (the sheet border, a title block, too small) is counted in
``skipped``. Points are page points in the visual frame inside; the API is page fractions (verts_norm), like open_area.
"""
from __future__ import annotations

import collections
import math
import re

from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union

GAP_FT = 0.35               # half-gap bridged each side of a dashed edge (0.7 ft gaps close)
GAP_PT_MIN, GAP_PT_MAX = 1.5, 6.0
MIN_SF = 3.0                # a ring smaller than this is a symbol, not a pour
SLAB_MIN_SF = 120.0         # at or over this a plain ring is a slab
PAD_MAX_SF = 80.0
OTHER_MIN_SF = 8.0
SLAB_NAMED_MIN_SF = 20.0
PAD_SIDE_FT = (1.5, 16.0)
PAD_ASPECT = 4.5
PAD_RECT = 0.9              # ring area / its minimum rotated rectangle: how square-cornered a pad is
STRIP_WIDTH_FT = (0.5, 4.0)  # a footing strip is this wide (outer minus inner ring)
STRIP_NEST = 0.55            # the inner ring is at least this share of the outer
HATCH_MIN_PIECES = 10
HATCH_MAX_PIECE_FT = 4.0
HATCH_LINES_MIN = 6          # distinct supporting lines
HATCH_PER_LINE_MAX = 2.6     # pieces per supporting line: a dash has many on one line, a hatch few
HATCH_COVER = 0.45
FRAME_SHARE = 0.55           # a ring spanning this much of the page is the sheet border / title block
SAME_IOU = 0.96
SKIP_LAYER = re.compile(r"GRID|DIM|ANNO|TTLB|TITL|TEXT|NOTE|IDEN|SYMB|DEFPOINT|TAG|LEGEND|BORDER|VIEWPORT|VPORT", re.I)
KIND_WORDS = (("footing", re.compile(r"FNDN|FOUND|FOOT|FTG|PAD|PIER|PILE|GRADE.?BEAM", re.I)),
              ("slab", re.compile(r"SLAB|SOG|OTLN|OUTLN|CONC|FLOR-?O", re.I)),
              ("wall", re.compile(r"SHEAR|CMU|WALL", re.I)))
FILL_LUM = (0.25, 0.985)     # a paint darker than this is text and arrowheads; lighter than this is a white mask


def _lum(rgb):
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


def _classes(pv: dict, W: float, H: float):
    """{(layer, pen): [(x0, y0, x1, y1), ...]} in page points."""
    segs, wid = pv.get("segs") or [], pv.get("widths") or []
    lay, names = pv.get("seg_layers") or [], pv.get("layer_names") or []
    out = collections.defaultdict(list)
    for i in range(len(segs) // 4):
        a = (segs[4 * i] * W, segs[4 * i + 1] * H, segs[4 * i + 2] * W, segs[4 * i + 3] * H)
        if abs(a[0] - a[2]) + abs(a[1] - a[3]) < 0.05:
            continue
        nm = names[lay[i]] if lay and i < len(lay) and 0 <= lay[i] < len(names) else ""
        w = wid[i] if i < len(wid) else 0.0
        out[(nm, round(float(w), 1))].append(a)
    return out


def _cell_field(segs, fpp: float, cell_ft: float, min_pieces: int = 1):
    """The 2-D extent a class's pieces occupy: occupied raster cells unioned, thin (1-D) runs opened away, gaps closed."""
    cell = cell_ft / fpp
    occ = collections.Counter()
    for x0, y0, x1, y1 in segs:
        n = max(1, int(math.hypot(x1 - x0, y1 - y0) / cell))
        for k in range(n + 1):
            t_ = k / n
            occ[(int((x0 + (x1 - x0) * t_) // cell), int((y0 + (y1 - y0) * t_) // cell))] += 1
    boxes = [box(i * cell, j * cell, (i + 1) * cell, (j + 1) * cell) for (i, j), n in occ.items() if n >= min_pieces]
    if not boxes:
        return None
    u = unary_union(boxes)
    f = u.buffer(-0.45 * cell, join_style=2).buffer(0.45 * cell, join_style=2)     # open: a dashed or solid line is 1 cell wide
    f = f.buffer(cell * 1.2, join_style=2).buffer(-cell * 1.2, join_style=2)        # close the gaps between cells
    return None if f.is_empty else f


def _texture(segs, fpp: float):
    """('stipple' | 'hatch', field polygon) when the class is a surface texture, else None.

    stipple  many tiny pieces spread over an AREA: the cells they occupy outnumber what a line of that length would cross.
    hatch    many parallel pieces on evenly spaced lines (a few pieces per line; a dashed edge has many on one line).
    A solid or dashed edge, a wall, a grid line is neither."""
    n = len(segs)
    if n < HATCH_MIN_PIECES:
        return None
    lens = [math.hypot(s[2] - s[0], s[3] - s[1]) * fpp for s in segs]
    total = sum(lens)
    cell_ft = 1.5
    cells = len({(int(((s[0] + s[2]) / 2) * fpp // cell_ft), int(((s[1] + s[3]) / 2) * fpp // cell_ft)) for s in segs})
    if n >= 150 and sorted(lens)[n // 2] <= 0.3 and n / max(cells, 1) >= 6.0:
        f = _cell_field(segs, fpp, 2.0, min_pieces=2)
        return ("stipple", f) if f is not None else None
    lines = collections.defaultdict(list)
    members = collections.defaultdict(list)
    for s in segs:
        th = math.atan2(s[3] - s[1], s[2] - s[0]) % math.pi
        d = (-(s[0] + s[2]) / 2 * math.sin(th) + (s[1] + s[3]) / 2 * math.cos(th)) * fpp
        b = round(math.degrees(th) / 4)
        lines[b].append(d)
        members[b].append(s)
    for ang, ds in lines.items():
        ds = sorted(set(round(d / 0.15) * 0.15 for d in ds))
        if len(ds) < HATCH_LINES_MIN or len(lines[ang]) / len(ds) > HATCH_PER_LINE_MAX * 2:
            continue
        gaps = [b - a for a, b in zip(ds, ds[1:]) if b - a > 0.1]
        if len(gaps) < HATCH_LINES_MIN - 1:
            continue
        med = sorted(gaps)[len(gaps) // 2]
        if 0.2 <= med <= 4.0 and sum(1 for g in gaps if abs(g - med) <= 0.3 * med) >= 0.7 * len(gaps):
            f = _cell_field(members[ang], fpp, max(1.0, med * 1.6), min_pieces=1)     # this family's pieces only
            return ("hatch", f) if f is not None else None
    return None


def _rings(lines, tol: float):
    """Closed regions of a class: holes of the bridged union, grown back by the bridge so the ring sits on the line."""
    u = unary_union([LineString([(a[0], a[1]), (a[2], a[3])]) for a in lines]).buffer(tol, cap_style=3, join_style=2)
    out = []
    for g in ([u] if u.geom_type == "Polygon" else list(u.geoms)):
        for r in g.interiors:
            p = Polygon(r).buffer(tol, join_style=2)
            if p.geom_type == "Polygon" and not p.is_empty:
                out.append(p)
    return out


def _fill_polys(pv: dict, W: float, H: float):
    """Painted closed figures, per paint colour, as unioned polygons (a poche drawn as many rectangles is one)."""
    fills, drw = pv.get("drawing_fill") or {}, pv.get("seg_drawing") or []
    segs = pv.get("segs") or []
    per = collections.defaultdict(list)
    for i, k in enumerate(drw):
        f = fills.get(k)
        rgb = (f or {}).get("fill_rgb")
        if not rgb or len(rgb) != 3 or (f.get("fill_opacity") is not None and f["fill_opacity"] <= 0):
            continue
        if not FILL_LUM[0] <= _lum(rgb) <= FILL_LUM[1]:
            continue
        per[(k, tuple(round(c, 2) for c in rgb))].append((segs[4 * i] * W, segs[4 * i + 1] * H, segs[4 * i + 2] * W, segs[4 * i + 3] * H))
    by_col = collections.defaultdict(list)
    for (k, rgb), ls in per.items():
        ring = [(l[0], l[1]) for l in ls] + [(ls[-1][2], ls[-1][3])]
        if len(ring) >= 4:
            p = Polygon(ring)
            if not p.is_valid:
                p = p.buffer(0)
            if not p.is_empty and p.area > 0:
                by_col[rgb].append(p)
    out = []
    for rgb, ps in by_col.items():
        u = unary_union(ps)
        for g in ([u] if u.geom_type == "Polygon" else list(u.geoms)):
            if g.geom_type == "Polygon" and g.area > 0:
                out.append((rgb, g))
    return out


def _iou(a, b) -> float:
    inter = a.intersection(b).area
    return inter / max(1e-9, a.union(b).area)


def _kind(name: str, sf: float, poly: Polygon, fpp: float) -> tuple[str, str]:
    for kind, rx in KIND_WORDS:
        if name and rx.search(name):
            return kind, f"layer {name}"
    mrr = poly.minimum_rotated_rectangle
    ratio = poly.area / max(1e-9, mrr.area)
    xs = list(mrr.exterior.coords)
    s1, s2 = math.dist(xs[0], xs[1]) * fpp, math.dist(xs[1], xs[2]) * fpp
    lo, hi = min(s1, s2), max(s1, s2)
    if sf >= SLAB_MIN_SF:
        return "slab", "large closed outline"
    if sf <= PAD_MAX_SF and ratio >= PAD_RECT and PAD_SIDE_FT[0] <= lo and hi <= PAD_SIDE_FT[1] and hi / max(lo, 1e-9) <= PAD_ASPECT:
        return "pad", "small square-cornered ring"
    return "other", "closed outline"


def outlines(pv: dict, ft_per_pt: float, *, min_sf: float = MIN_SF) -> dict:
    """Candidate pour outlines of one page walk (the dict sheet_image._page_vectors returns).

    {status, candidates: [{id, kind, sf, perimeter_lf, verts_norm, score, reasons, layer, pen, hatched, inside_of,
    also_drawn_as, width_ft?}], hatch_classes, skipped: [{why, n}]}"""
    W, H = float(pv["W"]), float(pv["H"])
    fpp = float(ft_per_pt)
    if not pv.get("segs") or fpp <= 0:
        return {"status": "no_vectors", "reason": "no vector linework on this sheet (a scan or a picture): outline the pours by eye",
                "candidates": [], "skipped": []}
    page = W * H
    tol = min(GAP_PT_MAX, max(GAP_PT_MIN, GAP_FT / fpp))
    skipped = collections.Counter()
    hatch_union, hatch_classes = [], []
    rings = []            # (poly, layer, pen, family, dashed)
    classes = _classes(pv, W, H)
    for (nm, pen), segs in classes.items():
        if nm and SKIP_LAYER.search(nm):
            skipped["annotation layer"] += 1
            continue
        if len(segs) < 3:
            continue
        tex = _texture(segs, fpp)
        if tex is not None:
            hatch_classes.append({"layer": nm, "pen": pen, "pieces": len(segs), "texture": tex[0]})
            hatch_union.append(tex)
            continue
        med = sorted(math.hypot(a[2] - a[0], a[3] - a[1]) for a in segs)[len(segs) // 2] * fpp
        if len(segs) >= 800 and med <= 0.5:
            skipped["glyph strokes or dot soup"] += 1
            continue
        shorts = sum(1 for a in segs if math.hypot(a[2] - a[0], a[3] - a[1]) * fpp <= 1.5)
        dashed = shorts >= 0.5 * len(segs)
        for poly in _rings(segs, tol):
            rings.append((poly, nm, pen, dashed))
    cands = []
    marks = []
    for poly, nm, pen, dashed in rings:
        sf = poly.area * fpp * fpp
        x0, y0, x1, y1 = poly.bounds
        if sf < min_sf:
            if sf >= 0.3:
                marks.append(poly.representative_point())      # a column circle or a bolt group: evidence for a pad around it
            skipped["smaller than %.0f SF" % min_sf] += 1
            continue
        if poly.area >= FRAME_SHARE * page or (x1 - x0) >= 0.9 * W or (y1 - y0) >= 0.9 * H:
            skipped["sheet border or title block"] += 1
            continue
        poly = poly.simplify(0.15, preserve_topology=True)
        kind, why = _kind(nm, sf, poly, fpp)
        if kind == "slab" and sf < SLAB_NAMED_MIN_SF and why.startswith("layer"):
            kind, why = "other", f"{why}, but only {sf:.1f} SF (a symbol or a detail ring, not a slab)"
        if kind == "other" and sf < OTHER_MIN_SF:
            skipped["unclassed ring under %.0f SF" % OTHER_MIN_SF] += 1
            continue
        cands.append({"poly": poly, "kind": kind, "layer": nm, "pen": pen, "dashed": dashed, "via": "outline",
                      "reasons": [why] + (["dashed edge, gaps bridged"] if dashed else [])})

    for c in cands:
        if c["kind"] == "pad" and any(c["poly"].contains(m) for m in marks):
            c["column_mark"] = True
            c["reasons"].append("a column mark (small ring) inside")
    for rgb, g in _fill_polys(pv, W, H):
        sf = g.area * fpp * fpp
        if sf < max(min_sf, 6.0):
            skipped["fill smaller than 6 SF"] += 1
            continue
        if g.area >= FRAME_SHARE * page:
            skipped["sheet border or title block"] += 1
            continue
        cands.append({"poly": g.simplify(0.15, preserve_topology=True), "kind": "wall", "layer": "", "pen": 0.0, "dashed": False,
                      "via": "fill", "reasons": ["painted figure (poche), grey %.2f" % _lum(rgb)]})
    hu = unary_union([f for _k, f in hatch_union]) if hatch_union else None
    # one outline drawn in several classes is one candidate
    cands.sort(key=lambda c: -c["poly"].area)
    keep = []
    for c in cands:
        dup = next((k for k in keep if abs(k["poly"].area - c["poly"].area) <= 0.06 * k["poly"].area
                    and _iou(k["poly"], c["poly"]) >= SAME_IOU), None)
        if dup is not None:
            dup.setdefault("also", []).append({"layer": c["layer"], "pen": c["pen"]})
            continue
        keep.append(c)
    # panels / joint cells: rings of one line class that tile a bigger ring of that class are its subdivision, not pours
    drop = set()
    for outer in keep:
        kids = [k for k in keep if k is not outer and k["via"] == "outline" and outer["via"] == "outline"
                and (k["layer"], k["pen"]) == (outer["layer"], outer["pen"]) and k["poly"].area < outer["poly"].area
                and outer["poly"].buffer(tol * 0.5).contains(k["poly"])]
        if len(kids) >= 4 and sum(k["poly"].area for k in kids) >= 0.5 * outer["poly"].area:
            drop.update(id(k) for k in kids)
            outer["reasons"].append("%d panels/joint cells inside, not proposed apart" % len(kids))
            skipped["panels of " + (outer["layer"] or "a line class")] += len(kids)
    keep = [k for k in keep if id(k) not in drop]
    # a joint grid with no edge ring around it: its panels tile one slab, proposed as that slab (the panels are listed, not proposed)
    pan = [k for k in keep if k["via"] == "outline" and k["kind"] in ("slab", "other", "pad") and k["poly"].area * fpp * fpp >= 8.0
           and not (k["layer"] and any(rx.search(k["layer"]) for _n, rx in KIND_WORDS))]
    groups = collections.defaultdict(list)
    for k in pan:
        groups[(k["layer"], k["pen"])].append(k)
    for _key, ks in groups.items():
        if len(ks) < 6:
            continue
        merged = unary_union([k["poly"].buffer(tol * 0.5, join_style=2) for k in ks])
        for g in ([merged] if merged.geom_type == "Polygon" else list(merged.geoms)):
            inside = [k for k in ks if g.contains(k["poly"])]
            if len(inside) < 6:
                continue
            med = sorted(k["poly"].area for k in inside)[len(inside) // 2]
            if sum(1 for k in inside if 0.2 * med <= k["poly"].area <= 3.0 * med) < 0.8 * len(inside):
                continue                    # panels are alike (a joint grid): rings of every size are different things
            outline = Polygon(g.exterior).buffer(-tol * 0.5, join_style=2)
            if outline.is_empty or outline.geom_type != "Polygon" or sum(k["poly"].area for k in inside) < 0.85 * outline.area:
                continue
            if any(k["poly"].area >= 0.9 * outline.area and id(k) not in {id(i) for i in inside} for k in keep):
                continue
            drop.update(id(k) for k in inside)
            skipped["panels of the grid (listed with the slab)"] += len(inside)
            keep.append({"poly": outline.simplify(0.15, preserve_topology=True), "kind": "slab", "layer": ks[0]["layer"], "pen": ks[0]["pen"],
                         "dashed": False, "via": "outline", "reasons": ["%d panels of a joint grid tile this outline; proposed as one slab" % len(inside)]})
    keep = [k for k in keep if id(k) not in drop]
    # hatch inside: how much of the ring the hatch covers
    for c in keep:
        c["hatched"] = False
        if hu is not None and not hu.is_empty:
            cover = hu.intersection(c["poly"]).area / max(1e-9, c["poly"].area)
            c["hatch_cover"] = round(cover, 2)
            c["hatched"] = cover >= HATCH_COVER
            if c["hatched"]:
                c["reasons"].append("hatch inside (%d%% of the ring)" % round(cover * 100))
    # a texture field (stipple, hatch) with no outline around it: its extent
    for texkind, field in hatch_union:
        for g in ([field] if field.geom_type == "Polygon" else list(field.geoms)):
            if g.is_empty or g.area * fpp * fpp < max(min_sf, 20.0) or g.area >= FRAME_SHARE * page:
                continue
            if any(g.intersection(k["poly"]).area >= 0.7 * g.area for k in keep):
                continue
            keep.append({"poly": g.simplify(0.15, preserve_topology=True), "kind": "slab" if texkind == "stipple" else "hatch_area",
                         "layer": "", "pen": 0.0, "dashed": False, "via": "hatch_extent", "hatched": True,
                         "reasons": [("a stipple (the concrete pattern)" if texkind == "stipple" else "a hatch")
                                     + " with no outline drawn around it: its extent"]})
    # nesting, and the footing strip between two rings of one family
    strips = []
    for outer in keep:
        for inner in keep:
            if inner is outer or inner["poly"].area >= outer["poly"].area:
                continue
            if not outer["poly"].buffer(tol * 0.5).contains(inner["poly"]):
                continue
            inner.setdefault("inside", []).append(outer)
            ratio = inner["poly"].area / outer["poly"].area
            if ratio >= STRIP_NEST and outer["via"] == "outline" and inner["via"] == "outline":
                band = outer["poly"].difference(inner["poly"])
                per_mid = (outer["poly"].length + inner["poly"].length) / 2
                width = band.area / max(1e-9, per_mid) * fpp
                if STRIP_WIDTH_FT[0] <= width <= STRIP_WIDTH_FT[1] and band.geom_type in ("Polygon", "MultiPolygon"):
                    inner["kind"] = "edge_line"
                    inner["reasons"].append("the inner edge of a footing strip (reference line, not a pour)")
                    strips.append({"poly": band, "kind": "footing_strip", "layer": inner["layer"] or outer["layer"], "pen": inner["pen"],
                                   "dashed": False, "via": "ring_pair", "hatched": False, "width_ft": round(width, 3),
                                   "lf": round(per_mid * fpp, 2),
                                   "reasons": ["the band between two outlines %.2f ft apart (outer minus inner)" % width]})
    keep += strips
    out = []
    for n, c in enumerate(sorted(keep, key=lambda c: (-c["poly"].area))):
        poly = c["poly"]
        geoms = [poly] if poly.geom_type == "Polygon" else list(poly.geoms)
        g0 = max(geoms, key=lambda g: g.area)
        sf = sum(g.area for g in geoms) * fpp * fpp
        score = {"outline": 0.8, "ring_pair": 0.65, "fill": 0.7, "hatch_extent": 0.4}[c["via"]]
        if c["kind"] != "other" and c["reasons"] and c["reasons"][0].startswith("layer"):
            score += 0.1
        if c.get("hatched") and c["via"] != "hatch_extent":
            score += 0.05
        if c["kind"] == "other":
            score -= 0.25
        # a ring read from shape alone (no layer says slab or footing, no hatch inside it) is any room or site boundary on a plan
        if c["via"] == "outline" and c["kind"] in ("slab", "pad") and not (c["reasons"] and c["reasons"][0].startswith("layer")) \
                and not c.get("hatched") and not c.get("column_mark"):
            score -= 0.3
            c["reasons"].append("read from shape alone: nothing names it a pour and no hatch is inside it")
        out.append({"id": f"pour:{n}", "kind": c["kind"], "sf": round(sf, 2), "perimeter_lf": round(sum(g.length for g in geoms) * fpp, 2),
                    "verts_norm": [[round(x / W, 5), round(y / H, 5)] for x, y in g0.exterior.coords[:-1]],
                    "holes_norm": [[[round(x / W, 5), round(y / H, 5)] for x, y in r.coords[:-1]] for g in geoms for r in g.interiors
                                   if Polygon(r).area * fpp * fpp >= 1.0],
                    "score": round(min(score, 0.99), 2), "reasons": c["reasons"], "layer": c["layer"], "pen": c["pen"],
                    "hatched": bool(c.get("hatched")), "via": c["via"],
                    **({"also_drawn_as": c["also"]} if c.get("also") else {}),
                    **({"width_ft": c["width_ft"], "lf": c["lf"]} if "width_ft" in c else {}),
                    "_poly": poly, "_inside": [id(o) for o in c.get("inside", [])], "_id": id(c)})
    for a in out:
        a["competes_with"] = []
        for b in out:
            if a is b or a["kind"] != b["kind"] or a["kind"] not in ("slab", "footing", "wall") or a["id"] > b["id"]:
                continue
            pa, pb = a["_poly"], b["_poly"]
            if pa.bounds[0] <= pb.bounds[2] and pb.bounds[0] <= pa.bounds[2] and _iou(pa, pb) >= 0.85:
                a["competes_with"].append({"id": b["id"], "iou": round(_iou(pa, pb), 3)})
                b.setdefault("competes_with", []).append({"id": a["id"], "iou": round(_iou(pa, pb), 3)})
                for o, why in ((a, b), (b, a)):
                    o["reasons"].append("nearly the same outline as %s (%.0f%% overlap): one of the two is the edge" % (why["id"], 100 * _iou(pa, pb)))
    ids = {o["_id"]: o["id"] for o in out}
    for o in out:
        o["inside_of"] = [ids[i] for i in o.pop("_inside") if i in ids]
        o.pop("_id")
    by_id = {o["id"]: o for o in out}
    for o in out:        # rings drawn inside a slab that are not pours: possible openings / pits, listed (never netted by themselves)
        if o["kind"] not in ("other", "pad") or o["via"] != "outline" or o["sf"] < OTHER_MIN_SF or o["layer"] and any(
                rx.search(o["layer"]) for _n, rx in KIND_WORDS) or any("column mark" in r for r in o["reasons"]):
            continue
        for sid in o["inside_of"]:
            s = by_id.get(sid)
            if s is not None and s["kind"] == "slab":
                s.setdefault("openings", []).append({"id": o["id"], "sf": o["sf"], "layer": o["layer"]})
    for o in out:
        if o.get("openings"):
            tot = round(sum(x["sf"] for x in o["openings"]), 2)
            o["net_sf_if_all_openings_deducted"] = round(o["sf"] - tot, 2)
            o["reasons"].append("%d ring(s) inside it (%.2f SF) may be openings or pits: listed, deduct only the ones the plan shows as voids" % (len(o["openings"]), tot))
    return {"status": "ok", "candidates": out, "hatch_classes": hatch_classes, "skipped": [{"why": k, "n": v} for k, v in skipped.items()],
            "ft_per_pt": fpp}


def detect(source_dir, sheet_id: str, ft_per_pt: float, **kw) -> dict:
    """outlines() of a sheet; the candidates lose their shapely geometry on the way out."""
    import sheet_image
    pv = sheet_image._page_vectors(source_dir, sheet_id, image_frac=False)
    res = outlines(pv, ft_per_pt, **kw)
    for c in res["candidates"]:
        c.pop("_poly", None)
    return res
