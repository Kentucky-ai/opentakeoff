"""The open-source OpenTakeoff app's on-device OCR, run on this computer: the offline reader of a scanned price list or a
photo of a quote when Kentucky AI's hosted price-list reader cannot be reached (costbook_imports.document_read).

The code is the open-source app's own (``frontend/src/lib/os/ocr``, verbatim from Kentucky-ai/opentakeoff
web/src/lib/ocr @ 2950ae40, AGPL-3.0) run in Node by ``mcp/scripts/os_ocr_cli.mjs``: ppu-paddle-ocr 6.6.0 (MIT) on
onnxruntime-node (MIT) with PaddlePaddle's PP-OCRv5 mobile detection and English recognition models (Apache-2.0, the
model cards' licence), pinned below to the same Hugging Face commits and sha256 as the open-source app's
``web/scripts/stage-ocr-model.mjs``. The models (12.7 MB) are fetched once into the user's cache the first time a scan is
read offline, or found in ``OTP_OCR_MODEL_DIR`` (det.onnx, rec.onnx); nothing else is downloaded and no page leaves the
computer. The character dictionary is committed (``mcp/scripts/os_ocr/ppocrv5_en_dict.txt``, from the open-source
repository).

Nothing here is the Plan Indexer's reading code: no ``reading/sidecar`` module, no RapidOCR, no table reader.
"""
from __future__ import annotations

import durable
import hashlib
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "mcp" / "scripts" / "os_ocr_cli.mjs"
DICT = ROOT / "mcp" / "scripts" / "os_ocr" / "ppocrv5_en_dict.txt"
DICT_SHA256 = "c60d46e9e01d500ed6388fe8681051eac9cf6692e0d57238315be171927a0a1b"
MODEL_REV = "ppocrv5-mobile-en-1"
_HF = "https://huggingface.co/{repo}/resolve/{commit}/inference.onnx"
MODELS = {
    "det": {"repo": "PaddlePaddle/PP-OCRv5_mobile_det_onnx", "commit": "e6f4fa85f00e168c862bc462aebca69eef9b3d3d",
            "bytes": 4826518, "sha256": "a431985659dc921974177a95adcfbb90fd9e51989a5e04d70d0b75f597b6e61d"},
    "rec": {"repo": "PaddlePaddle/en_PP-OCRv5_mobile_rec_onnx", "commit": "3fafbc3b5dcf93dd72add9f48368be8a3a2cd33b",
            "bytes": 7848423, "sha256": "b5f833dfc5d0eb71da397b4efa06ebeee9b431b690a47d6af40d77d8eabc557f"},
}
READER = f"opentakeoff-os-ocr@2950ae40 {MODEL_REV}"
TIMEOUT_S = float(os.environ.get("OTP_OS_OCR_TIMEOUT_S", "600"))


class Unavailable(RuntimeError):
    """The open-source OCR cannot run here: no Node, no OCR packages, or the models are missing and cannot be fetched."""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _cache_dir() -> Path:
    import platform_compat
    return platform_compat.user_cache_dir() / "ocr" / MODEL_REV


def _candidates(name: str) -> list[Path]:
    out = []
    if os.getenv("OTP_OCR_MODEL_DIR"):
        out.append(Path(os.environ["OTP_OCR_MODEL_DIR"]).expanduser() / f"{name}.onnx")
    out.append(_cache_dir() / f"{MODELS[name]['sha256'][:16]}-{name}.onnx")
    return out


def _have(name: str) -> Path | None:
    for c in _candidates(name):
        if c.is_file() and c.stat().st_size == MODELS[name]["bytes"]:
            return c
    return None


def _fetch(name: str) -> Path:
    m = MODELS[name]
    dest = _candidates(name)[-1]
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(f".{os.getpid()}.part")   # parallel first uses (test workers, two imports) each write their own
    import httpx
    try:
        with httpx.stream("GET", _HF.format(**m), follow_redirects=True, timeout=httpx.Timeout(30.0, read=120.0)) as r:
            if r.status_code != 200:
                raise Unavailable(f"the text-recognition model could not be downloaded ({r.status_code})")
            with open(tmp, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
    except httpx.HTTPError as e:
        tmp.unlink(missing_ok=True)
        raise Unavailable("the text-recognition model is downloaded once (13 MB) the first time a scan is read on this "
                          "computer, and it could not be reached") from e
    if tmp.stat().st_size != m["bytes"] or _sha256(tmp) != m["sha256"]:
        tmp.unlink(missing_ok=True)
        raise Unavailable("the downloaded text-recognition model is not the pinned file (sha256 mismatch)")
    durable.os_replace(tmp, dest)
    return dest


def models() -> dict:
    """{det, rec, dict}: paths of the pinned model files, fetched on first use. Raises Unavailable."""
    if not DICT.is_file() or _sha256(DICT) != DICT_SHA256:
        raise Unavailable("the text-recognition dictionary is missing")
    return {"det": str(_have("det") or _fetch("det")), "rec": str(_have("rec") or _fetch("rec")), "dict": str(DICT)}


def read_pages(pdf: str, pages: list[int], model_paths: dict | None = None) -> dict[int, list[dict]]:
    """{page: [{text, bbox (pt, top-left origin), conf}]} for each page of ``pdf``, read by the open-source OCR."""
    import platform_compat
    node = platform_compat.node_bin()
    if not node:
        raise Unavailable("text recognition needs Node.js on this computer")
    job = {"path": str(pdf), "pages": [int(p) for p in pages], "models": model_paths or models()}
    try:
        proc = subprocess.run([node, str(CLI)], input=json.dumps(job).encode(), capture_output=True, timeout=TIMEOUT_S,
                              check=False)
    except subprocess.TimeoutExpired as e:
        raise Unavailable("text recognition took too long") from e
    if proc.returncode != 0:
        tail = " | ".join(proc.stderr.decode("utf-8", "replace").strip().splitlines()[-3:])[:400]
        raise Unavailable(f"text recognition failed: {tail}")
    reply = json.loads(proc.stdout or b"{}")
    return {int(p["page"]): p["words"] for p in reply.get("pages") or []}
