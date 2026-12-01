"""A sheet's words, its text lines, and the largest text-free rectangle inside a room: the plan readers' shared helpers
(hatch_match's hatch read, the interior-elevation readers, the plan-callout and elevation-room steps in main.py).

The words are the Plan Indexer's (served_reading): nothing here reads what a plan says on its own.
"""
from __future__ import annotations

from pathlib import Path

MAX_WINDOW_PT = 240.0         # a huge merged room is read through a window this big
MIN_RECT_PT = 8.0


def sheet_words(src: Path, sheet_id: str) -> tuple[list, float, float]:
    """([(x0, y0, x1, y1, text, block, line)] in page points of the VISUAL (rotated) page, W, H), SHX labels included:
    the Plan Indexer's page-text sheet_words."""
    import served_reading
    from canvas_export import _parse_key
    fname, page_no = _parse_key(sheet_id)
    return served_reading.sheet_words(Path(src) / Path(fname).name, page_no)


def lines(words: list) -> list[dict]:
    grouped: dict = {}
    for x0, y0, x1, y1, t, blk, ln in words:
        grouped.setdefault((blk, ln), []).append((x0, y0, x1, y1, t))
    out = []
    for ws in grouped.values():
        ws.sort()
        out.append({"text": " ".join(w[4] for w in ws), "x0": min(w[0] for w in ws), "y0": min(w[1] for w in ws),
                    "x1": max(w[2] for w in ws), "y1": max(w[3] for w in ws), "first": ws[0]})
    return out


def tight_rect(rings: list, words: list, W: float, H: float, step_pt: float = 3.0):
    """(x0, y0, x1, y1) page points: the largest axis-aligned rectangle inside the room (rings = [exterior, *holes] in page
    fractions) that touches no word, shrunk 4 % each side and capped at MAX_WINDOW_PT around its centre; None when none >= 8 pt."""
    import numpy as np
    from PIL import Image, ImageDraw
    ext = [(x * W, y * H) for x, y in rings[0]]
    xs, ys = [p[0] for p in ext], [p[1] for p in ext]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    step = max(step_pt, max(x1 - x0, y1 - y0) / 300.0)           # bounds the grid (and the python scan) on a huge room
    gw, gh = int((x1 - x0) / step) + 1, int((y1 - y0) / step) + 1
    img = Image.new("L", (gw, gh), 0)
    d = ImageDraw.Draw(img)
    d.polygon([((x - x0) / step, (y - y0) / step) for x, y in ext], fill=1)
    for hole in rings[1:]:
        d.polygon([((x * W - x0) / step, (y * H - y0) / step) for x, y in hole], fill=0)
    g = np.array(img, dtype=bool)
    g[1:-1, 1:-1] = g[1:-1, 1:-1] & g[:-2, 1:-1] & g[2:, 1:-1] & g[1:-1, :-2] & g[1:-1, 2:]     # off the outline
    for wx0, wy0, wx1, wy1, *_ in words:
        if wx1 < x0 or wx0 > x1 or wy1 < y0 or wy0 > y1:
            continue
        a, b = int((wx0 - 2 - x0) / step), int((wy0 - 2 - y0) / step)
        c, e = int((wx1 + 2 - x0) / step) + 1, int((wy1 + 2 - y0) / step) + 1
        g[max(b, 0):max(e, 0), max(a, 0):max(c, 0)] = False
    best, brect = 0, None
    h = np.zeros(gw, dtype=int)
    for j in range(gh):                                            # largest rectangle in a binary matrix (histogram method)
        h = np.where(g[j], h + 1, 0)
        st = []
        for i in range(gw + 1):
            cur = h[i] if i < gw else 0
            s = i
            while st and st[-1][1] >= cur:
                s, hh = st.pop()
                if hh * (i - s) > best:
                    best, brect = hh * (i - s), (s, j - hh + 1, i, j + 1)
            st.append((s, cur))
    if not brect:
        return None
    a, b, c, e = brect
    rx0, ry0, rx1, ry1 = x0 + a * step, y0 + b * step, x0 + c * step, y0 + e * step
    sx, sy = (rx1 - rx0) * 0.04, (ry1 - ry0) * 0.04
    rx0, ry0, rx1, ry1 = rx0 + sx, ry0 + sy, rx1 - sx, ry1 - sy
    if rx1 - rx0 < MIN_RECT_PT or ry1 - ry0 < MIN_RECT_PT:
        return None
    cx, cy = (rx0 + rx1) / 2, (ry0 + ry1) / 2
    hw, hh2 = min(rx1 - rx0, MAX_WINDOW_PT) / 2, min(ry1 - ry0, MAX_WINDOW_PT) / 2
    return (cx - hw, cy - hh2, cx + hw, cy + hh2)
