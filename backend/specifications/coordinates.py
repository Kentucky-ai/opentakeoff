"""Explicit reader frames; the canonical viewer frame is top-left fractions."""
from __future__ import annotations

import math

from .contracts import Box


def page_box(box, width: float, height: float, *, origin: str) -> tuple[Box, bool]:
    """Reader display-point coordinates; never guess origin from numeric values.

    Display coordinates already include reader rotation. The adapter must use
    that reader's display dimensions, not apply a second PDF rotation.
    Returns a clipping flag so out-of-frame evidence is not silently repaired.
    """
    if len(box) != 4 or not all(math.isfinite(float(x)) for x in (*box, width, height)) or min(width, height) <= 0:
        raise ValueError("invalid reader coordinate frame")
    x0, y0, x1, y1 = map(float, box)
    if x0 > x1 or y0 > y1:
        raise ValueError("unordered reader box")
    if origin == "bottom_left":
        y0, y1 = height - y1, height - y0
    elif origin != "top_left":
        raise ValueError("unknown reader origin")
    values = (x0 / width, y0 / height, x1 / width, y1 / height)
    clipped = any(v < 0 or v > 1 for v in values)
    return Box(coordinates=tuple(max(0., min(1., v)) for v in values)), clipped


def pdf_box(box, crop_box, *, rotation=0, user_unit=1.) -> tuple[Box, bool]:
    """Original PDF user coordinates with crop offsets and clockwise rotation."""
    if rotation not in (0, 90, 180, 270) or not math.isfinite(user_unit) or user_unit <= 0:
        raise ValueError("unsupported PDF frame")
    left, bottom, right, top = map(float, crop_box)
    width, height = right - left, top - bottom
    if min(width, height) <= 0:
        raise ValueError("invalid crop box")
    x0, y0, x1, y1 = map(float, box)
    def transform(x, y):
        if rotation == 0: return x - left, top - y
        if rotation == 90: return y - bottom, x - left
        if rotation == 180: return right - x, y - bottom
        return top - y, right - x
    points = [transform(x, y) for x in (x0, x1) for y in (y0, y1)]
    out = (min(x for x, _ in points), min(y for _, y in points),
           max(x for x, _ in points), max(y for _, y in points))
    if rotation in (90, 270): width, height = height, width
    return page_box(tuple(x * user_unit for x in out), width * user_unit,
                    height * user_unit, origin="top_left")
