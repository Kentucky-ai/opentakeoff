"""Finish groups: plans that key each area's finishes by a numbered bubble instead of a room tag or code.

Live 2026-10-20, Georgetown College Leadership Complex A-1: a FINISH GROUPS legend under the plan lists groups 1-9, each
with its own FLOORS / WALL BASE / WALLS / CEILINGS lines (4 EAST AND WEST CORRIDORS: FLOORS LUXURY VINYL FLOORING), and
numbered bubbles on the plan point into the areas with a leader ending in a dot. The floor model found 33 rooms there,
none tagged, so every one came back UNASSIGNED FLOOR and the chat assigned 3 of them by eye before the turn ran out.

Read deterministically from the sheet's own text and linework:

  legend    each FLOORS: label and the circled number to its left in the same legend cell; the floor text is the words
            after the label on its line (the first line of a wrapped entry)
  bubbles   a digit word ringed by strokes at about its own height (the circle), not a legend number; its leader is the
            chain of strokes leaving the circle (as heavy as its first stroke, a few bends at most), and it must end in a
            filled dot: a chain that ends anywhere else ran into other linework and points nowhere this reader trusts
  rooms     the floor-model room holding a leader's dot takes that group's floor; a room two different floors point into
            keeps neither (the chat sorts it out)

Page fractions of the sheet as shown, points for the stroke tests. No model call.

    legend_floors(words) -> {group: floor text}
    group_rooms(rooms: {id: polygon}, words, page vectors) -> {id: {group, floor}} | {id: {conflict: [groups]}}
"""
from __future__ import annotations

import math
import re

FLOOR_LABEL = re.compile(r"^FLOORS?:$")       # the label with its colon, never the word FLOOR in a note
NEXT_LABEL = re.compile(r":$")
RING_SECTORS = 6          # a circle: stroke ends at the ring radius in at least this many of 8 directions
JOIN_PT = 1.5             # a leader's next stroke starts this close (points) to the last one's end
MAX_HOPS = 4              # a leader is straight or bends a few times; past that the chain has run into linework
DOT_MAX_PT = 9.0          # a leader's end dot: a filled figure no larger than this (points)
DOT_REACH_PT = 4.0        # a leader ends in a dot when its far end is this close to the dot's center


def _center(w):
    b = w["bbox"]
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def _digits(words):
    return [w for w in words if len(w.get("bbox") or []) == 4 and re.fullmatch(r"[1-9]|I", str(w.get("text") or "").strip())]


def _group(word) -> int:
    t = str(word["text"]).strip()
    return 1 if t == "I" else int(t)          # a "1" set in a font that draws it as I


def legend_floors(words: list[dict]) -> dict:
    """{group number: floor text} from the legend: each FLOORS: label, the circled number nearest to its left and above
    in the same cell, the words after the label on its line."""
    out = {}
    nums = _digits(words)
    for lab in words:
        if len(lab.get("bbox") or []) != 4 or not FLOOR_LABEL.match(str(lab.get("text") or "").strip().upper()):
            continue
        lx0, ly0, lx1, ly1 = lab["bbox"]
        h = ly1 - ly0
        cands = []
        for n in nums:
            nx, ny = _center(n)
            if nx < lx0 and lx0 - nx < 25 * h and -6 * h < ly0 - ny < 10 * h:
                cands.append((math.hypot(lx0 - nx, (ly0 - ny) * 1.5), n))
        if not cands:
            continue
        g = _group(min(cands, key=lambda c: c[0])[1])
        line = sorted((w for w in words if len(w.get("bbox") or []) == 4 and w["bbox"][0] > lx1
                       and abs((w["bbox"][1] + w["bbox"][3]) / 2 - (ly0 + ly1) / 2) < 0.6 * h
                       and w["bbox"][0] - lx1 < 40 * h), key=lambda w: w["bbox"][0])
        text, prev = [], lx1
        for w in line:
            t = str(w.get("text") or "").strip()
            if NEXT_LABEL.search(t) or (text and w["bbox"][0] - prev > 4 * h):
                break
            text.append(t)
            prev = w["bbox"][2]
        floor = re.sub(r"[\s,;:.]+$", "", " ".join(text)).upper()
        if floor and g not in out:
            out[g] = floor
    return out


def filled_dots(pv: dict) -> list:
    """Centers (points) of the small filled figures on the page: the dots leaders end in."""
    flat, owner, filled = pv["segs"], pv.get("seg_drawing") or [], pv.get("drawing_filled") or {}
    W, H = pv["W"], pv["H"]
    boxes: dict = {}
    for si, k in enumerate(owner):
        if not (filled.get(k) or filled.get(str(k))):
            continue
        a, b, c, d = flat[si * 4:si * 4 + 4]
        x0, y0, x1, y1 = boxes.get(k, (math.inf, math.inf, -math.inf, -math.inf))
        boxes[k] = (min(x0, a * W, c * W), min(y0, b * H, d * H), max(x1, a * W, c * W), max(y1, b * H, d * H))
    return [((x0 + x1) / 2, (y0 + y1) / 2) for x0, y0, x1, y1 in boxes.values()
            if 0.5 <= x1 - x0 <= DOT_MAX_PT and 0.5 <= y1 - y0 <= DOT_MAX_PT]


def _ring(cx, cy, h, segs_pt) -> float | None:
    """The ring radius when strokes circle the word at about its height, else None."""
    hits: dict = {}
    for a, b, c, d in segs_pt:
        for px, py in ((a, b), (c, d)):
            r = math.hypot(px - cx, py - cy)
            if 0.6 * h <= r <= 1.6 * h:
                sector = int(((math.degrees(math.atan2(py - cy, px - cx)) + 360) % 360) // 45)
                hits.setdefault(sector, []).append(r)
    if len(hits) < RING_SECTORS:
        return None
    radii = sorted(r for rs in hits.values() for r in rs)
    return radii[len(radii) // 2]


def _follow(start, segs_pt, used, widths, width):
    """Follow a chain of strokes from start (points) to its far end, through strokes as heavy as the leader's first."""
    x, y = start
    for _ in range(MAX_HOPS):
        nxt = None
        for i, (a, b, c, d) in enumerate(segs_pt):
            if i in used or (widths is not None and abs(widths[i] - width) > 0.05):
                continue
            if math.hypot(a - x, b - y) <= JOIN_PT:
                nxt = (i, (c, d))
            elif math.hypot(c - x, d - y) <= JOIN_PT:
                nxt = (i, (a, b))
            if nxt:
                break
        if not nxt:
            break
        used.add(nxt[0])
        x, y = nxt[1]
    return x, y


def bubble_targets(words: list[dict], pv: dict, groups: dict) -> list[dict]:
    """[{group, at, target}] for each plan bubble carrying a legend group number: the dot its leader ends in (page
    fractions). Legend numbers (a FLOORS: label beside them) are not bubbles."""
    W, H = pv["W"], pv["H"]
    flat, widths = pv["segs"], pv.get("widths")
    segs_pt = [(flat[i] * W, flat[i + 1] * H, flat[i + 2] * W, flat[i + 3] * H) for i in range(0, len(flat), 4)]
    dots = filled_dots(pv)
    labels = [w for w in words if len(w.get("bbox") or []) == 4 and FLOOR_LABEL.match(str(w.get("text") or "").strip().upper())]
    out = []
    for n in _digits(words):
        g = _group(n)
        if g not in groups:
            continue
        wh = n["bbox"][3] - n["bbox"][1]
        if any(lab["bbox"][0] > n["bbox"][2] and lab["bbox"][0] - n["bbox"][2] < 25 * wh
               and abs(lab["bbox"][1] - n["bbox"][1]) < 6 * wh for lab in labels):
            continue                                            # a legend number
        nx, ny = _center(n)
        cx, cy, h = nx * W, ny * H, wh * H
        near = [s for s in segs_pt if min(math.hypot(s[0] - cx, s[1] - cy), math.hypot(s[2] - cx, s[3] - cy)) <= 2.0 * h]
        r = _ring(cx, cy, h, near)
        if r is None:
            continue
        leaving = []
        for i, (a, b, c, d) in enumerate(segs_pt):
            for (px, py), (qx, qy) in (((a, b), (c, d)), ((c, d), (a, b))):
                if abs(math.hypot(px - cx, py - cy) - r) <= 0.25 * r and math.hypot(qx - cx, qy - cy) > 1.4 * r:
                    leaving.append((math.hypot(qx - px, qy - py), i, (qx, qy)))
        for _L, i, end in sorted(leaving, reverse=True):
            tx, ty = _follow(end, segs_pt, {i}, widths, widths[i] if widths is not None else None)
            dot = min(dots, key=lambda p: math.hypot(p[0] - tx, p[1] - ty), default=None)
            if dot is not None and math.hypot(dot[0] - tx, dot[1] - ty) <= DOT_REACH_PT:
                out.append({"group": g, "at": (nx, ny), "target": (dot[0] / W, dot[1] / H)})
                break
    return out


def group_rooms(rooms: dict, words: list[dict], pv: dict) -> dict:
    """{room id: {group, floor}} for the rooms a finish group's bubble points into; {room id: {conflict: [groups]}} when
    bubbles of different floors point into one room. ``pv``: the page vectors (sheet_image._page_vectors)."""
    from shapely.geometry import Point
    groups = legend_floors(words)
    if not groups:
        return {}
    hits: dict = {}
    for b in bubble_targets(words, pv, groups):
        p = Point(*b["target"])
        for rid, g in rooms.items():
            if g.contains(p) or g.distance(p) < 1e-4:
                hits.setdefault(rid, set()).add(b["group"])
                break
    out = {}
    for rid, gs in hits.items():
        floors = {groups[g] for g in gs}
        out[rid] = {"group": min(gs), "floor": floors.pop()} if len(floors) == 1 else {"conflict": sorted(gs)}
    return out
