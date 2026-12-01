"""Shapes counted by their tags (2026-10-22).

Bank E-201 (2026-10-22 trial): "Fixtures drawn as plain rectangles are not counted: ~20 L-500 strips and ~14
L-2 (20W) squares." USDA ARS E-201 the same: every "C4"-tagged fixture is a plain rectangle (type C, circuit 4).
A plain rectangle is every wall stub, door jamb and casework end on a plan, so its legend glyph can never be swept as
a shape (electrical_symbols.plain_rectangle). What identifies a fixture is the TAG drawn beside it. This module:

1. finds the CLOSED rectangles of the sheet's linework — each side's strokes start and end at the corners, so a wall's
   long line is never a side;
2. pairs each with the fixture tag beside it (a short mark like "C4", "L-500", "L-2(20W)" outside the rectangle within
   a few text heights; text INSIDE a box is a room or equipment label, never a tag);
3. groups rectangles by size (either orientation) and keeps a size that at least MIN_TAGGED tags label — a fixture
   type learned from its own tagged instances;
4. counts every rectangle of a kept size: the tagged ones, and untagged ones in the same run (a row of strips carries
   one tag), each disclosed as tagged or "same size, in a run with tagged ones".

Pure geometry over the PDF's own vectors and text; no model.
"""
from __future__ import annotations

import math
import re

TAG = re.compile(r"^[A-Z]{1,3}[-.]?\d{0,4}[A-Z]{0,3}(\(\s*[\w.]+\s*\))?$")
NOT_TAG = re.compile(r"^(?:N|S|E|W|UP|DN|TYP|EX|EXIST|NEW|NIC|NTS|CL|RM|NO|AND|THE|OF|TO)$")
# device and control abbreviations written beside boxes on lighting plans: never a fixture type (used when the set has
# no fixture schedule to say which marks are fixtures)
DEVICE_ABBR = re.compile(r"^(?:OS|VS|PS|DS|LVD|LVB|LV\d*|VSD|PE|PC|J|JB|TV|WP|GFI|GFCI|IG|SD|HD|TS|T|M|EM|NL|LC|RP|CP|DT|"
                         r"FA|FACP|TC|TTB|DP|MCC|ATS|VFD)$")
LOWER_WORD = re.compile(r"[a-z]{1,3}")
MIN_TAGGED = 3              # tagged instances that establish a fixture size
SIZE_TOL = 0.06             # sizes within this share (or 1.5 px) are one size
CORNER_TOL = 1.6            # px: a side ends at its corner within this
RUN_GAP = 3.0               # an untagged rectangle joins a run within this many of its own long side of a tagged one
TAG_REACH = 3.0             # a tag is beside a rectangle within this many text heights of its edge


def _np():
    import numpy as np
    return np


def rectangles(segs, min_side: float = 4.0, max_side: float = 900.0) -> list[tuple[float, float, float, float]]:
    """Closed axis-aligned rectangles (x0, y0, x1, y1) in the segments' frame. A side may be several end-to-end
    strokes, but none may run past a corner: the long line of a wall or a row of fixtures sharing one top edge is
    not a side."""
    np = _np()
    s = np.asarray(segs, dtype=np.float64).reshape(-1, 4)
    if not len(s):
        return []
    hor = np.abs(s[:, 1] - s[:, 3]) <= 0.5
    ver = np.abs(s[:, 0] - s[:, 2]) <= 0.5
    H = [(min(a[0], a[2]), max(a[0], a[2]), (a[1] + a[3]) / 2) for a in s[hor]]
    V = [(min(a[1], a[3]), max(a[1], a[3]), (a[0] + a[2]) / 2) for a in s[ver]]
    hruns, vruns = _runs(H), _runs(V)
    # vertical runs indexed by (x, y0, y1) cells
    vidx: dict = {}
    for (y0, y1, x) in vruns:
        vidx.setdefault((round(x / 2), round(y0 / 2), round(y1 / 2)), []).append((y0, y1, x))

    def vside(x, ya, yb):
        for dx in (-1, 0, 1):
            for d0 in (-1, 0, 1):
                for d1 in (-1, 0, 1):
                    for (y0, y1, xx) in vidx.get((round(x / 2) + dx, round(ya / 2) + d0, round(yb / 2) + d1), ()):
                        if abs(xx - x) <= CORNER_TOL and abs(y0 - ya) <= CORNER_TOL and abs(y1 - yb) <= CORNER_TOL:
                            return True
        return False

    by_span: dict = {}
    for (x0, x1, y) in hruns:
        if min_side <= x1 - x0 <= max_side:
            by_span.setdefault((round(x0 / 2), round(x1 / 2)), []).append((x0, x1, y))
    out = []
    seen = set()
    for key, tops in by_span.items():
        cands = []
        for dx0 in (-1, 0, 1):
            for dx1 in (-1, 0, 1):
                cands += by_span.get((key[0] + dx0, key[1] + dx1), [])
        for (x0, x1, ya) in tops:
            for (u0, u1, yb) in cands:
                if yb <= ya + min_side or yb - ya > max_side or abs(u0 - x0) > CORNER_TOL or abs(u1 - x1) > CORNER_TOL:
                    continue
                if vside(x0, ya, yb) and vside(x1, ya, yb):
                    r = (round(x0, 1), round(ya, 1), round(x1, 1), round(yb, 1))
                    if r not in seen:
                        seen.add(r)
                        out.append(r)
    # a rectangle split by an inner line (a fixture with a lamp line) also yields its halves: keep rectangles not
    # tiled exactly by two others; and of a double outline keep the outer one
    return _outermost(out)


def _runs(items: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    """Collinear strokes joined END TO END (a side drawn as several pieces), never across a corner where another
    stroke starts: (a0, a1, c) = extent along the line and the line's coordinate."""
    lines: dict = {}
    for a0, a1, c in items:
        lines.setdefault(round(c * 2) / 2, []).append((a0, a1, c))
    out = []
    for _k, lst in lines.items():
        lst.sort()
        cur = list(lst[0])
        for a0, a1, c in lst[1:]:
            if abs(a0 - cur[1]) <= 0.5 and abs(c - cur[2]) <= 0.5:
                cur[1] = max(cur[1], a1)
            else:
                out.append(tuple(cur))
                cur = [a0, a1, c]
            # every stroke is also a run of its own: a side shared by two abutting rectangles is a run per rectangle
            out.append((a0, a1, c))
        out.append(tuple(cur))
    return list(dict.fromkeys(out))


def _outermost(rects):
    keep = []
    for r in rects:
        inner = any(o != r and o[0] - 3 <= r[0] and o[1] - 3 <= r[1] and r[2] <= o[2] + 3 and r[3] <= o[3] + 3
                    and (o[2] - o[0]) - (r[2] - r[0]) <= 6 and (o[3] - o[1]) - (r[3] - r[1]) <= 6 for o in rects)
        if not inner:
            keep.append(r)
    return keep


def _size_key(w: float, h: float) -> tuple[float, float]:
    return (min(w, h), max(w, h))


def _same_size(a, b) -> bool:
    return all(abs(x - y) <= max(1.5, SIZE_TOL * max(x, y)) for x, y in zip(a, b))


def family(tag: str) -> str:
    """A tag's family: digit runs as '#' ("C4" and "C12" are one family, "C4E" another; "L-500" -> "L-#")."""
    return re.sub(r"\d+", "#", tag.upper())


# what may follow a schedule mark in its tag: a circuit number of one or two digits with an optional letter after it
# ("C4", "C4E", "A-12"), an emergency "E" alone, a wattage in brackets. NOT a third digit (Office Building E202A: room numbers
# "A217", "A202" read as fixture A) and NOT a bare letter ("AP", the wireless access point's lettering, read as A).
MARK_SUFFIX = re.compile(r"(?:-?\d{1,2}[A-Z]?|E)?(?:\(.*\))?")
PANEL_CIRCUIT = re.compile(r"^([A-Z0-9]{1,4})-(\d{1,3})(?:,\d{1,3})*$")


def is_mark_tag(tag: str, marks: set[str], panels: set[str] | None = None) -> bool:
    """The tag names a schedule mark: the mark itself, or the mark with a circuit number and/or an emergency suffix
    written on ("C" -> "C4", "C4E"; "L-2" -> "L-2(20W)"). A tag reading "<panel>-<circuit>" for a panel of the set
    ("A-27", "B-18" with panels A and B) is a home-run circuit label, never a fixture."""
    t = tag.upper()
    if t in marks:
        return True
    pc = PANEL_CIRCUIT.match(t)
    if pc and pc.group(1) in (panels or ()):
        return False
    return any(t.startswith(m) and MARK_SUFFIX.fullmatch(t[len(m):]) for m in marks)


def count(segs, texts: list[dict], zones: list | None = None, min_tagged: int = MIN_TAGGED,
          marks: set[str] | None = None, panels: set[str] | None = None) -> dict:
    """Tagged-rectangle counts on one sheet. segs: canvas px; texts: [{text, x0, y0, x1, y1}] canvas px; zones: canvas
    px rects [x0, y0, x1, y1] to skip (legend, schedules). -> {types: [{size, tags, families, count, tagged, members:
    [{at, tagged, tag}]}], rectangles}."""
    rects = [r for r in rectangles(segs) if not any(z[0] <= (r[0] + r[2]) / 2 <= z[2] and z[1] <= (r[1] + r[3]) / 2 <= z[3]
                                                     for z in zones or [])]
    tags = []
    for t in texts:
        if LOWER_WORD.fullmatch(str(t["text"]).strip()):
            continue                      # a switch leg "a", a circuit's sub-letter: never a fixture tag
        w = str(t["text"]).strip().upper()
        # a tag without a digit is at most three letters ("NLV"): "SHEET", "LIST" are words of a note
        if TAG.match(w) and not NOT_TAG.match(w) and not w.isdigit() and len(w) <= 10 \
                and (any(c.isdigit() for c in w) or len(w) <= 3):
            if marks and not is_mark_tag(w, marks, panels):
                continue                  # the fixture schedule says which marks are fixtures
            if not marks and DEVICE_ABBR.match(w):
                continue
            tags.append((w, t))
    # text inside a box is that box's label (a room number, an equipment name): the box is not a tagged fixture —
    # unless the fixture schedule names that text a fixture mark (Office Building E302A: every 2x2 "C" is lettered inside)
    labelled, inner = set(), {}
    tag_of = {id(t): w for w, t in tags}
    for i, r in enumerate(rects):
        for t in texts:
            cx, cy = (t["x0"] + t["x1"]) / 2, (t["y0"] + t["y1"]) / 2
            if r[0] < cx < r[2] and r[1] < cy < r[3]:
                if marks and id(t) in tag_of and i not in inner:
                    inner[i] = tag_of[id(t)]
                    continue
                labelled.add(i)
                break
    members = []
    for i, r in enumerate(rects):
        if i in labelled:
            continue
        if i in inner:
            members.append({"rect": r, "size": _size_key(r[2] - r[0], r[3] - r[1]), "tag": inner[i]})
            continue
        best = None
        for w, t in tags:
            th = max(1.0, t["y1"] - t["y0"])
            dx = max(r[0] - t["x1"], t["x0"] - r[2], 0.0)
            dy = max(r[1] - t["y1"], t["y0"] - r[3], 0.0)
            d = math.hypot(dx, dy)
            if d <= TAG_REACH * th and (best is None or d < best[0]):
                best = (d, w)
        members.append({"rect": r, "size": _size_key(r[2] - r[0], r[3] - r[1]), "tag": best[1] if best else None})
    groups: list[list[dict]] = []
    for m in members:
        g = next((g for g in groups if _same_size(g[0]["size"], m["size"])), None)
        (g.append(m) if g is not None else groups.append([m]))
    types = []
    for g in groups:
        tagged = [m for m in g if m["tag"]]
        if len(tagged) < min_tagged:
            continue
        fams: dict = {}
        for m in tagged:
            fams[family(m["tag"])] = fams.get(family(m["tag"]), 0) + 1
        top = max(fams.values())
        if top < max(min_tagged, 0.6 * len(tagged)):
            continue                      # tags of every kind: not one fixture type's marks
        # untagged members join through a chain of runs from a tagged one
        long_side = max(g[0]["size"])
        inn = {id(m) for m in tagged}
        grew = True
        while grew:
            grew = False
            for m in g:
                if id(m) in inn:
                    continue
                if any(_gap(m["rect"], o["rect"]) <= RUN_GAP * long_side for o in g if id(o) in inn):
                    inn.add(id(m))
                    grew = True
        mem = [m for m in g if id(m) in inn]
        # one size, several tag families ("C4" fixtures and "C4E" emergency ones): a type per family; an untagged
        # member takes the family of the nearest tagged one in its run
        for m in mem:
            m["family"] = family(m["tag"]) if m["tag"] else family(min(tagged, key=lambda o: _gap(m["rect"], o["rect"]))["tag"])
        for fam in sorted({m["family"] for m in mem}, key=lambda f: -fams.get(f, 0)):
            fm = [m for m in mem if m["family"] == fam]
            ft = [m for m in fm if m["tag"]]
            if len(ft) < 2:
                continue                  # a type is two or more tagged instances; a lone tag is a question
            tagc: dict = {}
            for m in ft:
                tagc[m["tag"]] = tagc.get(m["tag"], 0) + 1
            types.append({"size": [round(v, 1) for v in g[0]["size"]], "family": fam,
                          "label": max(tagc, key=tagc.get), "tags": sorted(tagc), "count": len(fm), "tagged": len(ft),
                          "members": [{"at": ((m["rect"][0] + m["rect"][2]) / 2, (m["rect"][1] + m["rect"][3]) / 2),
                                       "rect": m["rect"], "tagged": bool(m["tag"]), "tag": m["tag"]} for m in fm]})
    return {"types": types, "rectangles": len(rects)}


def _gap(a, b) -> float:
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)
