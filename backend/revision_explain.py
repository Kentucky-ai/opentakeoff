"""The vector revision compare with its annotation classes, honest statistics and words (revisions 2.1 / 2.2).

revision_api.compare reads the pages and the text; this module does the rest of a vector compare in pure geometry:

1. classify each sheet's ink BEFORE matching (revision_classify): revision clouds and delta tags are annotation, the
   title-block band is sheet issue info, the rest is the drawing;
2. diff the drawing (revision_compare.diff_vector) and, apart from it, the title block;
3. read the changed regions: moved objects (one translation lays removed linework on added), regions that move
   together merge, a moved tag travels with the change beside it, each region is inside a new cloud or outside every
   cloud;
4. the text: delta labels are the clouds' revision numbers, schedules are diffed row by row, the title block's text
   is sheet issue info, dimension strings retyped on their line are dimension changes, the same string a little way off
   is moved, one or two characters on their own are minor text;
5. measure, not guess, the alignment (matched linework length, anchor residual) and word every region.

Everything returned is additive to the earlier compare payload (docs: the package's DONE.md lists the fields).
"""
from __future__ import annotations

import math

import revision_classify as rcl
import revision_compare as rc

TEXT_JOIN_PX = 18.0          # a text change this close to a region's changed ink belongs to it
DIM_JOIN_PX = 420.0          # a dimension string sits between its (moved) ticks, far from them on a long dimension
TAG_JOIN_PX = 40.0           # a short tag ("112B") sits a foot or two off the symbol it names
TABLE_PAD_PX = 30.0


# ── per sheet ────────────────────────────────────────────────────────────────

def classify_sheet(segs: list, meta: dict, lines: list[dict] | None, w: float, h: float) -> dict:
    """Clouds, delta tags and the title-block band of one sheet, in its own canvas px. ``annotation`` holds the
    indexes of the segments that are annotation (never matched, never counted)."""
    flags = meta.get("flags")
    drawing = meta.get("seg_drawing")
    if flags is not None and len(flags) != len(segs):
        flags = None
    if drawing is not None and len(drawing) != len(segs):
        drawing = None
    clouds = rcl.find_clouds(segs, flags, drawing)
    cloud_idx = {i for c in clouds for i in c["chords"]}
    # triangles are small: only short paths can hold one (a dense sheet's hatch is not walked)
    deltas = rcl.find_deltas(segs, flags, lines, clouds)
    deltas = [d for d in deltas if not any(i in cloud_idx for i in d["chords"])]
    rcl.attach_deltas(clouds, deltas)
    for d in deltas:
        if d.get("line") is not None:
            d["line"]["_delta"] = True
    ann = cloud_idx | {i for d in deltas for i in d["chords"]}
    band = rcl.title_block_band([s for i, s in enumerate(segs) if i not in ann], lines, w, h)
    return {"clouds": clouds, "deltas": deltas, "annotation": ann, "band": band, "flags": flags}


def drawing_segs(segs: list, cls: dict) -> list:
    """The sheet's segments without its annotation (what alignment and matching read)."""
    ann = cls["annotation"]
    return [s for i, s in enumerate(segs) if i not in ann] if ann else list(segs)


# ── the compare ──────────────────────────────────────────────────────────────

def _band_union(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def _map_box(al, b):
    pts = [rc.apply(al, b[0], b[1]), rc.apply(al, b[2], b[1]), rc.apply(al, b[2], b[3]), rc.apply(al, b[0], b[3])]
    return rcl._bbox(pts)


def _iou(a, b) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def vector_compare(bsegs: list, bcls: dict, isegs: list, icls: dict, al: dict, base_px, inc_px) -> dict:
    """The classified vector diff, in the base frame. → {d (diff_vector of the drawing), tb (diff of the title block),
    band, clouds_new, clouds_kept, clouds_removed, deltas_new, annotation_segs (incoming, base frame), base_draw,
    inc_draw}."""
    al = rc.normalize_alignment(al)
    inc_band = _map_box(al, icls["band"]) if icls.get("band") else None
    if bcls.get("band") and inc_band and _iou(bcls["band"], inc_band) < 0.5:
        inc_band = None           # the two title blocks do not lie on each other (a bad alignment): the earlier one's
    band = _band_union(bcls.get("band"), inc_band)
    b_draw = drawing_segs(bsegs, bcls)
    i_draw = rcl.transform_segs(drawing_segs(isegs, icls), al, rc.apply) if not rc.is_identity(al) else drawing_segs(isegs, icls)
    b_lw = [s for s in b_draw if not rcl.in_band(band, s)]
    b_tb = [s for s in b_draw if rcl.in_band(band, s)]
    i_lw = [s for s in i_draw if not rcl.in_band(band, s)]
    i_tb = [s for s in i_draw if rcl.in_band(band, s)]
    d = rc.diff_vector(b_lw, i_lw, None)
    tb = rc.diff_vector(b_tb, i_tb, None) if (b_tb or i_tb) else None
    # clouds and deltas in the base frame; new = not on the earlier sheet at the same place
    inc_clouds = []
    for c in icls["clouds"]:
        poly = rcl.transform_poly(c["polygon"], al, rc.apply)
        inc_clouds.append({**c, "polygon": poly, "bbox": rcl._bbox(poly)})
    new, kept = [], []
    for c in inc_clouds:
        (kept if any(_iou(c["bbox"], b["bbox"]) >= 0.6 for b in bcls["clouds"]) else new).append(c)
    removed = [b for b in bcls["clouds"] if not any(_iou(c["bbox"], b["bbox"]) >= 0.6 for c in inc_clouds)]
    inc_deltas = []
    for dt in icls["deltas"]:
        bb = _map_box(al, dt["bbox"])
        inc_deltas.append({**dt, "bbox": bb})
    deltas_new = [dt for dt in inc_deltas if not any(_iou(dt["bbox"], b["bbox"]) >= 0.4 and b.get("label") == dt.get("label")
                                                    for b in bcls["deltas"])]
    ann = [s for i, s in enumerate(isegs) if i in icls["annotation"]]
    ann_base = rcl.transform_segs(ann, al, rc.apply) if not rc.is_identity(al) else ann
    # curve chords of both sheets (base frame): a region's arcs say "door" where a chord count says nothing
    curve_keys = set()
    bflags, iflags = bcls.get("flags"), icls.get("flags")
    if bflags is not None:
        curve_keys |= {rcl._seg_key(s, 1.0) for s, f in zip(bsegs, bflags) if f & rcl.SEG_CURVE}
    if iflags is not None:
        ic = [s for s, f in zip(isegs, iflags) if f & rcl.SEG_CURVE]
        ic = rcl.transform_segs(ic, al, rc.apply) if not rc.is_identity(al) else ic
        curve_keys |= {rcl._seg_key(rc.canonical(*s), 1.0) for s in ic}
        curve_keys |= {rcl._seg_key(s, 1.0) for s in ic}
    for r in d["regions"]:
        r.pop("cloud", None)     # the old "pure added cluster" guess: clouds are classified on the paths now
    return {"d": d, "tb": tb, "band": band, "clouds_new": new, "clouds_kept": kept, "clouds_removed": removed,
            "deltas_new": deltas_new, "deltas_inc": inc_deltas, "annotation_segs": ann_base,
            "annotation_base": [s for i, s in enumerate(bsegs) if i in bcls["annotation"]], "deltas_base": bcls["deltas"],
            "curve_keys": curve_keys, "base_draw": b_draw, "inc_draw": i_draw, "b_lw": b_lw, "i_lw": i_lw}


# ── regions: moves, merges, clouds ───────────────────────────────────────────

def _split(reg):
    segs, kinds = reg.get("segments") or [], reg.get("kinds") or []
    rem = [s for s, k in zip(segs, kinds) if k == "removed"]
    add = [s for s, k in zip(segs, kinds) if k == "added"]
    return rem, add


def _recount(reg):
    rem, add = _split(reg)
    reg["type"] = "modified" if rem and add else ("removed" if rem else "added")
    reg["segment_count"] = len(reg.get("segments") or [])
    if reg.get("segments"):
        bb = rcl._segs_bbox(reg["segments"])
        reg["bounds"] = [round(v, 3) for v in bb]
        reg["hull"] = rc.bbox_polygon(reg["bounds"], rc.HULL_PAD_PX)
    reg["_moves"] = rcl.detect_moves(rem, add)


def _merge(into, other):
    into["segments"] = list(into.get("segments") or []) + list(other.get("segments") or [])
    into["kinds"] = list(into.get("kinds") or []) + list(other.get("kinds") or [])
    into["text_changes"] = list(into.get("text_changes") or []) + list(other.get("text_changes") or [])
    if not into["text_changes"]:
        into.pop("text_changes")
    _recount(into)


def read_regions(regions: list[dict]) -> list[dict]:
    """Moves first, across regions: removed linework and the added linework one translation lays it on are one change
    even when they lie apart (a box moved 10 ft south leaves two clusters). Then a small moved region (a room tag's box)
    joins the nearest real change within reach, and regions that the same translation moves merge (a wall and the
    dimension ticks that moved with it)."""
    if not regions:
        return regions
    owner = {}
    for r in regions:
        for s in r.get("segments") or []:
            owner[s] = r["id"]
    rem_all = [s for r in regions for s, k in zip(r.get("segments") or [], r.get("kinds") or []) if k == "removed"]
    add_all = [s for r in regions for s, k in zip(r.get("segments") or [], r.get("kinds") or []) if k == "added"]
    if rem_all and add_all and len(rem_all) * len(add_all) <= 4_000_000:
        modes = rcl.detect_moves(rem_all, add_all, max_modes=10, max_shift=1500.0)
        by_id = {r["id"]: r for r in regions}
        parent = {r["id"]: r["id"] for r in regions}

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for m in modes:
            if m["length"] < 40.0:
                continue
            for a, b in m["pairs"]:
                ra, rb = find(owner.get(a, "")), find(owner.get(b, "")) if owner.get(b) else None
                if ra and rb and ra != rb:
                    parent[rb] = ra
        groups: dict = {}
        for r in regions:
            groups.setdefault(find(r["id"]), []).append(r)
        merged = []
        for gid, rs in groups.items():
            head = rs[0]
            for o in rs[1:]:
                head["segments"] = list(head.get("segments") or []) + list(o.get("segments") or [])
                head["kinds"] = list(head.get("kinds") or []) + list(o.get("kinds") or [])
            merged.append(head)
        regions = [r for r in regions if r in merged]
        mode_regions = []
        for m in modes:
            if m["length"] < 40.0:
                continue
            ids = {owner.get(a) for a, b in m["pairs"]} | {owner.get(b) for a, b in m["pairs"]}
            mode_regions.append({i for i in ids if i})
    else:
        mode_regions = []
    for r in regions:
        _recount(r)
    # a small moved region joins the nearest real change
    def small(r):     # one small object moved (a room tag's box) and nothing else
        if not r["_moves"]:
            return False
        obj = _primary(r["_moves"][0])
        if not obj:
            return False
        bb = rcl._segs_bbox(obj)
        rest = rcl.total_len(r.get("segments") or []) - sum(rcl.total_len(m["removed"]) + rcl.total_len(m["added"]) for m in r["_moves"])
        return math.hypot(bb[2] - bb[0], bb[3] - bb[1]) <= rcl.SMALL_REGION_PX and rest <= 20.0
    big = lambda r: not small(r) and rcl.total_len(r.get("segments") or []) >= 200
    for r in list(regions):
        if not small(r):
            continue
        best = None
        b = r["bounds"]
        for o in regions:
            if o is r or not big(o):
                continue
            g = rcl._box_gap(b, o["bounds"])
            if g <= rcl.TAG_JOIN_PX and (best is None or g < best[0]):
                best = (g, o)
        if best:
            o = best[1]
            tags = list(o.get("_tag_moves") or []) + r["_moves"] + list(r.get("_tag_moves") or [])
            keep_moves = o["_moves"]
            _merge(o, r)
            o["_tag_moves"] = tags
            o["_moves"] = [m for m in o["_moves"] if not any(abs(m["dx"] - t["dx"]) < 2 and abs(m["dy"] - t["dy"]) < 2
                                                             for t in tags)] or keep_moves
            regions.remove(r)
    # regions one translation moves together, near each other, are one change (a wall and its dimension ticks)
    alive = {r["id"]: r for r in regions}
    for ids in mode_regions:
        rs = [alive[i] for i in ids if i in alive]
        rs.sort(key=lambda r: -rcl.total_len(r.get("segments") or []))
        if len(rs) < 2:
            continue
        head = rs[0]
        for o in rs[1:]:
            if o["id"] in alive and rcl._box_gap(head["bounds"], o["bounds"]) <= 400:
                tags = list(head.get("_tag_moves") or []) + list(o.get("_tag_moves") or [])
                _merge(head, o)
                head["_tag_moves"] = tags
                alive.pop(o["id"], None)
    regions = [r for r in regions if r["id"] in alive]
    # merge by a shared primary move
    changed = True
    while changed:
        changed = False
        for i, a in enumerate(regions):
            if not a["_moves"]:
                continue
            ma = a["_moves"][0]
            for b in regions[i + 1:]:
                if not b["_moves"]:
                    continue
                mb = b["_moves"][0]
                if abs(ma["dx"] - mb["dx"]) <= 2.0 and abs(ma["dy"] - mb["dy"]) <= 2.0 and \
                        rcl._box_gap(a["bounds"], b["bounds"]) <= 400:
                    tags = list(a.get("_tag_moves") or []) + list(b.get("_tag_moves") or [])
                    _merge(a, b)
                    a["_tag_moves"] = tags
                    regions.remove(b)
                    changed = True
                    break
            if changed:
                break
    return regions


def attach_clouds(regions: list[dict], clouds: list[dict]) -> None:
    """A region is inside the new cloud that holds most of its changed ink (or its text); else outside every cloud."""
    if not clouds:
        for r in regions:
            r["in_cloud"] = None
        return
    from shapely.geometry import MultiLineString, Point, Polygon
    polys = []
    for c in clouds:
        p = Polygon(c["polygon"])
        if not p.is_valid:
            p = p.buffer(0)
        polys.append(p.buffer(6.0))
    for r in regions:
        segs = [s for s in (r.get("segments") or []) if (s[0], s[1]) != (s[2], s[3])]
        best = None
        if segs:
            # a moved object's cloud wraps where it went (or where it was): either side mostly inside counts
            rem, add = _split(r)
            sets = [x for x in (segs, [s for s in rem if (s[0], s[1]) != (s[2], s[3])],
                                [s for s in add if (s[0], s[1]) != (s[2], s[3])]) if x]
            mls = [MultiLineString([((s[0], s[1]), (s[2], s[3])) for s in x]) for x in sets]
            for c, p in zip(clouds, polys):
                f = max(p.intersection(ml).length / (ml.length or 1.0) for ml in mls)
                if f >= 0.5 and (best is None or f > best[0]):
                    best = (f, c)
        else:
            b = r["bounds"]
            pt = Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
            for c, p in zip(clouds, polys):
                if p.buffer(8.0).contains(pt):
                    best = (1.0, c)
                    break
        if best:
            c = best[1]
            r["in_cloud"] = {"hint": c["hint_id"], "rev": c.get("rev")}
            c.setdefault("_regions", []).append(r["id"])
        else:
            r["in_cloud"] = None


# ── text ─────────────────────────────────────────────────────────────────────

def _ink_distance(region, x, y) -> float:
    segs = region.get("segments") or []
    if not segs:
        b = region["bounds"]
        return rcl._box_gap(b, [x, y, x, y])
    return min(math.sqrt(rc._pt_seg_d2(x, y, s)) for s in segs)


def _nearest_region(regions, it, reach) -> dict | None:
    pts = [rcl._centre(it["bounds"])]
    for k in ("from_bounds", "to_bounds"):
        if it.get(k):
            pts.append(rcl._centre(it[k]))
    best = None
    for r in regions:
        if r.get("text") or r.get("schedule"):
            continue
        b = r["bounds"]
        for x, y in pts:
            if rcl._box_gap(b, [x, y, x, y]) > reach:
                continue
            d = _ink_distance(r, x, y)
            if d <= reach and (best is None or d < best[0]):
                best = (d, r)
    return best[1] if best else None


def text_compare(blines: list[dict], ilines_base: list[dict], band, regions: list[dict], *,
                 deltas_base: list[dict], deltas_inc: list[dict]) -> dict:
    """The text of two sheets read by zone. → {items (drawing text, paired), schedule (row changes), tables
    (base/incoming bboxes used), issue (title-block items + revision rows), minor, reflowed, unchanged_boxes,
    base_lines, incoming_lines}."""
    def is_delta_label(ln, deltas):
        if ln.get("_delta"):
            return True
        cx, cy = (ln["x0"] + ln["x1"]) / 2, (ln["y0"] + ln["y1"]) / 2
        return len(ln["text"].strip()) <= 3 and any(rcl._inside(d["bbox"], cx, cy, 2.0) for d in deltas)
    bl = [ln for ln in blines if not is_delta_label(ln, deltas_base)]
    il = [ln for ln in ilines_base if not is_delta_label(ln, deltas_inc)]
    b_tb = [ln for ln in bl if rcl.line_in(band, ln)]
    i_tb = [ln for ln in il if rcl.line_in(band, ln)]
    b_dr = [ln for ln in bl if not rcl.line_in(band, ln)]
    i_dr = [ln for ln in il if not rcl.line_in(band, ln)]
    # schedules, row by row
    bt, it_ = rcl.find_tables(b_dr), rcl.find_tables(i_dr)
    sched, used_b, used_i = rcl.diff_tables(bt, it_) if bt and it_ else ([], [], [])
    consumed = {id(ln) for t in used_b + used_i for ln in t["lines"]}
    b_rest = [ln for ln in b_dr if id(ln) not in consumed]
    i_rest = [ln for ln in i_dr if id(ln) not in consumed]
    t, moved = _diff_with_moves(b_rest, i_rest)
    items = rcl.pair_text_items(t["items"]) + moved
    minor = [x for x in items if rcl.is_minor(x)]
    items = [x for x in items if not rcl.is_minor(x)]
    # the title block: revision rows by key, the rest as "label before → after"
    issue = []
    tb_t = rc.diff_text_lines(b_tb, i_tb)
    btab, itab = rcl.find_tables(b_tb, min_rows=2), rcl.find_tables(i_tb, min_rows=2)
    rev_changes, ub, ui = rcl.diff_tables(btab, itab) if btab and itab else ([], [], [])
    rev_lines = {id(ln) for tt in ub + ui for ln in tt["lines"]}
    rev_boxes = [tt["bbox"] for tt in ub + ui]
    for ch in rev_changes:
        issue.append({"kind": "revision_row", **ch})
    for x in rcl.pair_text_items(tb_t["items"]):
        c = rcl._centre(x["bounds"])
        if any(rcl._inside(b, c[0], c[1], 4.0) for b in rev_boxes):
            continue
        lab = rcl.label_above(b_tb if x["type"] != "added" else i_tb, x["bounds"])
        issue.append({"kind": "text", "type": x["type"], "label": lab, "before": x.get("before"), "after": x.get("after"),
                      "bounds": x["bounds"]})
    moved_boxes = [b for it in items if it["type"] == "moved" for b in (it.get("from_bounds"), it.get("to_bounds")) if b]
    return {"items": items, "schedule": sched, "tables_base": [t["bbox"] for t in used_b],
            "tables_inc": [t["bbox"] for t in used_i], "issue": issue, "minor": minor,
            "unchanged_boxes": t["unchanged_boxes"] + tb_t["unchanged_boxes"] + moved_boxes,
            "base_lines": len(b_rest), "incoming_lines": len(i_rest), "rev_lines": len(rev_lines)}


def _diff_with_moves(bl: list[dict], il: list[dict]):
    """The plain text diff, with the same string found again further off taken out first as "moved": otherwise a block
    of text pushed down by a longer schedule pairs each line with the line that now sits where it was ("retyped")."""
    key = lambda ln: "".join(ln["text"].split())
    centre = lambda ln: ((ln["x0"] + ln["x1"]) / 2, (ln["y0"] + ln["y1"]) / 2)
    near = lambda a, b, pad: a["x0"] - pad <= b["x1"] and a["x1"] + pad >= b["x0"] and a["y0"] - pad <= b["y1"] and a["y1"] + pad >= b["y0"]
    by_key: dict = {}
    for j, ln in enumerate(il):
        by_key.setdefault(key(ln), []).append(j)
    same_b, same_i = set(), set()
    # in place first (the plain diff's own rule)
    for i, b in enumerate(bl):
        for j in by_key.get(key(b), ()):
            if j in same_i:
                continue
            inc = il[j]
            if math.dist(centre(b), centre(inc)) <= rc.TEXT_POS_TOL_PX or near(b, inc, 10):
                same_b.add(i)
                same_i.add(j)
                break
    pairs = []
    for i, b in enumerate(bl):
        if i in same_b:
            continue
        for j in by_key.get(key(b), ()):
            if j in same_i:
                continue
            d = math.dist(centre(b), centre(il[j]))
            if d <= 700:
                pairs.append((d, i, j))
    moved, mb, mi = [], set(), set()
    for d, i, j in sorted(pairs):
        if i in mb or j in mi:
            continue
        mb.add(i)
        mi.add(j)
        b, a = bl[i], il[j]
        bb = [b["x0"], b["y0"], b["x1"], b["y1"]]
        ab = [a["x0"], a["y0"], a["x1"], a["y1"]]
        (bx, by), (ax, ay) = centre(b), centre(a)
        moved.append({"type": "moved", "before": b["text"], "after": a["text"], "dx": ax - bx, "dy": ay - by,
                      "bounds": rcl._union(bb, ab), "from_bounds": bb, "to_bounds": ab})
    t = rc.diff_text_lines([ln for i, ln in enumerate(bl) if i not in mb], [ln for j, ln in enumerate(il) if j not in mi])
    return t, moved


def attach_text(regions: list[dict], items: list[dict]) -> tuple[list[dict], list[dict]]:
    """Each drawing text change joins the region whose changed ink is nearest (a dimension string the dimension whose
    ticks moved; a moved tag its box); one that lies on none becomes its own text region. Moved text that travels with
    others and touches no change is a re-flow. → (regions, reflowed)."""
    lone_moved = []
    n = sum(1 for r in regions if r.get("text"))
    for it in items:
        txt = (it.get("after") or it.get("before") or "").strip()
        reach = DIM_JOIN_PX if it.get("dimension") else TAG_JOIN_PX if len(txt) <= 5 else TEXT_JOIN_PX
        hit = _nearest_region(regions, it, reach)
        if hit is None and it.get("dimension"):
            hit = None
        if hit is not None:
            hit.setdefault("text_changes", []).append(it)
            continue
        if it["type"] == "moved":
            lone_moved.append(it)
            continue
        n += 1
        box = [round(v, 3) for v in it["bounds"]]
        regions.append({"id": f"crg-t-{n}", "type": it["type"] if it["type"] in ("added", "removed") else "modified",
                        "bounds": box, "hull": rc.bbox_polygon(box, rc.HULL_PAD_PX), "segment_count": 0, "text": True,
                        "text_changes": [it]})
    flow, rest = rcl.reflow_groups(lone_moved)
    for it in rest:
        n += 1
        box = [round(v, 3) for v in it["bounds"]]
        regions.append({"id": f"crg-t-{n}", "type": "modified", "bounds": box, "hull": rc.bbox_polygon(box, rc.HULL_PAD_PX),
                        "segment_count": 0, "text": True, "text_changes": [it]})
    return regions, flow


def _in_table(b, t) -> bool:
    """A changed-linework box that is the schedule's own rules: inside the table's rows (with a row of slack above and
    below for the border) and mostly over its columns (the ruled box runs past the text of the last column)."""
    rowh = 60.0
    if b[1] < t[1] - rowh or b[3] > t[3] + rowh:
        return False
    w = max(1e-9, b[2] - b[0])
    over = min(b[2], t[2] + 0.6 * (t[2] - t[0])) - max(b[0], t[0] - TABLE_PAD_PX)
    return over >= 0.5 * w


def schedule_regions(regions: list[dict], sched: list[dict], tables: list) -> tuple[list[dict], int]:
    """Row changes become regions (one per row key); linework changes inside a diffed schedule are its rows being
    redrawn and are absorbed. → (regions, absorbed)."""
    absorbed = 0
    if tables:
        keep = []
        for r in regions:
            b = r["bounds"]
            if not r.get("text") and not r.get("ink") and any(_in_table(b, t) for t in tables):
                absorbed += 1
                continue
            keep.append(r)
        regions = keep
    if sched:   # the pixels of a retyped cell are that cell's change
        boxes = [ch["bounds"] for ch in sched]
        regions = [r for r in regions if not (r.get("ink") and any(rcl._box_gap(r["bounds"], b) <= 8 for b in boxes))]
    by_key: dict = {}
    for ch in sched:
        by_key.setdefault((ch["table"], ch["key"] if ch["key"] is not None else "col:" + str(ch["column"])), []).append(ch)
    k = 0
    for (_, key), chs in by_key.items():
        k += 1
        box = [round(v, 3) for v in chs[0]["bounds"]]
        for ch in chs[1:]:
            box = [round(v, 3) for v in rcl._union(box, ch["bounds"])]
        typ = "added" if chs[0]["type"] == "row_added" else "removed" if chs[0]["type"] == "row_removed" else "modified"
        regions.append({"id": f"crg-s-{k}", "type": typ, "bounds": box, "hull": rc.bbox_polygon(box, rc.HULL_PAD_PX),
                        "segment_count": 0, "text": True, "schedule": [{kk: ch.get(kk) for kk in ("type", "key", "column", "before", "after", "table")}
                                                                    for ch in chs]})
    return regions, absorbed


# ── words ────────────────────────────────────────────────────────────────────

def _primary(move) -> list:
    """The biggest connected object a move carries (a wall, a box), when it carries most of the move's length."""
    rem = move["removed"]
    groups = rcl.connected_groups(rem) if len(rem) <= 400 else [rem]
    groups.sort(key=lambda g: -rcl.total_len(g))
    if len(groups) > 1 and rcl.total_len(groups[0]) < 0.6 * rcl.total_len(rem):
        return []
    return groups[0]


def _what(move, upp):
    """(what, size, count): a wall, one box of a size, N objects alike, or linework."""
    rem = _primary(move)
    if not rem:
        return "objects", None, len(rcl.connected_groups(move["removed"]))
    if rcl.looks_like_wall(rem, upp):
        return "wall", None, 1
    bb = rcl._segs_bbox(rem)
    w, h = bb[2] - bb[0], bb[3] - bb[1]
    if len(rem) >= 3 and w > 8 and h > 8:
        return "box", (w, h), 1
    return "linework", None, 1


def region_words(r: dict, upp: float | None, units: str, method: str = "vector", curve_keys: set | None = None,
                 plain: bool = False) -> list[dict]:
    """What changed in a region, as phrase objects the UI words in the reader's language (lib/revisionLedger.js
    regionWords) and ``summary`` words in English. ``plain`` (sheets that may be misaligned): lengths only — no
    moves, objects or doors read off linework that does not lie on its earlier self."""
    out = []
    if plain and method != "raster":
        rem, add = _split(r)
        lr, la = rcl.total_len(rem), rcl.total_len(add)
        L = lambda px: rcl.fmt_length(px, upp, units)
        if lr > 6 and la > 6:
            out.append({"kind": "redrawn", "removed": L(lr), "added": L(la)})
        elif la > 6:
            out.append({"kind": "added", "length": L(la)})
        elif lr > 6:
            out.append({"kind": "removed", "length": L(lr)})
        return out
    if method == "raster" or r.get("ink"):
        if r.get("ink") and not r.get("text_changes"):
            out.append({"kind": "ink"})
        elif method == "raster":
            out.append({"kind": "pixels", "n": int(r.get("segment_count") or 0)})
    L = lambda px: rcl.fmt_length(px, upp, units)
    texts = r.get("text_changes") or []
    moved_text = any(t["type"] == "moved" for t in texts)
    moves = r.get("_moves") or []
    big, small = [], list(r.get("_tag_moves") or [])
    for m in moves:
        obj = _primary(m)
        bb = rcl._segs_bbox(obj) if obj else None
        if obj and math.hypot(bb[2] - bb[0], bb[3] - bb[1]) <= rcl.SMALL_REGION_PX and not rcl.looks_like_wall(obj, upp):
            small.append(m)
        else:
            big.append(m)
    for m in big[:2]:
        what, size, count = _what(m, upp)
        ph = {"kind": "moved", "what": what, "distance": L(math.hypot(m["dx"], m["dy"])),
              "direction": rcl.direction(m["dx"], m["dy"]), "dx": round(m["dx"], 2), "dy": round(m["dy"], 2)}
        if count > 1:
            ph["count"] = count
        if size:
            ph["size"] = f"{L(size[0])} × {L(size[1])}"
        out.append(ph)
    if small and not moved_text:
        m = small[0]
        n = sum(len(rcl.connected_groups(x["removed"])) for x in small if len(x["removed"]) <= 400)
        out.append({"kind": "moved", "what": "objects" if n > 1 else "linework", "count": n,
                    "distance": L(math.hypot(m["dx"], m["dy"])), "direction": rcl.direction(m["dx"], m["dy"]),
                    "dx": round(m["dx"], 2), "dy": round(m["dy"], 2)})
    if r.get("segments") and not r.get("schedule"):
        rem, add = _split(r)
        used_r = {s for m in moves + list(r.get("_tag_moves") or []) for s in m["removed"]}
        used_a = {s for m in moves + list(r.get("_tag_moves") or []) for s in m["added"]}
        rem_rest = [s for s in rem if s not in used_r]
        add_rest = [s for s in add if s not in used_a]
        if (used_r or used_a) and max(len(rem_rest), len(add_rest), len(used_r), len(used_a)) <= rcl.TOUCH_MAX:
            # an edge of a moved object whose new place lies on linework already there (a box moved onto a grid
            # line) has no partner: it belongs to the object it touches
            touch = lambda s, group: any(rcl._box_gap((min(s[0], s[2]), min(s[1], s[3]), max(s[0], s[2]), max(s[1], s[3])),
                                                      (min(g[0], g[2]), min(g[1], g[3]), max(g[0], g[2]), max(g[1], g[3]))) <= 2.0
                                         for g in group)
            # only an edge across the motion (a box's leading edge); a line along it is a run that grew or shrank
            mv = [(m["dx"], m["dy"]) for m in moves + list(r.get("_tag_moves") or [])]

            def across(s):
                ax, ay = s[2] - s[0], s[3] - s[1]
                la = math.hypot(ax, ay) or 1.0
                for dx, dy in mv:
                    lm = math.hypot(dx, dy) or 1.0
                    if abs(ax * dx + ay * dy) / (la * lm) < 0.5:
                        return True
                return False
            rem_rest = [s for s in rem_rest if not (touch(s, used_r) and across(s))]
            add_rest = [s for s in add_rest if not (touch(s, used_a) and across(s))]
        flip = rcl.detect_flip(rem_rest, add_rest)
        if flip:
            out.append({"kind": "flipped", "axis": flip, "door": rcl.find_doors(add_rest, curve_keys or set()) > 0})
            rem_rest, add_rest = [], []
        door_boxes: list = []
        da = rcl.find_doors(add_rest, curve_keys or set(), door_boxes)
        dr = rcl.find_doors(rem_rest, curve_keys or set(), door_boxes)
        if da:
            out.append({"kind": "doors", "type": "added", "count": da})
        if dr:
            out.append({"kind": "doors", "type": "removed", "count": dr})
        lr, la = rcl.total_len(rem_rest), rcl.total_len(add_rest)
        explained = bool(da or dr)
        tag_boxes = [t["bounds"] for t in texts if t["type"] in ("added", "removed")]
        objs = {}
        for typ, segs in (("added", add_rest), ("removed", rem_rest)):
            got = []
            for w, h, bb in rcl.objects_of(segs, upp):
                c = rcl._centre(bb)
                if math.hypot(w, h) <= rcl.SMALL_REGION_PX and any(rcl._inside(bb, *rcl._centre(tb), 2) for tb in tag_boxes):
                    explained = True          # a tag's box: the tag's text says it
                    continue
                if any(rcl._box_gap(bb, db) <= 2 and rcl._overlap(bb, db) >= 0.5 for db in door_boxes):
                    continue                  # the door's own outline (leaf, swing and jambs)
                got.append((w, h, bb, c))
            objs[typ] = got
        # one object out, one of another size in at the same place: resized (a footing F2 4'-0" sq to F3 5'-0" sq)
        if len(objs["added"]) == 1 and len(objs["removed"]) == 1:
            (wa, ha, ba, ca), (wr, hr, br, cr) = objs["added"][0], objs["removed"][0]
            if rcl._box_gap(ba, br) <= 0 and (abs(wa - wr) > 2 or abs(ha - hr) > 2):
                out.append({"kind": "resized", "before": f"{L(wr)} × {L(hr)}", "after": f"{L(wa)} × {L(ha)}"})
                objs = {"added": [], "removed": []}
                explained = True
        for typ in ("added", "removed"):
            got = objs[typ]
            if not got:
                continue
            walls = [o for o in got if upp and min(o[0], o[1]) * upp <= 1.5 and max(o[0], o[1]) * upp >= 4.0]
            others = [o for o in got if o not in walls]
            for w in walls:
                out.append({"kind": "walls", "type": typ, "count": 1, "length": L(max(w[0], w[1]))})
            if others:
                same = all(abs(o[0] - others[0][0]) <= 0.1 * others[0][0] + 1 and abs(o[1] - others[0][1]) <= 0.1 * others[0][1] + 1
                           for o in others)
                ph = {"kind": "objects", "type": typ, "count": len(others)}
                if same:
                    ph["size"] = f"{L(others[0][0])} × {L(others[0][1])}"
                out.append(ph)
            explained = True
        has_dim = any(t.get("dimension") for t in texts)
        floor = 60.0 if has_dim else 6.0
        if explained:
            floor = float("inf")
        if lr > floor and la > floor:
            out.append({"kind": "redrawn", "removed": L(lr), "added": L(la)})
        elif la > floor:
            out.append({"kind": "added", "length": L(la)})
        elif lr > floor:
            out.append({"kind": "removed", "length": L(lr)})
    for ch in r.get("schedule") or []:
        if ch["type"] == "cell":
            out.append({"kind": "schedule_cell", "key": ch["key"], "column": ch["column"], "before": ch["before"], "after": ch["after"]})
        elif ch["type"] in ("column_added", "column_removed"):
            out.append({"kind": "schedule_column", "column": ch["column"], "type": ch["type"].split("_")[1]})
        else:
            out.append({"kind": "schedule_row", "key": ch["key"], "type": "added" if ch["type"] == "row_added" else "removed",
                        "cells": ch.get("after") or ch.get("before")})
    for t in sorted(texts, key=lambda t: (not t.get("dimension"), t["type"] != "modified")):
        if t.get("dimension") and t["type"] in ("modified", "added", "removed"):
            out.append({"kind": "dimension", "before": t.get("before"), "after": t.get("after")})
        elif t["type"] == "moved":
            out.append({"kind": "text", "type": "moved", "text": t.get("after"),
                        "distance": L(math.hypot(t["dx"], t["dy"])), "direction": rcl.direction(t["dx"], t["dy"])})
        else:
            out.append({"kind": "text", "type": t["type"], "before": t.get("before"), "after": t.get("after")})
    if r.get("in_cloud"):
        out.append({"kind": "in_cloud", "rev": r["in_cloud"].get("rev")})
    elif r.get("outside_cloud"):
        out.append({"kind": "outside_cloud"})
    return out


def phrase_en(p: dict) -> str:
    k = p.get("kind")
    q = lambda v: f"“{v}”"
    if k == "moved":
        what = ({"wall": "wall", "linework": "linework"}.get(p["what"])
                or (f"{p['count']} objects" if p["what"] == "objects" else f"{p['size']} box" if p.get("size") else "object"))
        return f"{what} moved {p['distance']} {p['direction']}".strip()
    if k == "redrawn":
        return f"linework redrawn ({p['removed']} removed, {p['added']} added)"
    if k == "added":
        return f"{p['length']} of linework added"
    if k == "removed":
        return f"{p['length']} of linework removed"
    if k == "dimension":
        if not p.get("before"):
            return f"dimension {p['after']} added"
        if not p.get("after"):
            return f"dimension {p['before']} removed"
        return f"dimension {p['before']} → {p['after']}"
    if k == "flipped":
        return "door swing reversed" if p.get("door") else f"linework flipped ({p['axis']})"
    if k == "resized":
        return f"object resized {p['before']} → {p['after']}"
    if k == "walls":
        return f"wall {p['type']} ({p['length']})"
    if k == "doors":
        n = p.get("count") or 1
        return f"{'door' if n == 1 else f'{n} doors'} {p['type']}"
    if k == "objects":
        n = p.get("count") or 1
        size = f" ({p['size']})" if p.get("size") else ""
        return f"{'1 object' if n == 1 else f'{n} objects'}{size} {p['type']}"
    if k == "schedule_cell":
        return f"{p['key']} {p['column']} {p.get('before') or '—'} → {p.get('after') or '—'}"
    if k == "schedule_column":
        return f"column {p['column']} {p['type']}"
    if k == "schedule_row":
        return f"row {p['key']} {p['type']}"
    if k == "text":
        t = p["type"]
        if t == "moved":
            return f"tag {q(p['text'])} moved {p['distance']} {p['direction']}".strip()
        if t == "modified":
            return f"{q(p.get('before'))} → {q(p.get('after'))}"
        txt = p.get("after") if t == "added" else p.get("before")
        tag = bool(txt) and len(txt) <= 5 and " " not in txt
        if t == "added":
            return f"tag {q(txt)} added" if tag else f"text added: {q(txt)}"
        return f"tag {q(txt)} removed" if tag else f"text removed: {q(txt)}"
    if k == "in_cloud":
        return f"inside cloud Δ{p['rev']}" if p.get("rev") else "inside a revision cloud"
    if k == "outside_cloud":
        return "outside any cloud"
    if k == "pixels":
        return f"{p['n']} changed pixels"
    if k == "ink":
        return "text or shading changed"
    if k == "cloud_empty":
        return "revision cloud with no change found inside"
    return ""


def summary_en(words: list[dict]) -> str:
    main = [p for p in words if p["kind"] not in ("in_cloud", "outside_cloud")]
    tail = [p for p in words if p["kind"] in ("in_cloud", "outside_cloud")]
    parts = [phrase_en(p) for p in main[:4]]
    if len(main) > 4:
        parts.append(f"{len(main) - 4} more")
    s = "; ".join(x for x in parts if x)
    if tail:
        s = (s + " · " if s else "") + phrase_en(tail[0])
    return s


def issue_en(it: dict) -> str:
    if it["kind"] == "revision_row":
        if it["type"] == "row_added":
            return f"revision {it['key']} added: {it.get('after') or ''}".strip()
        if it["type"] == "row_removed":
            return f"revision {it['key']} removed: {it.get('before') or ''}".strip()
        return f"revision {it['key']} {it.get('column') or ''}: {it.get('before') or '—'} → {it.get('after') or '—'}"
    if it["kind"] == "linework":
        return f"title block linework changed ({it.get('count')} lines)"
    if it["kind"] == "pixels":
        return f"title block changed ({it.get('count')} changed pixels)"
    lab = (it.get("label") + " ") if it.get("label") else ""
    if it["type"] == "modified":
        return f"{lab}{it.get('before')} → {it.get('after')}"
    if it["type"] == "added":
        return f"{lab}added: {it.get('after')}"
    if it["type"] == "moved":
        return f"{lab}{it.get('after')} moved"
    return f"{lab}removed: {it.get('before')}"


def rank(regions: list[dict], any_cloud: bool) -> list[dict]:
    """Changes outside every cloud first (an architect who forgot a cloud is what an estimator most needs to see), then
    by how much linework changed."""
    for r in regions:
        r["outside_cloud"] = bool(any_cloud and not r.get("in_cloud") and not r.get("ink"))

    def key(r):
        ln = rcl.total_len(r.get("segments") or [])
        return (0 if r["outside_cloud"] else 1, 1 if r.get("ink") else 0, -(ln + 50 * len(r.get("schedule") or []) + 20 * len(r.get("text_changes") or [])))
    return sorted(regions, key=key)


def ink_is_annotation(reg: dict, vc: dict, pad: float = 6.0) -> bool:
    """A pixel-supplement region that only shows annotation: inside the title-block band, or every hot cell of it on a
    cloud's or a delta's ink (either sheet's, in the base frame)."""
    b = reg["bounds"]
    c = rcl._centre(b)
    if vc.get("band") is not None and rcl._inside(vc["band"], c[0], c[1]):
        return True
    ann = list(vc.get("annotation_segs") or []) + list(vc.get("annotation_base") or [])
    boxes = [d["bbox"] for d in (vc.get("deltas_inc") or []) + (vc.get("deltas_base") or [])]
    if not ann and not boxes:
        return False
    cells = reg.get("cells") or [b]
    grid: dict = {}
    g = 64.0
    for s in ann:
        for gx in range(int((min(s[0], s[2]) - pad) // g), int((max(s[0], s[2]) + pad) // g) + 1):
            for gy in range(int((min(s[1], s[3]) - pad) // g), int((max(s[1], s[3]) + pad) // g) + 1):
                grid.setdefault((gx, gy), []).append(s)
    for cb in cells:
        x0, y0, x1, y1 = cb
        if any(rcl._box_gap(cb, db) <= pad for db in boxes):
            continue
        hit = False
        for gx in range(int(x0 // g) - 1, int(x1 // g) + 2):
            for gy in range(int(y0 // g) - 1, int(y1 // g) + 2):
                for s in grid.get((gx, gy), ()):
                    if rcl._box_gap(cb, [min(s[0], s[2]), min(s[1], s[3]), max(s[0], s[2]), max(s[1], s[3])]) <= pad:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                break
        if not hit:
            return False
    return True
