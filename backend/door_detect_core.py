# SPDX-License-Identifier: AGPL-3.0-only — includes code ported from OpenTakeoff (Kentucky AI and contributors); see THIRD-PARTY-NOTICES.md
"""The door detector's input and output around the model call, and its fusion with Premium's linework door reader.

Ported from OpenTakeoff web/src/lib/doorDetect/tiles.ts and fuse.ts (phase 5). tiles.ts matches the model's
published Python runner (detect_onnx.py in Kentucky-ai/opentakeoff-door-detector) step for step; this module is that
same math in numpy, used by the hosted service (deploy/modal/door_detect_app.py) so a browser run, the published
runner and the hosted run of one render give the same boxes. Every cutoff comes from door_detect_settings.json
(the open-source doorDetectSettings.json, unchanged).

A box is [x0, y0, x1, y1, score, class] (class ids: settings["model"]["classes"]). Pure: no model, no PDF.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

SETTINGS = json.loads((Path(__file__).with_name("door_detect_settings.json")).read_text())
MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)


def tile_origins(w: int, h: int, tile: int, stride: int) -> list[tuple[int, int]]:
    """Top-left corners covering a w x h render: a stride apart, the last one flush with the far edge."""
    def axis(n):
        last = max(n - tile, 0)
        out = list(range(0, last + 1, stride))
        if out[-1] != last:
            out.append(last)
        return out
    return [(x, y) for y in axis(h) for x in axis(w)]


def cut_tile(gray: np.ndarray, x: int, y: int, tile: int, blank_min: int) -> tuple[np.ndarray, bool]:
    """One tile of a grayscale page (white where it runs off the page) and whether it has no ink."""
    px = np.full((tile, tile), 255, dtype=np.uint8)
    h, w = gray.shape
    cw, ch = min(tile, w - x), min(tile, h - y)
    px[:ch, :cw] = gray[y:y + ch, x:x + cw]
    blank = int(px[:ch, :cw].min()) > blank_min if ch > 0 and cw > 0 else True
    return px, blank


def tile_tensor(px: np.ndarray, size: int) -> np.ndarray:
    """A gray tile -> the model input (1, 3, size, size): bilinear resize with pixel centres aligned (OpenCV
    INTER_LINEAR), three channels, 0-1, ImageNet-normalized."""
    tile = px.shape[0]
    scale = tile / size
    s = (np.arange(size) + 0.5) * scale - 0.5
    s = np.maximum(s, 0)
    lo = np.minimum(np.floor(s).astype(np.int64), tile - 1)
    hi = np.minimum(lo + 1, tile - 1)
    f = (s - lo).astype(np.float32)
    p = px.astype(np.float32)
    rows_lo, rows_hi = p[lo], p[hi]                       # (size, tile)
    top = rows_lo[:, lo] + (rows_lo[:, hi] - rows_lo[:, lo]) * f[None, :]
    bot = rows_hi[:, lo] + (rows_hi[:, hi] - rows_hi[:, lo]) * f[None, :]
    v = np.round(top + (bot - top) * f[:, None]) / 255.0
    out = np.stack([(v - MEAN[c]) / STD[c] for c in range(3)]).astype(np.float32)
    return out[None]


def decode_tile(dets, logits, cols: int, n_classes: int, tile: int, floor: float, top_k: int) -> list[list[float]]:
    """Raw output for one tile -> boxes in tile pixels. `dets` queries x 4 (cx, cy, w, h of the tile, 0-1); `logits`
    queries x cols. The top_k of ALL (query, class) pairs down to the floor; extra columns are ignored."""
    lg = np.asarray(logits, dtype=np.float32).reshape(-1)
    d = np.asarray(dets, dtype=np.float32).reshape(-1)
    n = lg.size
    cut = math.log(floor / (1 - floor))
    kth = -math.inf
    if n > top_k:
        kth = float(np.sort(lg)[n - top_k])
    idx = [i for i in range(n) if lg[i] >= cut - 1e-6]
    idx.sort(key=lambda i: (-float(lg[i]), i))
    out = []
    for i in idx:
        v = float(lg[i])
        if v < kth:
            break
        sc = 1 / (1 + math.exp(-v))
        if sc < floor:
            break
        q, c = divmod(i, cols)
        if c >= n_classes:
            continue
        cx, cy, w, h = (float(d[q * 4 + k]) * tile for k in range(4))
        out.append([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2, sc, c])
    return out


def merge_boxes(boxes: list, merge_overlap: float, strip_separate=()) -> list:
    """One door, one box: highest score first; a box overlapping a kept one by more than merge_overlap of the smaller
    is dropped. strip_separate classes compete only among themselves."""
    order = sorted(range(len(boxes)), key=lambda i: (-boxes[i][4], i))
    sep = set(strip_separate or ())
    keep = []
    for i in order:
        b = boxes[i]
        ar = (b[2] - b[0]) * (b[3] - b[1])
        ok = True
        for k in keep:
            if (b[5] in sep) != (k[5] in sep):
                continue
            ov = max(0, min(b[2], k[2]) - max(b[0], k[0])) * max(0, min(b[3], k[3]) - max(b[1], k[1]))
            if not (ov < merge_overlap * min(ar, (k[2] - k[0]) * (k[3] - k[1]))):
                ok = False
                break
        if ok:
            keep.append(b)
    return keep


def to_page_points(boxes: list, z: float) -> list:
    return [[round(b[0] / z, 2), round(b[1] / z, 2), round(b[2] / z, 2), round(b[3] / z, 2), round(b[4], 4), b[5]] for b in boxes]


def detect_page(gray: np.ndarray, run, settings: dict = SETTINGS) -> list:
    """Every merged box on one page render (gray uint8, rendered at detect.px_per_ft), in render pixels.
    ``run(tensor) -> (dets, logits, cols)`` calls the model on one tile."""
    P, M = settings["detect"], settings["model"]
    h, w = gray.shape
    boxes = []
    for x, y in tile_origins(w, h, P["tile"], P["stride"]):
        px, blank = cut_tile(gray, x, y, P["tile"], P["blank_min"])
        if blank:
            continue
        dets, logits, cols = run(tile_tensor(px, P["input"]))
        for b in decode_tile(dets, logits, cols, len(M["classes"]), P["tile"], P["floor"], P["top_k"]):
            boxes.append([b[0] + x, b[1] + y, b[2] + x, b[3] + y, b[4], b[5]])
    return merge_boxes(boxes, P["merge_overlap"], P.get("strip_separate") or [])


# ── fusion with the linework reader (fuse.ts: what the detector ADDS) ─────────

def _area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _inter(a, b):
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def reader_box(at, width_in: float, ppf: float) -> list:
    """A reader door's box in page points: its hinge (or pair centre) with the leaf width all round."""
    r = max(float(width_in or 36) / 12.0 * ppf, 1e-6)
    return [at[0] - r, at[1] - r, at[0] + r, at[1] + r]


def fuse(reader_boxes: list, det: list, ppf: float, settings: dict = SETTINGS) -> dict:
    """Which detector boxes are doors the reader did not find, and which reader doors a detector box agrees with.
    fuse.ts's rule: a box at or above its class minimum is added where no reader door is — not overlapping one by
    more than 20% of the smaller box, its centre not within 1 ft of one, not overlapping an added one by more than
    30%. Classes with no minimum (pocket, elevator) are never added. Boxes and reader boxes are in page points."""
    P = settings["fusion"]
    mins = P["class_minimums"]
    added, agreed = [], set()
    for i, v in enumerate(reader_boxes):
        for q in det:
            if q[5] in P.get("agree_classes", (0, 7)) and _inter(v, q) > 0.2 * min(_area(v), _area(q)):
                agreed.add(i)
                break
    g = ppf
    for b in sorted(det, key=lambda q: -q[4]):
        c = b[5]
        mn = mins.get(str(c))
        if mn is None or b[4] < mn:
            continue
        ar = _area(b)
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if any(_inter(b, v) > 0.2 * min(ar, _area(v)) or (v[0] - g <= cx <= v[2] + g and v[1] - g <= cy <= v[3] + g)
               for v in reader_boxes):
            continue
        if any(_inter(b, q) > 0.3 * min(ar, _area(q)) for q in added):
            continue
        added.append(b)
    # swingAdd.ts, first step: a swing box (class 0) of score >= swing_box.min where no reader door or added box is.
    # The open-source pass then fits the doorway line to the ink (swingfit.ts); Premium counts doors, so the box's
    # centre is the door's place and the box is shown for review — no line is invented.
    sw = P["swing_box"]
    if sw.get("off"):
        return {"added": added, "agreed": sorted(agreed)}
    taken = [list(v) for v in reader_boxes] + [list(q[:4]) for q in added]
    for b in sorted((q for q in det if q[5] == 0 and q[4] >= sw["min"]), key=lambda q: -q[4]):
        ar = _area(b)
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if any(_inter(b, v) > 0.2 * min(ar, _area(v)) or (v[0] <= cx <= v[2] and v[1] <= cy <= v[3]) for v in taken):
            continue
        added.append(b)
        taken.append(list(b[:4]))
    return {"added": added, "agreed": sorted(agreed)}
