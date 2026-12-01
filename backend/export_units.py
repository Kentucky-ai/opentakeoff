"""The project's measured units at the export edge.

Stored quantities are feet, SF, LF, SY and CY. A metric project (the estimate's ``units_system``, the canvas's
``units``, or the company default when the canvas never chose one) gets every export in m, m² and m³: the takeoff and
estimate data (CSV / XLSX), the Condition Report, the bid sheet and the proposal, the way the canvas export already was
(canvas_export._fmt_area / _fmt_len, room_export). Quantities convert; a unit price converts the other way, so the
extension (quantity × unit price) is the same dollars in both systems. Units that are not a length, an area or a volume
(EA, GAL, HR, LS, a carton) are left as they are.
"""
from __future__ import annotations

M_PER_FT = 0.3048
M2_PER_SF = M_PER_FT ** 2                # 0.09290304
M2_PER_SY = 9 * M2_PER_SF                # 0.83612736
M3_PER_CY = 27 * M_PER_FT ** 3           # 0.764554857984
M3_PER_CF = M_PER_FT ** 3

# imperial unit (lower case) -> (metric per one, metric label)
_UNITS = {
    "sf": (M2_PER_SF, "m²"), "sqft": (M2_PER_SF, "m²"), "sq ft": (M2_PER_SF, "m²"), "ft2": (M2_PER_SF, "m²"),
    "sy": (M2_PER_SY, "m²"), "yd2": (M2_PER_SY, "m²"), "sq yd": (M2_PER_SY, "m²"),
    "sq": (100 * M2_PER_SF, "m²"),       # a roofing square, 100 SF
    "lf": (M_PER_FT, "m"), "ft": (M_PER_FT, "m"),
    "cy": (M3_PER_CY, "m³"), "cf": (M3_PER_CF, "m³"),
}
# a measure field (feet-based) -> (metric field name, factor, metric unit)
MEASURE_FIELDS = {
    "area_sf": ("area_m2", M2_PER_SF, "m²"), "wall_sf": ("wall_m2", M2_PER_SF, "m²"),
    "perimeter_lf": ("perimeter_m", M_PER_FT, "m"), "joint_lf": ("joint_m", M_PER_FT, "m"),
    "seam_lf": ("seam_m", M_PER_FT, "m"), "length_lf": ("length_m", M_PER_FT, "m"),
    "volume_cy": ("volume_m3", M3_PER_CY, "m³"),
}


def system(model=None, ann=None, settings=None) -> str:
    """"metric" or "imperial": the estimate's units, else the canvas's, else (a canvas that never chose) the company's."""
    if str(getattr(model, "units_system", "") or "").lower() == "metric":
        return "metric"
    chosen = (ann or {}).get("units") if isinstance(ann, dict) else None
    if chosen in ("metric", "imperial"):
        return chosen
    if settings is None:
        try:
            import settings as _settings
            settings = _settings.get_settings()
        except Exception:  # noqa: BLE001 - no company settings readable: the stored model decides
            settings = {}
    return "metric" if (settings or {}).get("units_system") == "metric" else "imperial"


def is_metric(units) -> bool:
    return units == "metric"


def factor(unit) -> float | None:
    """Metric per one imperial ``unit``; None for a unit that does not convert."""
    hit = _UNITS.get(str(unit or "").strip().lower())
    return hit[0] if hit else None


def unit_label(unit, units="imperial"):
    hit = _UNITS.get(str(unit or "").strip().lower())
    return hit[1] if (hit and units == "metric") else unit


def qty(value, unit, units="imperial", nd: int | None = None):
    """(value, unit) in the export's units. A non-number value keeps its own value; the label still converts."""
    f = factor(unit) if units == "metric" else None
    if f is None:
        return value, unit
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value, _UNITS[str(unit).strip().lower()][1]
    v = value * f
    return (round(v, nd) if nd is not None else v), _UNITS[str(unit).strip().lower()][1]


def price(value, unit, units="imperial", nd: int | None = None):
    """A price per ``unit`` as a price per the metric unit (per SF → per m²), so qty × price keeps its dollars."""
    f = factor(unit) if units == "metric" else None
    if f is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    v = value / f
    return round(v, nd) if nd is not None else v


def basis_factor(basis, units="imperial") -> float | None:
    """A build-up row's basis (area_sf, perimeter_lf, ...) as a factor; None when it is not a length/area/volume."""
    hit = MEASURE_FIELDS.get(str(basis or ""))
    return hit[1] if (hit and units == "metric") else None


def basis_unit(basis, units="imperial") -> str:
    """The base unit a basis counts in: SF / LF / CY (imperial), m² / m / m³ (metric), "" otherwise."""
    hit = MEASURE_FIELDS.get(str(basis or ""))
    if not hit:
        return ""
    if units == "metric":
        return hit[2]
    return {"m²": "SF", "m": "LF", "m³": "CY"}[hit[2]]


def measure(field, value, units="imperial", nd: int | None = 2):
    """(field name, value) of a measure field in the export's units."""
    hit = MEASURE_FIELDS.get(field)
    if not hit or units != "metric":
        return field, value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return hit[0], value
    v = value * hit[1]
    return hit[0], (round(v, nd) if nd is not None else v)


def header(text: str, units="imperial") -> str:
    """A column heading in the export's units: "Area SF" → "Area m²", "Perimeter LF" → "Perimeter m"."""
    if units != "metric":
        return text
    import re
    out = re.sub(r"\bSF\b", "m²", text)
    out = re.sub(r"\bSY\b", "m²", out)
    out = re.sub(r"\bLF\b", "m", out)
    out = re.sub(r"\bCY\b", "m³", out)
    out = re.sub(r"\bft\b", "m", out)
    return out


def length_text(feet: float, units="imperial", d: int = 2) -> str:
    """A length the way a person reads it in the project's units: 7.2 m, or 4' (feet, as the condition stores it)."""
    if units == "metric":
        return f"{feet * M_PER_FT:,.{d}f}".rstrip("0").rstrip(".") + " m"
    return f"{feet:,.{d}f}".rstrip("0").rstrip(".") + "'"


def project_system(project_id, model=None, settings=None) -> str:
    """system() for a stored project: its estimate, its canvas's own choice, then the company's."""
    ann = None
    try:
        import main
        ann = main._read_annotations(project_id)
    except Exception:  # noqa: BLE001 - no canvas yet: the estimate and the company decide
        ann = None
    return system(model, ann, settings)
