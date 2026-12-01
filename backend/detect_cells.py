"""Take off a whole condition from the sheet's own labels, with the wall tracer.

`detect_rooms` already does the right thing about SEEDS: room labels sit inside
their rooms, so the plan tells you where to click and nobody has to convert a
dimension string into a page fraction. (That conversion is what put the agent's
seed on a wall line — dimensions are measured from a datum on the drawing, not
from the corner of the sheet.) What it could not do is run the wall tracers, and
it did not know what had already been taken off.

This drive fixes both:

  seeds     the label's own centre, then a short LADDER outward — a room number
            sits in a bubble as often as not, and a seed inside the bubble
            traces the bubble.
  engine    "cells" (wall-following polygon) or "boxes" (wall-face rectangle),
            not the raster flood.
  dedupe    a seed already inside a committed ring is not proposed again. This
            is the difference between a second pass that finishes the sheet and
            one that quietly doubles the bid.

Every ring comes back PENCIL. Nothing here writes ink.
"""
from __future__ import annotations

import re

# A room NUMBER, when nothing was asked for by name: "003", "139A", "1204".
# Deliberately numeric — the looser form that allowed a letter prefix pulled in
# every finish tag on the sheet (WB-1, MT-1, RF-1), and a finish tag names a
# MATERIAL, not a room, so seeding one traces whatever it happens to sit on.
# Tags are still reachable: ask for them by name and `wanted` matches them,
# which is what "take off the LVT-1 rooms" does.
ROOM_RE = re.compile(r"^\d{2,4}[A-Z]?$", re.I)

# Seed ladder, in feet from the label's centre. The centre first (it is right
# most of the time), then below — a room number is usually printed above its
# finish tag, and below the pair is open floor — then the sides.
LADDER_FT = [(0.0, 0.0), (0.0, 2.5), (0.0, 5.0), (0.0, -2.5),
             (2.5, 0.0), (-2.5, 0.0), (4.0, 4.0), (-4.0, 4.0)]

MIN_AREA_SF = 5.0


def _poly_area_norm(v):
    a = 0.0
    n = len(v)
    for i in range(n):
        x1, y1 = v[i]
        x2, y2 = v[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return abs(a) / 2.0


def _inside(v, x, y):
    hit = False
    n = len(v)
    for i in range(n):
        x1, y1 = v[i]
        x2, y2 = v[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xi = x1 + (x2 - x1) * (y - y1) / (y2 - y1)
            if x < xi:
                hit = not hit
    return hit


def committed_region(shapes, sheet_id, pad=0.12):
    """The bbox of the rings already committed on this sheet, padded.

    A sheet is often several drawings — an equipment plan above a finish plan,
    an enlarged detail beside both — and every one of them carries room
    numbers. Seeding all of them puts rooms on the wrong drawing, which is
    a known failure on multi-drawing sheets. The estimator's own ink says
    which drawing they are working in, so when they have committed anything on the
    sheet, that is the region."""
    xs, ys = [], []
    for sh in shapes or []:
        if sh.get("sheet_id") != sheet_id or sh.get("measure_role") != "floor_area":
            continue
        if (sh.get("origin") or {}).get("reviewed") is False:
            continue                      # pencil is not a decision about where to work
        for x, y in sh.get("verts_norm") or []:
            xs.append(x)
            ys.append(y)
    if len(xs) < 3:
        return None
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    return (max(0.0, min(xs) - w * pad), max(0.0, min(ys) - h * pad),
            min(1.0, max(xs) + w * pad), min(1.0, max(ys) + h * pad))


def label_seeds(lines, wanted=None, region=None):
    """[(room, x_norm, y_norm)] — one per room-number label on the sheet.

    `wanted` filters by room number, and matches a label that CONTAINS the
    request as well as one that equals it, so "C-1" finds "C-1A" and asking for
    a finish tag finds the rooms carrying it."""
    want = [w.strip().upper() for w in (wanted or []) if w and w.strip()]
    out = []
    for ln in lines:
        txt = (ln.get("text") or ln.get("str") or "").strip()
        if not txt:
            continue
        bbox = ln.get("bbox") or ln.get("rect")
        if not bbox or len(bbox) < 4:
            continue
        x = (float(bbox[0]) + float(bbox[2])) / 2.0
        y = (float(bbox[1]) + float(bbox[3])) / 2.0
        if region and not (region[0] <= x <= region[2] and region[1] <= y <= region[3]):
            continue
        up = txt.upper()
        if want:
            if not any(w == up or w in up for w in want):
                continue
        elif not ROOM_RE.match(txt):
            continue
        out.append((txt, x, y))
    return out


def _bbox(v):
    xs = [p[0] for p in v]
    ys = [p[1] for p in v]
    return (min(xs), min(ys), max(xs), max(ys))


def _overlap_frac(a, b):
    """Intersection over the SMALLER bbox — two rings for one room overlap
    almost entirely even when their outlines differ."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    if ix <= 0 or iy <= 0:
        return 0.0
    inter = ix * iy
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return inter / small if small > 0 else 0.0


def escaped_region(ring, region, slack=0.06):
    """True when the traced ring leaves the drawing it was seeded in.

    The region confines SEEDS; nothing stopped the flood itself from running out
    of the finish plan and up into the equipment plan above it. A ring that
    leaves by more than a little did not find this room — it found a way out.
    Also catches a ring off the page entirely (one traced to y = -0.30)."""
    x0, y0, x1, y1 = _bbox(ring)
    if x0 < -1e-6 or y0 < -1e-6 or x1 > 1 + 1e-6 or y1 > 1 + 1e-6:
        return True
    if not region:
        return False
    w = max(1e-6, region[2] - region[0])
    h = max(1e-6, region[3] - region[1])
    return (x0 < region[0] - slack * w or y0 < region[1] - slack * h
            or x1 > region[2] + slack * w or y1 > region[3] + slack * h)


def already_taken(shapes, sheet_id, x, y):
    """The label of a committed ring this point already sits in, or None."""
    for s in shapes or []:
        if s.get("sheet_id") != sheet_id or s.get("measure_role") != "floor_area":
            continue
        v = s.get("verts_norm") or []
        if len(v) >= 3 and _inside(v, x, y):
            return s.get("label") or s.get("id")
    return None


def drive(*, lines, shapes, sheet_id, trace, page_ft, upp,
          wanted=None, engine="cells", max_rooms=10, min_area_sf=MIN_AREA_SF,
          skip_taken=True, region=None,on_progress=None):
    """Label seeds → traced rings, deduped. `trace(seed) -> engine result dict`.

    Returns (rooms, report). Rings are returned in label order; a label whose
    ladder never produced a clean ring is reported, never guessed at.
    """
    fx, fy = page_ft
    seeds = label_seeds(lines, wanted, region)
    rooms, taken, refused, dupes = [], [], [], []
    remaining = []
    for index,(room, x, y) in enumerate(seeds):
        if on_progress:on_progress(rooms,index,len(seeds))
        if len(rooms) >= max_rooms:
            remaining.append(room)
            continue
        if skip_taken:
            owner = already_taken(shapes, sheet_id, x, y)
            if owner is not None:
                taken.append({"room": room, "already": owner})
                continue
        got = None
        for dx, dy in LADDER_FT:
            sx = x + (dx / fx if fx else 0.0)
            sy = y + (dy / fy if fy else 0.0)
            if not (0.0 <= sx <= 1.0 and 0.0 <= sy <= 1.0):
                continue
            res = trace([sx, sy])
            v = res.get("verts_norm") or []
            if len(v) < 3:
                continue
            if escaped_region(v, region):
                continue                        # left the drawing — not this room
            if upp:
                sf = _poly_area_norm(v) * (fx * fy)
                if sf < min_area_sf:            # the bubble, or a jamb notch
                    continue
                per = 0.0
                for k in range(len(v)):
                    ax, ay = v[k]
                    bx, by = v[(k + 1) % len(v)]
                    per += ((abs(bx - ax) * fx) ** 2 + (abs(by - ay) * fy) ** 2) ** 0.5
                got = {"room": room, "verts_norm": v, "area_sf": round(sf, 1),
                       "perimeter_lf": round(per, 1),
                       "seed_norm": [sx, sy], "engine": engine}
            else:
                got = {"room": room, "verts_norm": v, "seed_norm": [sx, sy], "engine": engine}
            # the fills tier names what it could not see a wall behind (base openings,
            # split questions) and the islands to cut out — carry them, verbatim
            for k in ("open_edges", "open_lf", "doors_crossed", "holes_norm"):
                if k in res:
                    got[k] = res[k]
            break
        if got is None:
            refused.append(room)
            continue
        # two labels inside one space (a room number and its finish tag) trace
        # the same ring — keep the first, report the second. Seed-inside-ring
        # alone was not enough: the ladder can walk a second seed clear of the
        # first ring and still trace the same space, which is how the canvas
        # ended up with rings stacked on rings.
        gb = _bbox(got["verts_norm"])
        clash = next((r for r in rooms
                      if _inside(r["verts_norm"], got["seed_norm"][0], got["seed_norm"][1])
                      or _overlap_frac(gb, _bbox(r["verts_norm"])) >= 0.5), None)
        if clash is not None:
            dupes.append({"room": room, "same_ring_as": clash["room"]})
            continue
        rooms.append(got)
    report = {"labels": len(seeds), "traced": len(rooms)}
    if region:
        report["region"] = [round(v, 4) for v in region]
    if taken:
        report["already_taken_off"] = taken
    if refused:
        report["no_clean_ring"] = refused
    if dupes:
        report["same_ring"] = dupes
    if remaining:
        report["remaining"] = remaining
    return rooms, report
