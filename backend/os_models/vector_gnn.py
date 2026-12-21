"""Relational Graph Neural Network over vector linework (#628) — Python NumPy runtime.

Matches frontend/src/lib/vectorGnn.js and scripts/vector_gnn/model.py with zero
PyTorch dependency at inference time (NumPy only).
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import numpy as np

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
DEFAULT_CONF_THRESHOLD = 0.55

SEG_CURVE = 1
SEG_CLIP = 2
SEG_FILLONLY = 4
SEG_POLYARC = 8

_WEIGHTS_PATH = Path(__file__).resolve().parent / "vector_gnn_weights.json"
_MODEL_CACHE: dict | None = None


def _load_model() -> dict:
    global _MODEL_CACHE
    if _MODEL_CACHE is None:
        payload = json.loads(_WEIGHTS_PATH.read_text(encoding="utf-8"))
        w = {
            k: np.asarray(v, dtype=np.float32).reshape(payload["shapes"][k])
            for k, v in payload["weights"].items()
        }
        _MODEL_CACHE = {
            "d_in": payload["d_in"],
            "hidden": payload["hidden"],
            "num_relations": payload["num_relations"],
            "num_layers": payload["num_layers"],
            "num_classes": payload["num_classes"],
            "w": w,
        }
    return _MODEL_CACHE


def _layer_flags(name: str | None) -> tuple[float, float, float, float]:
    if not name:
        return (0.0, 0.0, 0.0, 0.0)
    u = name.upper()
    if re.search(r"^(0|LAYER\d*|DEFPOINTS|G-ANNO-FLAT)$", u):
        return (0.0, 0.0, 0.0, 0.0)
    return (
        1.0 if ("WALL" in u or "PART" in u or "STRUC" in u) else 0.0,
        1.0 if ("DOOR" in u or "GLAZ" in u or "WIND" in u) else 0.0,
        1.0 if ("ANNO" in u or "DIM" in u or "TEXT" in u or "GRID" in u or "TTLB" in u) else 0.0,
        1.0 if ("FURN" in u or "MILL" in u or "CASE" in u or "PATT" in u or "HATCH" in u or "EQPM" in u) else 0.0,
    )


def _layer_norm_relu(x: np.ndarray, gamma: np.ndarray, beta: np.ndarray) -> np.ndarray:
    mean = x.mean(axis=-1, keepdims=True)
    var = ((x - mean) ** 2).mean(axis=-1, keepdims=True)
    norm = (x - mean) / np.sqrt(var + 1e-5) * gamma + beta
    return np.maximum(norm, 0.0)


def classify_vector_graph(
    segs: list[float] | np.ndarray,
    meta: list[int] | np.ndarray,
    subpaths: list[dict],
    ft_px: float,
    texts: list[dict] | None = None,
    layer_names: list[str] | None = None,
    seg_layers: list[int] | None = None,
) -> dict:
    """Classify each vector segment into one of 9 classes with confidence."""
    m = _load_model()
    n = len(meta)
    if n == 0:
        return {
            "classes": np.zeros(0, dtype=np.uint8),
            "confidences": np.zeros(0, dtype=np.float32),
            "counts": {c: 0 for c in CLASSES},
        }

    ft = max(float(ft_px), 1.0)
    s_arr = np.asarray(segs, dtype=np.float32).reshape(n, 4)
    m_arr = np.asarray(meta, dtype=np.int32)

    dx = s_arr[:, 2] - s_arr[:, 0]
    dy = s_arr[:, 3] - s_arr[:, 1]
    lens = np.hypot(dx, dy)
    lens_ft = lens / ft
    safe_l = np.maximum(lens, 1e-6)
    ux = dx / safe_l
    uy = dy / safe_l
    mx = 0.5 * (s_arr[:, 0] + s_arr[:, 2])
    my = 0.5 * (s_arr[:, 1] + s_arr[:, 3])

    pens = (m_arr >> 4) & 0x0F
    long_mask = lens_ft >= 1.5
    if np.any(long_mask):
        vals, counts = np.unique(pens[long_mask], return_counts=True)
        modal_pen = float(vals[np.argmax(counts)])
    else:
        modal_pen = float(np.median(pens))
    max_pen = max(float(np.max(pens)), 1.0)

    sp_closed = np.zeros(n, dtype=np.float32)
    sp_cnt_log = np.zeros(n, dtype=np.float32)
    sp_aspect = np.zeros(n, dtype=np.float32)
    sp_area_log = np.zeros(n, dtype=np.float32)
    closed_boxes = []
    for sp in subpaths:
        i0, i1 = max(0, sp.get("i0", 0)), min(n, sp.get("i1", 0))
        w_ft = max((sp.get("x1", 0.0) - sp.get("x0", 0.0)) / ft, 0.0)
        h_ft = max((sp.get("y1", 0.0) - sp.get("y0", 0.0)) / ft, 0.0)
        cnt = max(i1 - i0, 1)
        asp = min(w_ft, h_ft) / max(w_ft, h_ft, 1e-3)
        area_l = math.log1p(w_ft * h_ft) / 6.0
        cl = 1.0 if sp.get("closed") else 0.0
        sp_closed[i0:i1] = cl
        sp_cnt_log[i0:i1] = math.log1p(cnt) / 4.0
        sp_aspect[i0:i1] = asp
        sp_area_log[i0:i1] = area_l
        if cl and 0.2 < w_ft < 30.0 and 0.2 < h_ft < 30.0:
            closed_boxes.append((i0, i1, sp["x0"], sp["y0"], sp["x1"], sp["y1"]))

    near_text = np.zeros(n, dtype=np.float32)
    if texts:
        pad = 0.25 * ft
        for t in texts:
            hit = (
                (mx >= t["x"] - pad)
                & (mx <= t["x"] + t["w"] + pad)
                & (my >= t["y"] - pad)
                & (my <= t["y"] + t["h"] + pad)
            )
            near_text[hit] = 1.0

    cell = 2.0 * ft
    grid: dict[tuple[int, int], list[int]] = {}
    for i in range(n):
        cx0 = int(math.floor(min(s_arr[i, 0], s_arr[i, 2]) / cell))
        cx1 = int(math.floor(max(s_arr[i, 0], s_arr[i, 2]) / cell))
        cy0 = int(math.floor(min(s_arr[i, 1], s_arr[i, 3]) / cell))
        cy1 = int(math.floor(max(s_arr[i, 1], s_arr[i, 3]) / cell))
        if (cx1 - cx0 + 1) * (cy1 - cy0 + 1) > 64:
            cx0 = cx1 = int(math.floor(mx[i] / cell))
            cy0 = cy1 = int(math.floor(my[i] / cell))
        for cx in range(cx0, cx1 + 1):
            for cy in range(cy0, cy1 + 1):
                grid.setdefault((cx, cy), []).append(i)

    adj_src, adj_dst = [], []
    col_src, col_dst = [], []
    par_src, par_dst = [], []
    cont_src, cont_dst = [], []

    adj_tol, col_lat, col_gap, par_min, par_max = 0.18 * ft, 0.12 * ft, 1.5 * ft, 0.10 * ft, 1.8 * ft
    local_density = np.zeros(n, dtype=np.float32)
    has_wall_pair = np.zeros(n, dtype=np.float32)
    has_regular_pitch = np.zeros(n, dtype=np.float32)

    for i in range(n):
        if m_arr[i] & SEG_CLIP:
            continue
        cx, cy = int(math.floor(mx[i] / cell)), int(math.floor(my[i] / cell))
        cands = []
        seen = {i}
        for dx_c in (-1, 0, 1):
            for dy_c in (-1, 0, 1):
                for j in grid.get((cx + dx_c, cy + dy_c), ()):
                    if j not in seen:
                        seen.add(j)
                        cands.append(j)
                        if len(cands) >= 64:
                            break
                if len(cands) >= 64:
                    break
            if len(cands) >= 64:
                break
        local_density[i] = math.log1p(len(cands)) / 5.0
        ax1, ay1, ax2, ay2 = s_arr[i]
        par_offsets = []
        for j in cands:
            if m_arr[j] & SEG_CLIP:
                continue
            bx1, by1, bx2, by2 = s_arr[j]
            d_ee = min(
                math.hypot(ax1 - bx1, ay1 - by1),
                math.hypot(ax1 - bx2, ay1 - by2),
                math.hypot(ax2 - bx1, ay2 - by1),
                math.hypot(ax2 - bx2, ay2 - by2),
            )
            if d_ee <= adj_tol:
                adj_src.append(j); adj_dst.append(i)
            else:
                for px, py in ((bx1, by1), (bx2, by2)):
                    t = (px - ax1) * ux[i] + (py - ay1) * uy[i]
                    if 0.0 <= t <= lens[i] and abs((px - ax1) * uy[i] - (py - ay1) * ux[i]) <= adj_tol:
                        adj_src.append(j); adj_dst.append(i)
                        break

            if abs(ux[i] * ux[j] + uy[i] * uy[j]) >= 0.985:
                lat = abs((mx[j] - ax1) * uy[i] - (my[j] - ay1) * ux[i])
                t0 = (bx1 - ax1) * ux[i] + (by1 - ay1) * uy[i]
                t1 = (bx2 - ax1) * ux[i] + (by2 - ay1) * uy[i]
                lo_t, hi_t = min(t0, t1), max(t0, t1)
                overlap = min(lens[i], hi_t) - max(0.0, lo_t)
                gap = max(0.0, -hi_t, lo_t - lens[i])
                if lat <= col_lat and gap <= col_gap:
                    col_src.append(j); col_dst.append(i)
                elif par_min <= lat <= par_max and overlap > 0.25 * ft and overlap >= 0.12 * max(float(lens[i]), float(lens[j])):
                    par_src.append(j); par_dst.append(i)
                    par_offsets.append(lat)
                    if 0.25 * ft <= lat <= 1.1 * ft and lens_ft[i] >= 1.5 and lens_ft[j] >= 1.5:
                        has_wall_pair[i] = 1.0

        if len(par_offsets) >= 3:
            par_offsets.sort()
            diffs = [par_offsets[k + 1] - par_offsets[k] for k in range(len(par_offsets) - 1) if par_offsets[k + 1] - par_offsets[k] > 0.1 * ft]
            if len(diffs) >= 2:
                med = float(np.median(diffs))
                if med > 0 and sum(1 for d in diffs if abs(d - med) <= 0.25 * med) >= 0.65 * len(diffs):
                    has_regular_pitch[i] = 1.0

    for i0, i1, bx0, by0, bx1, by1 in closed_boxes:
        inside = np.where((mx >= bx0) & (mx <= bx1) & (my >= by0) & (my <= by1))[0]
        if len(inside) > 64:
            inside = inside[:64]
        for j in inside:
            if not (i0 <= j < i1):
                cont_src.append(i0); cont_dst.append(int(j))
                cont_src.append(int(j)); cont_dst.append(i0)

    edges = [
        (np.asarray(adj_src, dtype=np.int64), np.asarray(adj_dst, dtype=np.int64)),
        (np.asarray(col_src, dtype=np.int64), np.asarray(col_dst, dtype=np.int64)),
        (np.asarray(par_src, dtype=np.int64), np.asarray(par_dst, dtype=np.int64)),
        (np.asarray(cont_src, dtype=np.int64), np.asarray(cont_dst, dtype=np.int64)),
    ]

    adj_deg = np.bincount(edges[0][1], minlength=n) if len(adj_dst) else np.zeros(n)
    col_deg = np.bincount(edges[1][1], minlength=n) if len(col_dst) else np.zeros(n)
    par_deg = np.bincount(edges[2][1], minlength=n) if len(par_dst) else np.zeros(n)

    x = np.zeros((n, m["d_in"]), dtype=np.float32)
    x[:, 0] = np.log1p(lens_ft) / 4.0
    x[:, 1] = np.minimum(lens_ft / 20.0, 1.0)
    x[:, 2] = np.abs(ux)
    x[:, 3] = np.abs(uy)
    x[:, 4] = ((np.abs(ux) > 0.995) | (np.abs(uy) > 0.995)).astype(np.float32)
    x[:, 5] = ((np.abs(ux) > 0.2) & (np.abs(uy) > 0.2)).astype(np.float32)
    x[:, 6] = ((m_arr & SEG_CURVE) != 0).astype(np.float32)
    x[:, 7] = ((m_arr & SEG_POLYARC) != 0).astype(np.float32)
    x[:, 8] = sp_closed
    x[:, 9] = sp_cnt_log
    x[:, 10] = sp_aspect
    x[:, 11] = sp_area_log
    x[:, 12] = near_text
    x[:, 13] = pens / max_pen
    x[:, 14] = (pens > modal_pen).astype(np.float32)
    x[:, 15] = (pens - modal_pen) / 4.0
    x[:, 16] = ((m_arr & SEG_FILLONLY) != 0).astype(np.float32)
    x[:, 17] = (lens_ft < 0.35).astype(np.float32)
    x[:, 18] = np.log1p(adj_deg) / 3.0
    x[:, 19] = np.log1p(col_deg) / 3.0
    x[:, 20] = np.log1p(par_deg) / 3.0
    x[:, 21] = local_density
    x[:, 22] = has_regular_pitch
    x[:, 23] = has_wall_pair
    if layer_names and seg_layers:
        for i in range(n):
            li = seg_layers[i] if i < len(seg_layers) else -1
            lname = layer_names[li] if 0 <= li < len(layer_names) else None
            x[i, 24:28] = _layer_flags(lname)

    w = m["w"]
    h = _layer_norm_relu(x @ w["in_proj.weight"].T + w["in_proj.bias"], w["in_norm.weight"], w["in_norm.bias"])
    for l in range(m["num_layers"]):
        out = h @ w[f"layers.{l}.self_lin.weight"].T + w[f"layers.{l}.self_lin.bias"]
        for r, (src, dst) in enumerate(edges):
            if src.size == 0:
                continue
            agg = np.zeros_like(h)
            np.add.at(agg, dst, h[src])
            deg = np.bincount(dst, minlength=n).astype(np.float32)[:, None]
            agg = agg / np.maximum(deg, 1.0)
            out = out + agg @ w[f"layers.{l}.rel_lins.{r}.weight"].T
        h = h + _layer_norm_relu(out, w[f"layers.{l}.norm.weight"], w[f"layers.{l}.norm.bias"])

    logits = h @ w["head.weight"].T + w["head.bias"]
    logits -= logits.max(axis=-1, keepdims=True)
    probs = np.exp(logits)
    probs /= probs.sum(axis=-1, keepdims=True)
    cls_idx = probs.argmax(axis=-1).astype(np.uint8)
    confs = probs.max(axis=-1).astype(np.float32)
    counts = {name: int((cls_idx == idx).sum()) for idx, name in enumerate(CLASSES)}
    return {"classes": cls_idx, "confidences": confs, "counts": counts}
