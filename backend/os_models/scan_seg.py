"""On-device scanned sheet wall, opening, and room segmentation model server.

Serves the open-weights ScanSegUNet ONNX model from this server with zero external
network calls:
  GET /models/scan-seg/manifest.json   sha256, byte length, rev, tile config
  GET /models/scan-seg/model.onnx      ScanSegUNet (Apache-2.0)

Free for every account. Set ``OTP_SCAN_SEG=off`` or ``VITE_SCAN_SEG=off`` to disable.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse

HERE = Path(__file__).resolve().parent
MODEL_PATH = HERE / "scan_seg_unet_v1.onnx"
MODEL_REV = "scan-seg-unet-v1"
TILE_SIZE = 512
TILE_OVERLAP = 64

_SHA_MEMO: dict[str, tuple[int, str]] = {}


def enabled() -> bool:
    return (os.getenv("OTP_SCAN_SEG") or os.getenv("VITE_SCAN_SEG") or "").strip().lower() != "off"


def _file_info() -> dict | None:
    if not MODEL_PATH.is_file():
        return None
    st = MODEL_PATH.stat()
    key = str(MODEL_PATH)
    cached = _SHA_MEMO.get(key)
    if cached and cached[0] == st.st_mtime_ns:
        sha = cached[1]
    else:
        h = hashlib.sha256()
        with open(MODEL_PATH, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        sha = h.hexdigest()
        _SHA_MEMO[key] = (st.st_mtime_ns, sha)
    return {"bytes": st.st_size, "sha256": sha}


def manifest() -> dict:
    if not enabled():
        raise FileNotFoundError("on-device scan segmentation is turned off on this install")
    info = _file_info()
    if info is None:
        raise FileNotFoundError("scan_seg_unet_v1.onnx is not present")
    return {
        "rev": f"{MODEL_REV}-{info['sha256'][:12]}",
        "tileSize": TILE_SIZE,
        "overlap": TILE_OVERLAP,
        "channels": ["wall", "opening", "room"],
        "files": [
            {
                "name": "model",
                "url": "/models/scan-seg/model.onnx",
                "bytes": info["bytes"],
                "sha256": info["sha256"],
            }
        ],
    }


def router(require_auth) -> APIRouter:
    r = APIRouter()

    @r.get("/models/scan-seg/manifest.json")
    def get_manifest(_: None = Depends(require_auth)):
        try:
            return JSONResponse(manifest(), headers={"Cache-Control": "no-cache"})
        except FileNotFoundError as e:
            return JSONResponse({"detail": str(e)}, status_code=404, headers={"Cache-Control": "no-store"})

    @r.get("/models/scan-seg/model.onnx")
    def get_model(_: None = Depends(require_auth)):
        if not enabled():
            raise HTTPException(404, "on-device scan segmentation is turned off on this install")
        if not MODEL_PATH.is_file():
            raise HTTPException(404, "scan_seg_unet_v1.onnx not found")
        return FileResponse(
            MODEL_PATH,
            media_type="application/octet-stream",
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )

    return r
