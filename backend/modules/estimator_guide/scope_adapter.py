"""Read-only neutral views over the existing worksheet and saved quantities.

This is an additive boundary, not a new takeoff/pricing engine or a migration.
Missing provenance and measurement methods remain unknown, never synthesized.
"""
from __future__ import annotations

import math
import copy
from pathlib import PurePosixPath
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Measurement(Contract):
    field: str
    dimension: Literal["area", "length", "volume", "count"]
    unit: Literal["ft2", "ft", "yd3", "each"]
    value: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    state: Literal["saved", "invalid", "stale", "candidate", "missing"] = "saved"
    basis: str
    source: str
    usable: bool = True
    reason: str = ""
    method: str | None = None
    method_version: str | None = None
    metadata: dict = Field(default_factory=dict)
    verification: Literal["not_graded"] = "not_graded"

    @model_validator(mode="after")
    def unit_dimension(self):
        if {"area": "ft2", "length": "ft", "volume": "yd3", "count": "each"}[self.dimension] != self.unit:
            raise ValueError("measurement unit does not match its dimension")
        if self.state == "invalid" and (self.value is not None or self.usable):
            raise ValueError("invalid measurements cannot be used")
        return self


class EvidenceRef(Contract):
    kind: str
    ref: str = ""
    file: str = ""
    sheet: str = ""
    page: int | None = Field(default=None, ge=1)
    recorded_sha256: str | None = None
    current_manifest_sha256: str | None = None
    lineage: Literal["recorded", "missing", "ambiguous", "changed"] = "missing"
    text: str = ""
    source_details: dict = Field(default_factory=dict)
    # A recorded manifest hash is not proof of current bytes or a valid bbox.
    verified: Literal[False] = False


class ScopeView(Contract):
    id: str
    trade: str
    trade_source: Literal["explicit", "legacy_default"]
    tag: str
    surface: str
    work_phase: str = "unspecified"
    work_package_id: str = ""
    method: dict | None = None
    room_ids: list[str]
    building_id: str
    excluded: bool
    exclude_reason: str
    product_ref: str | None
    assembly_ref: str | None
    measurements: list[Measurement]
    missing_measurements: list[str]
    parameters: dict[str, float]
    parameter_metadata: dict = Field(default_factory=dict)
    quantity_metadata: dict = Field(default_factory=dict)
    wall_measurements: list[dict] = Field(default_factory=list, exclude_if=lambda value: not value)
    evidence: list[EvidenceRef]
    # Keep the legacy class available without treating it as a generic trade.
    legacy_flooring_type: str


class ProjectScope(Contract):
    schema_version: Literal["opentakeoff.scope.v1"] = "opentakeoff.scope.v1"
    project_id: str
    revision: int
    model_available: bool
    trades: list[str]
    scopes: list[ScopeView]
    source_count: int
    verification: Literal["not_graded"] = "not_graded"


# Preserve all numeric quantity fields, including distinct net/order/stair
# quantities. These are labels over saved values; no conversion or rounding.
_FIELDS = {
    "area_sf": ("area", "ft2", "surface_area"),
    "wall_sf": ("area", "ft2", "wall_surface_area"),
    "perimeter_lf": ("length", "ft", "perimeter"),
    "volume_cy": ("volume", "yd3", "volume"),
    "count": ("count", "each", "count"),
    "joint_lf": ("length", "ft", "joints"),
    "seam_lf": ("length", "ft", "seams"),
    "roll_order_lf": ("length", "ft", "roll_order"),
    "roll_order_sf": ("area", "ft2", "roll_order"),
    "roll_net_sf": ("area", "ft2", "roll_net"),
    "tile_order_sf": ("area", "ft2", "tile_order"),
    "tile_order_pieces": ("count", "each", "tile_order"),
    "tile_net_sf": ("area", "ft2", "tile_net"),
    "tile_piece_sf": ("area", "ft2", "tile_piece"),
    "steps": ("count", "each", "steps"),
    "treads": ("count", "each", "treads"),
    "risers": ("count", "each", "risers"),
    "nosing_lf": ("length", "ft", "nosing"),
    "stair_sf": ("area", "ft2", "stair_surface"),
    "landing_sf": ("area", "ft2", "landing_surface"),
    "stringer_lf": ("length", "ft", "stringers"),
}
_PRIMARY = ("area_sf", "perimeter_lf", "wall_sf", "volume_cy", "count")
_HASH = re.compile(r"[0-9a-fA-F]{64}\Z")


def _hash(value):
    return value.lower() if isinstance(value, str) and _HASH.fullmatch(value) else None


def _name(value):
    return PurePosixPath(str(value or "").replace("\\", "/")).name


def evidence(kind, ref, file, sheet, page, text, model, record, details=None):
    name = _name(file)
    inputs = [source for source in (model.source_inputs if model else []) if _name(source.path) == name] if name else []
    manifest = [source for source in (record.get("source_files") or [])
                if isinstance(source, dict) and _name(source.get("name")) == name] if name else []
    old = _hash(inputs[0].sha256) if len(inputs) == 1 else None
    current = _hash(manifest[0].get("sha256")) if len(manifest) == 1 else None
    if len(inputs) > 1 or len(manifest) > 1:
        state = "ambiguous"
    elif old and current and old != current:
        state = "changed"
    elif old and current:
        state = "recorded"
    else:
        state = "missing"
    page = page if isinstance(page, int) and not isinstance(page, bool) and page >= 1 else None
    return EvidenceRef(kind=kind, ref=ref or "", file=file or "", sheet=sheet or "", page=page,
                       recorded_sha256=old, current_manifest_sha256=current, lineage=state, text=text or "",
                       source_details=copy.deepcopy(details or {}))


def project_view(project_id, model, record):
    rows = []
    specifications = {s.id: s for s in model.spec_lines} if model else {}
    for item in model.scope_items if model else []:
        measure = item.measure
        quantities = []
        for field, (dimension, unit, basis) in _FIELDS.items():
            value = getattr(measure, field, None)
            if value is None:
                continue
            invalid = not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value < 0
            usable = not invalid
            reason = "Saved value is not finite and non-negative" if invalid else ""
            if field.startswith(("roll_order_", "tile_order_")):
                plan = getattr(measure, "roll_plan" if field.startswith("roll_") else "tile_plan", None)
                if plan != "figured":
                    usable = False
                    reason = reason or "Saved order plan is not current and figured"
            metadata = measure.quantity_metadata.get(field)
            state = "invalid" if invalid else "saved"
            if metadata:
                if metadata.state != "saved" or metadata.recorded_value != value:
                    usable = False
                    if not invalid:
                        state = metadata.state if metadata.state != "saved" else "stale"
                    reason = reason or "Quantity metadata is unresolved, stale or bound to a different saved value"
                current = {source.get("name"): source.get("sha256") for source in record.get("source_files", []) if isinstance(source, dict)}
                if any(ref.sha256 and current.get(ref.file) != ref.sha256 for ref in metadata.source_refs):
                    usable = False
                    if not invalid:
                        state = "stale"
                    reason = reason or "Quantity source revision is changed or unavailable"
            quantities.append(Measurement(field=field, dimension=dimension, unit=unit, basis=basis,
                value=None if invalid else value, state=state,
                source=measure.source, usable=usable, reason=reason,
                method=metadata.method.id if metadata and metadata.method else None,
                method_version=metadata.method.version if metadata and metadata.method else None,
                metadata=metadata.model_dump(mode="json") if metadata else {}))
        refs = []
        if item.source_file or item.source_sheet or item.source_page:
            refs.append(evidence("scope_source", item.id, item.source_file, item.source_sheet, item.source_page, "", model, record))
        for key in item.spec_line_refs:
            spec = specifications.get(key)
            refs.append(evidence("specification", key, spec.source_path if spec else "", "", spec.page if spec else None,
                                 spec.text if spec else "", model, record, spec.model_dump() if spec else None))
        for component in item.buildup or []:
            source = component.source or {}
            if source:
                refs.append(evidence(str(source.get("kind") or "component"), str(source.get("ref") or ""),
                    str(source.get("file") or source.get("source_file") or ""), str(source.get("sheet_id") or ""),
                    source.get("page"), str(source.get("text") or ""), model, record, source))
        rows.append(ScopeView(id=item.id, trade=item.trade or "flooring", trade_source="explicit" if item.trade else "legacy_default",
            tag=item.finish_tag, surface=item.surface, work_phase=item.phase or "unspecified",
            work_package_id=item.work_package_id, method=item.method.model_dump(mode="json") if item.method else None, room_ids=list(item.room_ids), building_id=item.building_id,
            excluded=item.excluded, exclude_reason=item.exclude_reason, product_ref=item.product_ref, assembly_ref=item.assembly_ref,
            measurements=quantities, missing_measurements=[f for f in _PRIMARY if getattr(measure, f, None) is None],
            parameters=dict(measure.params), parameter_metadata={key: value.model_dump(mode="json") for key, value in measure.parameter_metadata.items()},
            quantity_metadata={key: value.model_dump(mode="json") for key, value in measure.quantity_metadata.items()},
            wall_measurements=[value.model_dump(mode="json") for value in measure.wall_measurements],
            evidence=refs, legacy_flooring_type=item.flooring_type.value))
    return ProjectScope(project_id=project_id, revision=model.rev if model else 0, model_available=model is not None,
        trades=sorted({row.trade for row in rows}), scopes=rows, source_count=len(record.get("source_files") or []))
