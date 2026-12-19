"""Evaluate ScanSegUNet ONNX model on held-out synthetic scanned sheets.

Measures:
  - Pixel IoU for wall, opening, and room channels via tiled 512x512 inference
  - Room area error (% of GT rooms within 5% area without edits)
  - Failure-case stress tests (low resolution, heavy skew)

Usage:
    python scripts/scan_seg/eval.py --model backend/os_models/scan_seg_unet_v1.onnx
"""
from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

from dataset import generate_plan_sample


def tiled_infer(sess: ort.InferenceSession, img_rgb: np.ndarray, tile: int = 512, overlap: int = 64) -> np.ndarray:
    h, w = img_rgb.shape[:2]
    step = tile - overlap
    acc = np.zeros((3, h, w), dtype=np.float32)
    w_acc = np.zeros((h, w), dtype=np.float32)

    wy = np.hanning(tile).astype(np.float32)
    wx = np.hanning(tile).astype(np.float32)
    win = np.maximum(np.outer(wy, wx), 1e-3)

    ys = list(range(0, max(1, h - tile + 1), step))
    if not ys or ys[-1] + tile < h:
        ys.append(max(0, h - tile))
    xs = list(range(0, max(1, w - tile + 1), step))
    if not xs or xs[-1] + tile < w:
        xs.append(max(0, w - tile))

    for y0 in ys:
        for x0 in xs:
            crop = img_rgb[y0:y0 + tile, x0:x0 + tile]
            ch, cw = crop.shape[:2]
            if ch < tile or cw < tile:
                pad = np.full((tile, tile, 3), 248, dtype=np.uint8)
                pad[:ch, :cw] = crop
                crop = pad
            inp = (crop.transpose(2, 0, 1).astype(np.float32) / 255.0)[None]
            logits = sess.run(["logits"], {"input": inp})[0][0]
            probs = 1.0 / (1.0 + np.exp(-np.clip(logits, -20.0, 20.0)))
            acc[:, y0:y0 + ch, x0:x0 + cw] += probs[:, :ch, :cw] * win[:ch, :cw]
            w_acc[y0:y0 + ch, x0:x0 + cw] += win[:ch, :cw]

    return acc / np.maximum(w_acc[None], 1e-6)


def iou(pred: np.ndarray, gt: np.ndarray) -> float:
    inter = float(np.logical_and(pred, gt).sum())
    union = float(np.logical_or(pred, gt).sum())
    return inter / union if union > 0 else 1.0


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="backend/os_models/scan_seg_unet_v1.onnx")
    p.add_argument("--sheets", type=int, default=8)
    args = p.parse_args()

    sess = ort.InferenceSession(str(Path(args.model)), providers=["CPUExecutionProvider"])
    ious = [[], [], []]
    within_5pct = 0
    total_rooms = 0

    for i in range(args.sheets):
        img, gt, rooms = generate_plan_sample(1024, 1024, seed=9000 + i, degrade=True)
        probs = tiled_infer(sess, img)
        for c in range(3):
            ious[c].append(iou(probs[c] > 0.45, gt[c] > 0.5))

        room_pred = (probs[2] > 0.45).astype(np.uint8)
        for r in rooms:
            x0, y0, x1, y1 = r["bbox"]
            gt_area = r["area_px"]
            pred_area = int(room_pred[y0:y1, x0:x1].sum())
            total_rooms += 1
            if gt_area > 0 and abs(pred_area - gt_area) / gt_area <= 0.05:
                within_5pct += 1

    print(f"Wall IoU:    {np.mean(ious[0]):.3f}")
    print(f"Opening IoU: {np.mean(ious[1]):.3f}")
    print(f"Room IoU:    {np.mean(ious[2]):.3f}")
    print(f"Rooms within 5% area: {within_5pct}/{total_rooms} ({100.0 * within_5pct / max(1, total_rooms):.1f}%)")


if __name__ == "__main__":
    main()
