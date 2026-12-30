"""Procedural architectural vector-graph dataset for #628 (Apache-2.0).

Generates 2D vector floorplan sheets with per-segment ground-truth labels across
the 9 classes defined in issue #628:
  0: wall_face
  1: door_swing
  2: window
  3: hatch
  4: dimension_leader
  5: text_outline
  6: furniture_casework
  7: grid_line
  8: other

Includes clean control sheets and hard/dirty sheets:
  - hatch laid over walls (same pen weight as partitions)
  - vector text outlines inside rooms and crossing walls
  - furniture & casework closing off spaces
  - uniform-pen flattened sheets (no pen-weight signal)
  - missing or meaningless layer names (60% of sheets)
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

CLASSES = [
    "wall_face",
    "door_swing",
    "window",
    "hatch",
    "dimension_leader",
    "text_outline",
    "furniture_casework",
    "grid_line",
    "other",
]
NUM_CLASSES = len(CLASSES)

SEG_CURVE = 1
SEG_CLIP = 2
SEG_FILLONLY = 4
SEG_POLYARC = 8


@dataclass
class RoomTruth:
    name: str
    seed: tuple[float, float]
    area_sf: float
    poly: list[tuple[float, float]]


@dataclass
class VectorSheet:
    sheet_id: str
    is_hard: bool
    ft_px: float
    segs: list[float] = field(default_factory=list)       # flat [x1,y1,x2,y2,...]
    meta: list[int] = field(default_factory=list)         # flags | (pen << 4)
    subpaths: list[dict] = field(default_factory=list)    # {i0,i1,x0,y0,x1,y1,closed,flags}
    texts: list[dict] = field(default_factory=list)       # {x,y,w,h}
    layer_names: list[str] = field(default_factory=list)
    seg_layers: list[int] = field(default_factory=list)   # -1 if none
    labels: list[int] = field(default_factory=list)       # ground truth class 0..8
    rooms: list[RoomTruth] = field(default_factory=list)
    door_centers: list[tuple[float, float]] = field(default_factory=list)


def _add_primitive(
    sheet: VectorSheet,
    pts: list[tuple[float, float]],
    label: int,
    pen: int,
    flags: int = 0,
    closed: bool = False,
    layer_name: str | None = None,
) -> None:
    if len(pts) < 2:
        return
    li = -1
    if layer_name:
        if layer_name not in sheet.layer_names:
            sheet.layer_names.append(layer_name)
        li = sheet.layer_names.index(layer_name)
    i0 = len(sheet.meta)
    x0 = min(p[0] for p in pts)
    y0 = min(p[1] for p in pts)
    x1 = max(p[0] for p in pts)
    y1 = max(p[1] for p in pts)
    m = (flags & 0x0F) | ((max(0, min(15, pen)) & 0x0F) << 4)
    n_edges = len(pts) if closed else len(pts) - 1
    for k in range(n_edges):
        ax, ay = pts[k]
        bx, by = pts[(k + 1) % len(pts)]
        if abs(ax - bx) < 1e-6 and abs(ay - by) < 1e-6:
            continue
        sheet.segs.extend((ax, ay, bx, by))
        sheet.meta.append(m)
        sheet.seg_layers.append(li)
        sheet.labels.append(label)
    i1 = len(sheet.meta)
    if i1 > i0:
        sheet.subpaths.append(
            {"i0": i0, "i1": i1, "x0": x0, "y0": y0, "x1": x1, "y1": y1, "closed": closed, "flags": m}
        )


def _add_rect(
    sheet: VectorSheet, x0: float, y0: float, x1: float, y1: float, label: int, pen: int, flags: int = 0, layer: str | None = None
) -> None:
    _add_primitive(sheet, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], label, pen, flags, closed=True, layer_name=layer)


def _add_wall_run(
    sheet: VectorSheet, x0: float, y0: float, x1: float, y1: float, thick: float, pen: int, layer: str | None = None
) -> None:
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy)
    if L < 1e-3:
        return
    nx, ny = -dy / L * (thick * 0.5), dx / L * (thick * 0.5)
    _add_primitive(sheet, [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny)], 0, pen, 0, False, layer)
    _add_primitive(sheet, [(x0 - nx, y0 - ny), (x1 - nx, y1 - ny)], 0, pen, 0, False, layer)


def _add_door(
    sheet: VectorSheet,
    hinge: tuple[float, float],
    angle_rad: float,
    width_px: float,
    pen: int,
    swing_ccw: bool = True,
    polyarc: bool = True,
    layer: str | None = None,
) -> None:
    hx, hy = hinge
    lx = hx + width_px * math.cos(angle_rad)
    ly = hy + width_px * math.sin(angle_rad)
    _add_primitive(sheet, [(hx, hy), (lx, ly)], 1, pen, 0, False, layer)
    steps = 10
    arc_pts = []
    sgn = 1.0 if swing_ccw else -1.0
    for k in range(steps + 1):
        a = angle_rad + sgn * (math.pi * 0.5) * (k / steps)
        arc_pts.append((hx + width_px * math.cos(a), hy + width_px * math.sin(a)))
    fl = SEG_CURVE | (SEG_POLYARC if polyarc else 0)
    _add_primitive(sheet, arc_pts, 1, pen, fl, False, layer)


def _add_window(
    sheet: VectorSheet, x0: float, y0: float, x1: float, y1: float, thick: float, pen: int, layer: str | None = None
) -> None:
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy)
    if L < 1e-3:
        return
    nx, ny = -dy / L, dx / L
    for offset in (-thick * 0.5, -thick * 0.12, thick * 0.12, thick * 0.5):
        _add_primitive(
            sheet,
            [(x0 + nx * offset, y0 + ny * offset), (x1 + nx * offset, y1 + ny * offset)],
            2,
            pen,
            0,
            False,
            layer,
        )
    # end mullions
    _add_primitive(sheet, [(x0 - nx * thick * 0.5, y0 - ny * thick * 0.5), (x0 + nx * thick * 0.5, y0 + ny * thick * 0.5)], 2, pen, 0, False, layer)
    _add_primitive(sheet, [(x1 - nx * thick * 0.5, y1 - ny * thick * 0.5), (x1 + nx * thick * 0.5, y1 + ny * thick * 0.5)], 2, pen, 0, False, layer)


def _add_hatch_field(
    sheet: VectorSheet,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    pitch: float,
    pen: int,
    cross: bool = False,
    diag: bool = False,
    layer: str | None = None,
) -> None:
    if diag:
        span = (x1 - x0) + (y1 - y0)
        d = 0.0
        while d <= span:
            ax = x0 + max(0.0, d - (y1 - y0))
            ay = min(y1, y0 + d)
            bx = min(x1, x0 + d)
            by = y0 + max(0.0, d - (x1 - x0))
            if math.hypot(bx - ax, by - ay) > 2.0:
                _add_primitive(sheet, [(ax, ay), (bx, by)], 3, pen, 0, False, layer)
            d += pitch
        return
    y = y0 + pitch * 0.5
    while y < y1:
        _add_primitive(sheet, [(x0, y), (x1, y)], 3, pen, 0, False, layer)
        y += pitch
    if cross:
        x = x0 + pitch * 0.5
        while x < x1:
            _add_primitive(sheet, [(x, y0), (x, y1)], 3, pen, 0, False, layer)
            x += pitch


def _add_text_outlines(
    sheet: VectorSheet, cx: float, cy: float, ft: float, pen: int, n_chars: int = 4, layer: str | None = None
) -> None:
    """Vector glyph strokes (text converted to outlines) + optional word rect."""
    ch_w = 0.45 * ft
    ch_h = 0.70 * ft
    gap = 0.15 * ft
    total_w = n_chars * (ch_w + gap)
    ox = cx - total_w * 0.5
    oy = cy - ch_h * 0.5
    for k in range(n_chars):
        gx = ox + k * (ch_w + gap)
        # Draw a glyph-like stroke pattern (box/H/A/E shapes)
        kind = k % 3
        if kind == 0:
            _add_primitive(sheet, [(gx, oy), (gx, oy + ch_h)], 5, pen, 0, False, layer)
            _add_primitive(sheet, [(gx + ch_w, oy), (gx + ch_w, oy + ch_h)], 5, pen, 0, False, layer)
            _add_primitive(sheet, [(gx, oy + ch_h * 0.5), (gx + ch_w, oy + ch_h * 0.5)], 5, pen, 0, False, layer)
        elif kind == 1:
            _add_primitive(sheet, [(gx, oy), (gx + ch_w, oy), (gx + ch_w, oy + ch_h), (gx, oy + ch_h)], 5, pen, 0, True, layer)
        else:
            _add_primitive(sheet, [(gx, oy + ch_h), (gx + ch_w * 0.5, oy), (gx + ch_w, oy + ch_h)], 5, pen, 0, False, layer)
    sheet.texts.append({"x": ox, "y": oy, "w": total_w, "h": ch_h})


def _add_dimension(
    sheet: VectorSheet, x0: float, y0: float, x1: float, y1: float, offset: float, ft: float, pen: int, layer: str | None = None
) -> None:
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / L, dx / L
    ax, ay = x0 + nx * offset, y0 + ny * offset
    bx, by = x1 + nx * offset, y1 + ny * offset
    # Main dimension line
    _add_primitive(sheet, [(ax, ay), (bx, by)], 4, pen, 0, False, layer)
    # Extension lines
    _add_primitive(sheet, [(x0, y0), (ax + nx * 0.4 * ft, ay + ny * 0.4 * ft)], 4, pen, 0, False, layer)
    _add_primitive(sheet, [(x1, y1), (bx + nx * 0.4 * ft, by + ny * 0.4 * ft)], 4, pen, 0, False, layer)
    # Tick marks
    tk = 0.25 * ft
    _add_primitive(sheet, [(ax - tk, ay - tk), (ax + tk, ay + tk)], 4, pen, 0, False, layer)
    _add_primitive(sheet, [(bx - tk, by - tk), (bx + tk, by + tk)], 4, pen, 0, False, layer)


def _add_furniture_cluster(
    sheet: VectorSheet, x0: float, y0: float, x1: float, y1: float, ft: float, pen: int, layer: str | None = None
) -> None:
    """Casework counter, desk, or fixture cluster inside a room."""
    w, h = x1 - x0, y1 - y0
    if w < 1.5 * ft or h < 1.5 * ft:
        return
    # Closed casework box + millwork X
    _add_rect(sheet, x0, y0, x1, y1, 6, pen, 0, layer)
    _add_primitive(sheet, [(x0, y0), (x1, y1)], 6, pen, 0, False, layer)
    _add_primitive(sheet, [(x1, y0), (x0, y1)], 6, pen, 0, False, layer)


def _add_grid_line(
    sheet: VectorSheet, x0: float, y0: float, x1: float, y1: float, ft: float, pen: int, layer: str | None = None
) -> None:
    # Dashed grid segments + bubble circle at start
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy) or 1.0
    ux, uy = dx / L, dy / L
    dash = 2.2 * ft
    gap = 0.9 * ft
    t = 0.0
    while t < L:
        t2 = min(L, t + dash)
        _add_primitive(sheet, [(x0 + ux * t, y0 + uy * t), (x0 + ux * t2, y0 + uy * t2)], 7, pen, 0, False, layer)
        t += dash + gap
    # Grid bubble
    r = 1.1 * ft
    cx, cy = x0 - ux * r, y0 - uy * r
    pts = [(cx + r * math.cos(2 * math.pi * k / 12), cy + r * math.sin(2 * math.pi * k / 12)) for k in range(12)]
    _add_primitive(sheet, pts, 7, pen, SEG_CURVE, True, layer)


def generate_sheet(seed: int, is_hard: bool = False) -> VectorSheet:
    rng = random.Random(seed)
    ft = rng.choice([16.0, 18.0, 20.0, 24.0])
    sheet = VectorSheet(sheet_id=f"{'hard' if is_hard else 'clean'}_{seed}", is_hard=is_hard, ft_px=ft)

    # Layer naming policy: 60% flattened/missing/meaningless, 40% informative
    use_layers = rng.random() < 0.40
    meaningless = rng.random() < 0.50
    def lyr(good: str) -> str | None:
        if not use_layers:
            return None
        if meaningless:
            return rng.choice(["0", "Layer1", "DEFPOINTS", "G-ANNO-FLAT"])
        return good

    # Pen policy: hard sheets often have uniform pen (no heavy wall signal)
    uniform_pen = is_hard and (rng.random() < 0.60)
    wall_pen = 2 if uniform_pen else rng.choice([3, 4])
    light_pen = 2 if uniform_pen else rng.choice([1, 2])
    hatch_pen = wall_pen if (is_hard and rng.random() < 0.55) else 1

    # Building footprint: 2x2 or 3x2 room grid + optional corridor
    cols = rng.choice([2, 3])
    rows = 2
    ox, oy = 4.0 * ft, 4.0 * ft
    col_w = [rng.uniform(11.0, 18.0) * ft for _ in range(cols)]
    row_h = [rng.uniform(10.0, 16.0) * ft for _ in range(rows)]
    xs = [ox]
    for w in col_w:
        xs.append(xs[-1] + w)
    ys = [oy]
    for h in row_h:
        ys.append(ys[-1] + h)
    wall_t = 0.5 * ft

    # Outer shell walls with window openings
    for ci in range(cols):
        # top wall with optional window
        if rng.random() < 0.65 and col_w[ci] > 8 * ft:
            wx0 = xs[ci] + col_w[ci] * 0.3
            wx1 = xs[ci] + col_w[ci] * 0.7
            _add_wall_run(sheet, xs[ci], ys[0], wx0, ys[0], wall_t, wall_pen, lyr("A-WALL-EXT"))
            _add_window(sheet, wx0, ys[0], wx1, ys[0], wall_t, light_pen, lyr("A-GLAZ"))
            _add_wall_run(sheet, wx1, ys[0], xs[ci + 1], ys[0], wall_t, wall_pen, lyr("A-WALL-EXT"))
        else:
            _add_wall_run(sheet, xs[ci], ys[0], xs[ci + 1], ys[0], wall_t, wall_pen, lyr("A-WALL-EXT"))
        # bottom wall
        _add_wall_run(sheet, xs[ci], ys[-1], xs[ci + 1], ys[-1], wall_t, wall_pen, lyr("A-WALL-EXT"))

    for ri in range(rows):
        _add_wall_run(sheet, xs[0], ys[ri], xs[0], ys[ri + 1], wall_t, wall_pen, lyr("A-WALL-EXT"))
        _add_wall_run(sheet, xs[-1], ys[ri], xs[-1], ys[ri + 1], wall_t, wall_pen, lyr("A-WALL-EXT"))

    # Interior vertical partitions with doorways
    door_w = 3.0 * ft
    for ci in range(1, cols):
        for ri in range(rows):
            y_a, y_b = ys[ri], ys[ri + 1]
            mid_y = 0.5 * (y_a + y_b)
            d0, d1 = mid_y - door_w * 0.5, mid_y + door_w * 0.5
            p_pen = light_pen if (is_hard and rng.random() < 0.5) else wall_pen
            _add_wall_run(sheet, xs[ci], y_a, xs[ci], d0, wall_t, p_pen, lyr("A-WALL-INT"))
            _add_wall_run(sheet, xs[ci], d1, xs[ci], y_b, wall_t, p_pen, lyr("A-WALL-INT"))
            _add_door(sheet, (xs[ci], d0), math.pi * 0.5, door_w, light_pen, swing_ccw=(ri % 2 == 0), polyarc=True, layer=lyr("A-DOOR"))
            sheet.door_centers.append((xs[ci], mid_y))

    # Interior horizontal partitions with doorways
    for ri in range(1, rows):
        for ci in range(cols):
            x_a, x_b = xs[ci], xs[ci + 1]
            mid_x = 0.5 * (x_a + x_b)
            d0, d1 = mid_x - door_w * 0.5, mid_x + door_w * 0.5
            p_pen = light_pen if (is_hard and rng.random() < 0.5) else wall_pen
            _add_wall_run(sheet, x_a, ys[ri], d0, ys[ri], wall_t, p_pen, lyr("A-WALL-INT"))
            _add_wall_run(sheet, d1, ys[ri], x_b, ys[ri], wall_t, p_pen, lyr("A-WALL-INT"))
            _add_door(sheet, (d0, ys[ri]), 0.0, door_w, light_pen, swing_ccw=(ci % 2 == 0), polyarc=True, layer=lyr("A-DOOR"))
            sheet.door_centers.append((mid_x, ys[ri]))

    # Ground-truth rooms + room contents (hatch, furniture, text outlines)
    for ri in range(rows):
        for ci in range(cols):
            rx0 = xs[ci] + wall_t * 0.5
            ry0 = ys[ri] + wall_t * 0.5
            rx1 = xs[ci + 1] - wall_t * 0.5
            ry1 = ys[ri + 1] - wall_t * 0.5
            area_sf = ((rx1 - rx0) / ft) * ((ry1 - ry0) / ft)
            cx, cy = 0.5 * (rx0 + rx1), 0.5 * (ry0 + ry1)
            sheet.rooms.append(
                RoomTruth(
                    name=f"R{ri+1}0{ci+1}",
                    seed=(cx, cy),
                    area_sf=round(area_sf, 2),
                    poly=[(rx0, ry0), (rx1, ry0), (rx1, ry1), (rx0, ry1)],
                )
            )

            # Text outline label near center
            _add_text_outlines(sheet, cx, cy - 0.8 * ft, ft, light_pen, n_chars=4, layer=lyr("A-ANNO-TEXT"))

            # Hatch in some rooms (on hard sheets, hatch overlaps walls or uses wall pen)
            if (ri + ci) % 2 == 0 or is_hard:
                pad = -0.3 * ft if is_hard else 0.3 * ft
                _add_hatch_field(
                    sheet,
                    rx0 + pad,
                    ry0 + pad,
                    rx1 - pad,
                    ry1 - pad,
                    pitch=rng.uniform(0.6, 1.2) * ft,
                    pen=hatch_pen,
                    cross=(is_hard and rng.random() < 0.4),
                    diag=(rng.random() < 0.25),
                    layer=lyr("A-FLOR-PATT"),
                )

            # Furniture / casework inside rooms (on hard sheets, spans close to walls!)
            if is_hard or rng.random() < 0.6:
                fw = rng.uniform(2.5, 4.5) * ft
                fh = rng.uniform(2.0, 3.5) * ft
                fx0 = rx0 + 0.8 * ft
                fy0 = ry0 + 0.8 * ft
                _add_furniture_cluster(sheet, fx0, fy0, fx0 + fw, fy0 + fh, ft, wall_pen if is_hard else light_pen, layer=lyr("A-FURN"))
                if is_hard:
                    # Casework peninsula that nearly divides the room
                    _add_rect(sheet, rx0 + 0.2 * ft, ry1 - 2.6 * ft, rx1 - 2.5 * ft, ry1 - 0.2 * ft, 6, wall_pen, 0, lyr("A-MILL"))

    # Dimensions outside perimeter
    _add_dimension(sheet, xs[0], ys[0], xs[-1], ys[0], -2.2 * ft, ft, light_pen, lyr("A-ANNO-DIMS"))
    _add_dimension(sheet, xs[0], ys[0], xs[0], ys[-1], 2.2 * ft, ft, light_pen, lyr("A-ANNO-DIMS"))

    # Grid lines crossing the whole plan
    for ci in range(cols + 1):
        _add_grid_line(sheet, xs[ci], ys[0] - 3.0 * ft, xs[ci], ys[-1] + 2.0 * ft, ft, light_pen, lyr("S-GRID"))

    # Border ("other")
    _add_rect(sheet, 0.5 * ft, 0.5 * ft, xs[-1] + 3.5 * ft, ys[-1] + 3.5 * ft, 8, wall_pen, 0, lyr("A-ANNO-TTLB"))

    return sheet


def generate_minimal_sheet(seed: int) -> VectorSheet:
    """Sparse clean sheet with only walls, doors, and optional windows (no clutter)."""
    rng = random.Random(seed)
    ft = rng.choice([16.0, 18.0, 20.0, 24.0])
    sheet = VectorSheet(sheet_id=f"minimal_{seed}", is_hard=False, ft_px=ft)
    pen = rng.choice([1, 2, 3, 4])
    door_pen = rng.choice([1, pen])
    wall_t = rng.uniform(0.35, 0.65) * ft
    cols = rng.choice([1, 2])
    rows = rng.choice([1, 2])
    ox, oy = 2.0 * ft, 2.0 * ft
    col_w = [rng.uniform(10.0, 22.0) * ft for _ in range(cols)]
    row_h = [rng.uniform(10.0, 20.0) * ft for _ in range(rows)]
    xs = [ox]
    for w in col_w:
        xs.append(xs[-1] + w)
    ys = [oy]
    for h in row_h:
        ys.append(ys[-1] + h)
    for ci in range(cols):
        _add_wall_run(sheet, xs[ci], ys[0], xs[ci + 1], ys[0], wall_t, pen)
        _add_wall_run(sheet, xs[ci], ys[-1], xs[ci + 1], ys[-1], wall_t, pen)
    for ri in range(rows):
        _add_wall_run(sheet, xs[0], ys[ri], xs[0], ys[ri + 1], wall_t, pen)
        _add_wall_run(sheet, xs[-1], ys[ri], xs[-1], ys[ri + 1], wall_t, pen)
    door_w = 3.0 * ft
    for ci in range(1, cols):
        for ri in range(rows):
            mid_y = 0.5 * (ys[ri] + ys[ri + 1])
            d0, d1 = mid_y - door_w * 0.5, mid_y + door_w * 0.5
            _add_wall_run(sheet, xs[ci], ys[ri], xs[ci], d0, wall_t, pen)
            _add_wall_run(sheet, xs[ci], d1, xs[ci], ys[ri + 1], wall_t, pen)
            _add_door(sheet, (xs[ci], d0), math.pi * 0.5, door_w, door_pen, swing_ccw=(ri % 2 == 0), polyarc=True)
    for ri in range(1, rows):
        for ci in range(cols):
            mid_x = 0.5 * (xs[ci] + xs[ci + 1])
            d0, d1 = mid_x - door_w * 0.5, mid_x + door_w * 0.5
            _add_wall_run(sheet, xs[ci], ys[ri], d0, ys[ri], wall_t, pen)
            _add_wall_run(sheet, d1, ys[ri], xs[ci + 1], ys[ri], wall_t, pen)
            _add_door(sheet, (d0, ys[ri]), 0.0, door_w, door_pen, swing_ccw=(ci % 2 == 0), polyarc=True)
    return sheet


def build_split(n_train: int = 48, n_val: int = 12, n_test_clean: int = 8, n_test_hard: int = 12):
    train = [
        generate_minimal_sheet(1500 + i) if (i % 6 == 0) else generate_sheet(1000 + i, is_hard=(i % 2 == 1))
        for i in range(n_train)
    ]
    val = [generate_sheet(2000 + i, is_hard=(i % 2 == 1)) for i in range(n_val)]
    test_clean = [generate_sheet(3000 + i, is_hard=False) for i in range(n_test_clean)]
    test_hard = [generate_sheet(4000 + i, is_hard=True) for i in range(n_test_hard)]
    return train, val, test_clean, test_hard
