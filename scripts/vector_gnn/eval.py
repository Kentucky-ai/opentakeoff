"""Evaluate VectorGraphNet (#628) per-class precision/recall on held-out projects."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.vector_gnn.dataset import CLASSES, NUM_CLASSES, build_split
from scripts.vector_gnn.model import VectorGraphNet, build_graph_and_features


def load_model_from_json(weights_path: Path) -> VectorGraphNet:
    import json
    payload = json.loads(weights_path.read_text(encoding="utf-8"))
    model = VectorGraphNet(
        d_in=payload["d_in"],
        hidden=payload["hidden"],
        num_classes=payload["num_classes"],
    )
    sd = {}
    for k, vals in payload["weights"].items():
        shape = payload["shapes"][k]
        sd[k] = torch.tensor(vals, dtype=torch.float32).reshape(shape)
    model.load_state_dict(sd)
    model.eval()
    return model


def eval_sheets(model: VectorGraphNet, sheets, drop_layers: bool = False):
    conf = np.zeros((NUM_CLASSES, NUM_CLASSES), dtype=np.int64)
    t_graph = 0.0
    t_infer = 0.0
    n_segs = 0
    for s in sheets:
        t0 = time.perf_counter()
        x_np, edges_np = build_graph_and_features(s)
        if drop_layers:
            x_np[:, 24:28] = 0.0
        t1 = time.perf_counter()
        x = torch.from_numpy(x_np)
        edges = [(torch.from_numpy(a), torch.from_numpy(b)) for a, b in edges_np]
        with torch.no_grad():
            preds = model(x, edges).argmax(dim=-1).numpy()
        t2 = time.perf_counter()
        t_graph += t1 - t0
        t_infer += t2 - t1
        n_segs += len(s.labels)
        for yt, yp in zip(s.labels, preds):
            conf[yt, yp] += 1
    return conf, t_graph, t_infer, n_segs


def print_report(title: str, conf: np.ndarray, t_graph: float, t_infer: float, n_segs: int) -> None:
    print(f"\n=== {title} ({n_segs} segments; graph={t_graph*1000:.1f}ms, infer={t_infer*1000:.1f}ms) ===")
    print(f"{'Class':<20s} {'Support':>8s} {'Prec':>8s} {'Recall':>8s} {'F1':>8s}")
    f1s = []
    for c, name in enumerate(CLASSES):
        tp = conf[c, c]
        fp = conf[:, c].sum() - tp
        fn = conf[c, :].sum() - tp
        sup = conf[c, :].sum()
        prec = tp / max(tp + fp, 1)
        rec = tp / max(tp + fn, 1)
        f1 = 2 * prec * rec / max(prec + rec, 1e-9)
        if sup > 0:
            f1s.append(f1)
        print(f"{name:<20s} {sup:8d} {prec:8.3f} {rec:8.3f} {f1:8.3f}")
    acc = np.trace(conf) / max(conf.sum(), 1)
    print(f"Overall Acc: {acc:.4f}   Macro-F1: {np.mean(f1s):.4f}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", type=Path, default=ROOT / "frontend" / "src" / "lib" / "vectorGnnWeights.json")
    args = ap.parse_args()

    model = load_model_from_json(args.weights)
    _, _, test_clean, test_hard = build_split()

    for label, sheets, drop in [
        ("Held-Out Clean + Hard (with available layers)", test_clean + test_hard, False),
        ("Held-Out Clean + Hard (layers stripped)", test_clean + test_hard, True),
    ]:
        conf, tg, ti, ns = eval_sheets(model, sheets, drop_layers=drop)
        print_report(label, conf, tg, ti, ns)


if __name__ == "__main__":
    main()
