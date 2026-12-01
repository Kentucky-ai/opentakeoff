"""Additive dimensional/provenance metadata, separate from saved numeric values.

Metadata records what was stated. It is never proof of source interpretation,
calibration or human acceptance. Legacy records need no inferred metadata.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Dimension = Literal["scalar", "length", "area", "volume", "count"]
UNITS = {"1": "scalar", "ft": "length", "in": "length", "m": "length",
         "ft2": "area", "m2": "area", "yd2": "area", "ft3": "volume",
         "yd3": "volume", "m3": "volume", "each": "count"}
CANONICAL = {"scalar": "1", "length": "ft", "area": "ft2", "volume": "yd3", "count": "each"}
MEASURE_UNITS = {
    **dict.fromkeys(("area_sf", "wall_sf", "roll_order_sf", "roll_net_sf", "tile_order_sf", "tile_net_sf", "tile_piece_sf", "stair_sf", "landing_sf"), ("area", "ft2")),
    **dict.fromkeys(("perimeter_lf", "joint_lf", "seam_lf", "roll_order_lf", "band_lf", "nosing_lf", "stringer_lf"), ("length", "ft")),
    **dict.fromkeys(("count", "tile_order_pieces", "steps", "treads", "risers"), ("count", "each")),
    "volume_cy": ("volume", "yd3"),
}


class Metadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["opentakeoff.measurement_metadata.v1"] = "opentakeoff.measurement_metadata.v1"


class MethodRef(Metadata):
    id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,99}$")
    version: str = Field(min_length=1, max_length=40)
    adapter_version: str = Field(default="", max_length=40)


class SourceRef(Metadata):
    ref: str = Field(default="", max_length=200)
    file: str = Field(default="", max_length=200)
    sheet_id: str = Field(default="", max_length=240)
    page: int | None = Field(default=None, ge=1)
    sha256: str = Field(default="", pattern=r"^(?:[a-fA-F0-9]{64})?$")


class DrywallSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["opentakeoff.assisted_drywall.v1"]
    wall_type: str = Field(min_length=1, max_length=120)
    sides: int = Field(ge=1, le=2, strict=True)
    layers: int = Field(ge=1, le=20, strict=True)
    sheet_width_ft: float = Field(gt=0, allow_inf_nan=False)
    sheet_length_ft: float = Field(gt=0, allow_inf_nan=False)
    opening_min_sf: float = Field(ge=0, allow_inf_nan=False)
    insulation_layers: int = Field(ge=0, le=20, strict=True)
    waste_pct: float = Field(ge=0, le=1, allow_inf_nan=False)
    finish_level: str = Field(default="", max_length=120)
    requirements_note: str = Field(default="", max_length=1000)
    requirements_origin: Literal["user"] = "user"

    @field_validator("wall_type")
    @classmethod
    def wall_type_present(cls, value):
        if not value.strip():
            raise ValueError("wall type cannot be blank")
        return value.strip()

    @field_validator("sheet_width_ft", "sheet_length_ft", "opening_min_sf", "waste_pct", mode="before")
    @classmethod
    def explicit_number(cls, value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("an explicit numeric input is required")
        return value


class WallOpening(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=120)
    start_ft: float = Field(ge=0, allow_inf_nan=False)
    width_ft: float = Field(gt=0, allow_inf_nan=False)
    sill_ft: float = Field(ge=0, allow_inf_nan=False)
    head_ft: float = Field(gt=0, allow_inf_nan=False)

    @field_validator("start_ft", "width_ft", "sill_ft", "head_ft", mode="before")
    @classmethod
    def explicit_number(cls, value):
        return DrywallSpec.explicit_number(value)


class WallMeasurement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    shape_id: str = Field(min_length=1, max_length=256)
    condition_id: str = Field(min_length=1, max_length=256)
    method: MethodRef
    inputs: DrywallSpec
    openings: list[WallOpening] = Field(default_factory=list, max_length=100)
    source_refs: list[SourceRef] = Field(default_factory=list, max_length=100)
    dependency_fingerprint: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    multiplier: float = Field(gt=0, allow_inf_nan=False)
    gross_sf: float = Field(ge=0, allow_inf_nan=False)
    deduction_sf: float = Field(ge=0, allow_inf_nan=False)
    net_sf: float = Field(ge=0, allow_inf_nan=False)
    installed_board_sf: float = Field(ge=0, allow_inf_nan=False)
    insulation_sf: float = Field(ge=0, allow_inf_nan=False)
    framing_run_lf: float = Field(ge=0, allow_inf_nan=False)
    fractional_sheets: float = Field(ge=0, allow_inf_nan=False)


class ParameterMetadata(Metadata):
    dimension: Dimension
    unit: str
    origin: Literal["source", "user", "inferred", "unresolved"]
    state: Literal["resolved", "candidate", "unresolved", "invalid", "stale"] = "resolved"
    attributed_to: str = Field(default="", max_length=120)
    method: MethodRef | None = None
    source_refs: list[SourceRef] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def dimension_unit(self):
        if UNITS.get(self.unit) != self.dimension:
            raise ValueError("parameter unit does not match its dimension")
        if self.origin == "unresolved" and self.state == "resolved":
            raise ValueError("unresolved origin cannot claim a resolved input")
        return self


class QuantityMetadata(Metadata):
    dimension: Dimension
    unit: str
    state: Literal["saved", "missing", "invalid", "stale", "candidate"]
    method: MethodRef | None = None
    recorded_value: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    source_refs: list[SourceRef] = Field(default_factory=list, max_length=100)
    geometry_refs: list[str] = Field(default_factory=list, max_length=1000)
    calibration_ref: str = Field(default="", max_length=200)
    dependency_fingerprint: str = Field(default="", pattern=r"^(?:[a-fA-F0-9]{64})?$")
    @field_validator("recorded_value", mode="before")
    @classmethod
    def numeric_value(cls, value):
        if isinstance(value, bool):
            raise ValueError("a boolean is not a recorded quantity")
        return value

    # Net, deductions and order factors remain separate from the existing carrier.
    deductions: list[dict] = Field(default_factory=list, max_length=1000)
    multiplier: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    waste_fraction: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    purchase_rounding: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def dimension_unit(self):
        if UNITS.get(self.unit) != self.dimension:
            raise ValueError("quantity unit does not match its dimension")
        if self.state == "saved" and self.recorded_value is None:
            raise ValueError("saved quantity metadata requires its recorded value")
        if self.state in ("missing", "invalid") and self.recorded_value is not None:
            raise ValueError("missing/invalid metadata cannot carry a usable value")
        return self


def usable_parameter(name, metadata):
    if metadata.state != "resolved" or metadata.origin in ("inferred", "unresolved"):
        raise ValueError(f"parameter {name} is unresolved, inferred, invalid or stale")
    if metadata.unit != CANONICAL[metadata.dimension]:
        # Converting parameters is a method decision; this slice refuses instead
        # of silently interpreting meters or inches as internal feet.
        raise ValueError(f"parameter {name} requires an explicit conversion to {CANONICAL[metadata.dimension]}")
    if name.endswith("_ft") and (metadata.dimension, metadata.unit) != ("length", "ft"):
        raise ValueError(f"parameter {name} must be a length in feet")
    if name.endswith(("_in", "_m")) and metadata.dimension == "length":
        raise ValueError(f"parameter {name} needs an explicitly converted feet parameter")


def current_quantity(measure, field):
    metadata = (getattr(measure, "quantity_metadata", {}) or {}).get(field)
    if metadata is None:
        return True
    return metadata.state == "saved" and metadata.recorded_value == getattr(measure, field, None)


class ParameterDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=80)
    dimension: Dimension
    unit: str
    required: bool = True

    @model_validator(mode="after")
    def dimension_unit(self):
        if UNITS.get(self.unit) != self.dimension:
            raise ValueError("parameter definition has an incompatible unit")
        return self


def require_surface_parameter(shape, condition, *, new_proposal=False):
    # A saved drawn/overridden height has its own explicit feet representation.
    # The condition parameter is checked when it supplies a fallback or new trace.
    if not new_proposal and (shape.get("height_override") is True or shape.get("height_ft")):
        return
    metadata = (condition.get("parameter_metadata") or {}).get("height_ft")
    if metadata:
        from fastapi import HTTPException
        try:
            usable_parameter("height_ft", ParameterMetadata.model_validate(metadata))
        except ValueError as error:
            raise HTTPException(422, "Wall height needs a resolved parameter in feet") from error
