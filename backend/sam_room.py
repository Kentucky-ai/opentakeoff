"""SAM2 click-to-room inference (VIS-E-014 sam2-room-v1) — the mask half of the
trace-room-sam engine conversation.

The geometry stays in JS (mcp/sam.js runs traceRegion → snapVertices →
straightenDoorRuns — the SAME ring pipeline as the vector tier); this module
only answers "here is the model's mask for that window". Encoder runs here
(once per sheet window, LRU-cached — the 07-31 hybrid-serving decision);
decoder runs here for the agent path and in-browser for the canvas path later,
same ONNX artifact both places.

Model contract (blueprint-vision/scripts/export_onnx.py):
  encoder  pixel_values (1,3,1024,1024) f32 ImageNet-normalized -> f0, f1, emb
  decoder  f0, f1, emb, points (1,1,N,2 in 1024 space), labels (1,1,N i64)
           -> mask_logits (1,3,256,256), iou_scores (1,3)
Preprocessing parity: plain square resize + ImageNet norm (verified 2e-7 vs
Sam2Processor on 2026-08-01) — render the window as a SQUARE crop at px=1024
and the resize has already happened in the sheet renderer.
"""
from __future__ import annotations

import base64
import threading
from collections import OrderedDict
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

import config

_MEAN = (0.485, 0.456, 0.406)
_STD = (0.229, 0.224, 0.225)
_LOCK = threading.Lock()
_SESS: dict | None = None
_EMBED_CACHE: OrderedDict = OrderedDict()   # (source, sheet, crop) -> (f0, f1, emb)
_EMBED_CACHE_MAX = 8                        # ~16 MB fp32 each — bounded, per process


def available() -> bool:
    if not config.SAM_MODELS_DIR:
        return False
    d = Path(config.SAM_MODELS_DIR)
    return (d / "sam2_room_encoder.onnx").exists() and (d / "sam2_room_decoder.onnx").exists()


def _sessions() -> dict:
    global _SESS
    with _LOCK:
        if _SESS is None:
            import onnxruntime as ort
            d = Path(config.SAM_MODELS_DIR)
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            _SESS = {
                "enc": ort.InferenceSession(str(d / "sam2_room_encoder.onnx"),
                                            opts, providers=["CPUExecutionProvider"]),
                "dec": ort.InferenceSession(str(d / "sam2_room_decoder.onnx"),
                                            opts, providers=["CPUExecutionProvider"]),
            }
        return _SESS


def _render_chw(source_dir: Path, sheet_key: str, crop) -> "np.ndarray":
    """Square window crop -> (1,3,1024,1024) f32, ImageNet-normalized.
    Reuses render_sheet_image so rotation/clip behave exactly like every other
    surface that reads this sheet."""
    import numpy as np
    import io
    from PIL import Image
    import sheet_image
    png, _meta = sheet_image.render_sheet_image(source_dir, sheet_key, crop=tuple(crop), px=1024)
    with Image.open(io.BytesIO(png)) as image:
        arr = np.asarray(image.convert('RGB'), dtype=np.uint8)
    if arr.shape[0] != 1024 or arr.shape[1] != 1024:
        # page-edge clamp made the crop non-square — pad bottom/right with
        # white (paper), never distort: the model space stays 4 px per mask
        # cell and mcp/sam.js maps coordinates on that assumption
        canvas = np.full((1024, 1024, 3), 255, np.uint8)
        canvas[: min(1024, arr.shape[0]), : min(1024, arr.shape[1])] = arr[:1024, :1024]
        arr = canvas
    x = arr.astype(np.float32) / 255.0
    x = (x - np.asarray(_MEAN, np.float32)) / np.asarray(_STD, np.float32)
    return x.transpose(2, 0, 1)[None]


def _embed(source_dir: Path, sheet_key: str, crop) -> tuple:
    from pdfdoc import engine_name
    key = (engine_name(), str(source_dir), sheet_key, tuple(round(c, 6) for c in crop))
    with _LOCK:
        if key in _EMBED_CACHE:
            _EMBED_CACHE.move_to_end(key)
            return _EMBED_CACHE[key]
    px = _render_chw(source_dir, sheet_key, crop)
    enc = _sessions()["enc"]
    f0, f1, emb = enc.run(None, {"pixel_values": px})
    with _LOCK:
        _EMBED_CACHE[key] = (f0, f1, emb)
        while len(_EMBED_CACHE) > _EMBED_CACHE_MAX:
            _EMBED_CACHE.popitem(last=False)
    return f0, f1, emb


def embed_payload(source_dir: Path, sheet_key: str, crop) -> tuple[bytes, dict]:
    """The canvas half of the 07-31 hybrid-serving decision: encoder output for
    one window, fp16-packed for the browser decoder (onnxruntime-web). Returns
    (concatenated tensor bytes, meta) — meta rides a response header so the
    body stays a plain buffer. ~8 MB per window; grid-snapped windows make
    neighboring clicks cache hits on both sides."""
    import numpy as np
    f0, f1, emb = _embed(source_dir, sheet_key, crop)
    parts = [(n, np.ascontiguousarray(t.astype(np.float16)))
             for n, t in (("f0", f0), ("f1", f1), ("emb", emb))]
    meta = {"dtype": "float16",
            "tensors": [{"name": n, "shape": list(t.shape)} for n, t in parts]}
    return b"".join(t.tobytes() for _, t in parts), meta


def mask_for(source_dir: Path, sheet_key: str, req: dict) -> dict:
    """One fetch_sam answer: {"crop": [x0,y0,x1,y1] page fractions (square),
    "points": [[x,y],...] in 1024 model space, "labels": [1,...]} ->
    {"mask_b64": 256*256 bytes 0/1, "iou": float, "size": 256}.
    Errors come back as {"error": ...} so the engine can degrade cleanly."""
    import numpy as np
    try:
        crop = req["crop"]
        pts = req.get("points") or []
        lbl = req.get("labels") or [1] * len(pts)
        if not pts:
            return {"error": "no points"}
        f0, f1, emb = _embed(source_dir, sheet_key, crop)
        dec = _sessions()["dec"]
        points = np.asarray(pts, np.float32).reshape(1, 1, len(pts), 2)
        labels = np.asarray(lbl, np.int64).reshape(1, 1, len(pts))
        masks, ious = dec.run(None, {"f0": f0, "f1": f1, "emb": emb,
                                     "points": points, "labels": labels})
        k = int(np.argmax(ious[0]))
        mask = (masks[0, k] > 0).astype(np.uint8)
        return {"mask_b64": base64.b64encode(mask.tobytes()).decode("ascii"),
                "iou": float(ious[0, k]), "size": int(mask.shape[0])}
    except Exception as e:  # noqa: BLE001 — the engine surfaces it as a status
        return {"error": f"{type(e).__name__}: {e}"}
