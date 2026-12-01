"""Door detector (the door model in My models, phase 5): the OpenTakeoff ONNX door detector on a Modal L4, scale-to-zero.

A REFERENCE SERVER, not deployed by the app. The open-source app runs this model in the browser on WebGPU; Premium
calls it as a paid model on the Kentucky AI platform (POST /api/ka/v1/models/<slug>/predict, backend/door_detect.py).
This file is what the platform needs to host: the pinned weights, a GPU, and this predict contract.

Model: Kentucky-ai/opentakeoff-door-detector, pinned revision + file + sha256 from backend/door_detect_settings.json
(the open-source doorDetectSettings.json, unchanged). The weights are downloaded once into a Volume and their sha256
is checked before the session is built; a mismatch refuses to serve.

In:  POST /v1/detect, JSON {"inputs": {"image_png_b64": <the sheet rendered as PNG at px_per_ft>, "px_per_ft": 20}}.
Out: {"boxes": [[x0, y0, x1, y1, score, class]] in render px, "timing": {"run_s"}, "model": {...}}.
Tiling, input tensor, decoding and merging are backend/door_detect_core.py (the published runner's steps), shipped
into the image, so the hosted run and the open-source browser run of one render give the same boxes.

Secrets: Modal Secret 'otp-door-detect' holding DOOR_DETECT_KEY, the key the platform's model router sends as x-api-key.
Deploy (by the platform, if it hosts the model on Modal): modal deploy deploy/modal/door_detect_app.py"""
import hashlib
import io
import json
import time
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = json.loads((ROOT / "backend" / "door_detect_settings.json").read_text())
MODEL = SETTINGS["model"]

image = (modal.Image.debian_slim(python_version="3.11")
         .pip_install("onnxruntime-gpu==1.22.0", "numpy<3", "pillow", "huggingface_hub", "fastapi[standard]")
         .add_local_file(ROOT / "backend" / "door_detect_settings.json", "/app/door_detect_settings.json")
         .add_local_file(ROOT / "backend" / "door_detect_core.py", "/app/door_detect_core.py"))
app = modal.App("otp-door-detect", image=image)
weights = modal.Volume.from_name("otp-door-detect-weights", create_if_missing=True)


@app.cls(gpu="L4", volumes={"/weights": weights}, secrets=[modal.Secret.from_name("otp-door-detect")], timeout=300,
         scaledown_window=60, min_containers=0, max_containers=4)
class Detector:
    @modal.enter()
    def load(self):
        import sys
        sys.path.insert(0, "/app")
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        path = Path(hf_hub_download(MODEL["repo"], MODEL["file"], revision=MODEL["revision"], cache_dir="/weights"))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != MODEL["sha256"]:
            raise RuntimeError(f"door detector weights do not match the pinned sha256 ({digest})")
        weights.commit()
        self.session = ort.InferenceSession(str(path), providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
        import door_detect_core
        self.core = door_detect_core

    def _run(self, tensor):
        out = self.session.run(["dets", "labels"], {"input": tensor})
        dets, labels = out[0][0], out[1][0]
        return dets, labels, labels.shape[-1]

    @modal.fastapi_endpoint(method="POST", label="otp-door-detect-detect")
    async def detect(self, request: "fastapi.Request"):   # noqa: F821
        import os

        import numpy as np
        from fastapi import HTTPException
        from PIL import Image
        if request.headers.get("x-api-key", "") != os.environ["DOOR_DETECT_KEY"]:
            raise HTTPException(401, "unauthorized")
        import base64
        inputs = (await request.json()).get("inputs") or {}
        pxf = float(inputs.get("px_per_ft", SETTINGS["detect"]["px_per_ft"]))
        if abs(pxf - SETTINGS["detect"]["px_per_ft"]) > 1e-6:
            raise HTTPException(422, f"render the sheet at {SETTINGS['detect']['px_per_ft']} px per foot")
        Image.MAX_IMAGE_PIXELS = 80_000_000
        gray = np.asarray(Image.open(io.BytesIO(base64.b64decode(inputs["image_png_b64"]))).convert("L"))
        t0 = time.time()
        boxes = self.core.detect_page(gray, self._run, SETTINGS)
        return {"boxes": [[round(float(v), 2) for v in b[:4]] + [round(float(b[4]), 4), int(b[5])] for b in boxes],
                "timing": {"run_s": round(time.time() - t0, 3)},
                "model": {"repo": MODEL["repo"], "revision": MODEL["revision"], "file": MODEL["file"], "version": SETTINGS["version"]}}
