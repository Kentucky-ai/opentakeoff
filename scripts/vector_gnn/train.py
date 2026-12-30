"""Train VectorGraphNet (#628) on procedural architectural vector plans."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.vector_gnn.dataset import CLASSES, NUM_CLASSES, build_split
from scripts.vector_gnn.model import VectorGraphNet, build_graph_and_features, export_weights_json


def _to_tensors(sheet):
    x_np, edges_np = build_graph_and_features(sheet)
    x = torch.from_numpy(x_np)
    edges = [(torch.from_numpy(s), torch.from_numpy(d)) for s, d in edges_np]
    y = torch.tensor(sheet.labels, dtype=torch.long)
    return x, edges, y


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=35)
    ap.add_argument("--lr", type=float, default=3e-3)
    ap.add_argument("--train-sheets", type=int, default=48)
    ap.add_argument("--val-sheets", type=int, default=12)
    ap.add_argument("--out-js", type=Path, default=ROOT / "frontend" / "src" / "lib" / "vectorGnnWeights.json")
    ap.add_argument("--out-py", type=Path, default=ROOT / "backend" / "os_models" / "vector_gnn_weights.json")
    args = ap.parse_args()

    torch.manual_seed(42)
    np.random.seed(42)

    t0 = time.perf_counter()
    train_sheets, val_sheets, _, _ = build_split(n_train=args.train_sheets, n_val=args.val_sheets)
    train_data = [_to_tensors(s) for s in train_sheets]
    val_data = [_to_tensors(s) for s in val_sheets]
    print(f"Prepared {len(train_data)} train / {len(val_data)} val graphs in {time.perf_counter() - t0:.2f}s")

    # Compute class weights (inverse sqrt frequency, clamped)
    counts = np.zeros(NUM_CLASSES, dtype=np.float64)
    for _, _, y in train_data:
        counts += np.bincount(y.numpy(), minlength=NUM_CLASSES)
    weights = 1.0 / np.sqrt(np.maximum(counts, 1.0))
    weights = weights / np.mean(weights)
    weights = np.clip(weights, 0.3, 4.0)
    class_weights = torch.tensor(weights, dtype=torch.float32)

    model = VectorGraphNet()
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs)
    loss_fn = nn.CrossEntropyLoss(weight=class_weights)

    best_val_acc = 0.0
    best_state = None
    rng = np.random.default_rng(42)

    for epoch in range(1, args.epochs + 1):
        model.train()
        order = rng.permutation(len(train_data))
        total_loss = 0.0
        for idx in order:
            x, edges, y = train_data[idx]
            # Layer-dropout augmentation: 50% of steps mask layer features
            if rng.random() < 0.5:
                x_in = x.clone()
                x_in[:, 24:28] = 0.0
            else:
                x_in = x
            opt.zero_grad()
            logits = model(x_in, edges)
            loss = loss_fn(logits, y)
            loss.backward()
            opt.step()
            total_loss += float(loss.item())
        sched.step()

        # Validation
        model.eval()
        correct = 0
        total = 0
        with torch.no_grad():
            for x, edges, y in val_data:
                preds = model(x, edges).argmax(dim=-1)
                correct += int((preds == y).sum().item())
                total += int(y.numel())
        val_acc = correct / max(total, 1)
        if val_acc >= best_val_acc:
            best_val_acc = val_acc
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
        if epoch == 1 or epoch % 5 == 0 or epoch == args.epochs:
            print(f"epoch {epoch:2d}/{args.epochs}  loss={total_loss/len(train_data):.4f}  val_acc={val_acc:.4f}")

    if best_state is not None:
        model.load_state_dict(best_state)
    export_weights_json(model, args.out_js)
    export_weights_json(model, args.out_py)
    print(f"Best val_acc={best_val_acc:.4f}; exported weights to {args.out_js} ({args.out_js.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
