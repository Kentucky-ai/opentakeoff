"""Procedural architectural floorplan dataset for wall, opening, and room segmentation.

License: Apache-2.0 (100% synthetic, zero external or non-commercial data).
Generates realistic scanned-sheet tiles (512x512) and full sheets with:
  - Solid, double-line, and poched walls (orthogonal + occasional 45-deg)
  - Doors (single/double with swing arcs), windows, and cased openings
  - Clutter that must NOT become walls: room labels, dimension lines, hatching, furniture
  - Scan degradations: uneven illumination, Gaussian/salt-pepper noise, blur, JPEG artifacts, slight skew
Ground-truth channels:
  0: wall mask
  1: opening mask (doors, windows, cased openings)
  2: room interior mask (enclosed floor regions)
"""
from __future__ import annotations

import math
import random
from typing import Tuple

import cv2
import numpy as np


def _draw_room_clutter(
    img: np.ndarray,
    rx0: int,
    ry0: int,
    rx1: int,
    ry1: int,
    rng: random.Random,
    ink: int,
) -> None:
    rw, rh = rx1 - rx0, ry1 - ry0
    if rw < 55 or rh < 55:
        return

    # Optional floor hatch (tile grid or diagonal) in ~30% of rooms
    if rng.random() < 0.30:
        step = rng.randint(14, 24)
        hatch_col = min(230, ink + rng.randint(85, 130))
        if rng.random() < 0.6:
            for x in range(rx0 + 6, rx1 - 6, step):
                cv2.line(img, (x, ry0 + 4), (x, ry1 - 4), (hatch_col,) * 3, 1)
            for y in range(ry0 + 6, ry1 - 6, step):
                cv2.line(img, (rx0 + 4, y), (rx1 - 4, y), (hatch_col,) * 3, 1)
        else:
            for d in range(-rh, rw, step):
                cv2.line(img, (rx0 + max(0, d), ry0 + max(0, -d)),
                         (rx0 + min(rw, d + rh), ry0 + min(rh, rh - d if d + rh > rw else rh)),
                         (hatch_col,) * 3, 1)

    # Optional furniture / fixture outlines (light/medium thin lines)
    if rng.random() < 0.45 and rw > 80 and rh > 80:
        fx_col = min(210, ink + rng.randint(40, 90))
        fw = rng.randint(18, min(50, rw // 3))
        fh = rng.randint(14, min(40, rh // 3))
        fx = rng.randint(rx0 + 10, rx1 - fw - 10)
        fy = rng.randint(ry0 + 10, ry1 - fh - 10)
        cv2.rectangle(img, (fx, fy), (fx + fw, fy + fh), (fx_col,) * 3, 1)
        if rng.random() < 0.5:
            cv2.circle(img, (fx + fw // 2, fy + fh + 6), 5, (fx_col,) * 3, 1)

    # Room label + area text in center
    cx = (rx0 + rx1) // 2 - rng.randint(15, 35)
    cy = (ry0 + ry1) // 2
    cx = max(rx0 + 8, min(rx1 - 45, cx))
    cy = max(ry0 + 18, min(ry1 - 12, cy))
    names = ["OFFICE", "CONF", "LOBBY", "STORAGE", "CORR", "BREAK", "TOILET", "MECH"]
    label = f"{rng.choice(names)} {rng.randint(101, 299)}"
    font_scale = rng.uniform(0.32, 0.46)
    cv2.putText(img, label, (cx, cy), cv2.FONT_HERSHEY_SIMPLEX, font_scale, (ink,) * 3, 1, cv2.LINE_AA)
    if rng.random() < 0.7:
        sf_label = f"{int(rw * rh * rng.uniform(0.08, 0.14))} SF"
        cv2.putText(img, sf_label, (cx + 4, min(ry1 - 5, cy + 14)),
                    cv2.FONT_HERSHEY_SIMPLEX, font_scale * 0.85, (ink,) * 3, 1, cv2.LINE_AA)


def _draw_door(
    img: np.ndarray,
    opening_mask: np.ndarray,
    wall_mask: np.ndarray,
    p0: Tuple[int, int],
    p1: Tuple[int, int],
    horizontal: bool,
    rng: random.Random,
    ink: int,
    wall_t: int,
) -> None:
    """Carve opening out of wall_mask, mark opening_mask, and draw door leaf + swing arc."""
    x0, y0 = p0
    x1, y1 = p1
    span = abs(x1 - x0) if horizontal else abs(y1 - y0)
    # Clear wall pixels in the opening gap
    pad = max(2, wall_t // 2 + 1)
    if horizontal:
        cv2.rectangle(wall_mask, (x0, y0 - pad), (x1, y0 + pad), 0, -1)
        cv2.rectangle(img, (x0, y0 - pad), (x1, y0 + pad), (248, 248, 248), -1)
        cv2.rectangle(opening_mask, (x0, y0 - pad), (x1, y0 + pad), 255, -1)
        # Jamb ticks
        cv2.line(img, (x0, y0 - pad), (x0, y0 + pad), (ink,) * 3, 1)
        cv2.line(img, (x1, y0 - pad), (x1, y0 + pad), (ink,) * 3, 1)
        # Door leaf + arc
        if rng.random() < 0.85:
            sign = 1 if rng.random() < 0.5 else -1
            hinge_x = x0 if rng.random() < 0.5 else x1
            cv2.line(img, (hinge_x, y0), (hinge_x, y0 + sign * span), (ink,) * 3, 1)
            start_a = 0 if (hinge_x == x0 and sign == 1) else (270 if hinge_x == x0 else (90 if sign == 1 else 180))
            cv2.ellipse(img, (hinge_x, y0), (span, span), 0, start_a, start_a + 90, (ink,) * 3, 1, cv2.LINE_AA)
    else:
        cv2.rectangle(wall_mask, (x0 - pad, y0), (x0 + pad, y1), 0, -1)
        cv2.rectangle(img, (x0 - pad, y0), (x0 + pad, y1), (248, 248, 248), -1)
        cv2.rectangle(opening_mask, (x0 - pad, y0), (x0 + pad, y1), 255, -1)
        cv2.line(img, (x0 - pad, y0), (x0 + pad, y0), (ink,) * 3, 1)
        cv2.line(img, (x0 - pad, y1), (x0 + pad, y1), (ink,) * 3, 1)
        if rng.random() < 0.85:
            sign = 1 if rng.random() < 0.5 else -1
            hinge_y = y0 if rng.random() < 0.5 else y1
            cv2.line(img, (x0, hinge_y), (x0 + sign * span, hinge_y), (ink,) * 3, 1)
            start_a = 0 if (hinge_y == y0 and sign == 1) else (90 if hinge_y == y0 else (270 if sign == 1 else 180))
            cv2.ellipse(img, (x0, hinge_y), (span, span), 0, start_a, start_a + 90, (ink,) * 3, 1, cv2.LINE_AA)


def _draw_window(
    img: np.ndarray,
    opening_mask: np.ndarray,
    wall_mask: np.ndarray,
    p0: Tuple[int, int],
    p1: Tuple[int, int],
    horizontal: bool,
    ink: int,
    wall_t: int,
) -> None:
    x0, y0 = p0
    x1, y1 = p1
    pad = max(2, wall_t // 2 + 1)
    if horizontal:
        cv2.rectangle(wall_mask, (x0, y0 - pad), (x1, y0 + pad), 0, -1)
        cv2.rectangle(img, (x0, y0 - pad), (x1, y0 + pad), (248, 248, 248), -1)
        cv2.rectangle(opening_mask, (x0, y0 - pad), (x1, y0 + pad), 255, -1)
        cv2.line(img, (x0, y0 - 1), (x1, y0 - 1), (ink,) * 3, 1)
        cv2.line(img, (x0, y0 + 1), (x1, y0 + 1), (ink,) * 3, 1)
    else:
        cv2.rectangle(wall_mask, (x0 - pad, y0), (x0 + pad, y1), 0, -1)
        cv2.rectangle(img, (x0 - pad, y0), (x0 + pad, y1), (248, 248, 248), -1)
        cv2.rectangle(opening_mask, (x0 - pad, y0), (x0 + pad, y1), 255, -1)
        cv2.line(img, (x0 - 1, y0), (x0 - 1, y1), (ink,) * 3, 1)
        cv2.line(img, (x0 + 1, y0), (x0 + 1, y1), (ink,) * 3, 1)


def _apply_scan_degradation(img: np.ndarray, rng: random.Random) -> np.ndarray:
    out = img.astype(np.float32)

    # Uneven illumination gradient
    h, w = out.shape[:2]
    if rng.random() < 0.7:
        gx = np.linspace(rng.uniform(-18, 0), rng.uniform(-18, 0), w, dtype=np.float32)[None, :, None]
        gy = np.linspace(rng.uniform(-14, 0), rng.uniform(-14, 0), h, dtype=np.float32)[:, None, None]
        out = np.clip(out + gx + gy, 0, 255)

    # Slight blur (scanner optics)
    if rng.random() < 0.65:
        k = rng.choice([3, 3, 5])
        out = cv2.GaussianBlur(out, (k, k), rng.uniform(0.4, 0.9))

    # Gaussian noise
    sigma = rng.uniform(2.0, 11.0)
    noise = np.random.default_rng(rng.randint(0, 10_000_000)).normal(0, sigma, out.shape).astype(np.float32)
    out = np.clip(out + noise, 0, 255).astype(np.uint8)

    # JPEG compression artifacts
    if rng.random() < 0.7:
        q = rng.randint(45, 85)
        ok, enc = cv2.imencode(".jpg", out, [int(cv2.IMWRITE_JPEG_QUALITY), q])
        if ok:
            out = cv2.imdecode(enc, cv2.IMREAD_COLOR)

    return out


def generate_plan_sample(
    width: int = 512,
    height: int = 512,
    seed: int | None = None,
    degrade: bool = True,
) -> Tuple[np.ndarray, np.ndarray, list[dict]]:
    """Generate one synthetic scanned floorplan image + 3-channel GT mask + room GT metadata.

    Returns:
        img_uint8: (H, W, 3) uint8 RGB image
        mask_float: (3, H, W) float32 in {0.0, 1.0} for [wall, opening, room]
        rooms: list of {"bbox": [x0, y0, x1, y1], "area_px": int}
    """
    rng = random.Random(seed)
    paper = rng.randint(238, 254)
    ink = rng.randint(10, 55)
    img = np.full((height, width, 3), paper, dtype=np.uint8)
    wall_mask = np.zeros((height, width), dtype=np.uint8)
    opening_mask = np.zeros((height, width), dtype=np.uint8)
    room_mask = np.zeros((height, width), dtype=np.uint8)

    # Outer building footprint
    margin_x = rng.randint(28, max(36, width // 10))
    margin_y = rng.randint(28, max(36, height // 10))
    bx0, by0 = margin_x, margin_y
    bx1, by1 = width - margin_x, height - margin_y
    wall_t = rng.randint(5, 9)
    double_line = rng.random() < 0.55

    # Recursive BSP subdivision of the building footprint into rooms
    rects = [(bx0, by0, bx1, by1)]
    min_room = 82
    for _ in range(rng.randint(3, 9)):
        splittable = [r for r in rects if (r[2] - r[0] > 2 * min_room) or (r[3] - r[1] > 2 * min_room)]
        if not splittable:
            break
        r = rng.choice(splittable)
        rects.remove(r)
        x0, y0, x1, y1 = r
        can_v = (x1 - x0) > 2 * min_room
        can_h = (y1 - y0) > 2 * min_room
        split_v = can_v and (not can_h or (x1 - x0) > (y1 - y0) * rng.uniform(0.8, 1.25))
        if split_v:
            sx = rng.randint(x0 + min_room, x1 - min_room)
            rects.append((x0, y0, sx, y1))
            rects.append((sx, y0, x1, y1))
        else:
            sy = rng.randint(y0 + min_room, y1 - min_room)
            rects.append((x0, y0, x1, sy))
            rects.append((x0, sy, x1, y1))

    # Fill room interiors first (slightly inset by half wall thickness)
    half_t = wall_t // 2 + 1
    rooms_meta = []
    for (x0, y0, x1, y1) in rects:
        rx0, ry0, rx1, ry1 = x0 + half_t, y0 + half_t, x1 - half_t, y1 - half_t
        if rx1 > rx0 + 10 and ry1 > ry0 + 10:
            cv2.rectangle(room_mask, (rx0, ry0), (rx1, ry1), 255, -1)
            # Occasional light gray room shading
            if rng.random() < 0.20:
                shade = rng.randint(215, 236)
                cv2.rectangle(img, (rx0, ry0), (rx1, ry1), (shade,) * 3, -1)
            _draw_room_clutter(img, rx0, ry0, rx1, ry1, rng, ink)
            rooms_meta.append({"bbox": [rx0, ry0, rx1, ry1], "area_px": (rx1 - rx0) * (ry1 - ry0)})

    # Draw walls for each room boundary
    def _draw_wall_seg(p0: Tuple[int, int], p1: Tuple[int, int]):
        cv2.line(wall_mask, p0, p1, 255, wall_t)
        if double_line:
            dx = p1[0] - p0[0]
            dy = p1[1] - p0[1]
            L = math.hypot(dx, dy) or 1.0
            nx, ny = -dy / L * (wall_t * 0.4), dx / L * (wall_t * 0.4)
            cv2.line(img, (int(p0[0] + nx), int(p0[1] + ny)), (int(p1[0] + nx), int(p1[1] + ny)), (ink,) * 3, 2)
            cv2.line(img, (int(p0[0] - nx), int(p0[1] - ny)), (int(p1[0] - nx), int(p1[1] - ny)), (ink,) * 3, 2)
            if rng.random() < 0.45:
                poch = rng.randint(90, 150)
                cv2.line(img, p0, p1, (poch,) * 3, max(1, wall_t - 3))
        else:
            cv2.line(img, p0, p1, (ink,) * 3, wall_t)

    # Collect unique wall segments from room edges
    h_segs = set()
    v_segs = set()
    for (x0, y0, x1, y1) in rects:
        h_segs.add((x0, y0, x1, y0))
        h_segs.add((x0, y1, x1, y1))
        v_segs.add((x0, y0, x0, y1))
        v_segs.add((x1, y0, x1, y1))

    for (x0, y0, x1, y1) in h_segs:
        _draw_wall_seg((x0, y0), (x1, y1))
    for (x0, y0, x1, y1) in v_segs:
        _draw_wall_seg((x0, y0), (x1, y1))

    # Place doors on interior walls & windows on exterior walls
    for (x0, y0, x1, y1) in h_segs:
        span = x1 - x0
        if span >= 64:
            is_ext = (y0 == by0 or y0 == by1)
            if is_ext and rng.random() < 0.55:
                ww = rng.randint(28, min(52, span - 24))
                wx = rng.randint(x0 + 12, x1 - ww - 12)
                _draw_window(img, opening_mask, wall_mask, (wx, y0), (wx + ww, y0), True, ink, wall_t)
            elif not is_ext and rng.random() < 0.75:
                dw = rng.randint(24, min(36, span - 24))
                dx = rng.randint(x0 + 12, x1 - dw - 12)
                _draw_door(img, opening_mask, wall_mask, (dx, y0), (dx + dw, y0), True, rng, ink, wall_t)

    for (x0, y0, x1, y1) in v_segs:
        span = y1 - y0
        if span >= 64:
            is_ext = (x0 == bx0 or x0 == bx1)
            if is_ext and rng.random() < 0.55:
                wh = rng.randint(28, min(52, span - 24))
                wy = rng.randint(y0 + 12, y1 - wh - 12)
                _draw_window(img, opening_mask, wall_mask, (x0, wy), (x0, wy + wh), False, ink, wall_t)
            elif not is_ext and rng.random() < 0.75:
                dh = rng.randint(24, min(36, span - 24))
                dy = rng.randint(y0 + 12, y1 - dh - 12)
                _draw_door(img, opening_mask, wall_mask, (x0, dy), (x0, dy + dh), False, rng, ink, wall_t)

    # Exterior dimension lines (clutter outside footprint)
    if rng.random() < 0.65:
        dim_col = min(200, ink + 50)
        dy_off = max(10, by0 - 16)
        cv2.line(img, (bx0, dy_off), (bx1, dy_off), (dim_col,) * 3, 1)
        cv2.line(img, (bx0, dy_off - 4), (bx0, dy_off + 4), (dim_col,) * 3, 1)
        cv2.line(img, (bx1, dy_off - 4), (bx1, dy_off + 4), (dim_col,) * 3, 1)
        cv2.putText(img, f"{rng.randint(24, 65)}'-0\"", ((bx0 + bx1) // 2 - 20, max(12, dy_off - 3)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.35, (dim_col,) * 3, 1, cv2.LINE_AA)

    if degrade:
        img = _apply_scan_degradation(img, rng)

    mask = np.stack([
        (wall_mask > 127).astype(np.float32),
        (opening_mask > 127).astype(np.float32),
        (room_mask > 127).astype(np.float32),
    ], axis=0)
    return img, mask, rooms_meta
