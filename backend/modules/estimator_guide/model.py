"""Canonical estimator-guide data model — schema `tessera.worksheet.v1`.

One WorksheetModel document is the spine. Stable-ID foreign keys thread
spec-line -> scope-item -> product -> standard -> risk -> RFI, which is the
auditable lifecycle chain. Every downstream artifact (the rendered guide, the
vendor RFQ, the audit export) is a projection of this model.

Built first (key-independent) so the Claude pipeline (Phase 1) and the engines
(Phase 2-3) have a typed target. No product catalog — products are captured as
specified in the documents.
"""
from __future__ import annotations

import hashlib
import math
import re
import types
from datetime import datetime, timezone
from enum import Enum
from typing import Optional, Union, get_args, get_origin

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_core import PydanticUndefined
from measurement_metadata import Dimension, MEASURE_UNITS, MethodRef, ParameterMetadata, QuantityMetadata, WallMeasurement

SCHEMA = "tessera.worksheet.v1"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── content-stable ids ───────────────────────────────────────────────────────
# An entity's id is a hash of its *natural key* (the fields that identify it by
# content), not its list position — so a reparse leaves untouched entities' ids
# unchanged, keeping the issue_desk overlay, provenance and estimator decisions
# bound. Lives here (the shared base module) so the pipeline and every engine
# mint ids the same way.

def cid(prefix: str, *parts: str) -> str:
    """``PREFIX-<10 hex of sha1(natural key)>``; parts lowercased, '|'-joined."""
    key = "|".join((p or "").strip().lower() for p in parts)
    return f"{prefix}-{hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()[:10]}"


def rfi_id(title: str) -> str:
    """Content-stable RFI id keyed on its title — the same identity the RFI
    backfill already dedups on (risk.py), so an RFI keeps its id (and any
    resolution decision keeps binding) across reparses."""
    return cid("RFI", title.strip())


def risk_id(title: str) -> str:
    """Content-stable risk id keyed on its title (issue_desk overlay keys on it)."""
    return cid("RISK", title.strip())


def fs_row_id(tag: str) -> str:
    """Content-stable finish-schedule-row id, keyed on the schedule tag (CPT-1…)."""
    return cid("FS", (tag or "").strip())


def flag_id(condition: str) -> str:
    """Content-stable flag id keyed on its condition (issue_desk overlay keys on it)."""
    return cid("FLAG", condition.strip())


def compliance_id(scope_item: str, check: str) -> str:
    """Content-stable compliance-finding id; the issue_desk overlay keys on it."""
    return cid("CMP", scope_item, check)


# ── enums ────────────────────────────────────────────────────────────────────

class FlooringType(str, Enum):
    carpet_tile = "carpet_tile"
    carpet = "carpet"                 # broadloom (roll goods, SY) — distinct from modular carpet_tile
    lvt = "lvt"
    vct = "vct"
    sheet_vinyl = "sheet_vinyl"
    rubber = "rubber"
    ceramic = "ceramic"
    porcelain = "porcelain"
    stone = "stone"
    terrazzo = "terrazzo"
    hardwood = "hardwood"
    epoxy = "epoxy"
    polished_concrete = "polished_concrete"
    base = "base"
    stairs = "stairs"
    transition = "transition"
    other = "other"
    unknown = "unknown"


class ScopeStatus(str, Enum):
    present = "present"      # fully specified in the documents
    missing = "missing"      # called out but under-specified -> drives an RFI
    conflict = "conflict"    # documents disagree -> drives an RFI


class Severity(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class RFIPriority(str, Enum):
    blocking = "blocking"        # cannot estimate safely without an answer
    high = "high"                # estimable with a stated assumption
    nice_to_have = "nice_to_have"


class RFIStatus(str, Enum):
    open = "open"
    partial = "partial"
    resolved = "resolved"


class ComplianceResult(str, Enum):
    pass_ = "pass"
    fail = "fail"
    needs_info = "needs_info"


# ── sections ─────────────────────────────────────────────────────────────────

_INT_IN_PROSE = re.compile(r"-?\d+")


def _confidence_bucket(score: float) -> str:
    """0..1 score → the low|medium|high vocabulary the str confidence fields carry."""
    return "high" if score >= 0.8 else "medium" if score >= 0.5 else "low"


def _int_typed(ann) -> bool:
    """True for fields typed `int` or `Optional[int]` (either Union spelling) —
    the only shapes the prose-for-int coercion may touch. A str-typed field must
    never lose its prose to this."""
    if ann is int:
        return True
    if get_origin(ann) in (Union, types.UnionType):
        return set(get_args(ann)) == {int, type(None)}
    return False


class _Tolerant(BaseModel):
    """Absorb the LLM's shape drift so it never crashes a parse. Three coercions:
    explicit nulls become each field's default (a null `manufacturer` → "";
    Optional fields keep None), a bare string on a list-typed field wraps
    into a one-element list — a leg answering `existing_finishes_to_remove`
    with the prose "flooring and base throughout U.N.O." is giving a valid
    single-item answer in the wrong shape, and rejecting it would fail the
    whole document over packaging (a live failure) — and a
    prose string on an int-typed field keeps the number it carries: a
    `source_page` answered as "page 3" is a valid answer in the wrong shape
    (a live failure); numberless prose falls back
    to the field's default rather than failing the parse — and a number on a
    str-typed field keeps its value as text, with a unit-interval score on a
    `confidence` field bucketed into the field's own vocabulary: a leg scoring
    SpecLine.confidence as 0.95 is a valid "high" in the wrong shape (a live
    failure: two spec lines failed a 245-row
    schedule)."""

    @model_validator(mode="before")
    @classmethod
    def _coerce_nulls(cls, data):
        if not isinstance(data, dict):
            return data
        out = dict(data)
        for fname, finfo in cls.model_fields.items():
            key = fname if fname in out else (finfo.alias if finfo.alias and finfo.alias in out else None)
            if key is None:
                continue
            if out[key] is None:
                if finfo.default is not PydanticUndefined and finfo.default is not None:
                    out[key] = finfo.default
                elif finfo.default_factory is not None:
                    out[key] = finfo.default_factory()
            elif isinstance(out[key], str) and get_origin(finfo.annotation) is list:
                # scalar-for-list: wrap prose into [prose]; whitespace-only means
                # "nothing", which is the empty list, not [""].
                s = out[key].strip()
                out[key] = [s] if s else []
            elif (isinstance(out[key], (int, float)) and not isinstance(out[key], bool)
                  and finfo.annotation is str):
                # number-for-str: bucket a 0..1 `confidence` score into low|medium|high;
                # any other number keeps its digits as text instead of failing the row.
                v = out[key]
                if fname == "confidence" and 0 <= v <= 1:
                    out[key] = _confidence_bucket(float(v))
                else:
                    out[key] = str(v)
            elif isinstance(out[key], str) and _int_typed(finfo.annotation):
                # prose-for-int: "page 3" → 3; keep pydantic's own lax "3" → 3
                # behavior for clean digit strings. Numberless prose → default.
                m = _INT_IN_PROSE.search(out[key])
                if m:
                    out[key] = int(m.group())
                else:
                    out[key] = (finfo.default if finfo.default is not PydanticUndefined
                                else None)
        return out


class SourceInput(_Tolerant):
    path: str
    kind: str = "plan"            # plan | spec | addendum
    sha256: str = ""
    pages: Optional[int] = None


class ParseMeta(_Tolerant):
    extract_model: str = ""
    reason_model: str = ""
    parsed_at: str = Field(default_factory=_now)
    notes: list[str] = Field(default_factory=list)


class SpecLine(_Tolerant):
    id: str                       # e.g. SL-096519-1.5
    section: str = ""             # CSI section, e.g. "09 65 19"
    source_path: str = ""
    page: Optional[int] = None
    requirement_type: str = ""    # material | environmental | execution | quality | warranty
    text: str = ""
    astm_refs: list[str] = Field(default_factory=list)
    confidence: str = "medium"    # low | medium | high


class FinishScheduleRow(_Tolerant):
    """One row of the finish/material schedule AS PRINTED — ground truth captured
    verbatim and kept SEPARATE from the derived products/scope. It's the anchor for
    cross-reference (tag → rooms) and reconciliation (every scheduled tag must end up
    scoped). Provenance (source_sheet/page) makes each row a clickable receipt."""
    id: str                       # content-stable, keyed on tag (FS-<tag>)
    tag: str = ""                 # CPT-1, LVT-2, RB-1, WB-1, TR-1 …
    type: str = ""                # finish CATEGORY (controlled vocab: carpet/tile/vct/resilient/
                                  # transition/base/wall-covering/paint/wall-panel/other) — enables
                                  # flooring PRECISION scoring; distinct from the free-text description
    description: str = ""         # the finish description as printed
    manufacturer: str = ""
    product: str = ""             # style / pattern / model number as printed
    color: str = ""
    size: str = ""
    location: str = ""            # where the schedule says it's used (rooms/areas), as printed
    remarks: str = ""             # Remarks column verbatim — OFCI/NIC/by-owner/alternate notes
    source_sheet: str = ""        # e.g. "A-601 Finish Schedule"
    source_page: Optional[int] = None
    source_file: str = ""         # planset/spec PDF this row was read from (batch-stamped, not model-echoed)
    # Human-confirm lane (confidence.py): flag-only, never drops. 'high' = auto-acceptable
    # (both models agreed, has spec, not a near-duplicate); 'review' = needs an estimator's eye.
    needs_review: bool = False
    review_reasons: list[str] = Field(default_factory=list)  # e.g. ["single_model", "no_spec", "near_duplicate"]
    confidence: str = "high"      # 'high' | 'review'
    # Trade scope. Blank = DERIVED live (trade.row_scope reads the vocabulary). A value
    # is an estimator VERDICT ("this is ours" / "not ours") persisted via the
    # `schedule_row_scope` decision — it outranks the rule; the row itself stays verbatim.
    scope: str = ""               # '' | 'flooring' | 'other_trade'


class Building(_Tolerant):
    """A distinct building/structure on a multi-building project (e.g. an apartment
    complex). Lets the takeoff sum SF across all of them instead of one, and lets the
    comparables engine tell a partial scope from a whole-project one."""
    id: str
    name: str = ""
    number: str = ""               # building number/letter from the plans (e.g. "A", "2")
    unit_count: Optional[int] = None   # dwelling/suite count, when stated
    area_sf: Optional[float] = None    # building gross/floor area, when stated


class UnitType(_Tolerant):
    """A repeated dwelling/suite type on a multifamily or hotel project ("One Bed Unit,
    A101-A105 / A201-A205"). unit_types.expand() classifies these OUT of rooms at parse
    time; this record persists what it learned so the takeoff side can use the STATED
    instance count as a condition multiplier — measure the exemplar once, ×N. An empty
    instances list means the count is unknown and stays a question, never a guess."""
    name: str = ""
    instances: list[str] = Field(default_factory=list)  # stated unit numbers, document order ("A101", …)
    exemplar: str = ""             # the enumerated unit whose rooms represent this type; "" = none found
    member_count: int = 0          # rooms enumerated in the exemplar
    expanded: int = 0              # rooms cloned onto the other instances at parse time
    exemplar_borrowed: bool = False  # exemplar came from another type/building — room set assumed


class Room(_Tolerant):
    id: str
    name: str = ""
    number: str = ""
    building_id: str = ""          # the Building this room belongs to (multi-building jobs); else ""
    area_sf: Optional[float] = None
    perimeter_lf: Optional[float] = None
    wall_sf: Optional[float] = None
    finish_tags: list[str] = Field(default_factory=list)
    # finish_tags split by surface at extraction time (the room binder reads these to
    # decide floor polygon vs base run vs wall skip). finish_tags stays the complete
    # flat list — assemble() unions the splits back in, so downstream consumers
    # (crossref, capture, evals) see the same tags they always did.
    finish_floor: list[str] = Field(default_factory=list)   # floor finishes (LVT-1, CPT-1, PT-1 …)
    finish_base: list[str] = Field(default_factory=list)    # wall-base tags (RB-, wood base)
    finish_wall: list[str] = Field(default_factory=list)    # wall finishes (wall tile WT-/WC-)
    substrate: str = ""            # per-room substrate when the docs state it varies (else project-level)
    unit_type: str = ""            # the UnitType this room was derived for (clones only); "" = enumerated
    derived_from: str = ""         # the exemplar room this one was cloned from ("A101G"); "" = enumerated


class Measure(_Tolerant):
    # The canvas can declare a unit before any shapes exist. Never infer a quantity from it.
    canvas_unit: str = Field(default="", exclude_if=lambda value: not value)
    area_sf: Optional[float] = None
    perimeter_lf: Optional[float] = None
    # the part of perimeter_lf that is only a trade area's outline (a ceiling's wall angle, a roof's edge): written by the
    # canvas commit, so an area with no build-up still reads as measured one way (takeoff.emit_measured)
    outline_lf: Optional[float] = Field(default=None, exclude_if=lambda value: value is None)
    wall_sf: Optional[float] = None
    volume_cy: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    params: dict[str, float] = Field(default_factory=dict)
    parameter_metadata: dict[str, ParameterMetadata] = Field(default_factory=dict, exclude_if=lambda value: not value)
    quantity_metadata: dict[str, QuantityMetadata] = Field(default_factory=dict, exclude_if=lambda value: not value)
    wall_measurements: list[WallMeasurement] = Field(default_factory=list, max_length=1000, exclude_if=lambda value: not value)

    joint_lf: Optional[float] = None   # control/movement joints to fill (concrete) — allowance if unknown
    # Seam linear feet from the figured ROLL LAYOUT — what a heat-weld rod (sheet vinyl) or a
    # seam tape (broadloom carpet) is bought by. Deliberately not a factor off the area: a 14-ft
    # room off a 12-ft roll seams once down its length, the same area as two 7-ft rooms seams not
    # at all. Written by the canvas commit from `lib/rollgoods.js seamLfForStrips`, so a build-up
    # row with basis "seam_lf" gets the real figured length (the engine reads a basis off this
    # model by name, so nothing else had to change).
    seam_lf: Optional[float] = None
    # The length of each transition run that is a threshold at a doorway (derive_transitions' doorway runs). Under the
    # project's transition_sticks rule "per_doorway" each takes its own whole stick(s) (ceil(width / stick)) and only the
    # other runs are pooled; under "pooled" (the default) they pool like any run. Written by the canvas commit.
    doorway_runs_lf: list[float] = Field(default_factory=list, max_length=2000, exclude_if=lambda value: not value)
    # The roll ORDER from the figured cut plan (lib/rollgoods.js figureRollPlans), for a roll-goods
    # scope (carpet / sheet vinyl / rubber): footage down the roll and that footage × the roll
    # width. Same provenance as seam_lf — the canvas commit writes it from top-level `roll_plans`.
    # The FINISH line prices this instead of the net area (the net rides beside it as base_qty),
    # so seams, tucks and pattern match are in the bid as the cut plan lays them and no waste %
    # is stacked on top. Labor, adhesive and attic stock keep reading area_sf — what is INSTALLED.
    # `roll_plan` says what the commit found: "figured" (these are current) | "stale" (the plan
    # was figured on a different spec or area) | "incomplete" (it is missing rooms) | "missing"
    # (roll goods on the canvas and no plan sent) — anything but "figured" leaves the order
    # empty, and the finish line says why instead of silently pricing the net.
    roll_order_lf: Optional[float] = None
    roll_order_sf: Optional[float] = None
    roll_net_sf: Optional[float] = None
    roll_plan: Optional[str] = None
    roll_plan_note: str = ""
    # PATTERNED broadloom in the figured plan (a condition with a pattern repeat length): the tags of
    # those conditions, written by the same commit. Under the pattern-waste rule (order the accurate quantity, add 10% waste on top,
    # and leave the decision to keep or drop it to the estimator) the finish line orders the cut plan + 10% as a Decision. None on a plan without
    # a repeat — and on every measure committed before the rule existed.
    roll_pattern_tags: Optional[list[str]] = None
    # The TILE ORDER from the figured tile layout (frontend lib/tile/tileJob.js figureTileJob — the
    # OpenTakeoff tile engine laid on this scope's floors and wall faces): whole tiles for every
    # full piece and every cut, offcuts reused, ×N units nested. Same provenance and trust rule as
    # roll_order_*: the canvas commit writes it from top-level `tile_plans`, and `tile_plan` is
    # "figured" only while the plan's tile_setup and measured SF still match what is committed —
    # anything else ("stale" | "error" | "missing") leaves the order empty and the finish line prices
    # the net + the row's waste and SAYS so. The finish line prices this order with the net as its
    # base_qty and no waste % on top (#365's LAYOUT rung); labor, setting materials and attic stock keep
    # reading the net. None on every measure committed before tile layout existed.
    tile_sku_orders: list[dict] = Field(default_factory=list, exclude_if=lambda value: not value)
    tile_order_sf: Optional[float] = None
    tile_order_pieces: Optional[int] = None
    tile_net_sf: Optional[float] = None
    tile_piece_sf: Optional[float] = None
    tile_pieces: Optional[dict] = None        # {full, cut, corner} over the job (×N)
    tile_plan: Optional[str] = None
    tile_plan_note: str = ""
    # SHEET MEMBRANES figured as a cut plan (lib/membranes.js figureMembranePlans, roll engine P7):
    # one entry per build-up row that carries a `roll_profile` — {role, item, state, note, width_in,
    # rolls: [{code, width_in, length_ft, sf, label, count}], order_sf, net_sf, lap_seam_lf,
    # butt_seam_lf, band_lf, splices, splice_lf, splice_treatment?} — splices are END SPLICES (D6-B: a
    # drop joined across two rolls, one at most), their own count and LF, never a seam. Same provenance and trust rule as roll_order_*: the canvas commit writes
    # it from top-level `membrane_plans` and `state` is "figured" only while the plan still matches the
    # rows and floor + wall area it is committed against (walls, P8, add wall_lf and inside_corners /
    # outside_corners / unknown_corners); anything else leaves the row on its coverage with a
    # note. The estimate prints one line per stock roll size off a figured entry.
    membrane_plans: list[dict] = Field(default_factory=list)
    # KERDI-BAND LF from the figured membrane plans (butt seams when banded + the floor/wall plane
    # change) — what a build-up row with basis "band_lf" reads, the way a seam tape reads seam_lf.
    band_lf: Optional[float] = None
    steps: Optional[float] = None      # stair count — labor basis for stair treads/nosings (per-step rates)
    # STAIR GEOMETRY off the canvas (frontend/src/lib/stairs.js — the Tread
    # stairMetrics + the nosing fix): a flight drawn on the plan as a rectangle, counted from
    # the plan's own note. `steps` = risers when the canvas writes it (the per-step count).
    # Written by the commit only while the scope item has stair
    # shapes, cleared when the last one goes — never guessed from an area.
    treads: Optional[float] = None
    risers: Optional[float] = None
    nosing_lf: Optional[float] = None   # one per tread (+ the landing edge) × the clear width
    stair_sf: Optional[float] = None    # the finish surface: treads (+2" Hollywood) + wrapped risers + landings
    landing_sf: Optional[float] = None
    stringer_lf: Optional[float] = None  # open sides (and wall sides with skirts), along the slope
    count: Optional[float] = None      # EA — thresholds / transitions / floor devices counted on the canvas
    substrate: str = ""                # estimator override; else resolved from rooms → general
    source: str = "extracted"     # extracted | cross_ref | assumed | manual | takeoff

    @field_validator("params")
    @classmethod
    def _finite_params(cls, values):
        if len(values) > 32:
            raise ValueError("at most 32 named measure parameters")
        for name, value in values.items():
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,31}", name):
                raise ValueError("parameter names must be simple identifiers")
            if name in cls.model_fields or name in ("area_sy", "rooms", "conditions"):
                raise ValueError("parameters cannot replace measured quantities or counters")
            if not math.isfinite(value) or value < 0:
                raise ValueError("measure parameters must be finite and non-negative")
        return values

    @model_validator(mode="after")
    def metadata_fields(self):
        if len(self.parameter_metadata) > 32 or any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,31}", name)
            or name in type(self).model_fields for name in self.parameter_metadata):
            raise ValueError("parameter metadata needs valid unreserved names and at most 32 entries")
        for field, metadata in self.quantity_metadata.items():
            if MEASURE_UNITS.get(field) != (metadata.dimension, metadata.unit):
                raise ValueError("quantity metadata must refer to a measured numeric field")
        return self


class MeasureBucket(_Tolerant):
    """One slice of a scope item's measure, by WHERE it was traced.

    The measure itself is a single number per scope item, which is all the estimate needs —
    but the bid sheet is read by a PM who wants it per floor, and by a GC who asks for it per
    area. That dimension only exists on the shapes, so the commit records it here while it is
    summing them: `floor` from the condition's `variant_label` (a twin IS a floor) falling back
    to the sheet's level, `room` from the shape's label (the room binder stamps the detected
    room name on accept).

    Same role-aware rules as `Measure` (deducts subtract, ×N applied) so a bucket's quantities
    are exactly the slice of the total they came from — the buckets sum to the measure. Ordering
    quantities (waste, containers) are deliberately NOT here: a per-floor container round does
    not add up to the job's, and you don't buy 5.25 pails of adhesive per floor."""
    floor: str = ""                # level as the drawings name it, or the twin's variant label
    room: str = ""                 # shape label — a room name, a phase, or "Unassigned"
    area_sf: Optional[float] = None
    perimeter_lf: Optional[float] = None
    wall_sf: Optional[float] = None
    count: Optional[float] = None
    volume_cy: Optional[float] = None


# Cost categories a line can roll up under (v2 pricing). One list for the model, the cost
# library and the markup stack. Anything else is NOT a category: case/space variants are
# normalized ("Material" → "material"); an unknown value is cleared, so the line inherits
# labor/material from its role instead of crashing the pricer on an unknown bucket.
COST_CATEGORIES = ("labor", "material", "equipment", "subcontract", "other", "travel")


def normalize_cost_category(value) -> str:
    """The canonical category for `value`, or "" when it is not one."""
    text = str(value or "").strip().lower()
    return text if text in COST_CATEGORIES else ""


from suites.flooring.purchase import PurchaseCalculation


class BuildupComponent(_Tolerant):
    """One line of a condition's manual supporting-materials build-up — the finish
    (`role="finish"`) plus every supporting material the estimator carries under it
    (adhesive, primer, prep, weld rod, trim, labor …). Mirrors a recipe component
    (assemblies/*.yaml) but is set on the canvas condition, so `waste_pct` is the
    estimator's waste — typed, or stamped at mint from the estimator's default / the company's
    (the waste ladder, `waste_src` below; docs/design/WASTE_AND_CONTAINERS.md).

    DOLLAR-FREE by construction: material identity + the quantity parameters + waste,
    never a price. When a ScopeItem carries
    a build-up it REPLACES the recipe's components in run_takeoff (labor included), so
    it must be the complete set.

    `waste_pct` is a FRACTION (0.10 == 10%), matching the recipe `waste` key and
    `EstimateLine.waste_pct`; the canvas input shows/edits it as a percent.
    `seam_factor`/`surface_labor` are carried verbatim from the recipe on populate so
    a populated assembly produces the same quantities/labels as the recipe would."""
    key: str = ""                        # stable row id minted on the canvas
    item: str = ""                       # material / label, e.g. "LVT field material"
    role: str = ""                       # finish | adhesive | primer | prep | weld_rod | trim | base | labor | sundry | …
    cost_category: str = ""           # blank inherits labor/material from role
    cost_code: str = ""
    cost_item_ref: str = ""
    hours: Optional[float] = None

    @field_validator("cost_category", mode="before")
    @classmethod
    def _known_cost_category(cls, value):
        return normalize_cost_category(value)

    unit: str = ""                       # sf | lf | gal | sy | ea | bag | box
    basis: str = "area_sf"               # area_sf | perimeter_lf | wall_sf | count | manual
    qty_formula: str = ""                # basis=formula: stated measure names and params
    formula_dimension: Dimension | None = Field(default=None, exclude_if=lambda value: value is None)
    formula_unit: str | None = Field(default=None, exclude_if=lambda value: value is None)

    @field_validator("formula_unit")
    @classmethod
    def formula_output_unit(cls, value):
        from measurement_metadata import UNITS
        if value is not None and value not in UNITS:
            raise ValueError("unsupported formula output unit")
        return value

    @model_validator(mode="after")
    def formula_output_dimension(self):
        from measurement_metadata import UNITS
        if self.formula_dimension and self.formula_unit and UNITS[self.formula_unit] != self.formula_dimension:
            raise ValueError("formula output dimension and unit disagree")
        return self

    formula_inputs: list[dict] = Field(default_factory=list)  # canvas carrier measures and multipliers
    productivity_ref: str = ""
    waste_pct: float = 0.0               # estimator-set waste, as a FRACTION (0.10 == 10%)
    waste_note: str = ""

    @model_validator(mode="before")
    @classmethod
    def _percentage_waste(cls, data):
        if isinstance(data, dict):
            try:
                value = float(data.get("waste_pct", 0) or 0)
            except (TypeError, ValueError):
                return data
            if 1 < value <= 100:
                data = {**data, "waste_pct": value / 100,
                        "waste_note": f"Waste {value:g} interpreted as {value:g}%."}
        return data
    # The recipe's own waste, carried as a SUGGESTION only (recipe_defaults sets it;
    # The app never fills waste_pct itself — a waste number is always a deliberate
    # human choice). It has to be a real field or _Tolerant drops it at the
    # canvas-commit boundary, which is what made the rail's one-click "apply 10%"
    # affordance vanish the moment a condition was committed — leaving the standard
    # reachable only by typing it, and a row sitting at 0% looking deliberate.
    waste_suggested: Optional[float] = None
    # WHERE `waste_pct` came from (docs/design/WASTE_AND_CONTAINERS.md) — the waste ladder:
    #   "layout"     a roll-goods finish: the cut plan IS the waste, the row carries 0
    #   "condition"  set on this condition by hand (an edit, a play, an agent's accepted row)
    #   "estimator"  the estimator's own default (user_prefs.py), stamped when the row was minted
    #   "company"    the company default (settings.default_waste_pct, 8%), stamped at mint
    #   ""           a row minted before the ladder existed — its stored waste is the
    #                condition's, read exactly as before (existing bids never re-price).
    # `waste_by` names the estimator whose default an "estimator" row carries. Both are real
    # fields for the same reason waste_suggested is: _Tolerant drops unknown keys at the
    # canvas-commit boundary. Neither ever changes a quantity — the engine reads waste_pct.
    waste_src: str = ""
    waste_by: str = ""
    purchase_calculation: PurchaseCalculation | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def purchase_inputs_match(self):
        if self.purchase_calculation:
            calc = self.purchase_calculation
            if self.unit.strip().lower() != calc.unit.strip().lower() or self.basis != calc.basis:
                raise ValueError("purchase calculation belongs to a different unit or measurement basis")
            if self.role == "finish" and self.unit.strip().lower() in ("carton", "box", "ctn", "case", "cs") and calc.mode == "coverage" and calc.coats != 1:
                raise ValueError("a finish carton size uses one application; coating counts belong on supporting materials")
            import math
            if (calc.mode == "measure" and self.coverage is not None) or (calc.mode != "measure" and (self.coverage is None or not math.isclose(self.coverage, calc.coverage(), rel_tol=1e-10))):
                raise ValueError("purchase coverage no longer matches its supplier inputs")
        return self

    coverage: Optional[float] = None     # base units per purchase unit (e.g. 180 sf/gal)
    # The measured quantity THIS ROW rides, when it is not the scope item's own measure.
    #
    # Two conditions of one finish are one scope item and one bid line — the measures
    # SUM. Their build-ups do not: a row only some of them carry (one shower got
    # a waterproofing membrane; the rest of the wall tile did not) must be quantified off
    # the conditions that CARRY it, not off the summed wall. Riding the sum would have
    # ordered waterproofing for 2,657 SF of wall to cover 757 SF of shower.
    #
    # So the canvas commit sums each row over its own carriers and states the result
    # here; `_component_qty` prefers it over `getattr(measure, basis)`. Unset — the
    # ordinary case, including every row every contributing condition carries — means
    # "ride the scope item's measure", exactly as before. It is REWRITTEN on every
    # commit like any other measure, never a number that can go stale on its own.
    basis_qty: Optional[float] = None
    basis_from: str = ""                 # which condition(s) carry it, for the line's rationale
    weight_basis: str = Field(default="", exclude_if=lambda value: not value)   # "lb_per_ft" | "each_lb": basis_qty is a WEIGHT (LF x lb/ft, count x lb each) in the row's ton / lb unit
    # SHEET MEMBRANE profile (roll engine P7, lib/membranes.js): a membrane row that carries one is
    # figured as a CUT PLAN of real stock rolls on the canvas — {preset, rolls: [{code, width_in,
    # length_ft, sf, label}], seam_treatment overlap|butt|butt_band, overlap_in, band_at_walls,
    # edge_in, direction, max_splices_per_drop 0|1, splice_treatment lap|butt|butt_band}. Quantities and SKU identity only, never a price. A real field so it
    # survives BuildupComponent(**b) at the commit boundary (_Tolerant drops unknown keys).
    roll_profile: Optional[dict] = None
    # The STATED quantity of a `basis: manual` row — the edge trim's LF of exposed
    # edge, the sealant's LF of joint, the tack strip's LF of perimeter the scope
    # item never measured. Typed on the canvas row (or proposed by the agent); the
    # commit sums it across the conditions that carry the row into basis_qty, the
    # same seam every other measure rides. Without it a manual row could only ever
    # read "needs qty" (twelve rows once priced at zero).
    manual_qty: Optional[float] = None
    seam_factor: Optional[float] = None  # extra LF for field seams (perimeter basis) — carried from the recipe
    surface_labor: str = ""              # "tile" → surface-aware labor label — carried from the recipe
    sundry: bool = False                 # routes to the sundries vendor per vendors.yaml
    src: str = "manual"                  # manual | recipe (provenance; dollar-free)
    # Sourcebook spec — set when the estimator Specs a product onto this row. These are
    # real model fields (not payload extras) because _Tolerant DROPS unknown keys at the
    # canvas-commit boundary (BuildupComponent(**b)); the engine still reads only `coverage`.
    product_key: str = ""                # Sourcebook product key, e.g. "mapei/keraflex_sg"
    trowel: str = ""                     # chosen TDS notch / applicator label
    coverage_min: Optional[float] = None # TDS range floor (provenance/display only)
    coverage_max: Optional[float] = None # TDS range ceiling
    # Grout coverage params {tile_l_in, tile_w_in, tile_t_in, joint_in, bag_lbs} — kept so
    # the row stays re-editable; `coverage` holds the value they computed.
    grout: Optional[dict] = None
    # Spec detail for the PM / PO / submittal / bid sheet — color · size · finish · shape,
    # captured once at estimate time so ordering is exact (grout color, Schluter finish/
    # size/shape, base color/height, tile color/size/style). A real field so it survives
    # the canvas-commit boundary into the worksheet, not just the raw annotations blob.
    spec: str = ""
    # Bid ALTERNATES (see BidAlternate). `alternate` = this row exists only in that
    # alternate: out of the base bid, priced into the alternate (a VE LVP, the
    # glue-down adhesive of a CPT-01 glue-down alternate). `deduct_alternates` = a BASE
    # row that those alternates take out (the spec LVP the VE product replaces). Both
    # empty = an ordinary base row. Real fields so they survive the commit boundary.
    alternate: str = ""
    deduct_alternates: list[str] = Field(default_factory=list)
    # WHERE THE ROW CAME FROM (2026-09-27, conditions from the documents): the schedule
    # row / legend / spec paragraph / playbook / labor table / Decision that put it on
    # the condition — {kind, ref, sheet_id, sheet_label, bbox_norm, highlights, text,
    # section, paragraph, decision}. The canvas chip opens the sheet at it. Real fields,
    # not extras: _Tolerant drops unknown keys at the commit boundary.
    source: Optional[dict] = None
    # A placeholder for something the job needs that no document names (an adhesive, a
    # grout): it prices TBD and waits on its Decision. `need` is the function it holds.
    needs_product: bool = False
    need: str = ""


class ScopeItem(_Tolerant):
    id: str
    trade: str = ""                # blank preserves flooring; generic trades use explicit build-ups
    work_package_id: str = Field(default="", exclude_if=lambda value: not value)
    phase: str = Field(default="", max_length=80, exclude_if=lambda value: not value)
    method: MethodRef | None = Field(default=None, exclude_if=lambda value: value is None)
    room_ids: list[str] = Field(default_factory=list)
    building_id: str = ""          # the Building this scope sits in (multi-building jobs); derived from its rooms
    finish_tag: str = ""
    flooring_type: FlooringType = FlooringType.unknown
    surface: str = "floor"         # floor | wall | ceiling — drives the labor rate (wall tile installs slower than floor)
    # Install-pattern labor subgroup (pattern/herringbone/broadloom/heat-weld/…) —
    # set with the flooring type by the grouped condition-type picker; labor lines
    # carry the subgroup's own label so each pattern prices at its own rate.
    labor_class: str = ""
    measure: Measure = Field(default_factory=Measure)
    # Where the measure came from, by floor and room — written by the canvas commit, read by
    # the bid sheet's By Floor / By Room tabs. Empty on a model whose measures were parsed or
    # typed rather than traced; nothing downstream requires it.
    measure_by: list[MeasureBucket] = Field(default_factory=list)
    spec_line_refs: list[str] = Field(default_factory=list)
    product_ref: Optional[str] = None
    assembly_ref: Optional[str] = None
    status: ScopeStatus = ScopeStatus.present
    reviewed: bool = False         # estimator confirmed they've reviewed this scope line
    excluded: bool = False         # estimator dropped this scope from the bid (not in job)
    exclude_reason: str = ""       # e.g. "by others — wood base is not installed by the bidder"
    source_sheet: str = ""         # drawing sheet this came from (traceability)
    source_page: Optional[int] = None
    # The planset PDF the assumption/quantity came from — parse rows get it batch-stamped
    # (which file was in front of the model), canvas commits get it from the traced shapes'
    # sheet_id. source_sheet says WHERE ON THE SET; this says WHICH DOCUMENT.
    source_file: str = ""
    # Estimator's manual supporting-materials build-up (finish + supports, the estimator's waste).
    # When set, run_takeoff emits estimate_lines from it instead of the flooring
    # recipe. None → recipe fallback (back-compat: parsed/legacy models carry none).
    buildup: Optional[list[BuildupComponent]] = None
    # Hardwood spec {species, thickness_in, width_in} — feeds item naming and the
    # NWFA hints (width >5" over sleepers needs a 23/32 plywood layer). Hardwood only.
    wood_spec: Optional[dict] = None
    # Hardwood install method: glue_down | sleeper_staple | staple_plywood — selects
    # which typical set seeds (sleepers/vapor barrier/felt/staples vs adhesive+trowel).
    install: str = ""
    # Bid alternates (see BidAlternate). The commit writes, per alternate that CHANGES this
    # item's shapes, the measure and merged build-up the item would carry if the GC took
    # that alternate — pricing re-runs the engine on it and reports the difference. Empty
    # (every item on a job with no alternates) = the alternates leave this item alone.
    alternate_measures: list["AlternateMeasure"] = Field(default_factory=list)
    # Every shape on this item belongs to an ADD alternate: it is not in the base bid at
    # all, only in the alternate(s) named in alternate_measures (e.g. an Alt 1 restrooms area).
    alternate_only: bool = False


class AlternateMeasure(_Tolerant):
    """One scope item's quantities WITH one alternate accepted — written by the canvas
    commit, never typed. Same fields and rules as `Measure` (deducts subtract, ×N applied)
    over the shapes that alternate's scenario keeps: the base shapes it doesn't deduct, plus
    the shapes it adds. `buildup` is the merged build-up over that same set of carriers, so
    a row's basis_qty is what those shapes say. Quantities only — dollars are figured at
    pricing time by re-running the engine on this and diffing against the base."""
    alternate: str = ""
    area_sf: Optional[float] = None
    perimeter_lf: Optional[float] = None
    wall_sf: Optional[float] = None
    count: Optional[float] = None
    volume_cy: Optional[float] = None
    params: dict[str, float] = Field(default_factory=dict)
    parameter_metadata: dict[str, ParameterMetadata] = Field(default_factory=dict, exclude_if=lambda value: not value)
    quantity_metadata: dict[str, QuantityMetadata] = Field(default_factory=dict, exclude_if=lambda value: not value)
    wall_measurements: list[WallMeasurement] = Field(default_factory=list, max_length=1000, exclude_if=lambda value: not value)
    seam_lf: Optional[float] = None
    # the stair measures (Measure.treads …) of the scenario's stair shapes
    steps: Optional[float] = None
    treads: Optional[float] = None
    risers: Optional[float] = None
    nosing_lf: Optional[float] = None
    stair_sf: Optional[float] = None
    landing_sf: Optional[float] = None
    stringer_lf: Optional[float] = None
    buildup: Optional[list[BuildupComponent]] = None


# The stair measures the canvas commit writes (Measure / AlternateMeasure) — one list, read by
# the commit, the alternates scenario and the engine's basis labels.
STAIR_FIELDS = ("steps", "treads", "risers", "nosing_lf", "stair_sf", "landing_sf", "stringer_lf")


class BidAlternate(_Tolerant):
    """A GC bid alternate — "ALT 1: glue-down in lieu of stretch-in", "VE-2: MSI 12 mil".

    Priced separately and NEVER in the base bid total. The label is the GC's own numbering,
    verbatim, because it is what their bid form and the owner's award letter say. Membership
    lives on the things it qualifies — an add-on, a build-up row, a condition or one shape —
    in two forms:
      * `alternate = <id>`            → exists ONLY in this alternate (out of the base);
      * `deduct_alternates = [<id>]`  → a BASE item this alternate takes out.
    An alternate's price is the bid total with it accepted minus the base bid total, at the
    same margins, tax and freight — so an add prices positive, a deduct negative, and a
    substitution (VE product in, spec product out) prices the difference. `kind` is how the
    GC's form words it (ADD / DEDUCT); the sign comes from the arithmetic, and a kind that
    disagrees with its sign is flagged rather than silently flipped. Decision-log-backed
    (alternate_add / alternate_update / alternate_delete), like the add-ons."""
    id: str = ""
    label: str = ""             # the GC's numbering: "ALT 1", "Alternate #2", "VE-1"
    description: str = ""       # what the GC reads on the proposal line
    kind: str = "add"           # add | deduct — the form's wording


ScopeItem.model_rebuild()


class ProductRef(_Tolerant):
    """A product AS SPECIFIED in the documents (no catalog lookup)."""
    id: str
    role: str = ""                # finish | adhesive | primer | self_leveler | moisture_barrier | membrane | transition | base
    finish_tag: str = ""          # the schedule tag, e.g. CPT-1, LVT-1, RB-1
    name: str = ""
    manufacturer: str = ""
    spec_line_refs: list[str] = Field(default_factory=list)
    standard_refs: list[str] = Field(default_factory=list)
    selected_because: list[str] = Field(default_factory=list)  # risk ids
    substitution_for: Optional[str] = None
    owner_furnished: bool = False   # OFCI — the bidder still installs + captures qty; verify supporting materials
    source_sheet: str = ""          # drawing sheet / spec section this came from (traceability)
    dismissed: bool = False         # estimator settled it OUT of the bid (an Owner/GC answer) — the takeoff quantifies nothing for it


class AssemblyLayer(_Tolerant):
    product_ref: Optional[str] = None
    label: str = ""
    thickness: str = ""
    notes: str = ""


class Assembly(_Tolerant):
    id: str
    type: str = "single-stack"    # single-stack | split-transition
    common_stack: list[AssemblyLayer] = Field(default_factory=list)
    left_side: list[AssemblyLayer] = Field(default_factory=list)
    right_side: list[AssemblyLayer] = Field(default_factory=list)
    height_differential: str = ""
    ada_condition: str = ""        # none | bevel_required | ramp_required
    approval_required: bool = False


class Threshold(_Tolerant):
    metric: str = ""               # rh_pct | mver_lb | flatness_in_per_10ft | dcof
    limit: Optional[float] = None
    op: str = "<="
    basis: str = ""


class Standard(_Tolerant):
    id: str                        # STD-ASTM-F2170
    name: str = ""
    domain: str = ""               # moisture | flatness | slip | fire | accessibility | installation
    threshold: Optional[Threshold] = None


class Risk(_Tolerant):
    id: str
    category: str = ""             # moisture | substrate | abatement | flatness | transition | environmental
    severity: Severity = Severity.medium
    likelihood: str = "possible"   # unlikely | possible | likely
    title: str = ""
    detail: str = ""
    affects_scope: list[str] = Field(default_factory=list)
    affects_standards: list[str] = Field(default_factory=list)
    threshold_basis: str = ""
    mitigation: str = ""
    drives_rfi: list[str] = Field(default_factory=list)
    residual_severity: Severity = Severity.low


class Flag(_Tolerant):
    """An out-of-bounds condition that is ALWAYS surfaced for human review."""
    id: str
    condition: str = ""
    why_out_of_bounds: str = ""
    refs: list[str] = Field(default_factory=list)
    status: str = "needs_review"


class RFI(_Tolerant):
    id: str
    priority: RFIPriority = RFIPriority.high
    source: str = ""              # missing_spec | conflict | risk | site_walk
    title: str = ""
    rationale: str = ""
    relates_to: dict[str, list[str]] = Field(default_factory=dict)  # {spec_lines:[], scope_items:[], risks:[]}
    suggested_recipient: str = ""  # owner | architect | gc
    alternative: str = ""          # fallback to carry if the RFI isn't answered in time (allowance / alternate / qualification)
    status: RFIStatus = RFIStatus.open
    answer: str = ""
    resolved_by: str = ""          # estimator who resolved it (audit)
    resolved_at: str = ""          # ISO timestamp the RFI was resolved
    resolution_note: str = ""      # how it was resolved (carried into the audit trail)
    question_id: str = ""          # the Decision a person sent as this RFI ("Send as RFI")
    sent_at: str = ""              # when it was emailed (rfi_sent decision); "" = still a draft
    sent_to: str = ""
    drafted_at: str = ""           # when a draft of it was saved in the person's own mailbox


# Sources an engine wrote before 2026-10-21. An RFI is now only ever a person's (owner: the automatic ones
# "assumed things that werent rfis" and "made blockers"); an old engine RFI nobody sent or answered is shown
# apart as a suggestion and never counts, prints or alerts.
AUTO_RFI_SOURCES = frozenset({"missing_spec", "conflict", "risk", "verification", "reconciliation"})


def rfi_suggested(rfi) -> bool:
    """An engine-written RFI that no person sent or answered."""
    status = getattr(getattr(rfi, "status", ""), "value", getattr(rfi, "status", ""))
    return (str(getattr(rfi, "source", "") or "") in AUTO_RFI_SOURCES and not getattr(rfi, "sent_at", "")
            and not getattr(rfi, "drafted_at", "") and status != "resolved" and not getattr(rfi, "answer", ""))


def person_rfis(model) -> list:
    """The RFIs a person made or acted on: the ones that count."""
    return [r for r in (getattr(model, "rfis", None) or []) if not rfi_suggested(r)]


def question_id(title: str) -> str:
    """Content-stable Decisions-question id keyed on its title (the rfi_id rule):
    raising the same question twice updates it instead of stacking a duplicate,
    and an answer keeps binding across a reparse."""
    return cid("Q", title.strip())


class Citation(_Tolerant):
    """Where a Decisions option's evidence LIVES — clickable back to the sheet.

    ``bbox_norm`` is ``[x0, y0, x1, y1]`` in page fractions, origin top-left, y
    down: the SAME frame find_text / read_sheet_text / get_sheet_image /
    propose_takeoff use and the canvas draws in, so a citation an agent located
    with find_text opens on the canvas without any conversion. ``highlights``
    are the exact boxes to paint yellow (the conflicting words); the bbox is the
    region to frame. A spec paragraph with no drawn location still cites by
    ``ref`` alone — it just has nothing to click through to."""
    sheet_id: str = ""             # canvas sheet key: "file.pdf" (page 1) | "file.pdf#page"
    sheet_label: str = ""          # title-block number as the estimator says it ("A300")
    bbox_norm: list[float] = Field(default_factory=list)          # [x0,y0,x1,y1] page fractions
    highlights: list[list[float]] = Field(default_factory=list)   # [[x0,y0,x1,y1], ...] same frame
    text: str = ""                 # the words at the region, verbatim
    ref: str = ""                  # "A300 finish legend LV-1" / "09 6519 §2.3.H p.6"


class QuestionOption(_Tolerant):
    key: str = ""                  # "A", "B", ... — A is the recommended one by convention
    label: str = ""
    detail: str = ""
    citations: list[Citation] = Field(default_factory=list)


class Question(_Tolerant):
    """One Decisions question: something the documents leave to the estimator
    (or two documents disagree on), put as 2-4 cited options.

    NEVER a gate (an RFI never blocks the estimate): while ``status`` is open the
    estimate carries ``carried`` and keeps moving; the answer reconciles it.
    Decision-log-backed (question_raise / question_answer / question_delete) so
    it survives every reparse. Deliberately NOT an RFI: an RFI is a question OUT
    to the GC and renders as a GC-addressed mailto one click from sending — a
    question for the estimator must never ride that path. ``rfi_id`` links the
    two when the answer is "ask the architect"."""
    id: str
    title: str = ""
    context: str = ""              # the one or two sentences of evidence, citations inline
    options: list[QuestionOption] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)       # question-level evidence
    recommended: str = "A"
    carried: str = "A"             # what the estimate carries while the question is open
    audience: str = "estimator"    # estimator | pm | owner — who answers it
    rank: int = 0                  # money at stake order (1 = most); 0 = unranked
    source: str = "manual"         # manual | agent | engine:<name>
    relates_to: dict[str, list[str]] = Field(default_factory=dict)  # {scope_items, conditions, rfis}
    rfi_id: str = ""
    status: str = "open"           # open (carrying `carried`) | decided
    choice: str = ""               # the answered option key
    note: str = ""
    raised_by: str = ""
    raised_at: str = ""
    answered_by: str = ""
    answered_at: str = ""
    reviewed: bool = True          # False = an agent raised it (pencil) and no human has looked yet


class ComplianceFinding(_Tolerant):
    id: str
    scope_item: str = ""
    check: str = ""               # astm_match | warrantability | ibc | substitution
    result: ComplianceResult = ComplianceResult.needs_info
    detail: str = ""
    standard_refs: list[str] = Field(default_factory=list)
    blocks_warranty: bool = False


class VendorLineItem(_Tolerant):
    material: str = ""
    manufacturer: str = ""
    sku: str = ""                  # full specified identity (mfr · product · color · size) — shared with the bid line
    role: str = ""
    finish_tag: str = ""
    spec_refs: list[str] = Field(default_factory=list)
    vendor_email: str = ""
    owner_furnished: bool = False
    qty: float | None = None       # order quantity joined from the exploded build-up
    unit: str = ""                 # …and its unit (sf / lf / bag / gal / ea)
    not_stocked: bool = False      # specified line the distributor doesn't carry → substitution ask
    specified: list[str] = Field(default_factory=list)  # spec'd product(s) this line answers for
    from_buildup: bool = False     # the assembly's own consumable row, not a documented product
    attic_qty: float | None = None  # maintenance material on TOP of the install qty — shown, never merged
    net_qty: float | None = None    # the measured quantity before waste (the build-up's base_qty), when it is in qty's unit
    waste_pct: float | None = None  # …and the one waste percent those lines carry (None when they differ)
    waste_qty: float | None = None  # the waste on top of net_qty, in qty's unit (net x waste %)
    rounding_qty: float | None = None  # what whole purchase units / containers add on top of net + waste
    attic_note: str = ""            # …and the spec clause that demands it
    qty_note: str = ""              # how the quantity reads in purchase units ("1 x 8 ft stick")
    key: str = ""                   # stable id — what an estimator's re-route is keyed on
    vendor_key: str = ""            # the draft this line currently sits in ("sundries" / "mfr:…")
    price_check: bool = False       # quoted AND checked against the company's own price list
    cross_to: str = ""              # buy this as <brand> and cross the spec'd line over to it
    trim_spec: str = ""             # a profile's size + colour, and whether they were assumed


class VendorRFQ(_Tolerant):
    enabled: bool = False
    line_items: list[VendorLineItem] = Field(default_factory=list)
    drafts: list[dict] = Field(default_factory=list)  # {vendor_email, subject, body}
    # Withheld on purpose, with the reason — excluded scope, blank schedule row, a retail
    # SKU priced direct, a line the estimator dropped. A hole nobody mentions is worse
    # than one that's listed.
    omitted: list[dict] = Field(default_factory=list)
    # The estimator's edits. These OUTLIVE a Rebuild: the engine re-derives quantities and
    # routing from the model, then re-applies these on top.
    assignments: dict[str, str] = Field(default_factory=dict)       # line key -> vendor_key | "__drop__"
    body_overrides: dict[str, str] = Field(default_factory=dict)    # vendor_key -> hand-written body
    subject_overrides: dict[str, str] = Field(default_factory=dict)
    email_overrides: dict[str, str] = Field(default_factory=dict)
    name_overrides: dict[str, str] = Field(default_factory=dict)


class EstimateLine(_Tolerant):
    """One exploded component of a scope item's takeoff assembly — finish field
    material, weld rod, trim, prep, adhesive, etc. QUANTITIES ONLY: no dollars
    ever live here (pricing is joined at render time from the gitignored vendor
    feed — see Phase B). Produced deterministically by engines/takeoff.py from a
    recipe (assemblies/*.yaml) × the scope item's Measure."""
    purchase_calculation: PurchaseCalculation | None = Field(default=None, exclude_if=lambda value: value is None)
    purchase_pack_coverage: float | None = Field(default=None, exclude_if=lambda value: value is None)
    purchase_original_unit: str = Field(default="", exclude_if=lambda value: not value)
    id: str
    scope_item_ref: str = ""
    finish_tag: str = ""
    flooring_type: str = ""        # str (not the enum) so output stays loose
    recipe: str = ""               # which assemblies/*.yaml produced this line
    item: str = ""                 # human label, e.g. "Heat-weld rod"
    role: str = ""                 # finish | weld_rod | trim | prep | adhesive | primer | base | transition | sundry
    cost_category: str = ""           # blank inherits labor/material from role
    cost_code: str = ""
    cost_item_ref: str = ""
    productivity_ref: str = ""
    hours: Optional[float] = None

    @field_validator("cost_category", mode="before")
    @classmethod
    def _known_cost_category(cls, value):
        return normalize_cost_category(value)

    # Resolver product key when the row was spec'd from a picker — Sourcebook
    # ("mapei/keraflex_sg") or catalog ("cat:schluter/…"). Carried so downstream
    # joins (PO SKU map) can key exactly instead of fuzzy-matching the item name.
    product_key: str = ""
    unit: str = ""                 # sf | lf | ea | gal | bag | box
    basis: str = ""                # area_sf | perimeter_lf | wall_sf | count | manual
    base_qty: Optional[float] = None      # pre-waste measured quantity
    waste_pct: float = 0.0
    coverage: Optional[float] = None      # base units per purchase unit (e.g. 180 sf/gal)
    qty: Optional[float] = None           # final order quantity (waste + coverage applied)
    sundry: bool = False           # routes to the sundries vendor per vendors.yaml
    owner_furnished: bool = False  # OFCI finish — the bidder still installs + carries qty
    needs_qty: bool = False        # True when the scope item had no measure to expand
    price_tbd: bool = False        # finish not yet specified — qty flows, price is TBD; line excluded from the bid total until an RFI resolves
    rationale: str = ""            # plain-English why-this-line + how-the-qty-derives (no $ — see takeoff.py)
    notes: list[str] = Field(default_factory=list)
    # Attic stock (maintenance material the spec makes the bidder furnish to the owner). Its
    # own line so it's visible in the proposal and never hides inside a waste factor;
    # `parent_item` keeps it bunched onto the parent product on the PO, since it's one
    # order, not a second purchase.
    attic_stock: bool = False
    parent_item: str = ""
    # How the order quantity reads in the units it is BOUGHT in, when that differs from
    # the line's own ("1 x 8 ft stick"). Display only — the math stays in `qty`/`unit`.
    qty_note: str = ""
    # The bid alternate this line exists for (a build-up row with `alternate` set). Such a
    # line is only ever produced when the engine runs an alternate's scenario — the base
    # estimate never carries one — and it prices under its OWN label, not the scope's spec.
    alternate: str = ""


class ContainerRound(_Tolerant):
    """One product whose purchase containers were rounded ONCE across the job
    (engines/takeoff.py _round_containers_job_wide) and whose job total moved because of it.

    A pail, bag, carton, roll or stick of the SAME product is bought once for the job, so the
    fractional needs of every estimate line that buys it are summed and the whole-container
    round happens on the total. Rounding each scope item first bought a partial pail per scope
    (a floor-prep product under LVP: 77 + 24 + 4 + 1 = 106 pails for a job that needs
    102.71 → 103). The lines keep their scope attribution: the job total is apportioned back
    over them as whole containers (largest remainder), so they still sum to what is bought.

    Itemized because it changes a bid: `per_line` is what the old per-scope rounding bought,
    `job` what the job-wide round buys, `delta` the difference, and `lines` the EL ids it
    touched. Only products whose total CHANGED are listed — when the two agree, every line
    is exactly what per-scope rounding gave (the largest-remainder apportionment reduces to
    ceil per line), so nothing else in the estimate moves."""
    item: str = ""                 # the product as the lines name it
    product_key: str = ""
    unit: str = ""                 # the line unit (pail, bag, lf for sticks, …)
    container: str = ""            # what is counted: the unit, or "8 ft stick"
    lines: list[str] = Field(default_factory=list)       # EL ids apportioned
    finish_tags: list[str] = Field(default_factory=list)
    need: float = 0.0              # summed fractional containers across the lines
    per_line: float = 0.0          # Σ ceil(need) per line — the old rounding, in containers
    job: float = 0.0               # ceil(Σ need) — bought once, in containers
    delta: float = 0.0             # job − per_line (containers; ≤ 0 by construction)


class AtticStockReq(_Tolerant):
    """One maintenance-material clause: furnish N% of the amount installed.

    Waste and attic stock are DIFFERENT quantities and the app must not conflate them.
    Waste covers cuts the installer throws away; attic stock is whole product handed to the owner
    in the original carton, so it is figured on the INSTALLED amount and carries no
    waste of its own — 3% attic on a 10%-waste job is 1.03 × installed, never
    1.03 × 1.10."""
    pct: float = 0.0                                    # percent of the installed amount
    roles: list[str] = Field(default_factory=list)      # estimate-line roles it applies to
    match: str = ""                                     # …and an optional item-label filter ("grout")
    label: str = ""                                     # what the spec calls it ("tile and trim units")
    source: str = ""                                    # spec citation — goes on the line + the proposal


class ProjectMeta(_Tolerant):
    """Title-block / cover-sheet metadata for the RFQ emails + guide header."""
    address: str = ""
    architect: str = ""        # architect / design firm
    plan_date: str = ""
    commission_no: str = ""


class GeneralConditions(_Tolerant):
    """Project-level substrate + execution context that feeds the risk engine."""
    substrate_type: str = ""            # concrete | wood | existing_flooring | mixed | unknown
    slab_on_grade: Optional[bool] = None
    moisture_testing_specified: Optional[bool] = None
    flatness_spec: str = ""
    existing_finishes_to_remove: list[str] = Field(default_factory=list)
    building_age_known: Optional[bool] = None
    warranty_required: str = ""
    building_count: Optional[int] = None    # number of buildings/structures on the project
    unit_count: Optional[int] = None        # total dwelling/suite units across the project
    scope_may_be_partial: Optional[bool] = None  # finish schedule appears to cover only some buildings
    notes: str = ""


class Travel(_Tolerant):
    """Per-job travel inputs (the bid-sheet's travel page). Carried at cost —
    never marked up or taxed — and added straight into the bid total.

    Rate/threshold ASSUMPTIONS ($/mi, lodging threshold, guys-per-room, room
    rate/tax, home-base address) are NOT here: they live in company settings
    (backend/settings.py) so they're set once and nothing is hardcoded. This
    class holds only what varies per job. The job address lives on the project
    record (project.json), not here."""
    one_way_miles: float = 0.0     # base→job driving distance (auto via Google, or manual)
    deployments: int = 1           # round trips to the site
    crew: int = 0                  # guys on the job (drives room count)
    days: float = 0.0              # days on site to completion (= nights lodged)
    # Legacy fields — kept so old saved models still load. Superseded by the
    # company-settings rates + the fields above; the pricing engine falls back to
    # `miles` only when no one_way_miles is set.
    miles: float = 0.0
    trailer_rate: float = 2.44     # $/mi
    fuel_rate: float = 0.55        # $/mi
    nights: float = 0.0
    lodging_rate: float = 138.0    # $/night


class SiteWalk(_Tolerant):
    enabled: bool = False
    sections: list[dict] = Field(default_factory=list)


class AuditMeta(_Tolerant):
    version: int = 1
    prior_version: Optional[int] = None
    changed_ids: list[str] = Field(default_factory=list)
    decisions: list[dict] = Field(default_factory=list)
    # decisions whose target id no longer exists after a reparse — surfaced for
    # explicit reconciliation rather than silently dropped.
    orphaned_decisions: list[dict] = Field(default_factory=list)
    git_commit: Optional[str] = None


class EstimateAddon(_Tolerant):
    """A cost the takeoff cannot produce.

    Supervision. A second deployment. The charge for the job that is simply a pain
    to work. None of it follows from a measure, so no assembly can produce it and
    no recipe should pretend to — but it is real money the bidder has to provide or
    perform, and a bid without it is short.

    So it is typed, not derived: a name, how many, of what, at what each. The rate
    is the estimator's own — this is the ONE place in the estimate where a dollar
    is authored rather than joined from the rate card, which is why it carries
    `unit_cost` where an EstimateLine deliberately carries none. Decision-log-backed
    (addon_add / addon_update / addon_delete) so it survives a reparse like every
    other estimator judgement.

    `section` decides which half of the bid it lands in — labor takes the labor
    margin, material takes the material margin, tax and freight. Getting that wrong
    is the whole reason it is a field and not a guess off the name.
    """
    id: str = ""
    name: str = ""
    qty: Optional[float] = None
    unit: str = "ls"            # ls (lump sum) | ea | day | hr | wk | mo | sf | lf
    unit_cost: Optional[float] = None
    credit: bool = False
    qty_formula: str = ""
    # A quantity taken from the takeoff ("Add line" › "from the takeoff"): "<scope item id>:<measure>", followed live so
    # the line moves with the takeoff (drywall trade check 2026-11-21: a revision moved the walls and the labor lines kept
    # the old number). A typed quantity clears it.
    qty_from: str = Field(default="", exclude_if=lambda value: not value)
    section: str = "labor"      # labor | material | equipment | subcontract | other
    # the trade (work package) the line was added under in the estimate grid ("Add line" at the end of a trade's
    # group): it prices and groups with that trade; blank = the project's own costs
    work_package_id: str = Field(default="", exclude_if=lambda value: not value)
    # A line picked from the company cost library (e2e round 2, P1-4) keeps what the library item says, like a line
    # the canvas builds: its code (the grid's and proposal's tag), the cost item it came from, its waste (a fraction:
    # 0.05 = 5 %, the material line prices qty × (1 + waste)), its install hours per unit, and — unless the estimator
    # added the material or the labor alone — the item's labor as a sub-line: `labor_unit_cost` per unit on the same
    # quantity (net of waste), with `labor_hours_per_unit`. All blank on a typed line, which prices exactly as before.
    code: str = Field(default="", exclude_if=lambda value: not value)
    cost_item_ref: str = Field(default="", exclude_if=lambda value: not value)
    waste_pct: float = Field(default=0.0, exclude_if=lambda value: not value)
    hours_per_unit: Optional[float] = Field(default=None, exclude_if=lambda value: value is None)
    with_labor: bool = Field(default=False, exclude_if=lambda value: not value)
    labor_unit_cost: Optional[float] = Field(default=None, exclude_if=lambda value: value is None)
    labor_hours_per_unit: Optional[float] = Field(default=None, exclude_if=lambda value: value is None)
    labor_cost_item_ref: str = Field(default="", exclude_if=lambda value: not value)
    note: str = ""              # what it is FOR — the line a GC will ask about
    # Bid alternates (see BidAlternate): `alternate` = priced ONLY in that alternate, never
    # in the base (e.g. an ALT 1 floor scrape); `deduct_alternates` = a base add-on those
    # alternates take out.
    alternate: str = ""
    deduct_alternates: list[str] = Field(default_factory=list)


def _company_default(field: str, fallback: float) -> float:
    try:
        import settings
    except ImportError:   # the model used outside the app (a script with only this package on the path)
        return fallback
    return settings.estimate_default(field, fallback)


class WorksheetModel(_Tolerant):
    rev: int = 0
    updated_by: str = ""
    updated_at: str = ""
    schema_: str = Field(default=SCHEMA, alias="schema")
    project_id: str
    project_name: str = ""
    generated_at: str = Field(default_factory=_now)
    source_inputs: list[SourceInput] = Field(default_factory=list)
    parse_meta: ParseMeta = Field(default_factory=ParseMeta)
    spec_lines: list[SpecLine] = Field(default_factory=list)
    document_reading: list[dict] = Field(default_factory=list)  # cited general page facts; never accepted quantities
    finish_schedule: list[FinishScheduleRow] = Field(default_factory=list)  # the schedule table, verbatim (ground truth)
    buildings: list[Building] = Field(default_factory=list)
    rooms: list[Room] = Field(default_factory=list)
    unit_types: list[UnitType] = Field(default_factory=list)  # repeated-unit table (apartments/hotels) — stated counts, never guessed
    scope_items: list[ScopeItem] = Field(default_factory=list)
    products: list[ProductRef] = Field(default_factory=list)
    assemblies: list[Assembly] = Field(default_factory=list)
    standards: list[Standard] = Field(default_factory=list)
    risks: list[Risk] = Field(default_factory=list)
    flags: list[Flag] = Field(default_factory=list)
    rfis: list[RFI] = Field(default_factory=list)
    # Decisions: cited multiple-choice questions for the estimator/PM (decision-log-owned)
    questions: list[Question] = Field(default_factory=list)
    compliance: list[ComplianceFinding] = Field(default_factory=list)
    # Issue Desk overlay (per-sheet issue workspace). Keyed by derived issue id;
    # holds estimator-applied status/notes/text edits that don't belong on the
    # underlying rfi/flag/compliance/risk. Derived issues merge this on read.
    # Shape: {issue_id: {status, notes:[{text,by,at}], text_override}}
    issue_desk: dict[str, dict] = Field(default_factory=dict)
    estimate_lines: list[EstimateLine] = Field(default_factory=list)  # exploded takeoff (quantities only — Phase A)
    # Products whose containers the engine rounded once across the job and whose total moved
    # (ContainerRound). Rewritten by every run_takeoff — derived, never edited.
    container_rounding: list[ContainerRound] = Field(default_factory=list)
    # "job" — round each product's containers once across the job (the default for open bids
    # and new projects); "per_line" — each scope item rounds its own, exactly as before the
    # job-wide round existed. A bid already SUBMITTED / WON / LOST when this code first priced
    # it keeps "per_line" so its stated total never moves under it. The source of truth is the
    # PROJECT RECORD (`container_rounding`, stamped once by pipeline.container_rounding_mode);
    # load_model copies it here so the engine can read it. "" (a model built outside a
    # project, e.g. a test) = "job". In "per_line" mode container_rounding still lists what
    # the job-wide round WOULD change — a preview, nothing applied.
    container_rounding_mode: str = ""
    # FORWARD-ONLY ESTIMATING RULES (2026-09-27, docs/design/ESTIMATING_RULES_2026-09-27.md). The
    # source of truth is the PROJECT RECORD (`estimating_rules`), written in full when a project is
    # created; a record without it predates the rules and reads as the old behavior (stamped so,
    # once, at backend start — pipeline.stamp_existing_projects); load_model copies it here.
    # "" (a model built outside a project, e.g. a test) = the old behavior.
    #   recipe_pricing  "recipes" — a scope item with no build-up prices from its assemblies/*.yaml
    #                   recipe (every project that existed on 2026-09-27); "retired" — it prices
    #                   nothing and reads "needs takeoff" (new projects).
    #   pattern_waste   "off" — a patterned carpet orders its cut plan as figured; "decision" — the
    #                   cut plan + 10%, raised as a Decision (keep / leave off / on the net).
    recipe_pricing: str = ""
    pattern_waste: str = ""
    # "per_doorway": each doorway threshold is bought as its own whole stick(s); "" / "pooled": every run's LF pooled
    # into whole sticks (pipeline.ESTIMATING_RULES["transition_sticks"], the company's Settings default)
    transition_sticks: str = ""
    attic_stock: list[AtticStockReq] = Field(default_factory=list)  # maintenance material the spec makes the bidder furnish — detected from the documents, estimator-confirmable
    exclusions: list[str] = Field(default_factory=list)   # standard bid exclusions / by-others (e.g. asbestos/hazmat abatement)
    inclusions: list[str] = Field(default_factory=list)   # curated bid inclusions — seeded from live scope, estimator-edited
    # Costs no measure implies — supervision, deployments, difficulty. Typed by the
    # estimator, priced at the estimator's own rate, margined by section. See EstimateAddon.
    addons: list[EstimateAddon] = Field(default_factory=list)
    # GC bid alternates — priced separately, never in the base bid. See BidAlternate.
    alternates: list[BidAlternate] = Field(default_factory=list)
    notes: str = ""                                       # estimator's working notes for this guide
    suggestions: str = ""                                 # user training/improvement suggestions (captured on export)
    margin_pct: float = 30.0                              # DEPRECATED single markup % — kept for back-compat on old saved models; superseded by labor/material margins below
    # The markups below start at the company's defaults (Settings → Company, settings.estimate_default) when a NEW
    # estimate is made; a saved estimate stores its own values, so a company change never re-prices it.
    labor_margin_pct: float = Field(default_factory=lambda: _company_default("labor_margin_pct", 30.0))  # gross margin on labor: bid = cost / (1 - m); config %, not dollars
    material_margin_pct: float = Field(default_factory=lambda: _company_default("material_margin_pct", 30.0))  # gross margin on material: bid = cost / (1 - m)
    tax_rate_pct: float = Field(default_factory=lambda: _company_default("tax_rate_pct", 0.0))  # sales tax on the marked-up material bid
    freight_rate_pct: float = Field(default_factory=lambda: _company_default("freight_rate_pct", 2.0))  # freight: pre-margin pass-through on material cost — never marked up or taxed
    # Company-library estimate-template markups (company_library.py). All default to 0, so a
    # model that never had a template applied prices exactly as before. Overhead and
    # contingency are % of direct cost (labor + material incl. handling); bond is % of the
    # bid before it; round_to rounds the BASE bid total up to the next multiple (0 = off).
    profit_pct: float = Field(default_factory=lambda: _company_default("profit_pct", 0.0))   # company setup's profit (0 = none)
    escalation_pct: float = 0.0
    equipment_margin_pct: float = 0.0
    subcontract_margin_pct: float = 0.0
    tax_jurisdiction: str = ""
    markup_stack: list[dict] = Field(default_factory=list)
    labor_bindings: dict[str, dict] = Field(default_factory=dict)
    cost_code_overrides: dict[str, str] = Field(default_factory=dict)
    # The estimator's per-line edits in the estimate grid, keyed by pricing.line_key (scope :: label :: role), so they
    # survive a re-run of the takeoff engine: {"qty": typed quantity over the takeoff's, "description": the words the
    # line shows, "by_others": left out of the bid as work by others}. Dollar-free like the rest of the model; the
    # takeoff quantity is never overwritten (audit #34).
    line_overrides: dict[str, dict] = Field(default_factory=dict)
    # Reviewed marks per line: {"by", "at", "sig"}; sig is what the estimator looked at (pricing.review_signature), so
    # a later change to the line's item, quantity or price reopens it (audit #67).
    line_reviews: dict[str, dict] = Field(default_factory=dict)
    subcontract_quotes: list[dict] = Field(default_factory=list)
    currency: str = ""                # blank inherits the pricing source's currency
    units_system: str = "imperial"
    overhead_pct: float = Field(default_factory=lambda: _company_default("overhead_pct", 0.0))
    contingency_pct: float = Field(default_factory=lambda: _company_default("contingency_pct", 0.0))
    bond_pct: float = Field(default_factory=lambda: _company_default("bond_pct", 0.0))
    round_to: float = Field(default_factory=lambda: _company_default("round_to", 0.0))   # company setup's rounding (0 = off)
    travel: Travel = Field(default_factory=Travel)        # trailer/fuel/lodging, carried at cost
    labor_only: bool = False                              # install-only bid: owner furnishes ALL material — material excluded from the bid + POs + RFQs, only labor + travel carry
    labor_rate_overrides: dict[str, float] = Field(default_factory=dict)  # THIS-project labor rate overrides, {normalized labor label → rate/unit}; wins over the global rate card
    price_override_units: dict[str, str] = Field(default_factory=dict, exclude_if=lambda value: not value)  # kind:key -> unit at approval
    # THIS-project purchase packs and waste the person stated (a vendor quote, a chat message), keyed by the finish tag
    # (upper-cased): {"FT-1": {"container": "ctn", "per_container": 17.6, "unit": "sf", "source": "..."}} orders the
    # finish's own material row in whole cartons of 17.6 SF; {"FT-1": 0.10} sets that row's waste. Decision-logged
    # (pipeline targets purchase_override / waste_override), applied by the takeoff engine to the finish row only.
    purchase_overrides: dict[str, dict] = Field(default_factory=dict, exclude_if=lambda value: not value)
    waste_overrides: dict[str, float] = Field(default_factory=dict, exclude_if=lambda value: not value)
    finish_price_overrides: dict[str, float] = Field(default_factory=dict)  # THIS-project finish material prices, {normalized finish SKU label → price/unit}; manual entry from a rep's email quote — wins over the pricing feed and clears price-TBD
    # How this project prices a unit of work: "" follows the company setting (settings.pricing_method), else "separate"
    # (material cost + labor rate, each marked up) or "installed" (one installed price per unit, labor included).
    pricing_method: str = ""
    # How money is rounded: "" follows the company setting (settings.rounding_method), else "per_line", "sheet" (the
    # company bid sheet: unrounded through the total, each reported figure rounded once) or "sheet_rows".
    rounding_method: str = ""
    # What sales tax is figured on: "" follows the company setting (settings.tax_basis), else "sell", "cost" or
    # "cost_marked_up" (tax on cost, marked up with it). A tax jurisdiction states its own basis.
    tax_basis: str = ""
    # THIS-project installed unit prices, {normalized finish label -> sell price/unit, labor and material included}:
    # under the installed method the finish line prices at it and the scope's labor and supporting rows are included
    installed_prices: dict[str, float] = Field(default_factory=dict)
    # THIS-project coverage for a container-priced material whose build-up row states none (a bag of thinset, a roll of
    # membrane): {engines.takeoff.coverage_key(item, unit[, finish tag]) -> {coverage (base units per unit), measure
    # SF|LF, per_unit, source_url, quote, retrieved_at, manufacturer, product, conditions, range}}. Set only by an
    # approved propose_coverage_edit (the manufacturer's published figure, its URL and exact quote ride along) or the
    # estimator's own edit; the engine reads it only for a row with no coverage of its own (run_takeoff.emit).
    coverage_overrides: dict[str, dict] = Field(default_factory=dict)
    walkthrough: dict = Field(default_factory=dict)       # office estimating walkthrough: {section_id: {checks:{idx:bool}, notes:str}}
    project_meta: ProjectMeta = Field(default_factory=ProjectMeta)
    general: GeneralConditions = Field(default_factory=GeneralConditions)
    vendor_rfq: VendorRFQ = Field(default_factory=VendorRFQ)
    site_walk: SiteWalk = Field(default_factory=SiteWalk)
    audit: AuditMeta = Field(default_factory=AuditMeta)

    model_config = {"populate_by_name": True}


def empty_model(project_id: str, project_name: str = "") -> WorksheetModel:
    import settings
    defaults = settings.get_settings()
    return WorksheetModel(project_id=project_id, project_name=project_name,
                          currency=defaults.get("currency") or "", units_system=defaults.get("units_system") or "imperial")
