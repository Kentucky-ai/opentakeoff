"""The open-source app's on-device text reader (OCR) models, served from this server.

The open-source OpenTakeoff app reads scanned sheets and the pictures on vector sheets in the browser (web/src/lib/ocr:
ppu-paddle-ocr, MIT, on onnxruntime-web; PaddlePaddle's PP-OCRv5 mobile detection and English recognition models,
Apache-2.0). Its deployments stage the models into the site at build time (web/scripts/stage-ocr-model.mjs) and the
browser downloads them from the site itself, once, after the person agrees. Premium runs the same reader, copied
verbatim into frontend/src/lib/os/ocr, and serves the same files at the same paths, staged on first request instead of at
build time:

  GET /models/ocr/manifest.json   the manifest the reader's worker checks every file against (lib/os/ocr/manifest.ts)
  GET /models/ocr/det.onnx        PP-OCRv5 mobile detection, pinned Hugging Face commit, sha256-checked
  GET /models/ocr/rec.onnx        PP-OCRv5 mobile English recognition, pinned commit, sha256-checked
  GET /models/ocr/dict.txt        its character list (committed here beside the model's inference.yml it comes from)

The fourth file the reader needs, the onnxruntime-web asyncify wasm, ships in this build (the worker's ``?url`` import);
the manifest names its length and sha256, read from the built asset. Free for every account: no Plan Indexer, no
Kentucky AI call, and nothing about a plan leaves the browser — the server only hands out the model files. This is not the
Plan Indexer's OCR. ``VITE_OCR=off`` / ``OTP_OCR=off`` turns it off (the manifest answers 404: the app says "not installed").
"""
from __future__ import annotations

import durable
import hashlib
import logging
import os
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse

log = logging.getLogger("otp.os_models")
HERE = Path(__file__).resolve().parent

# web/scripts/stage-ocr-model.mjs @ Kentucky-ai/opentakeoff 2950ae40, unchanged: the model rev and the pinned files
MODEL_REV = "ppocrv5-mobile-en-1"


def _hf(repo: str, commit: str, file: str) -> str:
    return f"https://huggingface.co/{repo}/resolve/{commit}/{file}"


MODEL_FILES = [
    {"name": "det", "file": "det.onnx",
     "url": _hf("PaddlePaddle/PP-OCRv5_mobile_det_onnx", "e6f4fa85f00e168c862bc462aebca69eef9b3d3d", "inference.onnx"),
     "bytes": 4826518, "sha256": "a431985659dc921974177a95adcfbb90fd9e51989a5e04d70d0b75f597b6e61d"},
    {"name": "rec", "file": "rec.onnx",
     "url": _hf("PaddlePaddle/en_PP-OCRv5_mobile_rec_onnx", "3fafbc3b5dcf93dd72add9f48368be8a3a2cd33b", "inference.onnx"),
     "bytes": 7848423, "sha256": "b5f833dfc5d0eb71da397b4efa06ebeee9b431b690a47d6af40d77d8eabc557f"},
]
DICT = {"name": "dict", "file": "dict.txt", "path": HERE / "ppocrv5_en_dict.txt",
        "sha256": "c60d46e9e01d500ed6388fe8681051eac9cf6692e0d57238315be171927a0a1b"}
REC_YML = {"path": HERE / "en_PP-OCRv5_mobile_rec.inference.yml",
           "sha256": "27e91d0582f40168aa218303c76e184bc78fa7a5d105aad0cfbad8458b441067"}
ORT_WASM_GLOB = "ort-wasm-simd-threaded.asyncify*.wasm"
FETCH_TIMEOUT_S = 120.0

_LOCK = threading.Lock()
_WASM_MEMO: dict = {}


class NotAvailable(Exception):
    """The reader's files cannot be served (turned off, or a model could not be fetched or failed its check)."""


def enabled() -> bool:
    return (os.getenv("OTP_OCR") or os.getenv("VITE_OCR") or "").strip().lower() != "off"


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def cache_dir() -> Path:
    """Where the downloaded models are kept: OTP_OCR_MODEL_DIR, else the per-user cache (the desktop bundle may ship
    them there already)."""
    if os.getenv("OTP_OCR_MODEL_DIR"):
        return Path(os.environ["OTP_OCR_MODEL_DIR"]).expanduser()
    import platform_compat
    return platform_compat.user_cache_dir() / "ocr-models"


def parse_character_dict(yml: str) -> list[str]:
    """stage-ocr-model.mjs parseCharacterDict: the character list from a PaddleOCR inference.yml's character_dict block."""
    lines = yml.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == "character_dict:"), -1)
    if start < 0:
        raise ValueError("no character_dict in inference.yml")
    chars = []
    for line in lines[start + 1:]:
        s = line.strip()
        if not s.startswith("- "):
            break
        v = line.split("- ", 1)[1]
        if v.startswith('"'):
            raise ValueError(f"double-quoted dict entry not supported: {v}")
        chars.append(v[1:-1].replace("''", "'") if len(v) >= 2 and v.startswith("'") and v.endswith("'") else v)
    return chars


def dict_bytes() -> bytes:
    """The committed character list, checked as the stage script checks it: its sha256, and that it is the rec model's
    character_dict laid out as blank + characters + space."""
    data = DICT["path"].read_bytes()
    yml = REC_YML["path"].read_bytes()
    if hashlib.sha256(data).hexdigest() != DICT["sha256"] or hashlib.sha256(yml).hexdigest() != REC_YML["sha256"]:
        raise NotAvailable("the committed OCR character list fails its sha256")
    if data.decode("utf-8") != "\n" + "\n".join(parse_character_dict(yml.decode("utf-8"))) + "\n":
        raise NotAvailable("ppocrv5_en_dict.txt does not match the rec model's character_dict")
    return data


def model_file(name: str) -> Path:
    """One pinned model on this computer, fetched from its pinned Hugging Face commit the first time it is asked for and
    checked against its sha256 (a file that fails is fetched again; a wrong download is never kept)."""
    spec = next((f for f in MODEL_FILES if f["file"] == name), None)
    if spec is None:
        raise KeyError(name)
    dest = cache_dir() / f"{spec['sha256'][:16]}-{spec['file']}"
    with _LOCK:
        if dest.is_file() and dest.stat().st_size == spec["bytes"]:
            return dest
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".part")
        import httpx
        got = 0
        h = hashlib.sha256()
        try:
            with httpx.stream("GET", spec["url"], follow_redirects=True, timeout=httpx.Timeout(30.0, read=FETCH_TIMEOUT_S)) as r:
                if r.status_code != 200:
                    raise NotAvailable(f"the OCR model {name} could not be downloaded ({r.status_code})")
                with open(tmp, "wb") as out:
                    for chunk in r.iter_bytes(1 << 20):
                        got += len(chunk)
                        if got > spec["bytes"]:
                            raise NotAvailable(f"the OCR model {name} is over its pinned {spec['bytes']} bytes")
                        h.update(chunk)
                        out.write(chunk)
        except httpx.HTTPError as e:
            tmp.unlink(missing_ok=True)
            raise NotAvailable(f"the OCR model {name} could not be downloaded; try again when online") from e
        except NotAvailable:
            tmp.unlink(missing_ok=True)
            raise
        if got != spec["bytes"] or h.hexdigest() != spec["sha256"]:
            tmp.unlink(missing_ok=True)
            raise NotAvailable(f"the downloaded OCR model {name} is not the pinned file (sha256 mismatch)")
        durable.os_replace(tmp, dest)
        log.info("on-device OCR: %s staged (%d bytes)", name, got)
        return dest


def ort_wasm(static_dir: Path) -> dict | None:
    """The onnxruntime-web asyncify wasm this build ships ({bytes, sha256}), or None when the build has none."""
    hits = sorted((static_dir / "assets").glob(ORT_WASM_GLOB)) if (static_dir / "assets").is_dir() else []
    if not hits:
        return None
    p = hits[-1]
    key = (str(p), p.stat().st_mtime_ns)
    if _WASM_MEMO.get("key") != key:
        _WASM_MEMO.update(key=key, value={"bytes": p.stat().st_size, "sha256": _sha(p)})
    return _WASM_MEMO["value"]


def manifest(static_dir: Path) -> dict:
    """The manifest the stage script would write (lib/os/ocr/manifest.ts asManifest accepts exactly this): det, rec and
    dict with their /models/ocr/ urls, the build's ort wasm with none. Nothing is downloaded to answer it."""
    if not enabled():
        raise NotAvailable("on-device OCR is turned off on this install")
    wasm = ort_wasm(static_dir)
    if wasm is None:
        raise NotAvailable("this build ships no OCR runtime (frontend not built)")
    data = dict_bytes()
    files = [{"name": f["name"], "url": f"/models/ocr/{f['file']}", "bytes": f["bytes"], "sha256": f["sha256"]} for f in MODEL_FILES]
    files.append({"name": "dict", "url": "/models/ocr/dict.txt", "bytes": len(data), "sha256": DICT["sha256"]})
    files.append({"name": "ort-wasm", **wasm})
    return {"rev": f"{MODEL_REV}+ort-{wasm['sha256'][:12]}", "files": files}


def router(static_dir: Path, require_auth) -> APIRouter:
    r = APIRouter()

    @r.get("/models/ocr/manifest.json")
    def get_manifest(_: None = Depends(require_auth)):
        try:
            return JSONResponse(manifest(static_dir), headers={"Cache-Control": "no-cache"})
        except NotAvailable as e:
            return JSONResponse({"detail": str(e)}, status_code=404, headers={"Cache-Control": "no-store"})

    @r.get("/models/ocr/{name}")
    def get_model(name: str, _: None = Depends(require_auth)):
        if not enabled():
            raise HTTPException(404, "on-device OCR is turned off on this install")
        if name == "dict.txt":
            try:
                return _bytes(dict_bytes(), "text/plain; charset=utf-8")
            except NotAvailable as e:
                raise HTTPException(500, str(e)) from None
        try:
            path = model_file(name)
        except KeyError:
            raise HTTPException(404, "not found") from None
        except NotAvailable as e:
            raise HTTPException(503, str(e)) from None
        return FileResponse(path, media_type="application/octet-stream", headers={"Cache-Control": "public, max-age=31536000, immutable"})

    from . import scan_seg
    r.include_router(scan_seg.router(require_auth))

    return r


def _bytes(data: bytes, media: str):
    from fastapi.responses import Response
    return Response(content=data, media_type=media, headers={"Cache-Control": "no-cache"})


