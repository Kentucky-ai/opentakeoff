"""Reading configuration, frozen once per process at startup."""
from __future__ import annotations

import math
import json
import os
import sys
from pathlib import Path
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

ENGINE_VARIABLES = MappingProxyType({
    "vectorgrid": "OTP_READ_VECTORGRID", "ocr": "OTP_READ_OCR",
    "ink": "OTP_READ_INK", "visible": "OTP_READ_VISIBLE", "dwg": "OTP_READ_DWG",
    "rooms": "OTP_ROOMS_ENGINE", "linear": "OTP_LINEAR_ENGINE",
    "symbol_legend": "OTP_SYMBOL_LEGEND",
})
DEFAULTS = json.loads(Path(__file__).with_name("defaults.json").read_text())
if set(DEFAULTS["modes"]) != set(ENGINE_VARIABLES):
    raise ValueError("reading defaults must cover every engine")


def reading_mode(value: str | None = None) -> str:
    mode = (value or "off").strip().lower()
    if mode not in {"off", "shadow", "on"}:
        raise ValueError("reading mode must be off, shadow or on")
    return mode


def _number(env: Mapping[str, str], name: str, default: float) -> float:
    value = float(env.get(name, default))
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive finite number")
    return value


@dataclass(frozen=True)
class ReadingSettings:
    python: str
    modes: Mapping[str, str]
    mode_sources: Mapping[str, str]
    workers: int
    timeouts: Mapping[str, float]
    memory_mb: int
    cache_dir: str
    dwg2dxf: str
    ink_templates: str

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "ReadingSettings":
        env = os.environ if env is None else env
        workers = _number(env, "OTP_VECTORGRID_WORKERS", 2)
        memory = _number(env, "OTP_READING_MEMORY_MB", 1536)
        if workers != int(workers) or workers > 2:
            raise ValueError("OTP_VECTORGRID_WORKERS must be 1 or 2")
        if memory != int(memory):
            raise ValueError("OTP_READING_MEMORY_MB must be an integer")
        return cls(
            python=env.get("OTP_READING_PYTHON") or sys.executable,
            modes=MappingProxyType({engine: reading_mode(env.get(variable, DEFAULTS["modes"][engine]))
                                    for engine, variable in ENGINE_VARIABLES.items()}),
            mode_sources=MappingProxyType({engine: variable if variable in env else "default"
                                          for engine, variable in ENGINE_VARIABLES.items()}),
            workers=int(workers),
            timeouts=MappingProxyType({
                "grid": _number(env, "OTP_READING_TIMEOUT_GRID_S", 60),
                "ocr": _number(env, "OTP_READING_TIMEOUT_OCR_S", 30),
                "visible": _number(env, "OTP_READING_TIMEOUT_VISIBLE_S", 20),
                "cad": _number(env, "OTP_READING_TIMEOUT_CAD_S", 120),
            }),
            memory_mb=int(memory),
            cache_dir=env.get("OTP_READING_CACHE_DIR") or default_cache_dir(env),
            dwg2dxf=env.get("OTP_DWG2DXF") or default_dwg2dxf(),
            ink_templates=env.get("OTP_INK_TEMPLATES") or str(Path(__file__).with_name("ink_glyphs.json")),
        )


SERVER_CACHE_DIR = "/data/cache/reading"
SERVER_DWG2DXF = "/opt/otp/dwg2dxf"


def default_cache_dir(env: Mapping[str, str]) -> str:
    """The hosted server keeps /data/cache/reading (its volume). Local installs (OTP_LOCAL=1) and Windows/macOS
    hosts use OTP_CACHE_DIR/reading or the per-user cache directory instead of a path they cannot create."""
    if env.get("OTP_CACHE_DIR"):
        return str(Path(env["OTP_CACHE_DIR"]) / "reading")
    if sys.platform.startswith("linux") and env.get("OTP_LOCAL") != "1":
        return SERVER_CACHE_DIR
    from platform_compat import user_cache_dir
    return str(user_cache_dir() / "reading")


def default_dwg2dxf() -> str:
    """The image's converter when present; else a dwg2dxf on PATH (a desktop bundle puts it there); else the
    server path, which the health probe then reports as absent."""
    if Path(SERVER_DWG2DXF).is_file():
        return SERVER_DWG2DXF
    import shutil
    return shutil.which("dwg2dxf") or SERVER_DWG2DXF


SETTINGS = ReadingSettings.from_env()
