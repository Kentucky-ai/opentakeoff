"""Approximate room regions on a plan sheet from its own linework, so "which room is this callout / hatch in" is
answered by containment, not by the nearest tag.

The sheet's dark strokes (walls, partitions, door leaves and swings, casework) are rasterized; the frames printed
around tags and code stacks are left out (a stroke that lies wholly inside the padded box of printed text); what is
left white falls into connected regions. The region that holds a room's tag is that room's region.

A door drawn with its leaf and swing closes its opening; a cased opening, a pocket door or an open side does not, and
rooms joined by one share a region. So the regions are read at a few levels: the strokes as drawn, then thickened so
that gaps up to a doorway's width close. A point's room is read at the finest level whose region holds at most one
room's tag; where even the coarsest level holds several, the region only narrows the candidates.

Light strokes (hatch patterns, screened backgrounds) are not walls. A hatch drawn in the walls' own dark ink splits a
room into strips: a callout in another strip than its tag then finds no tag and stays unplaced, never guessed.

Read-only use of electrical_cache.sheet_ink / legend_index._Ink; nothing here writes a cache of its own.
"""
from __future__ import annotations

from pathlib import Path

DARK_LUM = 80               # a stroke this dark or darker bounds a region (legend_index / _stack_leaders: lum <= 80)
PX_PER_PT = 1.0             # raster resolution
TEXT_PAD_PT = 4.0           # a tag's or stack's frame is drawn within this of its printed text
MIN_REGION_PT2 = 1200.0     # a white piece smaller than this (35 x 35 pt) is a symbol, a desk, a fixture or a frame
MAX_REGION_SHARE = 0.08     # a piece over this share of the page is the outside of the building or a leak
NEAR_PT = (6.0, 15.0, 30.0, 50.0)   # a point on ink or in a small piece looks this far around, step by step
RING_TOL_PT = 2.0           # a region outline is simplified to within this (the hatch read clips the sheet to it)
HOLE_MIN_PT2 = 400.0        # furniture and fixtures smaller than this inside a region are not cut out of it
GAP_LEVELS_PT = (0.0, 16.0, 28.0)   # openings up to these widths closed, level by level (a 3 ft door at 1/8" = 27 pt)


class _Level:
    def __init__(self, labels, stats, grow_pt, s):
        self.labels, self.stats, self.grow = labels, stats, grow_pt
        h, w = labels.shape
        page = w * h
        self.valid = {}
        for i in range(1, len(stats)):
            x, y, bw, bh, area = (int(v) for v in stats[i])
            touches = x == 0 or y == 0 or x + bw >= w or y + bh >= h
            self.valid[i] = (not touches and area >= MIN_REGION_PT2 * s * s and area <= MAX_REGION_SHARE * page)
        self.keys: dict[int, set] = {}


class SheetRegions:
    """Connected white regions of one sheet at several gap levels. Coordinates in and out are normalized (0..1)."""

    def __init__(self, levels, W, H, scale):
        self.levels, self.W, self.H, self.s = levels, W, H, scale
        self.h, self.w = levels[0].labels.shape

    def _at(self, lv: _Level, x, y, within: int | None = None, strict: bool = False) -> int | None:
        """The region of ``lv`` holding the point. On a stroke, or inside a desk, counter or fixture drawn within a
        room: the valid region most of the surroundings belong to, looking a little further each step. At a coarser
        level only pixels of the point's own drawn region (``within``) count, so thickening never crosses a wall.
        ``strict`` (a leader's end): only the first step, and only when one region is there (not a wall between two,
        not a shaft or fixture drawn small)."""
        import numpy as np
        px, py = int(x * self.W * self.s), int(y * self.H * self.s)
        if not (0 <= px < self.w and 0 <= py < self.h):
            return None
        lab = int(lv.labels[py, px])
        base = self.levels[0].labels
        if lab and lv.valid.get(lab) and (within is None or int(base[py, px]) == within):
            return lab
        if lab and not lv.valid.get(lab) and int(lv.stats[lab][4]) >= MIN_REGION_PT2 * self.s * self.s:
            return None     # in the open outside or a leaked area: no room around it, never the room next door
        for near in NEAR_PT[:1] if strict else NEAR_PT:
            r = int((near + lv.grow / 2) * self.s)
            sl = (slice(max(0, py - r), py + r + 1), slice(max(0, px - r), px + r + 1))
            win = lv.labels[sl]
            if within is not None:
                win = win[base[sl] == within]
            counts = np.bincount(win.ravel(), minlength=1)
            best = [(int(n), v) for v, n in enumerate(counts.tolist()) if v and n and lv.valid.get(v)]
            if strict and (len(best) != 1 or (lab and not lv.valid.get(lab))):
                return None
            if best:
                return max(best)[1]
        return None

    def _chain(self, x, y, strict=False):
        """[(level, region)] for the point, finest first, each nested in the drawn (level 0) region. A drawn region too
        large to be a room (rooms and corridors run together through cased openings) is no room itself, but its rooms
        may come apart once the openings are closed."""
        l0 = self._at(self.levels[0], x, y, strict=strict)
        out = [(0, l0)] if l0 is not None else []
        within = l0 if l0 is not None else self._leak(x, y)
        if within is None:
            return []
        for i, lv in enumerate(self.levels[1:], 1):
            lab = self._at(lv, x, y, within=within, strict=strict)
            if lab is None:
                if out:
                    break
                continue
            out.append((i, lab))
        return out

    def _leak(self, x, y) -> int | None:
        """The drawn region under the point when it is too large to be a room but closed (not the sheet's outside)."""
        lv = self.levels[0]
        px, py = int(x * self.W * self.s), int(y * self.H * self.s)
        if not (0 <= px < self.w and 0 <= py < self.h):
            return None
        lab = int(lv.labels[py, px])
        if not lab:         # on a stroke (a leader's own end): the white around it
            import numpy as np
            r = int(NEAR_PT[0] * self.s)
            win = lv.labels[max(0, py - r):py + r + 1, max(0, px - r):px + r + 1].ravel()
            counts = np.bincount(win, minlength=1)
            counts[0] = 0
            lab = int(np.argmax(counts)) if counts.any() else 0
        if not lab or lv.valid.get(lab):
            return None
        bx, by, bw, bh, _ = (int(v) for v in lv.stats[lab])
        touches = bx == 0 or by == 0 or bx + bw >= self.w or by + bh >= self.h
        return None if touches or int(lv.stats[lab][4]) < MIN_REGION_PT2 * self.s * self.s else lab

    def set_tags(self, tags) -> None:
        """tags: [(room key, bbox_norm)]. Each level learns which rooms' tags each of its regions holds."""
        for lv in self.levels:
            lv.keys = {}
        for key, b in tags:
            for i, lab in self._chain((b[0] + b[2]) / 2, (b[1] + b[3]) / 2):
                self.levels[i].keys.setdefault(lab, set()).add(key)

    def locate(self, x, y, strict: bool = False) -> dict | None:
        """The room region holding a point: {level, region, keys (room tags in it), bbox} at the finest level whose
        region holds at most one room's tag, else the finest region (keys then name the rooms it may be in). None
        when the point is in no closed region (outside, on a legend, in the title block)."""
        chain = self._chain(x, y, strict)
        # drawn = False: the point's drawn area is too large to be a room (it runs on through openings); only closing
        # them found this region, weaker evidence than walls drawn all round
        drawn = bool(chain) and chain[0][0] == 0
        for i, lab in chain:
            keys = set(self.levels[i].keys.get(lab, set()))
            if len(keys) <= 1:
                return {"level": i, "region": lab, "keys": keys, "bbox": self.bbox(i, lab), "drawn": drawn}
        if not chain:
            return None
        i, lab = chain[0]
        return {"level": i, "region": lab, "keys": set(self.levels[i].keys.get(lab, set())), "bbox": self.bbox(i, lab),
                "drawn": drawn}

    def sealed(self, x, y, strict: bool = False) -> dict | None:
        """The point's region with every opening up to a doorway closed (the coarsest level that still holds it): the
        room a leader points into, even where a cased opening joins it to a tagged neighbour as drawn."""
        chain = self._chain(x, y, strict)
        if not chain:
            return None
        i, lab = chain[-1]
        return {"level": i, "region": lab, "keys": set(self.levels[i].keys.get(lab, set())), "bbox": self.bbox(i, lab)}

    def of_room(self, key, bbox) -> dict | None:
        """The region of a room's own tag: the finest level whose region holds no other room's tag."""
        for i, lab in self._chain((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2):
            if self.levels[i].keys.get(lab, set()) <= {key}:
                return {"level": i, "region": lab, "keys": {key}, "bbox": self.bbox(i, lab)}
        return None

    def bbox(self, level: int, lab: int) -> list[float]:
        x, y, w, h, _ = (int(v) for v in self.levels[level].stats[lab])
        return [round(x / self.s / self.W, 5), round(y / self.s / self.H, 5),
                round((x + w) / self.s / self.W, 5), round((y + h) / self.s / self.H, 5)]

    def rings(self, level: int, lab: int) -> list:
        """[exterior, *holes] of a region, normalized (furniture and fixtures inside it are holes). A region read at a
        coarser level is grown back by its level's thickening so its edges sit on the walls again."""
        import cv2
        import numpy as np
        lv = self.levels[level]
        x, y, w, h, _ = (int(v) for v in lv.stats[lab])
        g = int(lv.grow * self.s / 2)
        x0, y0 = max(0, x - g), max(0, y - g)
        x1, y1 = min(self.w, x + w + g), min(self.h, y + h + g)
        mask = (lv.labels[y0:y1, x0:x1] == lab).astype(np.uint8)
        if g:
            mask = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * g + 1, 2 * g + 1)))
            mask &= (self.levels[0].labels[y0:y1, x0:x1] > 0).astype(np.uint8)
        mask = np.pad(mask, 1)
        contours, hier = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return []

        def norm(c):
            c = cv2.approxPolyDP(c, RING_TOL_PT * self.s, True).reshape(-1, 2)
            return [[round((float(px) - 1 + x0) / self.s / self.W, 5), round((float(py) - 1 + y0) / self.s / self.H, 5)]
                    for px, py in c]
        outer = max(range(len(contours)), key=lambda i: cv2.contourArea(contours[i]) if hier[0][i][3] < 0 else -1)
        holes = [i for i in range(len(contours)) if hier[0][i][3] == outer and cv2.contourArea(contours[i]) >= HOLE_MIN_PT2 * self.s * self.s]
        return [r for r in [norm(contours[outer]), *(norm(contours[i]) for i in holes)] if len(r) >= 3]


def read_ink(project_dir, sheet):
    """The sheet's linework (legend_index._Ink over electrical_cache.sheet_ink), or None when it cannot be read."""
    try:
        import electrical_cache
        import legend_index
        source = Path(project_dir) / "source"
        if not (source / sheet.partition("#")[0]).exists():
            return None
        return legend_index._Ink(electrical_cache.sheet_ink(source, sheet))
    except Exception:   # noqa: BLE001 - linework is evidence when it reads, never a failure of the record
        return None


def build(ink, text_boxes, gaps_pt=GAP_LEVELS_PT) -> SheetRegions | None:
    """Regions of a sheet from its dark linework, the strokes inside padded text boxes (tag and stack frames) left out."""
    if ink is None or not len(ink.segs):
        return None
    import cv2
    import numpy as np
    W, H, s = float(ink.W), float(ink.H), PX_PER_PT
    w, h = int(W * s) + 1, int(H * s) + 1
    segs = ink.segs[ink.lum <= DARK_LUM] * s
    textmask = np.zeros((h, w), np.uint8)
    pad = TEXT_PAD_PT * s
    for b in text_boxes or []:
        if not (isinstance(b, (list, tuple)) and len(b) == 4):
            continue
        x0, y0 = int(max(0, b[0] * W * s - pad)), int(max(0, b[1] * H * s - pad))
        x1, y1 = int(min(w - 1, b[2] * W * s + pad)), int(min(h - 1, b[3] * H * s + pad))
        if x1 > x0 and y1 > y0:
            textmask[y0:y1 + 1, x0:x1 + 1] = 1
    if len(segs):
        inside = np.ones(len(segs), bool)
        for t in (0.0, 0.25, 0.5, 0.75, 1.0):
            px = np.clip((segs[:, 0] + t * (segs[:, 2] - segs[:, 0])).astype(int), 0, w - 1)
            py = np.clip((segs[:, 1] + t * (segs[:, 3] - segs[:, 1])).astype(int), 0, h - 1)
            inside &= textmask[py, px] == 1
        segs = segs[~inside]
    img = np.zeros((h, w), np.uint8)
    if len(segs):
        cv2.polylines(img, list(np.rint(segs).astype(np.int32).reshape(-1, 2, 2)), False, 255, 1)
    levels = []
    for gap in gaps_pt:
        r = max(1, int(round(gap * s / 2)))
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)) if gap else np.ones((3, 3), np.uint8)
        walls = cv2.dilate(img, k)
        _, labels, stats, _ = cv2.connectedComponentsWithStats((walls == 0).astype(np.uint8), connectivity=4)
        levels.append(_Level(labels, stats, float(gap), s))
    return SheetRegions(levels, W, H, s)
