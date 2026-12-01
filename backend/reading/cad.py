"""Premium DWG conversion through the pinned, bounded ACadSharp executable."""
from pathlib import Path
import tempfile

from .launch import ReadingSidecarError, run_json
from .settings import SETTINGS

ENGINE_VERSION = "otp-dwg2dxf/1 ACadSharp/3.8.0"


def converter_probe(settings=SETTINGS) -> dict:
    result = run_json("dwg", "", ("--version",), executable=settings.dwg2dxf,
                      timeout_kind="cad", settings=settings)
    if not isinstance(result, dict) or result.get("engine") != ENGINE_VERSION:
        raise ValueError("DWG converter is not the supported ACadSharp build")
    return result


def dwg_to_dxf(data: bytes, settings=SETTINGS) -> tuple[bytes, dict]:
    try:
        converter_probe(settings)
        with tempfile.TemporaryDirectory(prefix="otp-dwg-") as work:
            src, dst = Path(work) / "in.dwg", Path(work) / "out.dxf"
            src.write_bytes(data)
            result = run_json("dwg", "", (str(src), str(dst)), executable=settings.dwg2dxf,
                              timeout_kind="cad", settings=settings)
            if not isinstance(result, dict) or not result.get("ok") or not dst.is_file():
                raise ValueError("DWG reader did not produce a drawing")
            return dst.read_bytes(), {**result, "engine": ENGINE_VERSION}
    except (ReadingSidecarError, OSError) as error:
        kind = getattr(error, "kind", "unavailable")
        raise ValueError(f"DWG conversion failed ({kind}); export it from AutoCAD as DXF or PDF") from None
