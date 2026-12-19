"""Training and ONNX export recipe for ScanSegUNet (Apache-2.0).

Trains on synthetic architectural floorplan tiles with BCE + Soft Dice loss,
exports to ONNX opset 17, verifies with onnx.checker and onnxruntime parity.

Usage:
    python scripts/scan_seg/train.py --epochs 12 --samples 240 --out backend/os_models/scan_seg_unet_v1.onnx
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import time

import numpy as np
import onnx
import onnxruntime as ort
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

from dataset import generate_plan_sample
from model import ScanSegUNet


class SyntheticPlanDataset(Dataset):
    def __init__(self, n: int, size: int, seed_offset: int = 0) -> None:
        self.n = n
        self.size = size
        self.seed_offset = seed_offset

    def __len__(self) -> int:
        return self.n

    def __getitem__(self, idx: int):
        img, mask, _ = generate_plan_sample(self.size, self.size, seed=self.seed_offset + idx, degrade=True)
        x = torch.from_numpy(img.transpose(2, 0, 1).astype(np.float32) / 255.0)
        y = torch.from_numpy(mask)
        return x, y


def bce_dice_loss(logits: torch.Tensor, targets: torch.Tensor) -> torch.Tensor:
    # Upweight wall (0) and opening (1) channels since they are sparser than room (2)
    weights = torch.tensor([2.5, 3.0, 1.0], device=logits.device).view(1, 3, 1, 1)
    bce = F.binary_cross_entropy_with_logits(logits, targets, reduction="none")
    bce = (bce * weights).mean()

    probs = torch.sigmoid(logits)
    dims = (0, 2, 3)
    inter = (probs * targets).sum(dims)
    union = probs.sum(dims) + targets.sum(dims)
    dice = 1.0 - (2.0 * inter + 1e-4) / (union + 1e-4)
    return bce + dice.mean()


def train_and_export(args: argparse.Namespace) -> None:
    torch.manual_seed(42)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = ScanSegUNet(in_channels=3, num_classes=3, base=args.base).to(device)
    n_params = sum(p.numel() for p in model.parameters())
    print(f"ScanSegUNet params: {n_params:,} | device: {device}")

    ds = SyntheticPlanDataset(args.samples, args.tile_size, seed_offset=1000)
    dl = DataLoader(ds, batch_size=args.batch_size, shuffle=True, num_workers=0)

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs)

    t0 = time.time()
    for ep in range(1, args.epochs + 1):
        model.train()
        total_loss = 0.0
        for xb, yb in dl:
            xb, yb = xb.to(device), yb.to(device)
            opt.zero_grad()
            loss = bce_dice_loss(model(xb), yb)
            loss.backward()
            opt.step()
            total_loss += float(loss.item()) * xb.size(0)
        sched.step()
        print(f"Epoch {ep:02d}/{args.epochs}  loss={total_loss / len(ds):.4f}  elapsed={time.time() - t0:.1f}s")

    model.eval().cpu()
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    dummy = torch.randn(1, 3, 512, 512)
    torch.onnx.export(
        model,
        dummy,
        str(out_path),
        opset_version=17,
        dynamo=False,
        input_names=["input"],
        output_names=["logits"],
        dynamic_axes={"input": {0: "batch", 2: "height", 3: "width"},
                      "logits": {0: "batch", 2: "height", 3: "width"}},
    )
    onnx_model = onnx.load(str(out_path))
    onnx.checker.check_model(onnx_model)

    # Verify numerical parity against onnxruntime
    sess = ort.InferenceSession(str(out_path), providers=["CPUExecutionProvider"])
    test_x = torch.rand(1, 3, 512, 512)
    with torch.no_grad():
        pt_out = model(test_x).numpy()
    ort_out = sess.run(["logits"], {"input": test_x.numpy()})[0]
    max_diff = float(np.max(np.abs(pt_out - ort_out)))

    raw = out_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    print(f"Exported: {out_path} ({len(raw):,} bytes, sha256={sha[:16]}..., max_diff={max_diff:.2e})")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--epochs", type=int, default=12)
    p.add_argument("--samples", type=int, default=192)
    p.add_argument("--batch-size", type=int, default=8)
    p.add_argument("--tile-size", type=int, default=256)
    p.add_argument("--base", type=int, default=20)
    p.add_argument("--lr", type=float, default=3e-3)
    p.add_argument("--out", type=str, default="backend/os_models/scan_seg_unet_v1.onnx")
    train_and_export(p.parse_args())
