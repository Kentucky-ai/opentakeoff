"""Unit tests for backend/os_models/vector_gnn.py (#628)."""
from __future__ import annotations

import numpy as np

from os_models.vector_gnn import CLASSES, DEFAULT_CONF_THRESHOLD, classify_vector_graph


def test_classes_and_empty_input():
    assert len(CLASSES) == 9
    assert CLASSES[0] == "wall_face"
    assert CLASSES[1] == "door_swing"
    assert 0.0 < DEFAULT_CONF_THRESHOLD < 1.0
    out = classify_vector_graph([], [], [], 18.0)
    assert out["classes"].shape == (0,)
    assert out["confidences"].shape == (0,)
    assert sum(out["counts"].values()) == 0


def test_wall_and_hatch_classification_without_layers():
    ft = 18.0
    pen = 2 << 4
    segs: list[float] = []
    meta: list[int] = []
    subpaths: list[dict] = []

    def add_wall(x0: float, y0: float, x1: float, y1: float) -> None:
        dx, dy = x1 - x0, y1 - y0
        L = float(np.hypot(dx, dy)) or 1.0
        nx, ny = -dy / L * 0.25 * ft, dx / L * 0.25 * ft
        for ax, ay, bx, by in (
            (x0 + nx, y0 + ny, x1 + nx, y1 + ny),
            (x0 - nx, y0 - ny, x1 - nx, y1 - ny),
        ):
            i0 = len(meta)
            segs.extend((ax, ay, bx, by))
            meta.append(pen)
            subpaths.append(
                {
                    "i0": i0,
                    "i1": i0 + 1,
                    "x0": min(ax, bx),
                    "y0": min(ay, by),
                    "x1": max(ax, bx),
                    "y1": max(ay, by),
                    "closed": False,
                    "flags": pen,
                }
            )

    add_wall(0, 0, 20 * ft, 0)
    add_wall(20 * ft, 0, 20 * ft, 16 * ft)
    add_wall(20 * ft, 16 * ft, 0, 16 * ft)
    add_wall(0, 16 * ft, 0, 0)
    n_wall = len(meta)

    y = 1.0 * ft
    while y < 15.0 * ft:
        i0 = len(meta)
        segs.extend((1.0 * ft, y, 19.0 * ft, y))
        meta.append(pen)
        subpaths.append(
            {"i0": i0, "i1": i0 + 1, "x0": 1.0 * ft, "y0": y, "x1": 19.0 * ft, "y1": y, "closed": False, "flags": pen}
        )
        y += 0.7 * ft

    out = classify_vector_graph(segs, meta, subpaths, ft)
    assert out["classes"].shape == (len(meta),)
    assert np.all((out["confidences"] >= 0.0) & (out["confidences"] <= 1.0))
    wall_hits = int((out["classes"][:n_wall] == 0).sum())
    hatch_hits = int((out["classes"][n_wall:] == 3).sum())
    assert wall_hits >= 6
    assert hatch_hits >= int(0.7 * (len(meta) - n_wall))
