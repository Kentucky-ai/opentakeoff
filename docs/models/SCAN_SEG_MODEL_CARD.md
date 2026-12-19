# Model Card: `scan_seg_unet_v1` (Scanned Sheet Wall, Opening & Room Segmentation)

## Summary
- **Model ID**: `scan_seg_unet_v1`
- **Task**: Pixel-level 3-channel semantic segmentation (`wall`, `opening`, `room`) on scanned or flattened architectural floorplan sheets in the browser.
- **License**: Apache-2.0 (code, weights, training recipe, and synthetic data generator).
- **Runtime**: `onnxruntime-web` (WebGPU with WASM fallback), executed inside a dedicated Web Worker (`frontend/src/lib/scanSeg.worker.ts`) with zero external network calls.
- **Artifact**: `backend/os_models/scan_seg_unet_v1.onnx` (229,157 bytes, 53,075 parameters, ONNX opset 17).

## Architecture
- **Network**: 4-stage Depthwise-Separable U-Net (`ScanSegUNet`, `base=16`) with BatchNorm2d, ReLU6, MaxPool2d downsampling, and bilinear upsampling.
- **Input**: `[1, 3, 512, 512]` float32 RGB normalized to `[0, 1]`.
- **Output**: `[1, 3, 512, 512]` float32 logits for `[wall, opening, room]`.
- **Tiled Inference**: Full-size sheets are split into overlapping `512×512` tiles (`overlap=64`) and blended with a 2D Hann window (`frontend/src/lib/scanSegCore.js`) so memory usage stays bounded in a browser tab.

## Training Data & Licenses
| Source | License | Usage |
| --- | --- | --- |
| Procedural Architectural Plan Generator (`scripts/scan_seg/dataset.py`) | Apache-2.0 | Synthetic 2D plans with solid/double-line/poché walls, door swings, windows, room text labels, dimension lines, floor hatching, furniture, uneven illumination, Gaussian/JPEG scan noise |

No gated, research-only, or non-commercial datasets or weights are used.

## Training Recipe
Reproducible via:
```bash
python -u scripts/scan_seg/train.py --epochs 8 --samples 96 --base 16 --batch-size 8 --out backend/os_models/scan_seg_unet_v1.onnx
```
- Loss: Weighted `BCEWithLogitsLoss` (`[2.5, 3.0, 1.0]` for `[wall, opening, room]`) + Soft Dice loss.
- Optimizer: AdamW (`lr=3e-3`, `weight_decay=1e-4`), CosineAnnealingLR.

## Evaluation (Held-Out 1024×1024 Degraded Scanned Sheets)
Evaluated with `scripts/scan_seg/eval.py` across 8 held-out 1024×1024 synthetic scanned sheets (tiled `512×512`, `overlap=64`):
- **Wall IoU**: `0.924`
- **Opening IoU**: `0.628`
- **Room IoU**: `0.885`
- **Rooms within 5% area (no edits)**: `55/55 (100.0%)`

## Readability Gate & Known Failure Cases
Before running inference, `checkSheetReadability` (`frontend/src/lib/scanSegCore.js`) rejects unreadable inputs instead of returning a bad mask:
1. **Low resolution** (`min(w, h) < 400` px or `< 4 px/ft` calibrated): rejected with `low_resolution`.
2. **Angled / skewed photos** (dominant line orientation deviating `> 5°` from orthogonal axes): rejected with `angled_photo`.
3. **Blurry / low-contrast scans**: rejected with `blurry` or `low_contrast`.

**Failure cases to watch for on real-world scans**:
- **Diagonal or curved walls**: Training data is predominantly orthogonal; curved or 30°/60° walls may fragment or require vertex edits.
- **Heavy dark poché or dense cross-hatching**: Thick solid black furniture/equipment blocks can occasionally be confused with wall segments.
- **Faded or broken exterior walls**: Very faint pencil/blueprint scans can cause room polygons to bleed into margins if an opening/wall gap is missed.

## Human-in-the-Loop & Correction Capture
- All candidate room polygons land as proposals (`origin.method = "scan_seg_v1"`, `origin.source = "model-proposed"`, `origin.reviewed = false`) and never commit quantities automatically.
- Accepting, editing vertices, or dismissing a proposed room logs a labeled correction row (`proposed_verts_norm`, `corrected_verts_norm`, `vertices_moved`, `action`) to `POST /api/projects/{project_id}/scan-seg/corrections`.
