"""Floor review: what a person would catch on the canvas right after the floor model's takeoff, read deterministically.

owner 2026-10-19: "cant it just look and determine if its right or wrong and check after the cv model runs to make
quick fixes so it looks like it one shotted the floor takeoff". The floor model and its cleanups propose the rooms; this
lists what is still wrong with them so the chat fixes it in the same turn (and the automatic floor run fixes the one
case that needs no judgment). No model call. Flags, each with the shape ids it is about and its SF:

  duplicate_drawing  the same floor drawn twice on one sheet (a finish plan beside a floor pattern plan, AU Associates #9):
                     one copy is the takeoff, the other is withdrawn (keep: the copy holding more room tags / words)
  detached           a small group of floor shapes away from the plan (the truck dock and yard pieces on Sierra A8.1)
  outside_building   a shape with most of its area outside every building footprint the sheet's walls enclose
                     (floor_footprint; live 2026-10-20, Sierra A8.1: the dumpster pad, a 48 SF piece and the 522 SF bay
                     north of the store touch the plan's shape group, so 'detached' never saw them)
  tag_code_differs   a room tag inside a shape whose floor code is not the shape's finish (Ice Cream Shop A115: Back of Line 115,
                     T-02, inside the T-03 dining area): split it where the finish changes
  no_finish          shapes under UNASSIGNED FLOOR (informational: the documents may give no finish)
  off_wall_faces     pending floor shapes with a side that does not sit on a drawn wall face (wall_anchor.check_edges:
                     cut across a room, run inside a wall, follow a door swing or hatch); each comes with its crop for
                     get_sheet_vectors and, where a parallel face lies close beside the side, suggested_verts for
                     revise_proposal (the tracing method: every side on a wall face or across an opening on the wall line)

Everything is in page fractions of the sheet as shown (verts_norm, the index's boxes)."""
from __future__ import annotations

import os
import re
from pathlib import Path

JOIN = 0.004            # page fractions: shapes this close belong to one drawing
DUP_AREA_RATIO = 1.25   # two drawings within this area ratio may be the same floor
DUP_IOU = 0.6           # ... and are, when one laid over the other (centroids aligned) overlaps this much
DUP_ROOMS = 0.5         # ... and their rooms line up too (area-weighted best-match IoU, both ways): two floors of one building
                        # share the outline but not the rooms (Kamai bench sheet_08, 2026-10-31: a townhouse's first floor
                        # beside its second floor read as "the same floor drawn twice" and 1,697 SF of real floor was withdrawn)
DETACHED_SHARE = 0.10   # a group under this share of the main drawing's area ...
DETACHED_GAP = 0.01     # ... and this far from it is detached
OUTSIDE_SHARE = 0.5     # a shape with more than this share of its area outside every building footprint is outside
ACTIONABLE = ("duplicate_drawing", "detached", "outside_building", "tag_code_differs", "off_wall_faces", "enclosed_gap")
# A closed space the sheet's floor shapes surround without covering (owner 2026-11-08, sandbox Set E A101: the sink
# alcove between Hallway 101, RR 1/2 and Janitor 102 had no room tag, so the traced takeoff skipped it and said nothing;
# "it would be cooler if it realized it did that and had just corrected it"). Same sizes as the floor model's gap check
# (main.GAP_*): walls up to 1.5 ft are closed; 15-400 SF is a missed alcove / closet / vestibule, not a slab void.
GAP_CLOSE_FT, GAP_MIN_SF, GAP_MAX_SF, GAP_LIST_MAX = 0.75, 15.0, 400.0, 6
NO_FLOOR_WORDS = re.compile(r"\b(?:CHASE|SHAFT|ELEV(?:ATOR)?|OPEN\s+TO\s+BELOW|VOID)\b", re.I)
WALL_FACE_REVIEW = os.environ.get("OTP_WALL_FACE_REVIEW", "1") == "1"
WALL_FACE_SHAPES_MAX = 8    # shapes listed in one off_wall_faces flag (the rest counted): a tool result stays readable
CROP_PAD = 0.01             # page fractions around a shape for its get_sheet_vectors crop


def _norm(v) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(v or "").upper())


def _poly(s):
    from shapely.geometry import Polygon
    try:
        g = Polygon(s.get("verts_norm") or [], s.get("verts_norm_holes") or None).buffer(0)
    except (TypeError, ValueError):
        return None
    return None if g.is_empty else g


def drawings(shapes: list[dict]) -> list[dict]:
    """Floor shapes grouped into drawings (shapes within JOIN of each other): [{ids, geom, area}], largest first."""
    from shapely.ops import unary_union
    geo = {s["id"]: g for s in shapes if (g := _poly(s)) is not None}
    if not geo:
        return []
    merged = unary_union([g.buffer(JOIN) for g in geo.values()])
    parts = list(getattr(merged, "geoms", [merged]))
    out = []
    for part in parts:
        ids = [sid for sid, g in geo.items() if part.intersects(g)]
        if ids:
            union = unary_union([geo[i] for i in ids])
            out.append({"ids": ids, "geom": union, "area": union.area})
    return sorted(out, key=lambda d: -d["area"])


def _same_floor(a, b) -> float:
    """IoU of two drawings laid over each other (centroids aligned)."""
    from shapely import affinity
    if not a["area"] or not b["area"] or max(a["area"], b["area"]) > DUP_AREA_RATIO * min(a["area"], b["area"]):
        return 0.0
    ca, cb = a["geom"].centroid, b["geom"].centroid
    moved = affinity.translate(b["geom"], ca.x - cb.x, ca.y - cb.y)
    inter = a["geom"].intersection(moved).area
    union = a["geom"].union(moved).area
    return inter / union if union else 0.0


def _same_rooms(a, b, geo: dict) -> float:
    """How well two drawings' rooms line up when laid over each other (centroids aligned): for each room, the best IoU with
    a room of the other drawing, area-weighted, the lower of the two directions. 1.0 = the same rooms in the same places."""
    from shapely import affinity
    ca, cb = a["geom"].centroid, b["geom"].centroid
    ra = [geo[i] for i in a["ids"] if geo.get(i) is not None]
    rb = [affinity.translate(geo[i], ca.x - cb.x, ca.y - cb.y) for i in b["ids"] if geo.get(i) is not None]

    def one_way(xs, ys):
        tot = sum(x.area for x in xs)
        if not tot or not ys:
            return 0.0
        got = 0.0
        for x in xs:
            best = 0.0
            for y in ys:
                if x.intersects(y):
                    u = x.union(y).area
                    best = max(best, x.intersection(y).area / u if u else 0.0)
            got += best * x.area
        return got / tot
    return min(one_way(ra, rb), one_way(rb, ra))


def _inside_building(ids: list, shapes: list[dict], footprints) -> bool:
    """Every shape of a group lies inside a building footprint the sheet's walls enclose."""
    by_id = {s["id"]: s for s in shapes}
    try:
        return all(footprints.outside_norm(by_id[i].get("verts_norm"), by_id[i].get("verts_norm_holes")) <= OUTSIDE_SHARE
                   for i in ids if i in by_id)
    except Exception:  # noqa: BLE001 - unreadable: flag as before
        return False


CALLOUT = re.compile(r"^[A-Z]{1,4}-?\d{0,3}[A-Z]?$|^\d{1,2}$")     # a finish callout's lettering: "C", "3", "CPT-2", "T10"


def _lettering(g, words: list[dict]) -> list[str]:
    from shapely.geometry import Point
    return [str(w.get("text") or "").strip().upper() for w in words if len(w.get("bbox") or []) == 4
            and g.contains(Point((w["bbox"][0] + w["bbox"][2]) / 2, (w["bbox"][1] + w["bbox"][3]) / 2))]


def _finished_room(g, tags: list[dict], words: list[dict], inside: list) -> bool:
    """A shape outside every building footprint that the plan still finishes as a room: it holds a room tag and a finish
    callout of the kind the rooms inside the building carry (Mixed-Use A1 2026-10-20: VESTIBULE 101 with its "C 3" carpet box,
    in front of a storefront the wall pipeline does not close; the answer key has it as floor). A room tag alone is not
    enough: Sierra A8.1's EGRESS HALL 115 tag sits out in the open bay with a leader to the corridor, no callout."""
    from shapely.geometry import Point
    held = [t for t in tags if g.contains(Point(t["x"], t["y"]))]
    if not held:
        return False
    own = {str(t["tag"]).strip().upper() for t in held} | {p for t in held for p in str(t.get("name") or "").upper().split()}
    marks = {re.match(r"[A-Z]*", c).group(0) for c in _lettering(g, words) if c not in own and CALLOUT.match(c)}
    marks.discard("")
    if not marks:
        return False
    elsewhere = {re.match(r"[A-Z]*", c).group(0) for room in inside for c in _lettering(room, words) if CALLOUT.match(c)}
    return bool(marks & elsewhere)


def review(shapes: list[dict], conditions: list[dict], tags: list[dict], codes: dict, words: list[dict],
           sf_per_norm: float, unassigned_tag: str, footprints=None) -> dict:
    """{flags: [...], actionable: n}. shapes: the sheet's floor shapes; tags: [{tag, name, x, y}]; codes: room key ->
    floor code (schedule or the code printed in the room); words: [{text, bbox}] of the sheet (the keep/drop tie-break);
    sf_per_norm: square feet per unit of page-fraction area; footprints: the sheet's reliable building footprints
    (floor_footprint.Footprints) or None."""
    from shapely.geometry import Point
    by_cond = {c.get("id"): c for c in conditions if isinstance(c, dict)}
    finish = {s["id"]: str((by_cond.get(s.get("condition_id")) or {}).get("finish_tag") or "") for s in shapes}
    sf = lambda g: round(g.area * sf_per_norm, 1)  # noqa: E731
    flags: list[dict] = []
    groups = drawings(shapes)
    geo = {s["id"]: _poly(s) for s in shapes}
    paired: set = set()
    for i, a in enumerate(groups):
        for j in range(i + 1, len(groups)):
            b = groups[j]
            if i in paired or j in paired:
                continue
            iou = _same_floor(a, b)
            if iou < DUP_IOU:
                continue
            rooms = _same_rooms(a, b, geo)
            if rooms < DUP_ROOMS:          # same outline, different rooms: two floors of one building, both real floor
                continue

            def weight(d):
                n_tags = sum(1 for t in tags if d["geom"].contains(Point(t["x"], t["y"])))
                n_words = sum(1 for w in words if len(w.get("bbox") or []) == 4 and d["geom"].contains(
                    Point((w["bbox"][0] + w["bbox"][2]) / 2, (w["bbox"][1] + w["bbox"][3]) / 2)))
                return n_tags, n_words
            wa, wb = weight(a), weight(b)
            keep, drop = (a, b) if wa >= wb else (b, a)
            flags.append({"kind": "duplicate_drawing", "shape_ids": drop["ids"], "keep_shape_ids": keep["ids"],
                          "sf": sf(drop["geom"]), "iou": round(iou, 2), "rooms": round(rooms, 2),
                          "clear": max(wa, wb) > min(wa, wb) and (max(wa[0], wb[0]) >= 2 * max(1, min(wa[0], wb[0]))
                                                                   or max(wa[1], wb[1]) >= 2 * max(1, min(wa[1], wb[1]))),
                          "why": f"the same floor is drawn twice on this sheet ({round(iou * 100)}% the same outline): keep "
                                 f"the drawing with the room tags and finish callouts, withdraw the other copy "
                                 f"({len(drop['ids'])} shape(s), {sf(drop['geom'])} SF) with reason"})
            paired.update({i, j})
    dup_ids = {sid for f in flags for sid in f["shape_ids"] + f["keep_shape_ids"]}
    if groups:
        main = groups[0]
        for d in groups[1:]:
            if set(d["ids"]) & dup_ids or d["area"] >= DETACHED_SHARE * main["area"]:
                continue
            if footprints is not None and _inside_building(d["ids"], shapes, footprints):
                continue      # a room inside the building's walls (live 2026-10-20, Retail Store: the toilet inside the store
                              # room, whose floor was withdrawn as existing) is not a dock or a yard
            if d["geom"].distance(main["geom"]) > DETACHED_GAP:
                flags.append({"kind": "detached", "shape_ids": d["ids"], "sf": sf(d["geom"]),
                              "why": "floor shapes away from the plan (a truck dock, yard, site or a legend swatch?): look "
                                     "at them; withdraw them with reason if they are not floor inside the building"})
    if footprints is not None:
        seen = {sid for f in flags for sid in f["shape_ids"]}
        out = [(s["id"], g) for s in shapes if s["id"] not in seen and (g := _poly(s)) is not None
               and footprints.outside_norm(s.get("verts_norm"), s.get("verts_norm_holes")) > OUTSIDE_SHARE]
        if out:
            inside = [g for s in shapes if (g := _poly(s)) is not None
                      and footprints.outside_norm(s.get("verts_norm"), s.get("verts_norm_holes")) <= OUTSIDE_SHARE]
            out = [(sid, g) for sid, g in out if not _finished_room(g, tags, words, inside)]
        if out:
            flags.append({"kind": "outside_building", "shape_ids": [sid for sid, _g in out],
                          "sf": round(sum(sf(g) for _sid, g in out), 1),
                          "why": "floor shapes mostly outside the building: no exterior wall encloses them (a yard, a dock "
                                 "apron, a pad, a bay the plan leaves open); look at them and withdraw them with reason "
                                 "if they are not floor inside the building"})
    for s in shapes:
        g = _poly(s)
        if g is None or _norm(finish[s["id"]]) == _norm(unassigned_tag):
            continue
        for t in tags:
            code = codes.get(str(t["tag"]).strip().upper())
            if code and g.contains(Point(t["x"], t["y"])) and _norm(code) not in {_norm(p) for p in re.split(r"\s*/\s*", finish[s["id"]])} \
                    and _norm(finish[s["id"]]) not in {_norm(p) for p in re.split(r"\s*/\s*", code)}:
                flags.append({"kind": "tag_code_differs", "shape_ids": [s["id"]], "tag": t["tag"], "code": code,
                              "shape_finish": finish[s["id"]], "sf": sf(g),
                              "why": f"room {t['tag']} inside this {finish[s['id']]} shape is {code}: cut it out along "
                                     f"the line where the finish changes and propose it under {code}"})
    dropped = {sid for f in flags if f["kind"] == "duplicate_drawing" for sid in f["shape_ids"]}
    nf = [s for s in shapes if _norm(finish[s["id"]]) == _norm(unassigned_tag) and s["id"] not in dropped]
    if nf:
        flags.append({"kind": "no_finish", "shape_ids": [s["id"] for s in nf],
                      "sf": round(sum(sf(g) for s in nf if (g := _poly(s)) is not None), 1),
                      "why": "no finish given for these shapes: carried as UNASSIGNED FLOOR with a Decision; say so"})
    totals: dict = {}
    pencil = 0.0
    for s in shapes:
        g = _poly(s)
        if g is not None and s["id"] not in dropped:
            totals[finish[s["id"]] or "?"] = round(totals.get(finish[s["id"]] or "?", 0.0) + sf(g), 1)
            if (s.get("origin") or {}).get("reviewed") is False:
                pencil += sf(g)
    # pencil_sf: the part of the totals still awaiting Accept (audit 2026-10-22: one total for "pencil and accepted"
    # read as accepted; replies called the same rooms both)
    return {"flags": flags, "actionable": sum(1 for f in flags if f["kind"] in ACTIONABLE), "totals": totals,
            "pencil_sf": round(pencil, 1)}


def sheet_review(project_dir: Path, sheet_id: str, ann: dict, upp: float, unassigned_tag: str) -> dict:
    """review() for one sheet of a project: its floor shapes (pencil and ink), the index's room tags, the floor codes
    that are certain (the schedule row, or a tag stack read in the order the sheet's own key gives; never the code
    nearest a tag, which can be a wall tile: Ice Cream Shop A115, room 115's stack reads ceiling / T-01 wall / T-02 floor), the
    page's words, and its scale."""
    import floor_model_check
    import sheet_image
    shapes = [s for s in ann.get("shapes") or [] if s.get("sheet_id") == sheet_id
              and (s.get("measure_role") or "floor_area") == "floor_area" and len(s.get("verts_norm") or []) >= 3]
    if not shapes:
        return {"flags": [], "actionable": 0, "totals": {}}
    index = floor_model_check.sheet_index(project_dir, sheet_id)
    tags, _tables, schedule = index or ([], [], {})
    codes = {k: v.get("floor") for k, v in schedule.items() if v.get("floor")}
    words = floor_model_check.native_words(project_dir / "source", sheet_id)
    try:
        for k, v in floor_model_check.stacked_tag_codes(words, tags, schedule).items():
            if v.get("floor") and k not in codes:
                codes[k] = v["floor"]
    except Exception:   # noqa: BLE001 - the stacked codes are an extra; the schedule's stand without them
        pass
    try:
        w, h, _rot = sheet_image.sheet_page_pt(project_dir / "source", sheet_id)
        sf_per_norm = (w * 2.0 * upp) * (h * 2.0 * upp)
    except (FileNotFoundError, IndexError, ValueError):
        sf_per_norm = 0.0
    try:    # the building's footprint from the sheet's walls; None (no flag) when it cannot be read reliably
        import floor_footprint
        footprints = floor_footprint.sheet_footprints(project_dir / "source", sheet_id, 2.0 * upp,
                                                      [s["verts_norm"] for s in shapes], words) if upp else None
    except Exception:   # noqa: BLE001 - one flag less, never a failed review
        footprints = None
    out = review(shapes, ann.get("conditions") or [], tags, codes, words, sf_per_norm, unassigned_tag, footprints)
    flag = wall_face_flag(project_dir / "source", sheet_id, shapes, upp, sf_per_norm,
                          skip={sid for f in out["flags"] if f["kind"] in REVIEW_DROPS for sid in f["shape_ids"]})
    if flag:
        out["flags"].append(flag)
        out["actionable"] += 1
    try:
        gap = enclosed_gap_flag(shapes, ann.get("conditions") or [], w * 2.0 * upp, h * 2.0 * upp, words,
                                skip={sid for f in out["flags"] if f["kind"] in REVIEW_DROPS for sid in f["shape_ids"]}) \
            if upp and sf_per_norm else None
    except Exception:   # noqa: BLE001 - one flag less, never a failed review
        gap = None
    if gap:
        out["flags"].append(gap)
        out["actionable"] += 1
    return out


def enclosed_gap_flag(shapes: list[dict], conditions: list[dict], fx: float, fy: float, words: list[dict],
                      skip: set = frozenset()) -> dict | None:
    """The enclosed_gap flag: each closed space (GAP_MIN_SF..GAP_MAX_SF) that the sheet's floor shapes surround once
    walls up to 2 x GAP_CLOSE_FT are closed, with a point on its floor, its SF (between the room outlines, walls
    included) and the finish of the room sharing its longest side; None when there is none. fx, fy: feet per page fraction across and down. A space whose own words name a chase,
    shaft, elevator or void is left out (no floor goes there)."""
    from shapely import affinity
    from shapely.geometry import Point, Polygon
    from shapely.ops import unary_union
    by_cond = {c.get("id"): c for c in conditions if isinstance(c, dict)}
    rooms = []
    for s in shapes:
        g = _poly(s)
        if g is None or s.get("id") in skip:
            continue
        rooms.append((affinity.scale(g, fx, fy, origin=(0, 0)), s.get("condition_id")))
    if len(rooms) < 2:
        return None
    closed = unary_union([g for g, _c in rooms]).buffer(GAP_CLOSE_FT, join_style=2).buffer(-GAP_CLOSE_FT, join_style=2)
    gaps = []
    for poly in getattr(closed, "geoms", [closed]):
        for ring in getattr(poly, "interiors", []):
            hole = Polygon(ring)
            if not GAP_MIN_SF <= hole.area <= GAP_MAX_SF:
                continue
            named = [w for w in words or [] if NO_FLOOR_WORDS.search(str(w.get("text") or "")) and len(w.get("bbox") or []) == 4
                     and hole.contains(Point((w["bbox"][0] + w["bbox"][2]) / 2 * fx, (w["bbox"][1] + w["bbox"][3]) / 2 * fy))]
            if named:
                continue
            # the finish of the room it shares the longest side with (Set E A101: the alcove opens off Hallway 101, RF-1;
            # the biggest neighbor, Conference 105, only backs onto it)
            edge = hole.exterior
            near = sorted(((edge.intersection(g.buffer(2 * GAP_CLOSE_FT)).length, c) for g, c in rooms
                           if c and g.distance(hole) <= 2 * GAP_CLOSE_FT), key=lambda t: -t[0])
            pt = hole.representative_point()
            cond = near[0][1] if near else None
            gaps.append({"at": [round(pt.x / fx, 4), round(pt.y / fy, 4)], "sf": round(hole.area, 1),
                         "beside_condition_id": cond,
                         "beside_finish": str((by_cond.get(cond) or {}).get("finish_tag") or "") if cond else ""})
    if not gaps:
        return None
    gaps.sort(key=lambda g: -g["sf"])
    return {"kind": "enclosed_gap", "shape_ids": [], "sf": round(sum(g["sf"] for g in gaps), 1),
            "gaps": gaps[:GAP_LIST_MAX],
            "why": "closed space(s) between the rooms with no floor shape (an untagged alcove, closet or vestibule)"}


REVIEW_DROPS = ("duplicate_drawing", "detached", "outside_building")   # shapes those flags withdraw need no edge fixes


def wall_face_flag(source_dir: Path, sheet_id: str, shapes: list[dict], upp: float, sf_per_norm: float,
                   skip: set = frozenset()) -> dict | None:
    """The off_wall_faces flag for the sheet's PENDING floor shapes (accepted ones are the estimator's), or None: every
    side on a wall face, a sheet placed as a picture (no lines to judge by), no scale, or the check off."""
    if not WALL_FACE_REVIEW or not upp:
        return None
    import wall_anchor
    rows, sf = [], 0.0
    for s in shapes:
        if s.get("id") in skip or (s.get("origin") or {}).get("reviewed") is not False:
            continue
        try:
            r = wall_anchor.check_edges(source_dir, sheet_id, s["verts_norm"], upp)
        except (FileNotFoundError, ValueError, IndexError, OSError):
            return None
        if r["raster"]:
            return None
        if not r["off_edges"]:
            continue
        xs, ys = [p[0] for p in s["verts_norm"]], [p[1] for p in s["verts_norm"]]
        g = _poly(s)
        sf += g.area * sf_per_norm if g is not None else 0.0
        rows.append({"shape_id": s["id"], "label": s.get("label") or "", "on_face_share": r["on_share"],
                     "off_sides": [{k: e[k] for k in ("from", "to", "length_ft", "snap_in") if k in e} for e in r["off_edges"]],
                     "crop": [round(max(0.0, min(xs) - CROP_PAD), 4), round(max(0.0, min(ys) - CROP_PAD), 4),
                              round(min(1.0, max(xs) + CROP_PAD), 4), round(min(1.0, max(ys) + CROP_PAD), 4)],
                     **({"suggested_verts": r["suggested_verts"]} if r.get("suggested_verts") else {})})
    if not rows:
        return None
    rows.sort(key=lambda x: x["on_face_share"] if x["on_face_share"] is not None else 1.0)
    return {"kind": "off_wall_faces", "shape_ids": [x["shape_id"] for x in rows], "sf": round(sf, 1),
            "shapes": rows[:WALL_FACE_SHAPES_MAX], "more": max(0, len(rows) - WALL_FACE_SHAPES_MAX),
            "why": ("these pencil floor shapes have sides that do not sit on a drawn wall face (across the room, inside "
                    "a wall, along a door swing or hatch). For each: where suggested_verts is given, check it and "
                    "revise_proposal the shape to it; otherwise get_sheet_vectors on its crop (min_width_pt 0.5) and "
                    "revise_proposal the off sides onto the inner wall faces (a door or cased opening is crossed on the "
                    "wall line; a side across a wide opening or an open-plan split with no drawn line stays as is). Then one "
                    "get_sheet_image overlay on the crop to confirm")}
