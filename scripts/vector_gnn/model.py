"""Graph construction, feature extraction, and Relational GNN model for #628.

Nodes: vector segments (drawing primitives).
Edges (4 typed relations, built in O(N) via spatial hash grid):
  0: adjacency        (endpoint-to-endpoint or T-junction within 0.18 ft)
  1: collinearity     (parallel, lateral offset <= 0.12 ft, gap <= 1.5 ft)
  2: parallel_offset  (parallel, lateral offset in [0.10, 1.8] ft, overlap > 0.25 ft)
  3: containment      (segment midpoint inside another closed subpath bbox)

Node features (D_IN = 28): geometric, stylistic, local-density, optional layer cues.
Model: 3-layer Relational Message-Passing GNN (hidden = 48) -> 9-class logits.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from scripts.vector_gnn.dataset import NUM_CLASSES, SEG_CURVE, SEG_FILLONLY, SEG_POLYARC, VectorSheet

D_IN = 28
HIDDEN_DIM = 48
NUM_RELATIONS = 4
NUM_LAYERS = 3


def _layer_flags(name: str | None) -> tuple[float, float, float, float]:
    if not name:
        return (0.0, 0.0, 0.0, 0.0)
    u = name.upper()
    if re.search(r"^(0|LAYER\d*|DEFPOINTS|G-ANNO-FLAT)$", u):
        return (0.0, 0.0, 0.0, 0.0)
    is_wall = 1.0 if ("WALL" in u or "PART" in u or "STRUC" in u) else 0.0
    is_open = 1.0 if ("DOOR" in u or "GLAZ" in u or "WIND" in u) else 0.0
    is_anno = 1.0 if ("ANNO" in u or "DIM" in u or "TEXT" in u or "GRID" in u or "TTLB" in u) else 0.0
    is_furn = 1.0 if ("FURN" in u or "MILL" in u or "CASE" in u or "PATT" in u or "HATCH" in u or "EQPM" in u) else 0.0
    return (is_wall, is_open, is_anno, is_furn)


def build_graph_and_features(sheet: VectorSheet) -> tuple[np.ndarray, list[tuple[np.ndarray, np.ndarray]]]:
    """Build O(N) spatial-hash graph and 28-dim node features for a sheet."""
    ft = max(sheet.ft_px, 1.0)
    n = len(sheet.meta)
    segs = np.asarray(sheet.segs, dtype=np.float32).reshape(n, 4)
    meta = np.asarray(sheet.meta, dtype=np.int32)

    dx = segs[:, 2] - segs[:, 0]
    dy = segs[:, 3] - segs[:, 1]
    lens = np.hypot(dx, dy)
    lens_ft = lens / ft
    safe_l = np.maximum(lens, 1e-6)
    ux = dx / safe_l
    uy = dy / safe_l
    mx = 0.5 * (segs[:, 0] + segs[:, 2])
    my = 0.5 * (segs[:, 1] + segs[:, 3])

    pens = (meta >> 4) & 0x0F
    # Modal pen over segments >= 1.5 ft
    long_mask = lens_ft >= 1.5
    if np.any(long_mask):
        vals, counts = np.unique(pens[long_mask], return_counts=True)
        modal_pen = float(vals[np.argmax(counts)])
    else:
        modal_pen = float(np.median(pens)) if n > 0 else 1.0
    max_pen = max(float(np.max(pens)) if n > 0 else 1.0, 1.0)

    # Subpath stats per segment
    sp_closed = np.zeros(n, dtype=np.float32)
    sp_cnt_log = np.zeros(n, dtype=np.float32)
    sp_aspect = np.zeros(n, dtype=np.float32)
    sp_area_log = np.zeros(n, dtype=np.float32)
    closed_boxes: list[tuple[int, int, float, float, float, float]] = []
    for sp in sheet.subpaths:
        i0, i1 = sp["i0"], sp["i1"]
        w_ft = max((sp["x1"] - sp["x0"]) / ft, 0.0)
        h_ft = max((sp["y1"] - sp["y0"]) / ft, 0.0)
        cnt = max(i1 - i0, 1)
        asp = min(w_ft, h_ft) / max(w_ft, h_ft, 1e-3)
        area_l = math.log1p(w_ft * h_ft) / 6.0
        cl = 1.0 if sp.get("closed") else 0.0
        sp_closed[i0:i1] = cl
        sp_cnt_log[i0:i1] = math.log1p(cnt) / 4.0
        sp_aspect[i0:i1] = asp
        sp_area_log[i0:i1] = area_l
        if cl and w_ft > 0.2 and h_ft > 0.2 and w_ft < 30.0 and h_ft < 30.0:
            closed_boxes.append((i0, i1, sp["x0"], sp["y0"], sp["x1"], sp["y1"]))

    # Near text box
    near_text = np.zeros(n, dtype=np.float32)
    if sheet.texts:
        pad = 0.25 * ft
        for t in sheet.texts:
            tx0, ty0, tx1, ty1 = t["x"] - pad, t["y"] - pad, t["x"] + t["w"] + pad, t["y"] + t["h"] + pad
            hit = (mx >= tx0) & (mx <= tx1) & (my >= ty0) & (my <= ty1)
            near_text[hit] = 1.0

    # Spatial hash grid for O(N) edge construction
    cell = 2.0 * ft
    grid: dict[tuple[int, int], list[int]] = {}
    for i in range(n):
        cx0 = int(math.floor(min(segs[i, 0], segs[i, 2]) / cell))
        cx1 = int(math.floor(max(segs[i, 0], segs[i, 2]) / cell))
        cy0 = int(math.floor(min(segs[i, 1], segs[i, 3]) / cell))
        cy1 = int(math.floor(max(segs[i, 1], segs[i, 3]) / cell))
        # Cap huge lines to avoid flooding grid cells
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

    adj_tol = 0.18 * ft
    col_lat = 0.12 * ft
    col_gap = 1.5 * ft
    par_min = 0.10 * ft
    par_max = 1.8 * ft

    local_density = np.zeros(n, dtype=np.float32)
    has_wall_pair = np.zeros(n, dtype=np.float32)
    has_regular_pitch = np.zeros(n, dtype=np.float32)

    for i in range(n):
        cx = int(math.floor(mx[i] / cell))
        cy = int(math.floor(my[i] / cell))
        cands = set()
        for dx_c in (-1, 0, 1):
            for dy_c in (-1, 0, 1):
                for j in grid.get((cx + dx_c, cy + dy_c), ()):
                    if j != i:
                        cands.add(j)
        local_density[i] = math.log1p(len(cands)) / 5.0
        ax1, ay1, ax2, ay2 = segs[i]
        par_offsets = []
        for j in cands:
            bx1, by1, bx2, by2 = segs[j]
            # 1. Adjacency: endpoint-to-endpoint
            d_ee = min(
                math.hypot(ax1 - bx1, ay1 - by1),
                math.hypot(ax1 - bx2, ay1 - by2),
                math.hypot(ax2 - bx1, ay2 - by1),
                math.hypot(ax2 - bx2, ay2 - by2),
            )
            if d_ee <= adj_tol:
                adj_src.append(j)
                adj_dst.append(i)
            else:
                # T-junction: endpoint of j near segment i
                for px, py in ((bx1, by1), (bx2, by2)):
                    t = ((px - ax1) * ux[i] + (py - ay1) * uy[i])
                    if 0.0 <= t <= lens[i]:
                        lat = abs((px - ax1) * uy[i] - (py - ay1) * ux[i])
                        if lat <= adj_tol:
                            adj_src.append(j)
                            adj_dst.append(i)
                            break

            # Parallelism check
            dot = abs(ux[i] * ux[j] + uy[i] * uy[j])
            if dot >= 0.985:
                lat = abs((mx[j] - ax1) * uy[i] - (my[j] - ay1) * ux[i])
                t0 = (bx1 - ax1) * ux[i] + (by1 - ay1) * uy[i]
                t1 = (bx2 - ax1) * ux[i] + (by2 - ay1) * uy[i]
                lo_t, hi_t = min(t0, t1), max(t0, t1)
                overlap = min(lens[i], hi_t) - max(0.0, lo_t)
                gap = max(0.0, -hi_t, lo_t - lens[i])
                if lat <= col_lat and gap <= col_gap:
                    col_src.append(j)
                    col_dst.append(i)
                elif par_min <= lat <= par_max and overlap > 0.25 * ft and overlap >= 0.12 * max(float(lens[i]), float(lens[j])):
                    par_src.append(j)
                    par_dst.append(i)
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

    # 4. Containment edges via closed_boxes
    for i0, i1, bx0, by0, bx1, by1 in closed_boxes:
        inside = np.where((mx >= bx0) & (mx <= bx1) & (my >= by0) & (my <= by1))[0]
        if len(inside) > 64:
            inside = inside[:64]
        rep = i0
        for j in inside:
            if not (i0 <= j < i1):
                cont_src.append(rep)
                cont_dst.append(int(j))
                cont_src.append(int(j))
                cont_dst.append(rep)

    edges = [
        (np.asarray(adj_src, dtype=np.int64), np.asarray(adj_dst, dtype=np.int64)),
        (np.asarray(col_src, dtype=np.int64), np.asarray(col_dst, dtype=np.int64)),
        (np.asarray(par_src, dtype=np.int64), np.asarray(par_dst, dtype=np.int64)),
        (np.asarray(cont_src, dtype=np.int64), np.asarray(cont_dst, dtype=np.int64)),
    ]

    adj_deg = np.bincount(edges[0][1], minlength=n) if len(adj_dst) else np.zeros(n)
    col_deg = np.bincount(edges[1][1], minlength=n) if len(col_dst) else np.zeros(n)
    par_deg = np.bincount(edges[2][1], minlength=n) if len(par_dst) else np.zeros(n)

    # Assemble 28 features
    x = np.zeros((n, D_IN), dtype=np.float32)
    x[:, 0] = np.log1p(lens_ft) / 4.0
    x[:, 1] = np.minimum(lens_ft / 20.0, 1.0)
    x[:, 2] = np.abs(ux)
    x[:, 3] = np.abs(uy)
    x[:, 4] = ((np.abs(ux) > 0.995) | (np.abs(uy) > 0.995)).astype(np.float32)
    x[:, 5] = ((np.abs(ux) > 0.2) & (np.abs(uy) > 0.2)).astype(np.float32)
    x[:, 6] = ((meta & SEG_CURVE) != 0).astype(np.float32)
    x[:, 7] = ((meta & SEG_POLYARC) != 0).astype(np.float32)
    x[:, 8] = sp_closed
    x[:, 9] = sp_cnt_log
    x[:, 10] = sp_aspect
    x[:, 11] = sp_area_log
    x[:, 12] = near_text
    x[:, 13] = pens / max_pen
    x[:, 14] = (pens > modal_pen).astype(np.float32)
    x[:, 15] = (pens - modal_pen) / 4.0
    x[:, 16] = ((meta & SEG_FILLONLY) != 0).astype(np.float32)
    x[:, 17] = (lens_ft < 0.35).astype(np.float32)
    x[:, 18] = np.log1p(adj_deg) / 3.0
    x[:, 19] = np.log1p(col_deg) / 3.0
    x[:, 20] = np.log1p(par_deg) / 3.0
    x[:, 21] = local_density
    x[:, 22] = has_regular_pitch
    x[:, 23] = has_wall_pair

    for i in range(n):
        li = sheet.seg_layers[i] if i < len(sheet.seg_layers) else -1
        lname = sheet.layer_names[li] if 0 <= li < len(sheet.layer_names) else None
        x[i, 24:28] = _layer_flags(lname)

    return x, edges


class RelationalLayer(nn.Module):
    def __init__(self, dim: int):
        super().__init__()
        self.self_lin = nn.Linear(dim, dim, bias=True)
        self.rel_lins = nn.ModuleList([nn.Linear(dim, dim, bias=False) for _ in range(NUM_RELATIONS)])
        self.norm = nn.LayerNorm(dim)

    def forward(self, h: torch.Tensor, edges: list[tuple[torch.Tensor, torch.Tensor]]) -> torch.Tensor:
        n = h.shape[0]
        out = self.self_lin(h)
        for r, (src, dst) in enumerate(edges):
            if src.numel() == 0:
                continue
            agg = torch.zeros_like(h)
            agg.index_add_(0, dst, h[src])
            deg = torch.zeros(n, 1, device=h.device, dtype=h.dtype)
            deg.index_add_(0, dst, torch.ones(dst.shape[0], 1, device=h.device, dtype=h.dtype))
            agg = agg / torch.clamp(deg, min=1.0)
            out = out + self.rel_lins[r](agg)
        return F.relu(self.norm(out))


class VectorGraphNet(nn.Module):
    def __init__(self, d_in: int = D_IN, hidden: int = HIDDEN_DIM, num_classes: int = NUM_CLASSES):
        super().__init__()
        self.in_proj = nn.Linear(d_in, hidden)
        self.in_norm = nn.LayerNorm(hidden)
        self.layers = nn.ModuleList([RelationalLayer(hidden) for _ in range(NUM_LAYERS)])
        self.head = nn.Linear(hidden, num_classes)

    def forward(self, x: torch.Tensor, edges: list[tuple[torch.Tensor, torch.Tensor]]) -> torch.Tensor:
        h = F.relu(self.in_norm(self.in_proj(x)))
        for layer in self.layers:
            h = h + layer(h, edges)
        return self.head(h)


def export_weights_json(model: VectorGraphNet, out_path: Path) -> None:
    sd = model.state_dict()
    payload = {
        "version": 1,
        "d_in": D_IN,
        "hidden": HIDDEN_DIM,
        "num_relations": NUM_RELATIONS,
        "num_layers": NUM_LAYERS,
        "num_classes": NUM_CLASSES,
        "weights": {k: [round(float(v), 5) for v in t.detach().cpu().numpy().reshape(-1)] for k, t in sd.items()},
        "shapes": {k: list(t.shape) for k, t in sd.items()},
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload), encoding="utf-8")
