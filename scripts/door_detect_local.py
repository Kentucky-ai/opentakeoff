#!/usr/bin/env python3
"""A reference door detector on CPU: the same predict contract as deploy/modal/door_detect_app.py (what the Kentucky AI
platform hosts for POST /api/ka/v1/models/<slug>/predict), for checking a platform deployment or the model locally. The pinned model file is checked against the sha256 in
backend/door_detect_settings.json before it is served.

    OTP_DOOR_MODEL_PATH=door-detector-r4-medium-fp32.onnx OTP_DOOR_DETECT_KEY=<a key you choose> \\
        python scripts/door_detect_local.py --port 8090

CPU is slow (a 1/8" sheet takes ~10 s); the hosted GPU service is what the product uses."""
import argparse
import hashlib
import io
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import door_detect_core as core  # noqa: E402


def make_app(model_path: str, key: str):
    import numpy as np
    import onnxruntime as ort
    from fastapi import FastAPI, HTTPException, Request
    from PIL import Image
    data = Path(model_path).read_bytes()
    if hashlib.sha256(data).hexdigest() != core.SETTINGS["model"]["sha256"]:
        raise SystemExit("the model file does not match the pinned sha256")
    session = ort.InferenceSession(data, providers=["CPUExecutionProvider"])

    def run(t):
        d, lab = session.run(["dets", "labels"], {"input": t})
        return d[0], lab[0], lab.shape[-1]

    app = FastAPI()

    @app.post("/v1/detect")
    async def detect(request: Request):
        if not key or request.headers.get("x-api-key", "") != key:
            raise HTTPException(401, "unauthorized")
        import base64
        Image.MAX_IMAGE_PIXELS = 80_000_000
        inputs = (await request.json()).get("inputs") or {}
        gray = np.asarray(Image.open(io.BytesIO(base64.b64decode(inputs["image_png_b64"]))).convert("L"))
        t0 = time.time()
        boxes = core.detect_page(gray, run)
        return {"boxes": [[round(float(v), 2) for v in b[:4]] + [round(float(b[4]), 4), int(b[5])] for b in boxes],
                "timing": {"run_s": round(time.time() - t0, 3)}, "model": {"file": core.SETTINGS["model"]["file"], "device": "cpu"}}

    @app.get("/v1/health")
    def health():
        return {"ok": True}
    return app


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8090)
    a = ap.parse_args()
    import uvicorn
    uvicorn.run(make_app(os.environ["OTP_DOOR_MODEL_PATH"], os.environ.get("OTP_DOOR_DETECT_KEY", "")), host="127.0.0.1", port=a.port)
