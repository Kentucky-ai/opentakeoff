"""Authenticated runtime diagnostics; optional engines report absent explicitly."""
from pathlib import Path

from .launch import ROOT, ReadingSidecarError, run_json, runtime_state
from .settings import SETTINGS, DEFAULTS

MODULES = {
    # the table reader and OCR are Kentucky AI's (the Plan Indexer, and its free price-list reader): never installed here
    "vectorgrid": "sidecar/vectorgrid_rpc.py",   # public-build: optional
    "ocr": "sidecar/ocr_text.py",   # public-build: optional
    "visible": "sidecar/visible_pdf.py", "ink": "sidecar/ink_text.py", "dwg": "dwg2dxf",   # public-build: optional
}


def reading_health() -> dict:
    try:
        probe = run_json("health", "backend.reading.sidecar.health_probe", timeout_kind="ocr")
    except ReadingSidecarError as error:
        probe = {"python": SETTINGS.python, "libraries": {}, "ocr_models": {"status": "unknown"},
                 "error": {"kind": error.kind}}
    engines = {}
    for engine, relative in MODULES.items():
        installed = ((ROOT / "backend/reading" / relative).is_file() if engine != "dwg"
                     else Path(SETTINGS.dwg2dxf).is_file())
        engines[engine] = {"mode": SETTINGS.modes[engine], "installed": installed,
                           "status": "installed" if installed else "not_installed"}
    import hashlib
    templates = Path(SETTINGS.ink_templates)
    engines["ink"]["templates_present"] = templates.is_file()
    engines["ink"]["template_sha256"] = hashlib.sha256(templates.read_bytes()).hexdigest() if templates.is_file() else None
    cad_probe = {"path": SETTINGS.dwg2dxf, "present": Path(SETTINGS.dwg2dxf).is_file()}
    if cad_probe["present"]:
        from .cad import converter_probe
        try:
            cad_probe.update(converter_probe())
        except (ReadingSidecarError, ValueError):
            cad_probe["status"] = "failed"
    return {
        **probe, "configured_python": SETTINGS.python, "modes": dict(SETTINGS.modes),
        "mode_sources": dict(SETTINGS.mode_sources),
        "release_version": DEFAULTS["version"],
        "engines": engines, "runtime": runtime_state(),
        "worker_pool": {"configured_limit": SETTINGS.workers, "scope": "index_process",
                        "backend_index_passes": 2, "native_workers_per_backend_pass": 1,
                        "backend_native_worker_limit": 2,
                        "status": "available" if (ROOT / "frontend/src/lib/reading/vectorGridClient.ts").is_file()   # public-build: optional
                        else "not_installed"},
        "limits": {"memory_mb": SETTINGS.memory_mb, "timeouts_s": dict(SETTINGS.timeouts),
                   "cad_virtual_reservation_mb": 2560, "cad_resident_poll_ms": 50},
        "dwg2dxf": cad_probe,
    }
