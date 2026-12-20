"""The LF a linear run's openings take off (frontend lib/shapeMetrics.js runOpeningsLf, the same rule).

A derived base states its doors on origin.derived.openings_lf (derive_base, base_doors); the openings box on an ordinary run
keeps what was typed on origin.openings.lf. Before 2026-12-16 that box wrote origin.derived on any run, which marked an
ordinary run derived and dropped its rise / drop (frontend isDerivedRun), so a run saved then still carries them there."""
import math


def _positive(v) -> float:
    if v is None or isinstance(v, bool):
        return 0.0
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    return f if math.isfinite(f) and f > 0 else 0.0


def run_openings_lf(shape) -> float:
    origin = (shape.get("origin") or {}) if isinstance(shape, dict) else {}
    derived = origin.get("derived") if isinstance(origin.get("derived"), dict) else {}
    own = origin.get("openings") if isinstance(origin.get("openings"), dict) else {}
    return _positive(derived.get("openings_lf")) + _positive(own.get("lf"))
