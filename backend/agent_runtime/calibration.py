"""Current ruler capabilities; unsupported calibration cannot yield precision evidence."""
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import Literal
import math


class CalibrationRegion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["opentakeoff.calibration_region.v1"]
    id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$")
    bounds_norm: list[float] = Field(min_length=4, max_length=4)
    units_per_px: float
    confirmed: Literal[True]

    @field_validator("confirmed", mode="before")
    @classmethod
    def human_confirmation(cls, value):
        if value is not True:
            raise ValueError("region scale needs explicit human confirmation")
        return value

    @field_validator("bounds_norm", "units_per_px", mode="before")
    @classmethod
    def numeric(cls, value):
        values = value if isinstance(value, list) else [value]
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
            raise ValueError("calibration values must be finite numbers")
        return value

    @model_validator(mode="after")
    def rectangle(self):
        x0,y0,x1,y1 = self.bounds_norm
        if not 0 <= x0 < x1 <= 1 or not 0 <= y0 < y1 <= 1 or self.units_per_px <= 0:
            raise ValueError("region requires a positive bounded rectangle and scale")
        return self


def regions_supported(regions):
    if not isinstance(regions, list) or not 1 <= len(regions) <= 100:
        return False
    try:
        rows = [CalibrationRegion.model_validate(row) for row in regions]
        return len({row.id for row in rows}) == len(rows)
    except (ValueError, TypeError):
        return False


class CalibrationAxes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["opentakeoff.calibration_axes.v1"]
    units_per_px_x: float = Field(gt=0)
    units_per_px_y: float = Field(gt=0)
    confirmed: Literal[True]

    @field_validator("confirmed", mode="before")
    @classmethod
    def human_confirmation(cls, value):
        if value is not True:
            raise ValueError("axis scales need explicit human confirmation")
        return value

    @field_validator("units_per_px_x", "units_per_px_y", mode="before")
    @classmethod
    def numeric(cls, value):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("axis scales must be finite numbers")
        return value


def axes_supported(axes):
    try:
        CalibrationAxes.model_validate(axes)
        return True
    except (ValueError, TypeError):
        return False


def context(sheet):
    raw_origin = sheet.get("scale_origin")
    origin = raw_origin if isinstance(raw_origin, dict) else {}
    if origin.get("confirmed") is True:
        confirmation = "confirmed"
    elif "confirmed" in origin or raw_origin is not None and not isinstance(raw_origin, dict):
        confirmation = "unconfirmed"
    else:
        confirmation = "legacy_unrecorded"
    # Only explicitly versioned, confirmed rectangles or orthogonal axes
    # support these bounded methods. Historical metadata retains refusal.
    unsupported = bool(sheet.get("calibration_regions"))
    axes = sheet.get("calibration_axes")
    if axes is not None and not sheet.get("calibration_regions") and axes_supported(axes):
        return {"confirmation": "confirmed", "support": "orthogonal_axes", "axes": axes,
                "physical_unit": "ft", "coordinate_frame": "baseline_pixels_at_2px_per_pdf_point"}
    if axes is not None:
        unsupported = True
    if sheet.get("calibration_regions") and axes is None and regions_supported(sheet["calibration_regions"]):
        return {"confirmation": "confirmed", "support": "contained_regions", "regions": sheet["calibration_regions"],
                "physical_unit": "ft", "coordinate_frame": "baseline_pixels_at_2px_per_pdf_point"}
    out = {"confirmation": confirmation,
           "support": "unsupported_regions_or_axes" if unsupported else "uniform_sheet",
           "physical_unit": "ft", "coordinate_frame": "baseline_pixels_at_2px_per_pdf_point"}
    if confirmation == "unconfirmed":
        # who set the scale, so the refusal names them (B03: a person's carry read "an agent set this sheet's scale")
        out["set_by"] = {k: str(origin[k])[:160] for k in ("method", "actor", "carried_from", "via", "why") if origin.get(k)}
    return out


def _unconfirmed_message(calibration: dict) -> str:
    who = calibration.get("set_by") or {}
    tail = ("Confirm it (the person on the canvas or scale chip, or the agent with set_scale confirm:true, recorded as "
            "the agent's) before measured proposals, precision checks or sending to the estimate")
    if who.get("method") == "slip_sheet":
        src = who.get("carried_from") or "the earlier sheet"
        by = who.get("actor") or "the estimator"
        why = who.get("why") or "the two sheets do not line up closely enough to be sure it still holds"
        # a person carried it: they confirm it on the canvas (the agent path is said for agents' own scales, not here)
        return (f"Physical calibration needs confirmation: this sheet's scale was carried from {src} by {by} with its "
                f"takeoff, and {why}. Confirm it on the canvas (the Scale chip: Confirm the scale carried from the earlier "
                f"sheet) before measured proposals, precision checks or sending to the estimate")
    actor = str(who.get("actor") or "")
    if actor.startswith("agent") or who.get("via") == "mcp/agent" or not who:
        return ("Physical calibration needs confirmation: an agent set this sheet's scale and nobody confirmed it. " + tail)
    return f"Physical calibration needs confirmation: this sheet's scale was set by {actor} and is not confirmed. {tail}"


def require_supported(dependencies, role, *, allow_legacy_unconfirmed=False, shape=None):
    if role == "count":
        return
    calibration = dependencies.get("calibration") or {}
    if calibration.get("support") == "orthogonal_axes":
        axes = calibration.get("axes")
        if not axes_supported(axes):
            raise HTTPException(422, "Axis calibration records are invalid")
        if shape is None or shape.get("curved") or shape.get("stair"):
            raise HTTPException(422, "Axis calibration requires complete straight geometry; whole-sheet analysis, curves and stairs need a separate method")
        points = list(shape.get("verts_norm") or []) + [p for ring in shape.get("verts_norm_holes") or [] for p in ring]
        if not isinstance(points, list) or not points or any(not isinstance(p, list) or len(p) != 2 or any(isinstance(v, bool) or not isinstance(v, (int,float)) or not math.isfinite(v) or not 0 <= v <= 1 for v in p) for p in points):
            raise HTTPException(422, "Axis calibration needs complete normalized geometry")
        return {"upp": axes["units_per_px_x"], "method": {"id": "geometry.orthogonal_axes", "version": "1"}}
    if calibration.get("support") == "contained_regions":
        if not regions_supported(calibration.get("regions")):
            raise HTTPException(422, "Regional calibration records are invalid")
        if shape is None or shape.get("curved") or shape.get("stair"):
            raise HTTPException(422, "Regional calibration supports contained straight authored geometry; whole-sheet analysis, curves and stairs need a separate method")
        points = list(shape.get("verts_norm") or []) + [point for hole in shape.get("verts_norm_holes") or [] for point in hole]
        if not points or any(not isinstance(point, list) or len(point) != 2 or any(isinstance(v, bool) or not isinstance(v, (int,float)) or not math.isfinite(v) for v in point) for point in points):
            raise HTTPException(422, "Regional calibration needs complete normalized geometry")
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        touching, matches = [], []
        for region in calibration["regions"]:
            x0,y0,x1,y1 = region["bounds_norm"]
            if max(xs) >= x0 and min(xs) <= x1 and max(ys) >= y0 and min(ys) <= y1:
                touching.append(region)
                if all(x0 <= x <= x1 and y0 <= y <= y1 for x,y in points):
                    matches.append(region)
        if len(touching) != 1 or len(matches) != 1:
            raise HTTPException(422, "Geometry crosses, touches or overlaps calibration regions, or lies outside them; split and review it")
        return {"upp": matches[0]["units_per_px"], "region_id": matches[0]["id"],
                "method": {"id": "geometry.contained_region", "version": "1"}}
    if calibration.get("confirmation") == "unconfirmed" and not allow_legacy_unconfirmed:
        # Who may confirm follows the scale rules (main.set_scale / confirm_scale): a person, or the agent with set_scale
        # confirm:true, recorded as the agent's (founder 2026-11-28). An agent-set scale nobody confirmed is refused here.
        raise HTTPException(422, _unconfirmed_message(calibration))
    if calibration.get("support") == "unsupported_regions_or_axes":
        raise HTTPException(422, "Mixed-region or axis calibration is not supported by the current shared ruler; split or review the measurement instead of using the global scale")


def frame(dependencies, shape):
    """Resolve one complete candidate in the existing confirmed measurement frame."""
    resolved = require_supported(dependencies, shape["measure_role"], shape=shape)
    calibration = dependencies.get("calibration") or {}
    upp = resolved["upp"] if resolved else dependencies.get("upp")
    if isinstance(upp, bool) or not isinstance(upp, (int,float)) or not math.isfinite(upp) or upp <= 0:
        raise HTTPException(422, "Calibrate and reanalyze before measured candidate operations")
    y_upp = calibration["axes"]["units_per_px_y"] if calibration.get("support")=="orthogonal_axes" else upp
    return {"method": (resolved or {}).get("method", {"id":"geometry.uniform_sheet","version":"1"}),
        "region_id": (resolved or {}).get("region_id"), "units_per_px_x":upp,"units_per_px_y":y_upp,
        "physical_unit":"ft"}


def tracing_scale(sheet, region_id=None, point=None):
    """A routing scale from existing human records, never a model-authored calibration."""
    calibration=context(sheet)
    support=calibration["support"]
    if support=="contained_regions":
        matches=[r for r in calibration["regions"] if (r["id"]==region_id if region_id else
            point is not None and r["bounds_norm"][0]<=point[0]<=r["bounds_norm"][2]
            and r["bounds_norm"][1]<=point[1]<=r["bounds_norm"][3])]
        if len(matches)!=1:
            raise HTTPException(422, "Choose one existing calibration_region_id for this analysis")
        r=matches[0]
        if point and not (r["bounds_norm"][0]<=point[0]<=r["bounds_norm"][2] and r["bounds_norm"][1]<=point[1]<=r["bounds_norm"][3]):
            raise HTTPException(422, "Analysis seed lies outside the selected calibration region")
        return r["units_per_px"]
    if region_id:
        raise HTTPException(422, "calibration_region_id does not match this sheet's calibration")
    if support=="orthogonal_axes":
        return min(calibration["axes"]["units_per_px_x"],calibration["axes"]["units_per_px_y"])
    require_supported({"calibration":calibration},"floor_area")
    return sheet.get("units_per_px") or 0


def validate_edit(sheet, prior, user):
    """Only a human may author/confirm this method; old unsupported data survives."""
    values = sheet.get("calibration_regions")
    old = (prior or {}).get("calibration_regions")
    axes, old_axes = sheet.get("calibration_axes"), (prior or {}).get("calibration_axes")
    if values == old and axes == old_axes:
        return
    if (user or {}).get("role") == "agent":
        # Existing records are retained by the scale-origin stamper. A new
        # agent sheet must not mint a confirmed regional scale either.
        raise HTTPException(403, "Regional scale changes require a human calibration decision")
    if values not in (None, []) and not regions_supported(values):
        raise HTTPException(422, "Use valid confirmed calibration rectangles with unique IDs and explicit scales")
    if axes is not None and not axes_supported(axes):
        raise HTTPException(422, "Use valid confirmed horizontal and vertical axis scales")
    if axes is not None and values:
        raise HTTPException(422, "Choose one axis or regional calibration method for this sheet")


def uniform_upp(sheet) -> float:
    """The sheet's own feet-per-pixel scale, for a whole-sheet read. A sheet with viewport scales keeps it: the main plan is
    at the sheet scale and the details are boxed (see viewports.py: whole-sheet tools leave the boxes out and say so, they
    never answer "no scale" because viewports exist). 0 only where the sheet has no single scale at all (X/Y axes, or
    calibration metadata this app cannot read)."""
    if not isinstance(sheet, dict):
        return 0.0
    if context(sheet)["support"] not in ("uniform_sheet", "contained_regions"):
        return 0.0
    try:
        v = float(sheet.get("units_per_px") or 0)
    except (TypeError, ValueError):
        return 0.0
    return v if v > 0 else 0.0


def uniform_upp_of(ann: dict, sheet_id) -> float:
    return uniform_upp(next((s for s in (ann or {}).get("sheets") or [] if isinstance(s, dict) and s.get("sheet_id") == sheet_id), None))


def shape_upp(sheet, shape: dict) -> float:
    """The feet-per-pixel scale a SHAPE is measured at: the viewport that holds ALL its points; else, on a sheet with
    viewport scales, the sheet's own scale when the shape lies clear of every viewport; 0 only when it crosses a viewport
    edge (or lies in two), where no single scale is true (twin of lib/calibration.js resolveCalibration)."""
    if not isinstance(sheet, dict):
        return 0.0
    ctx = context(sheet)
    if ctx["support"] == "uniform_sheet":
        return uniform_upp(sheet)
    if ctx["support"] != "contained_regions":
        return 0.0
    pts = list(shape.get("verts_norm") or []) + [p for r in shape.get("verts_norm_holes") or [] for p in r]
    if not pts:
        return 0.0
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    inside, touching = [], 0
    for r in ctx["regions"]:
        x0, y0, x1, y1 = r["bounds_norm"]
        if max(xs) >= x0 and min(xs) <= x1 and max(ys) >= y0 and min(ys) <= y1:
            touching += 1
            if min(xs) >= x0 and max(xs) <= x1 and min(ys) >= y0 and max(ys) <= y1:
                inside.append(r)
    if touching == 0:
        return uniform_upp(sheet)
    return float(inside[0]["units_per_px"]) if len(inside) == 1 and touching == 1 else 0.0
