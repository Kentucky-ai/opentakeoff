"""Takeoff assembly engine — deterministic, no LLM.

Expands every scope item into EstimateLines by multiplying the scope item's
Measure (area_sf / perimeter_lf / wall_sf / joint_lf) against a recipe from
`assemblies/*.yaml` (the shipped labor reference), applying waste + coverage, then
appending **substrate-driven add-ons** (`assemblies/_substrate.yaml`, when a company
keeps one) keyed on what the finish sits on.

Substrate is read from the parsed docs (room.substrate → project general), with an
estimator override on the measure. When the structural/concrete sheets don't show
joint footage, the joint-filler line is carried as an ALLOWANCE rather than dropped.

QUANTITIES ONLY. No dollars are produced here — $/unit is joined at render time
from the gitignored vendor pricing feed (pricing.py). Keeping pricing out of this
layer is what lets the exploded takeoff live in the workspace git repo.
"""
from __future__ import annotations

import tenant_text as _tt

import functools
import logging
import math
import re
from pathlib import Path

import yaml

from modules.estimator_guide import identity
from modules.estimator_guide.model import (
    Building, ContainerRound, EstimateLine, Flag, WorksheetModel, ScopeItem, Measure, FlooringType, ScopeStatus, question_id,
)

log = logging.getLogger(__name__)
from suites.flooring import ASSEMBLIES_DIR as _RECIPE_DIR  # recipes live in the Flooring suite

# ── unit of measure ──────────────────────────────────────────────────────────
# One canonical spelling per unit. MIRRORS frontend lib/buildup.js normUnit —
# test_uom_parity.py pins the two tables together. Everything downstream keys off
# the unit STRING, and an unrecognized spelling doesn't raise, it just quietly
# skips the conversion (or drops the quantity), so a single missing alias silently
# corrupts a bid: 900 SF of broadloom carpet ordering as 900 SY.
_UNIT_ALIASES = {
    "sf": "sf", "sqft": "sf", "sq ft": "sf", "sft": "sf", "square foot": "sf",
    "square feet": "sf", "ft2": "sf",
    "sfca": "sf",   # square feet of contact area: how concrete price lists sell forming (concrete trade check 2026-11-21)
    "lf": "lf", "lnft": "lf", "ln ft": "lf", "lin ft": "lf", "linear ft": "lf",
    "linear foot": "lf", "linear feet": "lf", "lft": "lf",
    "ft": "lf", "foot": "lf", "feet": "lf", "lineal ft": "lf", "lineal foot": "lf", "lineal feet": "lf",
    "sq": "sq", "square": "sq",   # a roofing / siding square (100 SF); "squares" arrives depluralized
    "sy": "sy", "syd": "sy", "sqyd": "sy", "sq yd": "sy", "square yard": "sy",
    "square yards": "sy", "yd2": "sy",
    "ea": "ea", "each": "ea", "pc": "ea", "pcs": "ea", "unit": "ea",
    "gal": "gal", "gallon": "gal", "pail": "pail", "bag": "bag", "box": "box",
    "sheet": "sheet", "roll": "roll", "tube": "tube", "carton": "carton",
    "cy": "cy",
    "cubic yard": "cy",
    "cubic yards": "cy",
    "yd3": "cy",
    "cf": "cf",
    "cubic foot": "cf",
    "cubic feet": "cf",
    "ft3": "cf",
    "m": "m",
    "meter": "m",
    "metre": "m",
    "m2": "m2",
    "m²": "m2",
    "square meter": "m2",
    "square metre": "m2",
    "m3": "m3",
    "m³": "m3",
    "cubic meter": "m3",
    "cubic metre": "m3",
}


def norm_unit(u: str) -> str:
    """Canonical unit spelling. MIRRORS frontend lib/buildup.js normUnit.

    Lowercase, collapse punctuation/whitespace runs, then try the alias table four
    ways: as-is, depluralized, despaced, and both ("SQ. YDS." → "sq yds" → "sq yd";
    "S.Y." → "s y" → "sy"). The despaced pass catches the letter-by-letter
    abbreviations plansets write constantly. An unknown unit passes through cleaned
    but is never invented into a real one."""
    t = re.sub(r"[.\s_-]+", " ", str(u or "").lower()).strip()
    if not t:
        return ""
    bare = t.replace(" ", "")
    return (_UNIT_ALIASES.get(t) or _UNIT_ALIASES.get(re.sub(r"s$", "", t))
            or _UNIT_ALIASES.get(bare) or _UNIT_ALIASES.get(re.sub(r"s$", "", bare)) or t)


# Units you buy as whole things — a partial one can't be ordered, so a quantity in
# these rounds UP. Bulk units (sf, lf, sy) don't.
_DISCRETE_UNITS = {"ea", "bag", "box", "pail", "roll", "tube", "carton", "sheet", "pc"}
_AREA_UNITS = {"sf"}
_LINEAR_UNITS = {"lf"}
# Area units that aren't square FEET — converted to SF on the way in, because
# every measure downstream (Measure.area_sf, the recipe bases) is square feet.
# Carpet takeoffs and schedules routinely quote SY; before this, an SY quantity
# matched neither _AREA_UNITS nor _LINEAR_UNITS and was DROPPED without a warning,
# so a broadloom scope came through with no area at all.
_AREA_UNIT_TO_SF = {"sy": 9.0}
# (basis, component price-unit) → base units per price unit. Lets a recipe price a
# labor line in the unit the bid sheet uses (e.g. carpet labor is $/SY) while the
# scope is measured in SF: 1 SY = 9 SF, so qty in SY = area_sf / 9.
_UNIT_PER_BASE = {("area_sf", "sy"): 9.0, ("wall_sf", "sy"): 9.0,
                  # a stair runner is bought and labored by the yard (the stair rate is
                  # per step + per SY of runner) — the stair measures are square feet
                  ("stair_sf", "sy"): 9.0, ("landing_sf", "sy"): 9.0,
                  ("area_sf", "m2"): 10.763910416709722, ("wall_sf", "m2"): 10.763910416709722,
                  ("perimeter_lf", "m"): 3.280839895013123,
                  ("volume_cy", "cf"): 0.037037037037037035, ("volume_cy", "m3"): 1.3079506193143922,
                  # roofing and siding buy and install by the square (100 SF): a shingle row priced per SQ off a
                  # 2,000 SF roof is 20 SQ, not 2,000 (trade check 2026-10-30)
                  ("area_sf", "sq"): 100.0, ("wall_sf", "sq"): 100.0}
# Flooring where the slab IS the finish — substrate add-ons don't apply.
_NO_SUBSTRATE_ADDONS = {"polished_concrete", "epoxy"}


@functools.lru_cache(maxsize=1)
def load_recipes() -> dict[str, dict]:
    """flooring_type → recipe dict, keyed by filename stem (== the FlooringType
    enum value). Resolves `same_as` aliases (ceramic/stone → porcelain). The
    `_substrate.yaml` add-on file is loaded separately, not as a flooring recipe."""
    raw: dict[str, dict] = {}
    for f in sorted(_RECIPE_DIR.glob("*.yaml")):
        if f.stem == "_substrate":
            continue
        raw[f.stem] = yaml.safe_load(f.read_text()) or {}
    resolved: dict[str, dict] = {}
    for key, data in raw.items():
        if "same_as" in data:
            src = raw.get(data["same_as"], {})
            resolved[key] = {**src, "flooring_type": key, "_alias_of": data["same_as"]}
        else:
            resolved[key] = data
    return resolved


@functools.lru_cache(maxsize=1)
def load_substrate_addons() -> dict[str, list]:
    """substrate (concrete|gypcrete|…) → list of add-on component dicts."""
    f = _RECIPE_DIR / "_substrate.yaml"
    if not f.exists():
        return {}
    data = yaml.safe_load(f.read_text()) or {}
    return {k: v for k, v in data.items() if isinstance(v, list)}


def _ft(value) -> str:
    return value.value if hasattr(value, "value") else str(value or "")


def _to_float(v) -> float | None:
    if v is None:
        return None
    try:
        return float(str(v).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def norm_substrate(s: str) -> str:
    """Map a raw substrate string to a canonical bucket the add-ons key on."""
    s = (s or "").strip().lower()
    if not s:
        return ""
    if "gyp" in s:                                   # gypcrete / gypsum / gyp-crete
        return "gypcrete"
    if any(k in s for k in ("concrete", "slab", "cementitious", "on-grade", "on grade")):
        return "concrete"
    if any(k in s for k in ("ply", "osb", "wood", "subfloor", "underlayment board")):
        return "wood"
    if "existing" in s:
        return "existing"
    return s


def _component_qty(comp: dict, measure, room_count: int) -> tuple[float | None, float | None]:
    """Return (base_qty, order_qty). base_qty is the raw measured quantity for
    this component's basis; order_qty has seam allowance, waste, and coverage
    applied. (None, None) when the basis quantity is missing."""
    base, order, _need = _component_qty_need(comp, measure, room_count)
    return base, order


def _purchase_ceil(value: float) -> int:
    """Ignore floating-point noise at whole packs, preserve real extra demand.

    A fixed epsilon can discard a tiny positive order. A few machine-precision
    units at a *positive* integer only correct multiplication/division noise.
    Mirrors totals.js purchaseCeil.
    """
    nearest = round(value)
    if nearest > 0 and abs(value - nearest) <= 4 * 2.220446049250313e-16 * max(1, abs(value)):
        value = nearest
    return math.ceil(value)


def _linear_wall_sf(measure) -> float | None:
    """A trade's wall area off a LINEAR condition with a stated height: run LF × height_ft (the Add condition dialog's
    Height on a linear condition). Trade check 2026-10-30: a masonry wall drawn as 109 LF at H 12' with a wall-SF
    assembly priced nothing ("needs a wall area measure"). Only a current run and a usable stated height count; a
    wall measured with the surface tool keeps its own wall_sf."""
    from formulas import measure_env
    env = measure_env(measure)
    run, height = env.get("perimeter_lf"), env.get("height_ft")
    if run is None or height is None or run <= 0 or height <= 0:
        return None
    return run * height


def _component_qty_need(comp: dict, measure, room_count: int, *, new_units=False, generic=False) -> tuple[float | None, float | None, float | None]:
    """_component_qty plus the FRACTIONAL container need behind a coverage row's order —
    eff ÷ coverage before the ceil — so the job-wide round (_round_containers_job_wide) can
    sum a product's needs across scope items and round once. None when the row has no
    coverage (a bulk quantity is not a container count)."""
    basis = comp.get("basis", "area_sf")
    typed_formula_dimension = None
    from measurement_metadata import current_quantity
    if (basis == "area_sf" and comp.get("basis_qty") is None and not (getattr(measure, "area_sf", None) or 0) > 0
            and (getattr(measure, "wall_sf", None) or 0) > 0 and current_quantity(measure, "wall_sf")):
        # a condition measured only as wall surface (surface_area runs) prices its SF rows on the wall SF, whatever its
        # trade or flooring type (beta.2 2026-11-21: FRP-1 showed 193 SF wall on the canvas and "Needs quantity" in
        # the estimate, its General rows riding area_sf)
        basis = "wall_sf"
        comp = {**comp, "basis": "wall_sf"}
    elif (basis == "area_sf" and comp.get("basis_qty") is None and comp.get("coverage") and _run_only(measure)
          and _BASIS_UNIT_DIMENSION.get(norm_unit(comp.get("unit"))) == "area"):
        # an SF row on a run, with the LF one SF covers stated (what _run_area_gap asks for): ordered off the run
        basis = "perimeter_lf"
        comp = {**comp, "basis": "perimeter_lf"}
    if not current_quantity(measure, basis):
        return None, None, None
    # A row can STATE the measure it rides (BuildupComponent.basis_qty), and when it
    # does that wins over the scope item's own. It is how a build-up row carried by
    # only SOME of the conditions that resolve onto one scope item gets quantified off
    # its own carriers — the shower's waterproofing off the shower's wall, not off
    # every wall on the job. `manual` still means "the estimator types the quantity".
    #
    # A stated NON-POSITIVE is "its carriers measured nothing in this basis", not a
    # measured zero: falling back to the scope item's measure would hand the row a
    # quantity it is not entitled to, and taking 0.0 literally would order
    # ceil(0 ÷ coverage) = 0 with nothing flagged. Both are wrong, so it flags — the
    # same call `si.measure.area_sf = None` makes for a base-only scope.
    stated = comp.get("basis_qty")
    if basis == "formula":
        from formulas import FormulaError, eval_formula, measure_dimensions, measure_env
        try:
            inputs = comp.get("formula_inputs") or [{"measure": measure.model_dump(), "multiplier": 1}]
            base = 0.0
            for carrier in inputs:
                multiplier = float(carrier.get("multiplier", 1))
                if not math.isfinite(multiplier) or multiplier <= 0:
                    raise FormulaError("invalid condition multiplier")
                source = Measure.model_validate(carrier["measure"])
                from measurement_metadata import UNITS, CANONICAL
                dimension = comp.get("formula_dimension")
                output_unit = comp.get("formula_unit")
                typed = bool(source.parameter_metadata) or dimension is not None or output_unit is not None
                purchase_dimension = {"sf": "area", "sy": "area", "m2": "area", "lf": "length", "m": "length",
                    "cy": "volume", "cf": "volume", "m3": "volume", "gal": "volume", "ea": "count"}.get(norm_unit(comp.get("unit")))
                if output_unit:
                    if dimension and UNITS[output_unit] != dimension:
                        raise FormulaError("formula output dimension and unit disagree")
                    dimension = UNITS[output_unit]
                if typed and dimension is None and not comp.get("coverage"):
                    dimension = purchase_dimension
                if typed and not comp.get("coverage") and (not purchase_dimension or dimension != purchase_dimension):
                    raise FormulaError("formula needs a stated coverage to convert to this purchase unit")
                expr = comp.get("qty_formula", "")
                if typed and re.search(r"\barea_sy\b", expr) and output_unit != "yd2":
                    raise FormulaError("typed area_sy formulas must declare their output in square yards")
                value = eval_formula(expr, measure_env(source, room_count), strict=True,
                    dimensions=measure_dimensions(source) if typed else None, expected_dimension=dimension)
                if typed:
                    typed_formula_dimension = dimension
                    if output_unit and output_unit != CANONICAL.get(dimension):
                        factors = {"yd2": 9, "m2": 10.763910416709722, "in": 1 / 12, "m": 3.280839895013123,
                            "ft3": 1 / 27, "m3": 1.3079506193143922}
                        value *= factors[output_unit]
                base += value * multiplier
            if not math.isfinite(base) or base < 0:
                return None, None, None
        except (FormulaError, ValueError, TypeError, KeyError):
            return None, None, None
    elif basis == "manual":
        # A manual row IS a stated quantity: the commit sums the carriers' typed
        # manual_qty into basis_qty. Nothing stated (or a non-positive) still
        # flags — "manual" never invents a number. Unit conversion, waste and
        # coverage then apply exactly as they do to a measured basis.
        if stated is None or not (float(stated) > 0):
            return None, None, None
        base = float(stated)
    elif stated is not None:
        if not (float(stated) > 0):
            return None, None, None
        base = float(stated)
    elif basis == "count":
        # Canvas counts are measured objects, not rooms. Prefer their committed
        # count; keep room-count recipes working only when no count was measured.
        base = getattr(measure, "count", None)
        if base is None and not generic:
            base = room_count
        if not base or float(base) <= 0:
            return None, None, None
    else:
        base = getattr(measure, basis, None)
        if base is None and basis == "wall_sf" and generic:
            base = _linear_wall_sf(measure)
    if base is None:
        return None, None, None

    base = float(base)
    if generic and (not math.isfinite(base) or base < 0):
        return None, None, None
    coverage = comp.get("coverage")
    # Convert to the component's price unit when it differs from the basis unit
    # (e.g. carpet labor priced per SY off an area_sf scope). Labor stays waste-free,
    # so the converted qty is what gets priced — no 9× overcharge.
    #
    # ONLY when the row has no coverage. A coverage is "BASE units per purchase unit"
    # (BuildupComponent.coverage — 67 sf/gal, 450 sf per SY of attic stock), so it
    # already converts the basis into the unit bought; converting first divided by 9
    # twice. A 2% carpet attic-stock row (unit sy, coverage 450 = 9 ÷ 2%) on 19,272 SF
    # ordered ceil(2,141 SY ÷ 450) = 5 SY instead of ceil(19,272 ÷ 450) = 43.
    price_unit = norm_unit(comp.get("unit"))
    conversion_basis = {"area": "area_sf", "length": "perimeter_lf", "volume": "volume_cy", "count": "count"}.get(typed_formula_dimension, basis)
    calc = comp.get("purchase_calculation")
    if calc:
        calc = calc.model_dump() if hasattr(calc, "model_dump") else calc
        if basis == "manual":
            conversion_basis = "area_sf" if calc.get("manual_measure_unit") == "sf" else "perimeter_lf"
        elif basis == "seam_lf":
            conversion_basis = "perimeter_lf"
    conv = _UNIT_PER_BASE.get((conversion_basis, price_unit))
    if price_unit in ("m", "m2") and not (new_units or comp.get("purchase_calculation")):
        conv = None  # existing flooring quantities retain their pre-opt-in behavior
    if conv and not coverage:
        base = base / conv

    eff = base
    if calc and calc.get("mode") == "measure":
        eff *= calc.get("area_fraction", 1)
    seam = comp.get("seam_factor")
    if seam:
        eff *= 1.0 + float(seam)
    eff *= 1.0 + float(comp.get("waste", 0.0))
    if not math.isfinite(eff):
        return None, None, None

    if coverage:
        need = eff / float(coverage)
        if not math.isfinite(need):
            return None, None, None
        order = float(_purchase_ceil(need))
    elif price_unit == "ea" and eff > base:
        # each-priced items with waste are bought whole: 32 anchor bolts + 5 % orders 34, never 33.6 (concrete trade
        # check 2026-11-21). The canvas preview (TakeoffsPanel buildupQty) rounds the same way.
        need = None
        order = float(_purchase_ceil(round(eff, 6)))
    else:
        need = None
        order = round(eff, 2)
    return round(float(base), 2), order, need


def tile_waste_rule() -> str:
    """The company's rule for a tile finish with a figured layout (settings.tile_waste_rule): "larger" orders the larger
    of the layout and net x (1 + the row's waste %); "layout" orders the layout alone."""
    try:
        import settings
        rule = str(settings.get_settings().get("tile_waste_rule") or "larger")
    except Exception:  # noqa: BLE001 - the engine used outside the app
        rule = "larger"
    return rule if rule in ("larger", "layout") else "larger"


TON_UNITS = {"ton", "tons", "tn"}
LB_UNITS = {"lb", "lbs", "pound", "pounds"}
WEIGHT_UNITS = TON_UNITS | LB_UNITS
WEIGHT_NEEDS = {"perimeter_lf": "Needs weight (lb/ft): enter the member's weight, or a designation such as W14X30, on the condition",
                "count": "Needs weight (each weighs lb): enter what one weighs on the condition"}
_BASIS_UNITS = {"area": {"sf", "sy", "m2", "sq"}, "length": {"lf", "m", "ft"}, "volume": {"cy", "cf", "m3"}}


def _basis_dimension(basis: str) -> str | None:
    if basis == "volume_cy":
        return "volume"
    if basis.endswith("_sf"):
        return "area"
    if basis.endswith("_lf"):
        return "length"
    return None   # counts, steps, manual and formula rows state their own quantity


def purchase_unit_gap(comp: dict, basis: str, unit: str) -> str | None:
    """Why a measured row cannot be stated in its purchase unit, or None. An area or length quantity becomes a roll,
    bag, pail or carton count only through the row's stated coverage (base units per pack); without one the measured
    SF/LF would be carried as that many packs. Exact unit conversions (SF to SY, LF to m) are not gaps."""
    dimension = _basis_dimension(basis or "area_sf")
    u = norm_unit(unit)
    # Steel is bought by weight. A ton / lb row on a run (LF) or a count (EA) is figured from the condition's weight:
    # lb/ft x LF, or lb each x count (the commit states it in basis_qty and marks weight_basis). With no weight the
    # measured LF or EA must never be priced as tons or pounds, so the line says what it needs.
    if u in WEIGHT_UNITS and (basis or "") in WEIGHT_NEEDS and not comp.get("coverage"):
        return None if comp.get("weight_basis") else WEIGHT_NEEDS[basis]
    if dimension is None or not u or comp.get("coverage") or u in _BASIS_UNITS[dimension]:
        return None
    measured = {"area": "SF", "length": "LF", "volume": "CY"}[dimension]
    return (f"sold per {unit}, measured in {measured}: state how many {measured} one {unit} covers (the row's coverage) "
            f"before this line is ordered or priced — no {unit} count is figured from the {measured}")


def _run_area_gap(comp: dict, measure) -> str | None:
    """Why an area row on a condition measured only as a run has no quantity: purchase_unit_gap's unit mismatch, as a
    run's SF row would be stated on its LF. None for any other row, or a run whose row states its own quantity."""
    if comp.get("basis", "area_sf") != "area_sf" or comp.get("basis_qty") is not None or comp.get("coverage"):
        return None
    if _BASIS_UNIT_DIMENSION.get(norm_unit(comp.get("unit"))) != "area" or not _run_only(measure):
        return None
    return purchase_unit_gap(comp, "perimeter_lf", comp.get("unit", ""))


def _run_only(measure) -> bool:
    """A condition measured only as a run: LF, and no area, wall surface or volume."""
    have = lambda f: (getattr(measure, f, None) or 0) > 0
    return have("perimeter_lf") and not (have("area_sf") or have("wall_sf") or have("volume_cy"))


_BASIS_UNIT_DIMENSION = {u: d for d, units in _BASIS_UNITS.items() for u in units}


COVERAGE_NOTE = "look up the manufacturer's published coverage (the assistant's find_manufacturer_coverage)"


def coverage_key(item: str, unit: str, finish_tag: str = "") -> str:
    """A project coverage's key (WorksheetModel.coverage_overrides): the row's item and purchase unit, optionally one
    finish tag's ("TL2::thinset 500|bag"); a key without a tag covers that item on every finish."""
    k = " ".join(str(item or "").lower().split()) + "|" + norm_unit(unit)
    return f"{str(finish_tag).strip().upper()}::{k}" if str(finish_tag or "").strip() else k


def project_coverage(model, si, comp: dict) -> dict | None:
    """The project's stated coverage for a container-priced row with none of its own (this finish's first, then the
    item's on every finish), when the row's measured basis needs one. Never replaces a row's own coverage."""
    found = getattr(model, "coverage_overrides", None) or {}
    if not found or comp.get("coverage"):
        return None
    if purchase_unit_gap(comp, comp.get("basis", "area_sf"), comp.get("unit", "")) is None:
        return None
    for key in (coverage_key(comp.get("item", ""), comp.get("unit", ""), getattr(si, "finish_tag", "")),
                coverage_key(comp.get("item", ""), comp.get("unit", ""))):
        row = found.get(key)
        if isinstance(row, dict) and isinstance(row.get("coverage"), (int, float)) and row["coverage"] > 0:
            measure = row.get("measure", "SF")
            if measure != {"area": "SF", "length": "LF", "volume": "CY"}.get(_basis_dimension(comp.get("basis", "area_sf")) or ""):
                continue   # a coverage in SF never converts a length (or the reverse)
            return row
    return None


# A placeholder for a material the documents require but name no product for, consumed over the finish's own surface
# (doc_conditions mints it basis manual: the product is open). Its quantity is not: the finish's measure, through a
# coverage (live 2026-11-06, Coffee Shop: mortar, grout and adhesive read "Needs quantity" and the bid could not finish).
SURFACE_NEEDS = frozenset({"adhesive", "install", "mortar", "grout", "primer", "membrane", "sealer"})
_SURFACE_BASES = ("area_sf", "wall_sf", "perimeter_lf")


def placeholder_basis(b, comp: dict, finish_basis: str | None) -> dict:
    """A surface-consumable placeholder row (needs_product, no quantity stated) measured on the finish's basis, so a
    coverage turns it into bags / pails; any other row as it is."""
    g = b.get if isinstance(b, dict) else (lambda k, d=None: getattr(b, k, d))
    if (finish_basis in _SURFACE_BASES and comp.get("basis") == "manual" and comp.get("basis_qty") is None
            and g("needs_product") and str(g("need") or "") in SURFACE_NEEDS and is_container_unit(comp.get("unit"))):
        return {**comp, "basis": finish_basis}
    return comp


def is_container_unit(unit) -> bool:
    import coverage_lookup
    return coverage_lookup.is_container(str(unit or ""))


def library_coverage(book: dict | None, comp: dict) -> dict | None:
    """The company price list's coverage for a container-priced row with none of its own: the one material item the row
    names (its cost_item_ref, else the item whose name, code or alias is the row's item) sold in the row's unit, with a
    positive coverage. None when the row has its own, needs none, or the price list does not say."""
    if not book or comp.get("coverage") or purchase_unit_gap(comp, comp.get("basis", "area_sf"), comp.get("unit", "")) is None:
        return None
    items = book.get("items") or {}
    hit = items.get(comp.get("cost_item_ref") or "")
    if hit is None:
        name = " ".join(str(comp.get("item") or "").lower().split())
        found = [it for it in items.values() if it.get("category") == "material" and name and name in {
            " ".join(str(x or "").lower().split()) for x in (it.get("name"), it.get("code"), *(it.get("aliases") or []))}]
        hit = found[0] if len(found) == 1 else None
    if not hit or norm_unit(hit.get("unit")) != norm_unit(comp.get("unit")):
        return None
    cov = hit.get("coverage")
    if isinstance(cov, bool) or not isinstance(cov, (int, float)) or not math.isfinite(cov) or cov <= 0:
        return None
    src = hit.get("coverage_source") if isinstance(hit.get("coverage_source"), dict) else {}
    measure = src.get("measure") or {"area": "SF", "length": "LF"}.get(_basis_dimension(comp.get("basis", "area_sf")) or "", "SF")
    return {"coverage": float(cov), "measure": measure, "by": f"company price list: {hit.get('name', '')}"[:120],
            **{k: src[k] for k in ("source_url", "quote", "retrieved_at", "manufacturer") if src.get(k)}}


def coverage_source_note(row: dict, unit: str) -> str:
    """The estimate line's note for a project coverage: the figure and where it came from."""
    where = row.get("manufacturer") or "the manufacturer"
    note = f"coverage {_g(row['coverage'])} {row.get('measure', 'SF')} per {unit}"
    if row.get("source_url"):
        note += (f" from {where}'s published data ({row['source_url']}, retrieved {str(row.get('retrieved_at') or '')[:10]})"
                 + (f": \u201c{row['quote'][:240]}\u201d" if row.get("quote") else ""))
    else:
        note += f" ({row['by']})" if row.get("by") else " (stated for this project)"
    if row.get("range"):
        end = "high end (fewer units ordered)" if row.get("end") == "high" else "low (conservative) end"
        note += f" — the {end} of the published {_g(row['range'][0])}–{_g(row['range'][1])}"
    return note


def _flag_percent_waste(model, si, b) -> None:
    """A build-up waste typed as a percent (10, not 0.10) is read as that percent on load
    (BuildupComponent._percentage_waste). Say so once per model: log it and raise a review
    flag, so the estimator sees "waste 10 read as 10%" instead of a silent rescale."""
    note = getattr(b, "waste_note", "") if not isinstance(b, dict) else b.get("waste_note", "")
    if not note:
        return
    item = getattr(b, "item", "") if not isinstance(b, dict) else b.get("item", "")
    fid = f"waste-pct-{si.id}-{re.sub(r'[^A-Za-z0-9]+', '-', str(item)).strip('-')}"
    if any(f.id == fid for f in model.flags):
        return
    log.warning("project %s: %s %s — %s", model.project_id, si.id, item, note)
    model.flags.append(Flag(id=fid, condition=f"waste:percent_read · {si.id} · {item}",
                            why_out_of_bounds=f"{note} Confirm the intended waste.",
                            refs=[si.id], status="needs_review"))


def _comp_from_buildup(b) -> dict:
    """Translate a manual ScopeItem.buildup component into the comp dict the
    emit()/_component_qty machinery expects. The estimator's `waste_pct` (a fraction)
    maps onto the recipe `waste` key so the manual waste flows through unchanged;
    seam_factor/surface_labor ride along so a populated assembly matches the recipe.
    Dollar-free — no price ever crosses this boundary."""
    g = b.get if isinstance(b, dict) else (lambda k, d=None: getattr(b, k, d))
    comp = {
        "item": g("item", "") or "", "role": g("role", "") or "", "unit": g("unit", "") or "",
        "basis": g("basis", "area_sf") or "area_sf",
        "qty_formula": g("qty_formula", "") or "",
        "formula_dimension": g("formula_dimension", None),
        "formula_unit": g("formula_unit", None),
        "formula_inputs": g("formula_inputs", []) or [],
        "waste": float(g("waste_pct", 0.0) or 0.0),
        "purchase_calculation": g("purchase_calculation"),
        "coverage": g("coverage"), "sundry": bool(g("sundry", False)),
        "product_key": g("product_key", "") or "",   # spec'd identity → exact PO join
    }
    for field in ("cost_category", "cost_code", "cost_item_ref", "productivity_ref", "hours"):
        if g(field) not in (None, ""):
            comp[field] = g(field)
    if g("seam_factor"):
        comp["seam_factor"] = g("seam_factor")
    if g("waste_note"):
        comp["notes"] = [str(g("waste_note"))]
    # Where the waste came from (BuildupComponent.waste_src) — rationale text only, the
    # quantity reads `waste`. A row minted before the ladder carries none and reads as before.
    if g("waste_src"):
        comp["waste_src"] = str(g("waste_src"))
        if g("waste_by"):
            comp["waste_by"] = str(g("waste_by"))
    if g("surface_labor"):
        comp["surface_labor"] = g("surface_labor")
    # a sheet membrane figured as a cut plan (roll engine P7) — see _membrane_lines
    if isinstance(g("roll_profile"), dict):
        comp["roll_profile"] = g("roll_profile")
    # The row's own measure, when it does not ride the scope item's (see
    # BuildupComponent.basis_qty). Passed through as-is so _component_qty can prefer it.
    if g("basis_qty") is not None:
        comp["basis_qty"] = g("basis_qty")
    if g("basis_from"):
        comp["basis_from"] = g("basis_from")
    if g("weight_basis"):
        comp["weight_basis"] = g("weight_basis")
    # A bid-alternate row (BidAlternate): only ever emitted in its alternate's scenario —
    # run_takeoff filters it out of the base — and it prices under its own label.
    if g("alternate"):
        comp["alternate"] = str(g("alternate"))
    # Sourcebook provenance → estimate-line notes, so the trowel/grout basis of a
    # coverage number survives into the guide and exports. Math is untouched — the
    # engine still consumes only `coverage`.
    notes = []
    if g("trowel"):
        cmin, cmax = g("coverage_min"), g("coverage_max")
        rng = f" · TDS {cmin:g}–{cmax:g} per {comp['unit'] or 'unit'}" if cmin and cmax and cmin != cmax else ""
        notes.append(f"trowel {g('trowel')}{rng}")
    grout = g("grout")
    if isinstance(grout, dict) and grout.get("tile_l_in"):
        notes.append(
            f"grout: {grout.get('tile_l_in'):g}x{grout.get('tile_w_in', 0):g}x{grout.get('tile_t_in', 0):g}\" tile"
            f" @ {grout.get('joint_in', 0):g}\" joint · {grout.get('bag_lbs', 0):g} lb bag"
        )
    if notes:
        comp["notes"] = notes
    return comp


_KIND_WORDS = (
    # most specific first: a "quarry tile" is quarry, a "rubber base" resilient, a "porcelain tile base" tile
    ("quarry", re.compile(r"\bquarry\b", re.I)),
    ("resilient", re.compile(r"\b(?:vinyl|rubber|resilient|lvt|lvp|vct|thermoplastic|tpr|tpo|roppe|johnsonite|burke)\b", re.I)),
    ("carpet", re.compile(r"\b(?:carpet|broadloom)\b", re.I)),
    ("wood", re.compile(r"\b(?:wood|hardwood|millwork|oak|maple)\b", re.I)),
    ("stone", re.compile(r"\b(?:stone|marble|granite|limestone|travertine|slate)\b", re.I)),
    ("terrazzo", re.compile(r"\bterrazzo\b", re.I)),
    ("tile", re.compile(r"\b(?:tile|tiles|porcelain|ceramic|dal[- ]?tile|bullnose|mosaic)\b", re.I)),
)


def material_kind(*texts) -> str:
    """What a finish is made of, from its own words (schedule/legend/product name, finish tag, a cost item's name):
    quarry | resilient | carpet | wood | stone | terrazzo | tile, or "" when the words do not say. Used so a tile base
    never takes a vinyl base rate and a quarry floor never the porcelain rate (live 2026-11-05)."""
    text = " ".join(str(t or "") for t in texts)
    for kind, rx in _KIND_WORDS:
        if rx.search(text):
            return kind
    return ""


# Words a base / trim name shares with every product line, so never the link between them.
_COMMON_WORDS = {"cove", "base", "trim", "bullnose", "the", "and", "with", "matte", "gloss", "white", "gray", "grey",
                 "black", "daltile", "american", "olean", "tile", "color", "series", "collection", "inch", "field"}


def distinctive_words(*texts) -> set:
    """The words of a product name that can tie a base or trim to its floor line ("astronomy", "solstice")."""
    words = " ".join(str(t or "") for t in texts).lower()
    return {w for w in re.findall(r"[a-z]{4,}", words) if w not in _COMMON_WORDS}


# What a flooring type is made of, for a finish whose product name says nothing ("Nebula Vesper 12x24" as porcelain).
_TYPE_KIND = {"ceramic": "tile", "porcelain": "tile", "stone": "stone", "terrazzo": "terrazzo", "hardwood": "wood",
              "lvt": "resilient", "vct": "resilient", "sheet_vinyl": "resilient", "rubber": "resilient",
              "carpet": "carpet", "carpet_tile": "carpet"}


def type_kind(flooring_type) -> str:
    """The material kind a flooring type names (porcelain = tile), or "" (base, transition, other, unknown)."""
    return _TYPE_KIND.get(str(getattr(flooring_type, "value", flooring_type) or "").strip().lower(), "")


def kind_from_shared_word(own_texts, candidates: dict) -> str:
    """The material kind of a base / trim whose own words name none ("Astronomy Solstice cove"): the kind of the
    product line it shares a distinctive word with ("Astronomy AT72 Solstice 12x24" = tile). candidates is
    {tag: (kind, texts)}; "" when none (or two of different kinds) match. Live 2026-11-06, Coffee Shop run B."""
    mine = distinctive_words(*own_texts)
    if not mine:
        return ""
    # the line sharing the MOST words decides: "Fictional Co Nebula Vesper cove" is the "Fictional Co Nebula Vesper"
    # tile, not the "Fictional Plank Co" vinyl that shares only the company name (run D 2026-11-06)
    score = {}
    for kind, texts in candidates.values():
        n = len(mine & distinctive_words(*texts)) if kind else 0
        if n:
            score[kind] = max(score.get(kind, 0), n)
    best = max(score.values(), default=0)
    kinds = {k for k, n in score.items() if n == best}
    return next(iter(kinds)) if best and len(kinds) == 1 else ""


def base_labor_class(kind: str) -> str:
    """The base labor class a base of this material installs as: a tile, quarry or stone cove / bullnose is set in
    thinset (Tile Base Labor), a wood base is millwork; a resilient base (or one whose material is unknown) keeps the
    default resilient base labor."""
    return {"tile": "tile", "quarry": "tile", "stone": "tile", "wood": "millwork"}.get(kind or "", "")


def is_material_row(role: str, flooring_type) -> bool:
    """The finish's own material row: role finish, or the primary role of its type (a base condition's material is
    booked as role "base", a transition's as "transition"). Waste and purchase packs stated for the finish land here."""
    from modules.estimator_guide.doc_conditions import PRIMARY_ROLE
    return role == "finish" or (bool(role) and role == PRIMARY_ROLE.get(_ft(flooring_type)))


def _tag_key(tag) -> str:
    return " ".join(str(tag or "").upper().split())


def project_purchase(model, comp: dict, si) -> dict:
    """The person's stated waste and purchase pack for this finish (model.waste_overrides / purchase_overrides), on the
    finish's own material row (a base's "base" row too, see is_material_row): waste replaces the row's; a pack ("17.6 SF per carton") makes the row bought in whole
    packs through a supplier-stated purchase calculation, so the job-wide container round orders full cartons and a
    per-SF price is carried per carton through the stated size. Labor and supporting rows are untouched."""
    if not is_material_row(comp.get("role") or "", si.flooring_type) or comp.get("alternate"):
        return comp
    key = _tag_key(si.finish_tag)
    waste = (getattr(model, "waste_overrides", None) or {}).get(key)
    if waste is not None:
        comp = {**comp, "waste": float(waste), "waste_src": "project"}
    pack = (getattr(model, "purchase_overrides", None) or {}).get(key)
    if not pack or comp.get("purchase_calculation") or comp.get("roll_profile"):
        return comp
    basis = comp.get("basis") or "area_sf"
    measured = {"area_sf": "sf", "wall_sf": "sf", "perimeter_lf": "lf"}.get(basis)
    if measured != pack.get("unit"):
        return {**comp, "notes": list(comp.get("notes") or []) + [
            f"the stated pack ({_g(pack.get('per_container'))} {str(pack.get('unit') or '').upper()} per "
            f"{pack.get('container')}) does not fit this row's {basis} measure; not applied"]}
    calc = {"mode": "coverage", "basis": basis, "unit": pack["container"], "coverage_per_unit": float(pack["per_container"]),
            "coats": 1, "original_unit": norm_unit(comp.get("unit")) or measured,
            "source_ref": str(pack.get("source") or "stated for this project")[:500]}
    # project_pack: the pack is the person's statement about the finish already on the estimate, so the line keeps its
    # document identity (and the label its prices are keyed by), unlike a product picked in Purchase setup
    return {**comp, "unit": pack["container"], "coverage": float(pack["per_container"]), "purchase_calculation": calc,
            "project_pack": True}


def _scope_substrates(si, rooms_by_id: dict, model: WorksheetModel) -> list[str]:
    """Resolve the substrate(s) a scope item sits on. Estimator override on the
    measure wins; else the distinct substrates of its rooms (the parsed plans);
    else the project-level general substrate. Empty list = unknown."""
    if getattr(si.measure, "substrate", ""):
        return [norm_substrate(si.measure.substrate)]
    subs = []
    for rid in si.room_ids:
        rs = norm_substrate(getattr(rooms_by_id.get(rid), "substrate", "") if rooms_by_id.get(rid) else "")
        if rs and rs not in subs:
            subs.append(rs)
    if subs:
        return subs
    g = norm_substrate(model.general.substrate_type)
    return [g] if g else []


_BASIS_LABEL = {"area_sf": "floor area", "perimeter_lf": "perimeter", "wall_sf": "wall area",
                "count": "count (EA)", "joint_lf": "control/movement joints", "manual": "manual entry",
                "band_lf": "figured KERDI-BAND length",
                # the stair measures a flight drawn on the plan figures (lib/stairs.js)
                "steps": "steps (risers)", "treads": "treads", "risers": "risers",
                "nosing_lf": "stair nosing (treads × width)", "stair_sf": "stair finish surface",
                "landing_sf": "stair landings", "stringer_lf": "stringer / skirt length"}
_ROLE_PHRASE = {
    "finish": "finish material", "adhesive": "adhesive to set the finish",
    "primer": "primer/sealer for the substrate", "self_leveler": "self-leveler to flatten the substrate",
    "prep": "substrate prep", "weld_rod": "heat-weld rod for seam welding", "trim": "trim",
    "base": "wall base", "transition": "transition strip", "moisture_barrier": "moisture-mitigation barrier",
    # One role, three jobs — waterproofing FIRST, because that is the one an estimator
    # loses money forgetting and the one the wet-area assemblies actually carry.
    "membrane": "membrane — waterproofing / uncoupling / crack-isolation",
    "sundry": "sundry materials", "labor": "labor",
}


def _g(v) -> str:
    return f"{v:g}" if isinstance(v, (int, float)) else str(v)


# How the rationale names the rung of the waste ladder a row's % came from
# (BuildupComponent.waste_src). A row with no source says nothing extra, exactly as before.
def _waste_from(src: str, by: str = "") -> str:
    if src == "estimator":
        return f" ({by}'s default)" if by else " (the estimator's default)"
    if src == "company":
        return " (company default)"
    if src == "condition":
        return " (set on this condition)"
    if src == "project":
        return " (stated for this project)"
    return ""


def _line_rationale(item, role, si, basis, base_qty, qty, waste, coverage, unit, owner_furnished, needs_qty,
                    recipe_name, basis_from="", waste_src="", waste_by=""):
    """Plain-English why-this-line + how-the-qty-derives. No dollars — the cost basis
    is named (rate card × qty) so the reasoning is documented without leaking pricing."""
    rooms = len(si.room_ids)
    where = f" across {rooms} room{'' if rooms == 1 else 's'}" if rooms else ""
    blabel = _BASIS_LABEL.get(basis, basis or "area")
    # A wall scope's Surface runs land in area_sf as well as wall_sf (the commit writes
    # both), so a wall-tile row on `area_sf` used to explain itself as "floor area" on a
    # condition that has no floor. The scope item knows which surface it is.
    if basis == "area_sf" and (getattr(si, "surface", "floor") or "floor") != "floor":
        blabel = f"{si.surface} area"
    # A row riding its own carriers' measure rather than the scope item's says WHOSE
    # (see BuildupComponent.basis_qty) — otherwise the line reads as a wall-area
    # quantity that does not match the wall area printed beside it.
    if basis_from:
        blabel += f" of {basis_from}"
    role_phrase = item if role == "labor" and item else _ROLE_PHRASE.get(role, item or role or "line item")
    parts = [f"{role_phrase} for {si.finish_tag or 'this scope'}{where}."]
    if needs_qty or base_qty is None:
        parts.append(f"Quantity pending — needs a {blabel} measure (carry as an allowance or take it off on the canvas).")
    else:
        d = f"Qty from {blabel}"
        if waste:
            # waste is a FRACTION everywhere in the model (0.07 == 7%, see
            # BuildupComponent.waste_pct). Printed raw it read "+ 0.07% waste" on a 7%
            # row — the one sentence the estimator reads to CHECK the quantity,
            # understating the estimator's own waste a hundredfold.
            d += f" + {_g(waste * 100)}% waste{_waste_from(waste_src, waste_by)}"
        if coverage:
            d += f" ÷ {_g(coverage)} {unit}/unit coverage"
        d += f" → order {_g(qty)} {unit}".rstrip()
        parts.append(d + ".")
    if owner_furnished and role == "finish":
        parts.append("Owner-furnished — install only, no material buy.")
    parts.append("Cost = this quantity × the rate-card unit cost (joined at pricing; estimator owns the markup).")
    return " ".join(parts)


_ROLL_TYPES = {"carpet", "sheet_vinyl", "rubber"}   # mirrors lib/rollgoods.js ROLL_FLOORING_TYPES


# PATTERN WASTE (order the accurate cut plan, add 10% on top, and leave the decision to
# keep it to the estimator, rather than ordering 3x). A patterned broadloom orders its
# accurate cut plan (the repeat figured into every drop) PLUS 10%, and that 10% is a Decision per
# finish: A keep it, taken on the cut plan (recommended, carried); B leave it off; C keep it, taken
# on the net. Never a flat allowance. Engine-owned words so the commit that raises it and the
# engine that reads its answer agree on the question's id.
_PIECE_UNITS = {"ea", "pc", "piece", "tile", "each"}
_CARTON_UNITS = {"carton", "box", "ctn", "case", "cs"}


def _tile_plan_qty(comp: dict, si, base_qty, unit: str) -> dict | None:
    """The finish line of a tile scope, off the figured TILE LAYOUT (Measure.tile_order_*).

    The layout (the OpenTakeoff tile engine, in lib/tile/) buys a whole tile for
    every full piece and every cut, reuses offcuts, and nests ×N units as N copies — so the order
    IS the waste: no % rides on top (#365's LAYOUT rung; the company default waste applies only when there is no
    layout). The net stays the line's base_qty (labor, setting materials and attic stock read it).

    The line stays in SF until the estimator records a supplier-stated purchase
    calculation for its carton size. A verified carton profile converts the layout
    SF to whole packs, rounded job-wide; generic legacy coverage is not a quote.

    Returns None when this is not a tile finish or no layout state exists; {"note"} alone when a
    layout exists but cannot be applied; else the qty, its unit, its note and its rationale."""
    if comp.get("role") != "finish" or (comp.get("basis") or "area_sf") not in ("area_sf", "wall_sf") \
            or comp.get("basis_qty") is not None:
        return None
    m = si.measure
    state = getattr(m, "tile_plan", None)
    if not state:
        return None
    if state != "figured":
        why = getattr(m, "tile_plan_note", "") or state
        return {"note": f"tile layout not applied ({state}): {why}. Priced at the NET area + the row's waste until it is."}
    order_sf, pieces = float(m.tile_order_sf or 0.0), int(m.tile_order_pieces or 0)
    net_sf = float(m.tile_net_sf or 0.0)
    u = norm_unit(unit) or "sf"
    out_unit, extra = unit, ""
    quoted = comp.get("purchase_calculation")
    quoted = quoted.model_dump() if hasattr(quoted, "model_dump") else quoted
    sku_orders = getattr(m, "tile_sku_orders", []) or []
    sid = (quoted or {}).get("tile_sku_id")
    if sid:
        selected = next((x for x in sku_orders if x["sku_id"] == sid), None)
        if not selected:
            return {"note": "The selected tile SKU has no current layout order. Refigure the layout and select its SKU."}
        order_sf, pieces, net_sf = selected["order_sf"], int(selected["pieces"]), selected["net_sf"]
    elif len(sku_orders) > 1:
        return {"note": "This layout contains multiple tile SKUs. Select the SKU on each material's Purchase setup."}
    purchase_need = None
    if quoted and quoted.get("mode") == "coverage" and comp.get("coverage"):
        purchase_need = order_sf / float(comp["coverage"])
        qty = float(_purchase_ceil(purchase_need))
        extra = f" — quoted pack {_g(comp['coverage'])} SF/{unit}; {qty:g} {unit} ordered"
    elif u in _CARTON_UNITS:
        out_unit, qty = "sf", round(order_sf, 2)
        extra = (f" — stated in SF: the row is sold per {unit!r}, and the carton count waits on the vendor's "
                 "quote (it gives the carton size)")
    elif u in _PIECE_UNITS:
        qty = float(pieces)
    elif u in _AREA_UNIT_TO_SF:
        qty = round(order_sf / _AREA_UNIT_TO_SF[u], 2)
    elif u == "m2" and comp.get("purchase_calculation"):
        qty = round(order_sf / _UNIT_PER_BASE[("area_sf", "m2")], 2)
    elif u == "sf":
        qty = round(order_sf, 2)
    else:
        return {"note": f"tile layout figured {pieces:,} tiles but this row is sold per {unit!r}, which the layout "
                        "can't be stated in — set the row's unit to sf or ea"}
    tp = (selected.get("counts") or {}) if sid else (m.tile_pieces or {})
    net = f"{_g(net_sf)} SF"
    over = f" (+{(order_sf / net_sf - 1) * 100:.1f}% over the {_g(round(net_sf, 2))} SF laid)" if net_sf else ""
    split = f"{tp.get('full', 0):,} full, {tp.get('cut', 0):,} cut, {tp.get('corner', 0):,} corner" if tp else ""
    qty_note = f"tile layout: {pieces:,} tiles ({split}) = {_g(round(order_sf, 2))} SF · net {net}{over}{extra}"
    rationale = (f"Field tile for {si.finish_tag or 'this scope'}. Qty from the TILE LAYOUT — every room and wall face "
                 f"laid in its pattern at its joint, a whole tile bought for every full piece and every cut ({split}), "
                 f"offcuts reused where a straight cut fits another, ×N units nested: {pieces:,} tiles = "
                 f"{_g(round(order_sf, 2))} SF, against {net} net{over}. The layout is the waste — no % on top. "
                 + ("Quoted pack coverage applied. " if purchase_need is not None else "No carton count until the vendor quote gives the carton size. ")
                 + "Labor, setting materials and attic stock read the net. Cost = this quantity × the rate-card unit cost.")
    return {"qty": qty, "unit": out_unit, "qty_note": qty_note, "rationale": rationale, "need": purchase_need,
            "base_qty": (net_sf / _AREA_UNIT_TO_SF[u] if u in _AREA_UNIT_TO_SF and not comp.get("coverage") else net_sf) if sid else base_qty}


PATTERN_WASTE_PCT = 0.10
PATTERN_WASTE_CHOICES = {"A": "cut_plan", "B": None, "C": "net"}


def pattern_waste_title(tag: str) -> str:
    return f"Keep the 10% pattern waste on {tag or 'this carpet'}?"


def _roll_plan_qty(comp: dict, si, base_qty, unit: str, pattern: dict | None = None) -> dict | None:
    """The finish line of a roll-goods scope, off the figured CUT PLAN.

    A broadloom or sheet order is the footage the cut plan takes off the roll — seams,
    wall tucks, pattern match and the remnants nothing fits in — not the net area plus a
    percentage. The canvas figures that plan (lib/rollgoods.js figureRollPlans, the
    family's rooms with every ×N unit nested) and the commit writes it onto the measure;
    this turns it into the row's unit. The net stays the line's base_qty, which is what
    attic stock is figured on (never on the cut). No waste % is stacked on the plan: the
    cut plan IS the waste (AGENTS: never add cutting waste twice to a derived cut qty).

    Returns None when this is not a roll finish or no plan state exists; {"note"} alone
    when a plan exists but cannot be applied (stale, incomplete, a unit it can't speak) —
    the line then prices the net and SAYS so; else the qty, its note and its rationale."""
    if comp.get("role") != "finish" or (comp.get("basis") or "area_sf") != "area_sf" \
            or comp.get("basis_qty") is not None or _ft(si.flooring_type) not in _ROLL_TYPES:
        return None
    m = si.measure
    state = getattr(m, "roll_plan", None)
    if not state:
        return None
    if state != "figured":
        why = getattr(m, "roll_plan_note", "") or state
        return {"note": f"roll cut plan not applied ({state}): {why}. Priced at the NET area until it is."}
    order_lf, order_sf = float(m.roll_order_lf or 0.0), float(m.roll_order_sf or 0.0)
    cut_lf, cut_sf = order_lf, order_sf
    width0 = order_sf / order_lf if order_lf else 0.0
    # pattern waste: + 10% of the cut plan (A) or of the net (C) — never on a plan that is not current
    pw_sf = 0.0
    pattern_note = ""
    if pattern:
        base = pattern.get("base")
        net_sf = float(getattr(m, "roll_net_sf", None) or 0.0)
        if base == "cut_plan":
            pw_sf = PATTERN_WASTE_PCT * cut_sf
        elif base == "net":
            pw_sf = PATTERN_WASTE_PCT * net_sf
        if pw_sf > 0 and width0 > 0:
            order_sf += pw_sf
            order_lf += pw_sf / width0
    u = norm_unit(unit) or "sf"
    cov = comp.get("coverage")
    if cov:
        qty = float(_purchase_ceil(order_sf / float(cov)))
    elif u == "lf":
        qty = round(order_lf, 2)
    elif u in _AREA_UNIT_TO_SF:
        qty = round(order_sf / _AREA_UNIT_TO_SF[u], 2)
    elif u == "m2" and comp.get("purchase_calculation"):
        qty = round(order_sf / _UNIT_PER_BASE[("area_sf", "m2")], 2)
    elif u == "m" and comp.get("purchase_calculation"):
        qty = round(order_lf / _UNIT_PER_BASE[("perimeter_lf", "m")], 2)
    elif u == "sf":
        qty = round(order_sf, 2)
    else:
        return {"note": f"roll cut plan figured ({_g(round(order_lf, 2))} LF of roll) but this row is sold "
                        f"per {unit!r}, which the plan can't be stated in — set the row's unit to sy, sf or lf"}
    width = order_sf / order_lf if order_lf else 0.0
    net = f"{_g(base_qty)} {unit}" if base_qty is not None else "—"
    over = f" (+{(qty / float(base_qty) - 1) * 100:.1f}%)" if base_qty and not cov else ""
    qty_note = f"roll cut plan: {order_lf:,.2f} LF of {_g(round(width, 2))}' roll · net {net}{over}"
    # the cut plan and the 10% in the row's own unit (SY for carpet), so the notes add up as read
    def in_u(sf_v: float) -> str:
        if cov:
            return f"{_g(round(sf_v, 2))} SF"
        v = sf_v / width if u == "lf" and width else sf_v / _AREA_UNIT_TO_SF[u] if u in _AREA_UNIT_TO_SF else sf_v
        return f"{_g(round(v, 2))} {unit}"
    if pattern:
        state = ("decided" if pattern.get("decided") else "carried — Decision open" if pattern.get("raised")
                 else "carried — Decision not raised yet")
        on = {"cut_plan": "the cut plan", "net": "the net"}.get(pattern.get("base") or "", "")
        pattern_note = (f"pattern waste: +10% on {on} = +{in_u(pw_sf)} ({pattern['choice']}, {state}) — "
                        f"\"{pattern['title']}\"" if pattern.get("base") else
                        f"pattern waste: left off ({pattern['choice']}, {state}) — \"{pattern['title']}\"")
    if pw_sf > 0:
        qty_note = (f"roll cut plan: {cut_lf:,.2f} LF of {_g(round(width, 2))}' roll ({in_u(cut_sf)}) + 10% pattern waste "
                    f"on {'the cut plan' if pattern.get('base') == 'cut_plan' else 'the net'} ({in_u(pw_sf)}) "
                    f"= {_g(qty)} {unit} · net {net}{over}")
    rooms = len(si.room_ids)
    where = f" across {rooms} room{'' if rooms == 1 else 's'}" if rooms else ""
    rationale = (f"Field material for {si.finish_tag or 'this scope'}{where}. Qty from the ROLL CUT PLAN — "
                 f"{order_lf:,.2f} LF off a {_g(round(width, 2))}-ft roll = {_g(qty)} {unit} ordered, against "
                 f"{net} net installed{over}: every room of the family nested on the roll (×N units as N "
                 "copies), each run chosen for fewest seams then least footage, seams, tucks and any "
                 "pattern match included — no waste % on top. Attic stock is figured on the net. "
                 "Cost = this quantity × the rate-card unit cost (joined at pricing; estimator owns the markup).")
    if pattern:
        rationale = rationale.replace(" — no waste % on top.", (
            f" — plus 10% PATTERN WASTE on {'the cut plan' if pattern.get('base') == 'cut_plan' else 'the net'} "
            f"({in_u(pw_sf)}), the Decision \"{pattern['title']}\" ({pattern['choice']}); no other % on top."
            if pw_sf > 0 else f" — the 10% pattern waste is LEFT OFF (Decision \"{pattern['title']}\": "
                              f"{pattern['choice']}); no % on top."))
    return {"qty": qty, "qty_note": qty_note, "rationale": rationale, "pattern_note": pattern_note}


def _membrane_lines(comp: dict, si) -> dict | None:
    """A membrane row (KERDI / DITRA …) that carries a roll_profile, off its figured CUT PLAN.

    The canvas nests every drop the rooms need on the membrane's real roll width and buys each
    physical roll as the shortest stock length that holds its cuts (lib/membranes.js); the commit
    books that onto Measure.membrane_plans. So the row becomes ONE LINE PER STOCK SIZE — "1 × 3'3" ×
    98'5" + 1 × 3'3" × 23'" — each a whole-roll count, no waste % on top (the cut plan IS the waste;
    AGENTS: never add cutting waste twice). A size the row itself already names (its coverage is
    that roll's SF) keeps the row's label and Spec, so it still joins the rate card it always did;
    any other size is labelled with its size and prices under that label (unpriced until carded —
    never a guess).

    None when the row has no profile or no plan state; {"note"} when a plan exists but is not
    current — the row then keeps its coverage quantity and says why; else {"lines": [...]}."""
    if not isinstance(comp.get("roll_profile"), dict):
        return None
    ident = (" ".join(str(comp.get("role") or "").lower().split()), " ".join(str(comp.get("item") or "").lower().split()))
    entry = next((e for e in (getattr(si.measure, "membrane_plans", None) or [])
                  if (" ".join(str(e.get("role") or "").lower().split()), " ".join(str(e.get("item") or "").lower().split())) == ident), None)
    if not entry:
        return None
    if entry.get("state") != "figured":
        return {"note": f"membrane roll plan not applied ({entry.get('state')}): {entry.get('note') or ''} "
                        "Quantified by the row's coverage until it is.".replace("  ", " ")}
    rolls = entry.get("rolls") or []
    net, order = float(entry.get("net_sf") or 0.0), float(entry.get("order_sf") or 0.0)
    over = f" (+{(order / net - 1) * 100:.1f}%)" if net else ""
    mix = " + ".join(f"{int(r.get('count') or 0)} × {r.get('label') or r.get('code')}" for r in rolls)
    seams = []
    if entry.get("lap_seam_lf"):
        seams.append(f"{_g(entry['lap_seam_lf'])} LF lapped seams")
    if entry.get("butt_seam_lf"):
        seams.append(f"{_g(entry['butt_seam_lf'])} LF butt seams")
    if entry.get("band_lf"):
        seams.append(f"{_g(entry['band_lf'])} LF to band")
    if entry.get("wall_lf"):
        seams.append(f"{_g(entry['wall_lf'])} LF of wall, {int(entry.get('inside_corners') or 0)} inside / "
                     f"{int(entry.get('outside_corners') or 0)} outside corners"
                     + (f" ({int(entry['unknown_corners'])} of unknown kind)" if entry.get("unknown_corners") else ""))
    # END SPLICES (D6-B, one per drop at most) — their own clause, never folded into the seams: a
    # lap or a plain butt buys nothing more (the lap is in the roll length); a butt + band splice's
    # LF is already inside the band LF above, so the KERDI-BAND row buys it once
    splices = int(entry.get("splices") or 0)
    how = entry.get("splice_treatment")
    how_txt = {"lap": "lapped", "butt": "butted, no band", "butt_band": "butted under KERDI-BAND (in the band LF)"}.get(
        how if isinstance(how, str) else "", "mixed")
    splice_note = (f"end splices: {splices} ({_g(round(float(entry.get('splice_lf') or 0.0), 2))} LF, {how_txt})"
                   if splices else "")
    # FULL PIECES (2026-09-27): a splice only where it takes a whole roll off the order — say what it
    # saved, or that the drops are laid whole. A plan figured before the rule carries no splice_rule.
    fp = entry.get("full_piece") if isinstance(entry.get("full_piece"), dict) else None
    if entry.get("splice_rule") == "full_pieces":
        if splices and fp:
            saved = int(fp.get("roll_count") or 0) - sum(int(r.get("count") or 0) for r in (entry.get("rolls") or []))
            short = int(entry.get("short_pieces") or 0)
            splice_note += (f" — saves {saved} roll{'' if saved == 1 else 's'} over full pieces "
                            f"({int(fp.get('roll_count') or 0)} rolls, {_g(round(float(fp.get('order_sf') or 0.0), 2))} SF)"
                            + (f", {short} short piece{'' if short == 1 else 's'}" if short else ""))
        elif not splices:
            splice_note = "full pieces: no splice takes a roll off the order"
    plan_note = (f"membrane cut plan: {mix} = {_g(round(order, 2))} SF ordered · net {_g(round(net, 2))} SF{over}"
                 + (f" · {', '.join(seams)}" if seams else "") + (f" · {splice_note}" if splice_note else ""))
    row_cov = comp.get("coverage")
    rooms = len(si.room_ids)
    where = f" across {rooms} room{'' if rooms == 1 else 's'}" if rooms else ""
    lines = []
    for r in rolls:
        sf, count = float(r.get("sf") or 0.0), int(r.get("count") or 0)
        own = row_cov is not None and abs(float(row_cov) - sf) < 0.5
        label = comp.get("item") if own else f"{comp.get('item')} — {r.get('label') or r.get('code')} roll ({_g(sf)} SF)"
        c = {**comp, "item": label, "unit": "roll", "coverage": sf}
        c.pop("roll_profile", None)
        if not own:
            c["product_key"] = ""       # a spec'd product names ONE roll size; this is another
        what = "Floor protection" if str(comp.get("role") or "").lower() == "protection" else "Membrane"
        rationale = (f"{what} for {si.finish_tag or 'this scope'}{where}. Qty from the {what.upper()} CUT PLAN — "
                     f"every drop the rooms need at the roll's width, each ×N unit nested, each roll bought as "
                     f"the shortest stock length that holds its cuts"
                     + ((f" (a drop takes one end splice only where that takes a roll off the order — {splice_note})"
                         if entry.get("splice_rule") == "full_pieces" else
                         f" (a drop may take one end splice where that orders less — {splice_note})") if splices else "")
                     + f": {mix} = {_g(round(order, 2))} SF against "
                     f"{_g(round(net, 2))} SF net{over}. This line is the {r.get('label') or r.get('code')} rolls "
                     f"({r.get('code')}). No waste % on top — the cut plan is the waste. "
                     "Cost = this quantity × the rate-card unit cost (joined at pricing; estimator owns the markup).")
        lines.append({"comp": c, "base_qty": round(sf * count, 2), "qty": float(count),
                      "qty_note": plan_note, "rationale": rationale})
    return {"lines": lines}


def _has_waterproofing_labor(si) -> bool:
    """Is the waterproofing labor already MEASURED on this scope item?

    The shower allowance below exists because nothing measured it — an each-count
    the estimator confirms by hand. The wall-tile assembly now carries a real
    "Waterproofing labor" line quantified off the wall SF (the membrane's
    labor rides the tile's square footage and books as its own
    additional labor line). Sprouting the allowance beside it would put the same
    work on the bid sheet twice — once measured, once as a blank each — so the
    measured line wins and the allowance stays out of its way."""
    for b in (getattr(si, "buildup", None) or []):
        if (getattr(b, "role", "") or "") != "labor":
            continue
        item = (getattr(b, "item", "") or "").lower().replace("-", " ").replace("_", " ")
        if "waterproof" in item.replace(" ", "") or "water proof" in item:
            return True
    return False


def run_takeoff(model: WorksheetModel, scenario: str | None = None) -> WorksheetModel:
    """Rebuild model.estimate_lines from the current scope items + measures.

    `scenario` is a bid alternate id (modules/estimator_guide/alternates.py): None — every
    caller but the alternate pricer — is the BASE bid, which leaves out every build-up row
    that exists only in an alternate and every scope item whose shapes all belong to one.
    Given an id, the rows that alternate adds come in and the rows it deducts go out; the
    caller hands in a model already swapped to that scenario's measures
    (alternates.scenario_model). A job with no alternates takes exactly the old path."""
    from modules.estimator_guide.alternates import item_in
    recipes = load_recipes()
    addons = load_substrate_addons()
    products_by_id = {p.id: p for p in model.products}
    fs_by_tag, prod_by_tag = identity.index_by_tag(getattr(model, "finish_schedule", []), model.products)
    rooms_by_id = {r.id: r for r in model.rooms}

    moisture_scopes: set[str] = set()
    for r in model.risks:
        if r.category in ("moisture", "substrate"):
            moisture_scopes.update(r.affects_scope)

    lines: list[EstimateLine] = []
    counter = [0]
    book_cache: list = []

    def price_book():
        """The company price list this project prices with, read once per run (None outside the app)."""
        if not book_cache:
            try:
                import costbook
                import store
                book_cache.append(costbook.for_project(model.project_id, store.get_project(model.project_id) or {}))
            except Exception:   # noqa: BLE001 - the engine used outside the app: no library coverage
                book_cache.append(None)
        return book_cache[0]
    # Which scope items have already had their INSTALL labor line named. The labor-class
    # relabel below turns a labor row into the bid sheet's named install row ("Wall Tile
    # Labor"), and every entry in that map names installing the finish — so it belongs to
    # ONE row per scope. An assembly can carry a second, different labor line (the wall
    # branch's Waterproofing labor is applying the membrane, at a different rate for
    # different work), and renaming that one too booked it onto the tile row and priced
    # 757 SF of waterproofing at the wall-tile rate. Install labor is authored first —
    # in every assembly and in the estimator's own build-up — so the first labor row of a
    # scope takes the name and the rest keep theirs.
    named_install_labor: set = set()
    # EL id → the line's FRACTIONAL container need (eff ÷ coverage before the ceil, or the
    # stick count before rounding). Local to this run — it is what the job-wide round sums;
    # nothing persists it (the estimate line keeps its rounded qty as always).
    container_need: dict[str, float] = {}
    stick_ids: set[str] = set()          # lines _book_sticks turned into whole sticks
    tile_rule = tile_waste_rule()

    def scope_kind(si) -> str:
        """The scope's material kind from the documents' own words: its finish schedule row (type, description,
        manufacturer, product, size), its product and its tag."""
        fs = fs_by_tag.get(identity.ntag(si.finish_tag))
        prod = products_by_id.get(si.product_ref) if si.product_ref else prod_by_tag.get(identity.ntag(si.finish_tag))
        return material_kind(*((fs.type, fs.description, fs.manufacturer, fs.product) if fs else ()),
                             *((getattr(prod, "manufacturer", ""), getattr(prod, "name", "")) if prod else ()))

    def _rows_text(si) -> list[str]:
        out = []
        for b in getattr(si, "buildup", None) or []:
            g = b.get if isinstance(b, dict) else (lambda k, d=None, b=b: getattr(b, k, d))
            if is_material_row(g("role", "") or "", si.flooring_type):
                out += [g("item", "") or "", g("product_key", "") or ""]
        return out

    base_kinds: dict = {}

    def base_kind(si) -> str:
        """A base's material: its documents' own words, its material row's name, else the kind of the floor / wall
        product line it shares a distinctive word with (kind_from_shared_word)."""
        if si.id not in base_kinds:
            kind = scope_kind(si) or material_kind(*_rows_text(si))
            if not kind:
                cands = {}
                for o in model.scope_items:
                    if o is si or _ft(o.flooring_type) in ("base", "transition"):
                        continue
                    fs = fs_by_tag.get(identity.ntag(o.finish_tag))
                    prod = prod_by_tag.get(identity.ntag(o.finish_tag))
                    texts = [*((fs.manufacturer, fs.product, fs.description) if fs else ()),
                             *((getattr(prod, "manufacturer", ""), getattr(prod, "name", "")) if prod else ()),
                             *_rows_text(o)]
                    # the floor's own type counts: on a new project the conditions the assistant made carry a
                    # product name only ("Nebula Vesper 12x24", type porcelain) and no schedule row says tile (run D)
                    cands[o.finish_tag] = (scope_kind(o) or material_kind(*_rows_text(o)) or type_kind(o.flooring_type),
                                           texts)
                fs = fs_by_tag.get(identity.ntag(si.finish_tag))
                prod = prod_by_tag.get(identity.ntag(si.finish_tag))
                kind = kind_from_shared_word([*((fs.manufacturer, fs.product, fs.description) if fs else ()),
                                              *((getattr(prod, "manufacturer", ""), getattr(prod, "name", "")) if prod else ()),
                                              *_rows_text(si)], cands)
            base_kinds[si.id] = kind
        return base_kinds[si.id]

    def emit(comp, si, recipe_name, *, owner_furnished, extra_notes=None, force_needs_qty=False, price_tbd=False, finish_label="",
             fixed=None):
        flooring = not si.trade
        if flooring and fixed is None:
            comp = project_purchase(model, comp, si)
        # A membrane row with a figured cut plan becomes one line per stock roll size (each
        # emitted with its `fixed` roll count); a plan that is not current rides as a note.
        if flooring and fixed is None and comp.get("roll_profile"):
            mem = _membrane_lines(comp, si)
            if mem and mem.get("lines"):
                for ln in mem["lines"]:
                    emit(ln["comp"], si, recipe_name, owner_furnished=owner_furnished, extra_notes=extra_notes,
                         force_needs_qty=force_needs_qty, price_tbd=price_tbd, finish_label=finish_label, fixed=ln)
                return
            if mem and mem.get("note"):
                extra_notes = list(extra_notes or []) + [mem["note"]]
        if fixed is None:
            stated = project_coverage(model, si, comp) or library_coverage(price_book(), comp)
            if stated:
                # A container-priced row with no coverage of its own, covered by the project's approved figure (the
                # manufacturer's published coverage, cited): ordered from it instead of waiting for a quantity.
                comp = {**comp, "coverage": float(stated["coverage"])}
                extra_notes = list(extra_notes or []) + [coverage_source_note(stated, comp.get("unit", ""))]
        counter[0] += 1
        base_qty, qty, need = _component_qty_need(comp, si.measure, len(si.room_ids), new_units=bool(si.trade) or model.units_system == "metric", generic=bool(si.trade))
        # `fixed`: a quantity figured elsewhere (a membrane cut plan's roll count) — stated, not derived.
        # Like a carpet cut plan it is a LAYOUT, not a container count, so the job-wide container
        # round (#365) leaves it alone: no fractional need is recorded for it.
        if fixed is not None:
            base_qty, qty = fixed["base_qty"], fixed["qty"]
            need = None
        # A manual row with nothing stated flags like any other missing measure. It
        # used to be exempt — "the estimator types it" — and so priced at nothing
        # with no flag anywhere (2026-09-23: twelve rows on one bid).
        needs_qty = force_needs_qty or base_qty is None
        if force_needs_qty:
            base_qty, qty, need = None, None, None
        notes = list(comp.get("notes", [])) + list(extra_notes or [])
        if comp.get("purchase_calculation"):
            from suites.flooring.purchase import PurchaseCalculation
            calc = PurchaseCalculation.model_validate(comp["purchase_calculation"])
            notes.append(calc.explanation())
        if comp.get("basis") == "formula":
            notes.append(("quantity formula needs review: " if needs_qty else "quantity formula: ") +
                         str(comp.get("qty_formula") or "(empty)"))
        if recipe_name == "_default":
            notes.append("no specific assembly for this finish — assign one")
        if comp.get("allowance_if_missing") and needs_qty:
            notes.append("not found on structural/concrete sheets — carry as an allowance")
        if comp.get("role") == "prep" and si.id in moisture_scopes and not comp.get("minimal"):
            notes.append("moisture/substrate risk on this area — verify prep scope")
        if owner_furnished and comp.get("role") == "finish":
            notes.append(f"owner-furnished finish — {_tt.OUR} installs; carry install qty, not material buy")
        # Only the FINISH line waits on an unanswered spec — its price genuinely
        # depends on the selection. Labor and sundries price off the company's own rate
        # card regardless, so the RFI never zeroes them.
        # An alternate's own product row is not waiting on the schedule: the alternate
        # names it.
        price_tbd = price_tbd and comp.get("role") == "finish" and not comp.get("alternate")
        if price_tbd:
            notes.append("finish not yet specified — quantity carried, price TBD pending the RFI "
                         "(this line stays out of the total; the rest of the assembly still prices)")
        # Surface-aware tile labor: floors, walls, and ceilings carry different
        # install rates (the bid sheet splits Tile Labor / Wall Tile Labor), so the
        # labor line is labelled by the scope item's surface for the pricing join.
        item_label = comp.get("item", "")
        if flooring and comp.get("surface_labor") == "tile":
            item_label = _TILE_LABOR_LABEL.get(getattr(si, "surface", "floor") or "floor", "Tile Labor")
        # Labor-class subgroups (pattern/herringbone/broadloom/heat-weld/…): the
        # subgroup's own label wins on labor lines so each install pattern joins its
        # own rate in pricing.local.json (unpriced labels fall back to the role rate).
        lc = getattr(si, "labor_class", "") or ""
        if flooring and comp.get("role") == "labor" and si.id not in named_install_labor:
            named_install_labor.add(si.id)
            if _ft(si.flooring_type) == "base" and ("base", lc) not in _LABOR_CLASS_LABEL:
                # (no labor class, or one with no base install of its own, e.g. a typed "cove") the install labor follows the base's material: a tile cove/bullnose base the documents name (FLOOR
                # TILE BASE) installs as tile base, never at the resilient (vinyl/rubber) base rate (live 2026-11-05),
                # nor labelled "Vinyl Base Labor" when only its product line says tile ("Astronomy Solstice cove",
                # live 2026-11-06); a wood base is millwork. A resilient or unknown base keeps the default.
                lc = base_labor_class(base_kind(si)) or lc
            lbl = _LABOR_CLASS_LABEL.get((_ft(si.flooring_type), lc)) if lc else None
            # a type with its own rate (stone) books there even on the standard install
            lbl = lbl or _TYPE_LABOR_LABEL.get(_ft(si.flooring_type))
            if not lbl and not lc and _ft(si.flooring_type) in ("ceramic", "porcelain") \
                    and (getattr(si, "surface", "floor") or "floor") == "floor" \
                    and scope_kind(si) == "quarry":
                # quarry tile is its own install (and rate), not the porcelain/ceramic floor tile rate (live 2026-11-05:
                # one tile labor rate priced a 12x24 porcelain and a 6x6 quarry alike)
                lbl = "Quarry Tile Labor"
            if lbl:
                item_label = lbl
        # Finish material reads the ACTUAL specified SKU (mfr · product · color ·
        # size) so the bid line + its description name the real product, not
        # a generic "field material". Pricing is unaffected — the finish price joins
        # off the scope's product_ref, not this label.
        # An alternate's finish row is a DIFFERENT product (the VE plank in lieu of the spec
        # one) — it keeps its own name, or it would print and price as the spec product.
        if flooring and comp.get("role") == "finish" and finish_label and not comp.get("alternate"):
            if comp.get("item"):
                notes.append(f"assembly finish material: {comp.get('item')}")
            if comp.get("purchase_calculation") and not comp.get("project_pack"):
                notes.append(f"document finish identity: {finish_label}; purchase product selected explicitly by estimator")
            else:
                item_label = finish_label
        basis = comp.get("basis", "area_sf")
        # Base is bought by the LF — the ONE legitimate
        # sf-denominated base line is field-cut base, which always carries a
        # coverage (LF of base per SF of parent tile). A base-role `sf` with no
        # conversion is parse noise (e.g. a rubber
        # base row at unit sf) and must not reach the bid sheet as an SF quantity.
        unit = comp.get("unit", "")
        if flooring and comp.get("role") == "base" and unit == "sf" and not comp.get("coverage"):
            unit = "lf"
            notes.append("unit corrected sf → lf: base is bought by the LF "
                         "(field-cut base states its LF-per-SF coverage; this row had none)")
        waste = float(comp.get("waste", 0.0))
        rationale = _line_rationale(
            item_label, comp.get("role", ""), si, basis, base_qty, qty,
            waste, comp.get("coverage"), unit,
            owner_furnished, needs_qty, recipe_name, comp.get("basis_from", ""),
            comp.get("waste_src", ""), comp.get("waste_by", ""),
        )
        # stair landings are in the BASE bid and stay ITEMIZED: a runner line
        # on stair_sf says how much of it is landing (only when the canvas figured landings)
        if basis == "stair_sf" and getattr(si.measure, "landing_sf", None):
            ls, tot = float(si.measure.landing_sf), float(si.measure.stair_sf or 0.0)
            notes.append(f"itemized: flights {_g(round(tot - ls, 2))} SF + landings {_g(round(ls, 2))} SF "
                         f"({_g(round(ls / 9, 2))} SY) — the landings are in the base bid")
        # A roll-goods finish prices the figured CUT PLAN (Measure.roll_order_*), with the net
        # riding beside it as base_qty — which is also what attic stock is figured on.
        qty_note = ""
        if fixed is not None:
            qty_note, rationale = fixed["qty_note"], fixed["rationale"]
            if waste:
                notes.append(f"the row's {_g(round(waste * 100, 2))}% waste is not added — the membrane cut plan "
                             "already carries the cut waste")
            waste = 0.0
        roll = None if (not flooring or needs_qty or owner_furnished or fixed is not None) else _roll_plan_qty(comp, si, base_qty, unit,
                                                                                            pattern=pattern_for(si))
        if roll and roll.get("qty") is not None:
            qty, qty_note, rationale = roll["qty"], roll["qty_note"], roll["rationale"]
            if roll.get("pattern_note"):
                notes.append(roll["pattern_note"])
            need = None      # the cut plan is a LAYOUT, not a container count to re-round
            if waste:
                notes.append(f"the row's {_g(round(waste * 100, 2))}% waste is not added — the roll cut plan "
                             "already carries the cut waste")
            waste = 0.0
        elif roll:
            notes.append(roll["note"])
            if comp.get("purchase_calculation") or any(s in roll["note"] for s in ("stock roll", "pattern column", "inconsistent")):
                qty, need, needs_qty = None, None, True
        tile = None if (not flooring or needs_qty or owner_furnished or fixed is not None or roll) else _tile_plan_qty(comp, si, base_qty, unit)
        if tile and tile.get("qty") is not None:
            qty, qty_note, rationale = tile["qty"], tile["qty_note"], tile["rationale"]
            unit = tile.get("unit") or unit
            base_qty = tile.get("base_qty", base_qty)
            need = tile.get("need")  # quoted packs round job-wide; unquoted tiles/SF stay layouts
            net_sf = float(getattr(si.measure, "tile_net_sf", None) or 0.0)
            per = {"sf": 1.0, **_AREA_UNIT_TO_SF}.get(norm_unit(unit))
            waste_kept = False
            calc_sku = comp.get("purchase_calculation")
            calc_sku = (calc_sku.model_dump() if hasattr(calc_sku, "model_dump") else calc_sku or {}).get("tile_sku_id")
            # a layout split into tile SKUs (each its own pack and net, PR #1012) orders each SKU's layout as figured
            if waste and net_sf and tile_rule == "larger" and not calc_sku:
                # The company bid sheet buys tile at net x (1 + waste %) (2026-11-05 parity run: a 24x24 layout's 1.5%
                # cut waste replaced the company's 10% and under-ordered). The larger of the two is ordered; with a
                # quoted pack size the larger need is bought in whole packs.
                layout_pct = (float(getattr(si.measure, "tile_order_sf", 0) or 0) / net_sf - 1) * 100
                if need is not None and comp.get("coverage"):
                    want = net_sf * (1 + waste) / float(comp["coverage"])
                    if want > need:
                        need, qty, waste_kept = want, float(_purchase_ceil(want)), True
                elif per and round(net_sf * (1 + waste) / per, 2) > qty:
                    qty, waste_kept = round(net_sf * (1 + waste) / per, 2), True
                if waste_kept:
                    notes.append(f"ordered at the row's {_g(round(waste * 100, 2))}% waste ({_g(qty)} {unit}) — more than "
                                 f"the tile layout's {layout_pct:.1f}% cut waste")
                    rationale += f" The row's {_g(round(waste * 100, 2))}% waste exceeds the layout's cut waste, so net × (1 + waste) is ordered."
            if waste and not waste_kept:
                notes.append(f"the row's {_g(round(waste * 100, 2))}% waste is not added — the tile layout "
                             "already carries the cut waste")
            if not waste_kept:
                waste = 0.0
        elif tile:
            notes.append(tile["note"])
            if comp.get("purchase_calculation") or si.measure.tile_sku_orders:
                qty, need, needs_qty = None, None, True
        gap = None if (needs_qty or qty is None or fixed is not None or (roll and roll.get("qty") is not None)
                       or (tile and tile.get("qty") is not None)) else purchase_unit_gap(comp, basis, unit)
        if gap is None and needs_qty and not force_needs_qty and fixed is None:
            # an area row on a condition measured only as a run (a linear condition priced per SF, no height to make its
            # wall): the SF cannot come from the LF, said as the unit mismatch it is, never "needs a floor area measure"
            # of a run that has none (tester 3b)
            gap = _run_area_gap(comp, si.measure)
        if gap:
            # A measured SF/LF stated in a pack unit (2026-11-05 parity run: a per-roll price x the measured SF priced six figures of membrane):
            # never priced until the row states how much one pack covers.
            notes.append(gap if gap.startswith("Needs weight") else gap + "; or " + COVERAGE_NOTE)
            if gap.startswith("Needs weight"):
                rationale = f"{item_label or 'Steel'} for {si.finish_tag or 'this scope'}. {gap}."
            elif rationale:
                # its quantity sentence says why there is none, never "→ order 50 sf" beside no quantity (tester 3b)
                head = rationale.split(". ", 1)[0] + "."
                at = min((i for i in (rationale.find("Owner-furnished"), rationale.find("Cost = ")) if i >= 0), default=-1)
                rationale = f"{head} Quantity pending — {gap}." + (f" {rationale[at:]}" if at >= 0 else "")
            qty, need, needs_qty = None, None, True
        if need is not None and not needs_qty and not owner_furnished:
            container_need[f"EL-{counter[0]:04d}"] = need
        lines.append(EstimateLine(
            id=f"EL-{counter[0]:04d}", scope_item_ref=si.id, finish_tag=si.finish_tag,
            flooring_type=_ft(si.flooring_type), recipe=recipe_name, item=item_label,
            role=comp.get("role", ""), product_key=comp.get("product_key", "") or "",
            cost_category=comp.get("cost_category", ""), cost_code=comp.get("cost_code", ""),
            cost_item_ref=comp.get("cost_item_ref", ""), hours=comp.get("hours"),
            productivity_ref=comp.get("productivity_ref", ""),
            unit=unit, basis=basis,
            purchase_calculation=comp.get("purchase_calculation"),
            purchase_pack_coverage=(comp["coverage"] if norm_unit(unit) in _CARTON_UNITS and comp.get("purchase_calculation") else None),
            purchase_original_unit=(comp["purchase_calculation"].original_unit if hasattr(comp.get("purchase_calculation"), "original_unit") else (comp.get("purchase_calculation") or {}).get("original_unit", "")),
            base_qty=base_qty, waste_pct=waste, coverage=comp.get("coverage"),
            qty=qty, sundry=bool(comp.get("sundry", False)), owner_furnished=owner_furnished,
            needs_qty=needs_qty, price_tbd=price_tbd, rationale=rationale, notes=notes, qty_note=qty_note,
            alternate=comp.get("alternate", "") or "",
        ))

    # FORWARD-ONLY RULES (2026-09-27; pipeline.estimating_rules stamps them per project).
    recipes_retired = (getattr(model, "recipe_pricing", "") or "recipes") == "retired"
    pattern_on = (getattr(model, "pattern_waste", "") or "off") == "decision"
    questions_by_id = {q.id: q for q in (getattr(model, "questions", None) or [])}

    def pattern_for(si) -> dict | None:
        """The pattern-waste call for a patterned roll finish: its Decision's answer (carried A —
        keep, on the cut plan — while it is open, or when it was never raised)."""
        if not pattern_on or not getattr(si.measure, "roll_pattern_tags", None):
            return None
        title = pattern_waste_title(si.finish_tag)
        q = questions_by_id.get(question_id(title))
        choice = (q.choice if q and q.status == "decided" and q.choice else (q.carried if q else "A")) or "A"
        return {"title": title, "qid": question_id(title), "choice": choice,
                "decided": bool(q and q.status == "decided"), "raised": q is not None,
                "base": PATTERN_WASTE_CHOICES.get(choice)}

    def emit_counted(si, finish_label, tbd) -> bool:
        """A COUNT condition with no build-up is its own line: the counted thing, N each, waiting on a
        price (audit #5, 2026-10-30). A count is unambiguous — 4 transition strips are 4 EA of the strip —
        so it reaches the estimate the way an area or linear condition does, instead of a "needs takeoff"
        row that priced $0 while the proposal listed the item as included. Area, linear and volume scopes
        with no build-up keep the needs-takeoff line: their purchase unit is a choice the documents make."""
        m = si.measure
        count = getattr(m, "count", None) or 0
        if count <= 0 or any((getattr(m, f, None) or 0) > 0 for f in ("area_sf", "perimeter_lf", "wall_sf", "volume_cy")):
            return False
        counter[0] += 1
        label = finish_label or si.finish_tag or "Counted item"
        lines.append(EstimateLine(
            id=f"EL-{counter[0]:04d}", scope_item_ref=si.id, finish_tag=si.finish_tag,
            flooring_type=_ft(si.flooring_type), recipe="_count", item=label,
            role="finish", unit="ea", basis="count", base_qty=float(count), qty=float(count), price_tbd=tbd,
            rationale=(f"{si.finish_tag or 'This item'}: {_g(count)} EA counted on the canvas, priced per each. "
                       "Type its unit price, or apply an assembly to price its materials and labor separately."),
            notes=["counted item — no build-up; priced per each"],
        ))
        return True

    def _wall_sides(m) -> float:
        """The condition's ``sides`` parameter (a partition boarded on both faces): a whole number 1-10, else 1. Only a
        line with no build-up reads it here; an assembly's own formula (wall_sf * sides * layers) applies it itself."""
        try:
            v = float((getattr(m, "params", None) or {}).get("sides") or 1)
        except (TypeError, ValueError):
            return 1
        return v if v.is_integer() and 1 <= v <= 10 else 1

    _MEASURED_UNITS = (("area_sf", "sf"), ("perimeter_lf", "lf"), ("wall_sf", "sf"), ("volume_cy", "cy"))

    def emit_measured(si, finish_label, tbd) -> bool:
        """A condition measured in ONE way (a run's length, an area, a volume) with no build-up keeps its quantity:
        N LF / SF / CY waiting on a price, as a count does (owner decision 2026-11-21, electrical trade check: a
        measured trench read "Needs quantity" though 214.5 LF were on the canvas). Two measures (a room's floor and
        its perimeter) are still a choice the documents make, and a quantity parsed from the documents is not a
        takeoff: those keep the needs-takeoff line. One rule with the flooring trade check's decision b (FP-1, 403.84 SF
        traced with no build-up read "Needs quantity" with no unit)."""
        m = si.measure
        # measured on the canvas or typed by the estimator; a quantity parsed from the documents still waits for its takeoff
        if (getattr(m, "count", None) or 0) > 0 or getattr(m, "source", "") not in ("canvas", "manual", "takeoff"):
            return False
        found = [(f, u) for f, u in _MEASURED_UNITS if (getattr(m, f, None) or 0) > 0]
        area, wall = getattr(m, "area_sf", None) or 0, getattr(m, "wall_sf", None) or 0
        if any(f == "volume_cy" for f, _ in found):
            # a volume condition (a footing, a slab with its depth): its area and outline are only how the cubic yards
            # were measured; the CY is what is bought (audit B14: FTG-F2's 8.89 CY read "Needs quantity")
            found = [(f, u) for f, u in found if f == "volume_cy"]
        elif wall > 0 and area > 0 and abs(area - wall) <= 1e-6 * max(1.0, area):
            # every square foot is wall surface (Wall-area runs on an Area condition: TILE-1's 208 SF of wall): the wall SF
            # is the one measure, its run length only how it was drawn (audit B14)
            found = [(f, u) for f, u in found if f == "wall_sf"]
        if any(f == "wall_sf" for f, _ in found) and not area > 0:
            # wall-surface runs carry their run length too; the surface is what is bought (beta.2 2026-11-21: FRP-1's
            # 193 SF wall read "Needs quantity" with a blank unit because its 9 runs' LF made it two measures)
            found = [(f, u) for f, u in found if f == "wall_sf"]
        outline = getattr(m, "outline_lf", None) or 0
        if outline > 0 and (getattr(m, "area_sf", None) or 0) > 0 and abs((m.perimeter_lf or 0) - outline) < 1e-6:
            # a trade area's LF is only its outline (kept for a wall angle or edge row): the area is what was measured
            found = [(f, u) for f, u in found if f != "perimeter_lf"]
        if len(found) != 1:
            return False
        field, unit = found[0]
        qty = float(getattr(m, field))
        sides = _wall_sides(m) if field == "wall_sf" else 1
        qty *= sides          # a wall boarded both sides is bought twice: params.sides (audit B38: GWB-1 read one side)
        counter[0] += 1
        label = finish_label or si.finish_tag or "Measured item"
        lines.append(EstimateLine(
            id=f"EL-{counter[0]:04d}", scope_item_ref=si.id, finish_tag=si.finish_tag,
            flooring_type=_ft(si.flooring_type), recipe="_measured", item=label,
            role="finish", unit=unit, basis=field, base_qty=qty, qty=qty, price_tbd=tbd,
            rationale=(f"{si.finish_tag or 'This item'}: {_g(qty)} {unit.upper()} measured on the canvas"
                       + (f" ({_g(sides)} sides of {_g(qty / sides)} {unit.upper()})" if sides != 1 else "")
                       + f", priced per {unit.upper()}. Type its unit price, or apply an assembly to price its materials and "
                       "labor separately."),
            notes=[f"measured item — no build-up; priced per {unit.upper()}"] + ([f"{_g(sides)} sides"] if sides != 1 else []),
        ))
        return True

    def emit_needs_takeoff(si, finish_label, tbd):
        if emit_counted(si, finish_label, tbd) or emit_measured(si, finish_label, tbd):
            return
        # An estimate line the estimator added from this condition's takeoff (its quantity is "<scope item>:<measure>") IS
        # the condition's price: its empty placeholder must not keep the bid at "Not priced" beside it (pass 2 insulation,
        # DM-1: area and perimeter both measured, removal and disposal added from the Estimate tab, the stub stayed).
        if any(str(getattr(a, "qty_from", "") or "").split(":", 1)[0] == si.id for a in (getattr(model, "addons", None) or [])):
            return
        counter[0] += 1
        m = si.measure
        measured = any((getattr(m, f, None) or 0) > 0 for f in ("area_sf", "perimeter_lf", "wall_sf", "count", "volume_cy"))
        why = ("measured, but it has no build-up — build it from the documents on the canvas (the "
               "schedule / spec / legend products, each cited)" if measured else
               "no takeoff yet — take it to the canvas")
        lines.append(EstimateLine(
            id=f"EL-{counter[0]:04d}", scope_item_ref=si.id, finish_tag=si.finish_tag,
            flooring_type=_ft(si.flooring_type), recipe="_needs_takeoff", item=finish_label or si.finish_tag or "Scope item",
            role="finish", unit="", basis="manual", base_qty=None, qty=None, needs_qty=True, price_tbd=tbd,
            rationale=(f"{si.finish_tag or 'This scope item'}: {why}. Apply an assembly or type its build-up."
                       if si.trade else f"{si.finish_tag or 'This scope item'}: {why}. Recipe pricing is retired for this project "
                       "(new projects since 2026-09-27): an assembly template never prices a scope item — "
                       "the documents and the takeoff do."),
            notes=[f"needs takeoff — {why}"],
        ))

    for si in model.scope_items:
        if getattr(si, "excluded", False):
            continue  # estimator dropped this scope from the bid (by-others / not in job)
        if getattr(si, "alternate_only", False):
            continue  # every shape on it belongs to an add-alternate: not in this scenario
        # Under-specified finish: the quantity still flows (so the bid is structurally
        # complete) but the line is marked price-TBD and excluded from the bid total —
        # it does NOT silently zero the scope. The RFI is informational, not a hold.
        tbd = si.status.value == "missing"

        ft = _ft(si.flooring_type)
        recipe = recipes.get(ft) or recipes.get("_default", {})
        if ft == "terrazzo" or (ft == "base" and si.labor_class == "terrazzo_cove"):
            recipe = {**recipe, **((recipe.get("variants") or {}).get(si.labor_class) or {})}
        recipe_name = recipe.get("flooring_type", ft) or "_default"
        prod = products_by_id.get(si.product_ref) if si.product_ref else None
        owner_furnished = bool(prod and prod.owner_furnished)
        finish_label = identity.finish_identity(si.finish_tag, prod, fs_by_tag, prod_by_tag)  # actual specified SKU

        # 1) components — the estimator's MANUAL build-up if one was set (its waste,
        # labor included, labelled "_manual"); else the flooring recipe. Either way
        # the substrate-driven add-ons below still apply. waste already flows from
        # comp["waste"] → EstimateLine.waste_pct, so capture banks the real waste.
        buildup = getattr(si, "buildup", None)
        if buildup:
            import settings
            finish_waste = next((comp["waste"] for b in buildup
                                 if (comp := _comp_from_buildup(b))["role"] == "finish"), 0.0)
            # Backend quantities gross supporting rows up by the finish waste only once the
            # company has saved that choice (the browser order report does so by default).
            carry_finish = settings.saved_value("supporting_waste") == "finish"
            finish_basis = next((c["basis"] for b in buildup if is_material_row((c := _comp_from_buildup(b))["role"],
                                                                                si.flooring_type)), None)
            # Bid-alternate rows are in or out by scenario; a build-up whose every row is
            # out still IS a manual build-up (it emits nothing — it never falls back to
            # the recipe).
            for b in buildup:
                if not item_in(b, scenario):
                    continue
                comp = placeholder_basis(b, _comp_from_buildup(b), finish_basis)
                _flag_percent_waste(model, si, b)
                if carry_finish and comp["role"] not in ("finish", "labor", "attic_stock"):
                    comp["waste"] = (1 + comp["waste"]) * (1 + finish_waste) - 1
                emit(comp, si, "_manual", owner_furnished=owner_furnished, price_tbd=tbd, finish_label=finish_label)
        elif si.trade or recipes_retired:
            # RECIPE PRICING RETIRED (a project created on or after 2026-09-27, or switched on
            # purpose): an assembly template is never the price of a scope item. One line says
            # what it needs — a takeoff, or a build-up from the documents — and prices nothing.
            emit_needs_takeoff(si, finish_label, tbd)
            continue
        else:
            for comp in recipe.get("components", []):
                emit(comp, si, recipe_name, owner_furnished=owner_furnished, price_tbd=tbd, finish_label=finish_label)

        # 2) substrate-driven add-ons (gypcrete sealer/prep, concrete joint filler)
        #    — recipe items only. A MANUAL build-up is the estimator's whole
        #    statement of the assembly: the populate offered the same
        #    add-ons (recipe-defaults appends them, keyed on the condition's
        #    substrate) and the estimator kept, edited or removed each one on purpose.
        #    Appending them again silently priced a primer and "minimal prep" on
        #    every scope item, slab floors and wall tile included, on top of the
        #    primer carried by hand on the gypcrete floors alone (hundreds of
        #    gallons that nothing on the canvas said). Prep and sealer go only
        #    where the estimator puts them.
        if buildup:
            continue
        if recipe.get("substrate_addons") is False or ft in _NO_SUBSTRATE_ADDONS:
            continue
        subs = _scope_substrates(si, rooms_by_id, model)
        ambiguous = len(subs) > 1
        for sub in subs:
            for comp in addons.get(sub, []):
                extra = [f"substrate: {sub}"]
                # When a scope spans >1 substrate we can't split an area-based
                # add-on from the single total — flag it for a per-substrate qty.
                split = ambiguous and comp.get("basis") == "area_sf"
                if split:
                    extra.append(f"scope spans {' + '.join(subs)} — enter the {sub} area")
                emit(comp, si, recipe_name, owner_furnished=False, extra_notes=extra, force_needs_qty=split, price_tbd=tbd)

    # 3) condition-driven labor a *finish* takeoff doesn't quantify (site judgment).
    # Carried as allowances so the bid is structurally complete — the app flags the
    # scope rather than fabricating a quantity; the estimator confirms it, then the
    # bid-sheet rate prices it. These are the lines that close labor parity to a
    # full bid sheet (shower waterproofing, floor prep, trench leveling).
    def emit_allowance(si, item, unit, note):
        counter[0] += 1
        lines.append(EstimateLine(
            id=f"EL-{counter[0]:04d}", scope_item_ref=si.id, finish_tag=si.finish_tag,
            flooring_type=_ft(si.flooring_type), recipe="_allowance", item=item,
            role="labor", unit=unit, basis="manual", base_qty=None, qty=None,
            needs_qty=True, rationale=f"{item}: {note} Cost = quantity × the rate-card unit cost (joined at pricing).",
            notes=[note],
        ))

    # "missing" (finish unspecified, RFI out) still gets its prep/site allowances —
    # floor prep doesn't wait on the architect's finish pick. Only an estimator's
    # explicit exclusion drops a scope from allowance sprouting.
    active = [s for s in model.scope_items if not getattr(s, "excluded", False) and not s.trade]
    # Only for finish-takeoff-driven scope (a Stack import) — a parsed guide carries
    # its own prep/site scope, so we don't sprout these allowances there, and a canvas
    # commit stamps source="canvas" so a traced job never grows a Trench Leveling row.
    if any(getattr(s.measure, "source", "") == "takeoff" for s in active):
        for si in active:
            if "shower" in (si.finish_tag or "").lower() and not _has_waterproofing_labor(si):
                emit_allowance(si, "Shower Water Proofing Labor", "ea",
                               "allowance — confirm shower count (each); not carried on the finish takeoff")
        floors = [s for s in active if getattr(s, "surface", "floor") == "floor"]
        if floors:
            emit_allowance(floors[0], "Floor Prep Labor", "sf",
                           "allowance — confirm prep SF; floor prep isn't on the finish takeoff")
            emit_allowance(floors[0], "Trench Leveling Labor", "ls",
                           "allowance — confirm if slab trench leveling applies (lump)")

    _emit_specified_sundries(model, lines, counter)
    # one whole stick per doorway only where the project's rule says so (the company's Settings default): many
    # contractors cut several thresholds from one stick, so pooled LF stays the default
    _book_sticks(lines, container_need, stick_ids,
                 {s.id: list(s.measure.doorway_runs_lf) for s in model.scope_items
                  if getattr(s, "measure", None) is not None and getattr(s.measure, "doorway_runs_lf", None)}
                 if getattr(model, "transition_sticks", "") == "per_doorway" else None)
    # "per_line" (a bid already submitted when this rule arrived, or the estimator's switch)
    # prices exactly as before; the job-wide numbers are still figured, as a preview only.
    model.container_rounding = _round_containers_job_wide(
        lines, container_need, stick_ids,
        apply=(getattr(model, "container_rounding_mode", "") or "job") != "per_line")
    _emit_attic_stock(model, lines, counter)
    model.estimate_lines = lines
    return model


# Metal/rigid profiles ship in STICKS, and a run is cut out of whole sticks — the drop
# is scrap, not inventory. So a 3'-3" threshold is one stick, not 3.27 lf of profile,
# and the quantity that goes to a rep or onto a PO has to be a whole number of them
# (transitions come in 8 ft, 10 ft or 12 ft sticks, so the count rounds up to the
# nearest stick).
#
# Schluter is always figured at 8 ft. The published stick is 8'2-5/8" / 2.5 m
# (`sourcebook.SCHLUTER_STICK_LF` = 8.202) — that is the manufacturing length, not the
# length you plan work off. Figuring 8 means the last couple of inches are never
# load-bearing in the count, so the buy is never short by one stick. Same reason the
# default for an unnamed profile is the SHORT end of 8/10/12: it can only
# over-order, and only ever by part of one stick.
_STICK_FT_DEFAULT = 8.0
_STICK_FT = {"schluter": 8.0}
# Profile families that come in sticks whatever ROLE the build-up filed them under — a
# Jolly cap on field-cut tile base is a `base` row and still a stick.
_STICK_PROFILES = ("schluter", "jolly", "rondec", "schiene", "reno-", "reno ", "renotk",
                   "quadec", "dilex", "profile")


def _stick_ft(label: str, product_key: str = "") -> float:
    blob = f"{label} {product_key}".lower()
    for name, ft in _STICK_FT.items():
        if name in blob:
            return ft
    return _STICK_FT_DEFAULT


def _is_stick(ln: EstimateLine) -> bool:
    if ln.role == "labor" or getattr(ln, "attic_stock", False):
        return False        # labor is paid by the foot installed, not by the stick
    if ln.role == "transition":
        return True
    blob = f"{ln.item} {getattr(ln, 'product_key', '')}".lower()
    return any(w in blob for w in _STICK_PROFILES)


def _doorway_sticks(ln: EstimateLine, run: float, stick: float, doorways: dict | None) -> tuple[int, int] | None:
    """(sticks, doorway count) for a profile line whose scope item has doorway thresholds: each doorway its own whole
    stick(s), the rest of the run pooled as before. None when the line has no doorway runs (pooled as before)."""
    widths = [float(w) for w in (doorways or {}).get(ln.scope_item_ref) or [] if float(w) > 0]
    if not widths or (ln.basis or "perimeter_lf") != "perimeter_lf":
        return None
    per_door = sum(int(math.ceil(w / stick - 1e-9)) for w in widths)
    rest = max(0.0, run - sum(widths) * (1.0 + float(ln.waste_pct or 0)))     # waste_pct is a fraction
    return per_door + int(math.ceil(rest / stick - 1e-9)), len(widths)


def _book_sticks(lines: list[EstimateLine], need: dict | None = None, sticks_out: set | None = None,
                 doorways: dict | None = None) -> None:
    """Round a profile's linear quantity UP to whole sticks.

    Stays denominated in LF on purpose. Everything downstream is built on the linear
    foot — the PO's pack cover (`size: 8.2` per piece on the Schluter SKUs), the $/LF
    rate card, the bid-sheet row — so switching the unit to EA here would silently
    break the pack math (`ceil(3 ea / 8.2 lf-per-pack)` = 1 stick for three sticks'
    worth of profile). Rounding the FOOTAGE to a whole multiple of the stick is the
    same purchase, said in the units the rest of the app already speaks, and the stick
    count rides along in `qty_note` so a rep and a PM both read it as pieces.

    A row that already carries a coverage is left alone: that IS an estimator-set
    stick length and that number wins."""
    for ln in lines:
        if not _is_stick(ln) or ln.needs_qty or ln.qty is None or ln.coverage:
            continue
        if norm_unit(ln.unit) != "lf":
            continue        # already booked by the piece, or not a linear buy at all
        run = float(ln.qty)                       # order LF (waste already applied)
        if run <= 0:
            continue
        stick = _stick_ft(ln.item, getattr(ln, "product_key", ""))
        sticks = int(math.ceil(run / stick - 1e-9))
        per_door = _doorway_sticks(ln, run, stick, doorways)
        if per_door is not None:
            sticks = max(sticks, per_door[0])
        ln.coverage = stick
        ln.qty = round(sticks * stick, 2)
        if need is not None and per_door is None:
            need[ln.id] = run / stick          # sticks before the round — the job-wide round sums these
        if sticks_out is not None:
            sticks_out.add(ln.id)
        ln.qty_note = (f"{sticks} × {_g(stick)} ft stick{'' if sticks == 1 else 's'}"
                       + (f" — one full stick per doorway ({per_door[1]} doorways), offcuts not carried to another "
                          "doorway" if per_door is not None else f" — {_g(run)} lf of run rounded up to whole sticks"))
        ln.notes.append("profiles are cut from whole sticks; the drop is scrap, so the buy "
                        "rounds up to the next stick")
        ln.rationale = (f"{ln.rationale} Bought in {_g(stick)} ft sticks: {_g(run)} lf of run "
                        f"needs {sticks} stick{'' if sticks == 1 else 's'} = {_g(ln.qty)} lf.").strip()


def _plural(container: str, n: float) -> str:
    """'pail' → 'pails', but a bulk unit stays as it is ('lf', 'sf', 'gal')."""
    if n == 1 or container in ("lf", "sf", "sy", "gal", "ea"):
        return container
    return f"{container}s"


def _container_key(ln: EstimateLine, stick: bool) -> tuple:
    """Which lines buy THE SAME container. The spec'd product key when the row carries one
    (an exact identity), else the line's own name — normalized for case and spacing only.
    Never fuzzier than that: "Primer L (5-gal pail)" and "Mapei Primer L gypcrete sealer
    (5-gal pail)" may well be one pail, but merging on a guess would be a silently wrong buy
    (the app asks rather than guesses), so two spellings stay two products. The
    unit must agree (pails do not sum with gallons), a stick buy also keys on its length,
    and a bid alternate's own row never pools with the base bid's."""
    ident = ("costbook:" + ln.cost_item_ref if ln.cost_item_ref else "") or (getattr(ln, "product_key", "") or "").strip().lower() \
        or re.sub(r"\s+", " ", (ln.item or "").strip().lower())
    return (ident, norm_unit(ln.unit), round(float(ln.coverage), 4) if stick else None,
            getattr(ln, "alternate", "") or "", getattr(ln, "purchase_pack_coverage", None),
            ln.purchase_calculation.tile_sku_id if ln.purchase_calculation else "")


def _round_containers_job_wide(lines: list[EstimateLine], need: dict,
                               sticks: set | None = None, apply: bool = True) -> list[ContainerRound]:
    """Round each product's purchase containers ONCE across the job.

    A pail, bag, carton, roll of band or stick of one product is bought for the job, not per
    scope item. Every line that buys it has already been rounded up on its own (the scope
    item's partial pail), so a product spread over N scope items could buy up to N−1 extra
    containers. Here the lines' fractional needs are summed, the job buys ceil(Σ need), and
    that total is apportioned back over the lines as whole containers — floor each line's
    need, then hand the remaining containers to the largest fractions (ties in line order).
    The lines keep their scope item (By Floor, alternates, the PO's tag column all still
    read it) and still sum to what is bought.

    Not touched: labor (paid on what is installed), attic stock (its own once-per-product
    round already), a roll-goods finish priced off its cut plan (a layout, not a container
    count), owner-furnished and quantity-less lines, and every product that sits on one line.
    When a product's job total equals the per-line total, the apportionment IS ceil per line,
    so its lines are left exactly as they were. Returns the products whose total moved —
    model.container_rounding, the itemized list of what this rule changed. With
    apply=False (a project on per-line rounding) the same list is returned as a PREVIEW
    and no line is touched."""
    groups: dict[tuple, list[EstimateLine]] = {}
    for ln in lines:
        if ln.id not in need or ln.qty is None or ln.needs_qty or ln.role == "labor" \
                or getattr(ln, "attic_stock", False) or ln.owner_furnished or not ln.coverage:
            continue
        stick = ln.id in (sticks or ())
        groups.setdefault(_container_key(ln, stick), []).append(ln)
    out: list[ContainerRound] = []
    for key, grp in groups.items():
        if len(grp) < 2:
            continue
        stick = key[2] is not None
        # Do not round fractional demand before the purchase ceiling. Two
        # 0.5000002-pack needs require two packs, not one.
        needs = [float(need[ln.id]) for ln in grp]
        per_line = sum(_purchase_ceil(n) for n in needs)
        job = _purchase_ceil(math.fsum(needs))
        if job >= per_line:
            continue            # nothing to save — apportionment would reproduce ceil per line
        alloc = [int(math.floor(n + 1e-9)) for n in needs]
        left = job - sum(alloc)
        order = sorted(range(len(grp)), key=lambda i: (-(needs[i] - alloc[i]), i))
        for i in order[:max(0, left)]:
            alloc[i] += 1
        size = float(grp[0].coverage) if stick else None
        container = f"{_g(size)} ft stick" if stick else (norm_unit(grp[0].unit) or grp[0].unit or "unit")
        tags = sorted({ln.finish_tag for ln in grp if ln.finish_tag})
        for ln, n, a in (zip(grp, needs, alloc) if apply else ()):
            old_qty = ln.qty
            new_qty = round(a * size, 2) if stick else float(a)
            ln.qty = new_qty
            share = (f"job-wide round: this line needs {_g(round(n, 2))} {_plural(container, round(n, 2))} of the {len(grp)} lines' "
                     f"{_g(round(sum(needs), 2))} → {job} bought once (per-line rounding bought "
                     f"{per_line}); {a} carried here")
            if stick:
                ln.qty_note = f"{a} × {_g(size)} ft stick{'' if a == 1 else 's'} — {share}"
            else:
                ln.qty_note = f"{_g(new_qty)} {ln.unit} — {share}"
            ln.notes.append("containers of one product are rounded ONCE across the job, not per "
                            "scope item — the lines of this product sum to the whole containers bought")
            stale = f"→ order {_g(old_qty)} {ln.unit}".rstrip()
            fresh = (f"→ {_g(round(n, 2))} {_plural(container, round(n, 2))} needed; {_g(new_qty)} {ln.unit} "
                     f"carried after the job-wide round").rstrip()
            ln.rationale = (ln.rationale.replace(stale, fresh) if stale in ln.rationale
                            else ln.rationale)
            ln.rationale = (f"{ln.rationale} Job-wide container round: {len(grp)} lines of this "
                            f"product need {_g(round(sum(needs), 2))} {_plural(container, 2)} → {job} bought "
                            f"once, not {per_line}.").strip()
        out.append(ContainerRound(
            item=grp[0].item, product_key=getattr(grp[0], "product_key", "") or "",
            unit=grp[0].unit, container=container, lines=[ln.id for ln in grp],
            finish_tags=tags, need=round(sum(needs), 4), per_line=float(per_line),
            job=float(job), delta=float(job - per_line)))
    return out


# A setting material the DOCUMENTS specify but no assembly carries still has to be
# bought, and a rep can't quote "some". These spread over the surface they serve, so
# their quantity is that surface's area — the same basis the assembly's own mortar and
# grout rows already use.
_AREA_FUNCTIONS = {"membrane", "sealer", "primer", "prep", "mortar", "grout", "adhesive"}
# A grout/tile sealer is sold by the gallon; the documents never state its spread rate,
# so the container count rides an ASSUMED coverage the line says out loud. Rule:
# order a full container, mark it up, and charge to apply it.
_SEALER_SF_PER_GAL = 250.0
# …but WHICH surface. A crack-isolation membrane spec'd on the tile details covers the
# TILE, not the carpet down the hall, and on a job that is 20,000 sf of carpet beside
# 200 sf of tile, guessing wrong is a four-figure error in an email to a rep. So the
# trade has to be readable off the product itself — its ANSI/ASTM references (the A108
# / A118 / A137 family is tile, start to finish) or its own name — and a product that
# names no trade keeps saying "quantity to follow" rather than borrowing an area.
_TRADE_REFS = ((("a108", "a118", "a137"), "tile"),)
_TRADE_WORDS = ((("tile", "grout", "thinset", "thin-set", "mortar", "terrazzo", "stone"), "tile"),
                (("carpet",), "carpet"), (("resilient", "lvt", "lvp", "vinyl", "rubber"), "resilient"))
_TRADE_TYPES = {
    "tile": {"porcelain", "ceramic", "stone", "terrazzo"},
    "carpet": {"carpet", "carpet_tile"},
    "resilient": {"lvt", "vct", "sheet_vinyl", "rubber", "resilient"},
}


def _product_trade(p) -> str:
    refs = " ".join(getattr(p, "standard_refs", []) or []).lower()
    for words, trade in _TRADE_REFS:
        if any(w in refs for w in words):
            return trade
    blob = f"{getattr(p, 'name', '')} {getattr(p, 'manufacturer', '')}".lower()
    for words, trade in _TRADE_WORDS:
        if any(w in blob for w in words):
            return trade
    return ""


def _emit_specified_sundries(model: WorksheetModel, lines: list[EstimateLine], counter: list) -> None:
    """Quantify a specified setting material that no build-up row already covers.

    The RFQ used to send these to the distributor as a bare product name with
    "quantity to follow" — a membrane and a grout sealer named on the tile details
    that no assembly happened to carry. A rep can't price that, so the takeoff figures
    it here (and the PO and the bid get it too, not just the email): the surface it
    serves, summed across every taken-off scope of ITS trade.

    Deliberately narrow. Only area-spread functions — a metal edge strip is linear and
    the documents don't say where it runs, so it stays unquantified and says so rather
    than inheriting a floor area. Only products whose trade is readable. And only
    functions the build-up doesn't already answer for, so this never doubles a row the
    assembly is already buying."""
    from modules.estimator_guide.engines import rfq as rfq_engine

    if bool(getattr(model, "labor_only", False)):
        return
    scopes = {si.id: si for si in model.scope_items if not getattr(si, "excluded", False) and not si.trade}
    covered = {rfq_engine._function(l.item) for l in lines if l.role != "labor"}
    for p in getattr(model, "products", []) or []:
        if getattr(p, "owner_furnished", False) or (p.finish_tag or "").strip():
            continue          # a tagged product resolves through its own scope's build-up
        if getattr(p, "dismissed", False):
            continue          # the estimator settled it out of the bid (ProductRef.dismissed)
        if not rfq_engine._is_sundry(p.role or "", p.name or ""):
            continue
        fn = rfq_engine._function(p.name or "")
        if fn not in _AREA_FUNCTIONS or fn in covered:
            continue
        trade = _product_trade(p)
        types = _TRADE_TYPES.get(trade)
        if not types:
            continue          # trade unreadable — never borrow somebody else's area
        targets = [si for si in scopes.values()
                   if _ft(si.flooring_type) in types
                   and getattr(si, "surface", "floor") == "floor"
                   and (getattr(si.measure, "area_sf", None) or 0) > 0]
        if not targets:
            continue
        area = round(sum(float(si.measure.area_sf) for si in targets), 2)
        tags = sorted({si.finish_tag for si in targets if si.finish_tag})
        item = (f"{p.manufacturer} {p.name}".strip() if p.manufacturer
                and not (p.name or "").lower().startswith(p.manufacturer.lower()) else p.name)
        where = f"{_g(area)} sf across {', '.join(tags) or 'the taken-off scope'}"
        common = dict(scope_item_ref=targets[0].id, finish_tag=tags[0] if len(tags) == 1 else "",
                      flooring_type=_ft(targets[0].flooring_type), recipe="_specified")
        if fn == "sealer":
            # A sealer is BOUGHT by the container and APPLIED by the square foot. Quoting it
            # in sf priced a whole gallon per square foot (a four-figure
            # charge on a 46 sf toilet room), and quoting nothing for the labor left the application
            # free. So: whole gallons, never less than one, and its own labor line.
            gallons = max(1, int(math.ceil(area / _SEALER_SF_PER_GAL - 1e-9)))
            counter[0] += 1
            lines.append(EstimateLine(
                id=f"EL-{counter[0]:04d}", **common, item=item,
                role="primer", unit="gal", basis="area_sf", coverage=_SEALER_SF_PER_GAL,
                base_qty=area, waste_pct=0.0, qty=float(gallons), sundry=True,
                qty_note=f"{gallons} gal over {_g(area)} sf @ {_g(_SEALER_SF_PER_GAL)} sf/gal (assumed)",
                rationale=(f"Specified in the documents but not carried by any assembly. It seals the "
                           f"{trade} floor — {where} — bought by the gallon at an assumed "
                           f"{_g(_SEALER_SF_PER_GAL)} sf/gal, rounded up to whole containers and never "
                           "less than one. Cost = gallons × the rate-card unit cost (joined at pricing)."),
                notes=["specified product, no assembly row — whole containers over the "
                       f"{trade} floor area; coverage is ASSUMED, confirm with the vendor"],
            ))
            counter[0] += 1
            lines.append(EstimateLine(
                id=f"EL-{counter[0]:04d}", **common, item="Floor sealing labor",
                role="labor", unit="sf", basis="area_sf",
                base_qty=area, waste_pct=0.0, qty=area,
                rationale=(f"Applying the specified sealer over the {trade} floor — {where}. "
                           "Priced at the rate card's floor sealing labor rate."),
                notes=["labor for the specified sealer — the material line above buys the gallons"],
            ))
            continue
        counter[0] += 1
        lines.append(EstimateLine(
            id=f"EL-{counter[0]:04d}", **common, item=item,
            role=p.role or "sundry", unit="sf", basis="area_sf",
            base_qty=area, waste_pct=0.0, qty=area, sundry=True,
            rationale=(f"Specified in the documents but not carried by any assembly. It covers the "
                       f"{trade} floor area — {where} — so that is the quantity to quote. Cost = this "
                       "quantity × the rate-card unit cost (joined at pricing)."),
            notes=["specified product, no assembly row — quantity is the "
                   f"{trade} floor area it covers; confirm the coverage rate with the vendor"],
        ))


def _attic_match(req, ln: EstimateLine) -> bool:
    """Does this maintenance-material clause speak for this line? Role first, then the
    optional label filter — a "grout" clause must not attach to the mortar row sitting
    next to it in the same build-up."""
    if ln.role not in (req.roles or []):
        return False
    if req.match and req.match.lower() not in (ln.item or "").lower():
        return False
    return True


def _emit_attic_stock(model: WorksheetModel, lines: list[EstimateLine], counter: list) -> None:
    """Furnish-extra-material lines — one per PRODUCT, not one per scope.

    Its OWN line, deliberately: attic stock is product handed to the owner, so it has
    to be nameable in the proposal and picked up at closeout — folded into a waste
    factor it becomes invisible. Figured on the INSTALLED amount (`base_qty`), never
    on the wasted order quantity. A line with no measure sprouts nothing — there is
    no 3% of unknown.

    The product is the unit of bunching because ROUNDING MUST HAPPEN ONCE. 3% of a
    47 sf floor and 3% of its 24 lf of base each need a sliver of the same grout;
    ceiling them separately buys two bags of attic grout for a job that installs two
    — so the fractional needs are summed against each line's own coverage and the
    whole-container round happens on the total."""
    reqs = [r for r in (getattr(model, "attic_stock", []) or []) if float(r.pct or 0) > 0]
    if not reqs or bool(getattr(model, "labor_only", False)):
        return   # install-only: the owner furnishes material, including its own attic stock
    # Only scopes that have actually been taken off. A count-basis row can produce a
    # quantity from the room count alone (2 pre-formed corners on a NO-BASE scope),
    # and 3% of that is a maintenance submittal for material nobody is installing.
    measured = {si.id for si in model.scope_items
                if not si.trade and any(getattr(si.measure, f, None) for f in
                       ("area_sf", "perimeter_lf", "wall_sf", "joint_lf", "seam_lf"))}
    groups: dict = {}
    for req in reqs:
        for ln in list(lines):
            if ln.attic_stock or ln.needs_qty or ln.base_qty is None or ln.owner_furnished:
                continue
            if ln.scope_item_ref not in measured:
                continue
            if not _attic_match(req, ln):
                continue
            base = float(ln.base_qty) * float(req.pct) / 100.0
            key = (re.sub(r"\s+", " ", (ln.item or "").strip().lower()), norm_unit(ln.unit), ln.role)
            g = groups.get(key)
            if g is None:
                g = groups[key] = {"src": ln, "req": req, "base": 0.0, "need": 0.0, "tags": set()}
            g["base"] += base
            g["need"] += (base / float(ln.coverage)) if ln.coverage else base
            g["tags"].add(ln.finish_tag)
    for (_, unit, _), g in groups.items():
        ln, req = g["src"], g["req"]
        # A container is bought whole: a coverage-denominated line (bags, pails) and a
        # discrete unit (each, box) both round up; a bulk unit (sf, lf) does not.
        discrete = bool(ln.coverage) or unit in _DISCRETE_UNITS
        qty = float(math.ceil(g["need"] - 1e-9)) if discrete else round(g["need"], 2)
        counter[0] += 1
        what = req.label or "attic stock"
        tags = sorted(t for t in g["tags"] if t)
        lines.append(EstimateLine(
            id=f"EL-{counter[0]:04d}", scope_item_ref=ln.scope_item_ref,
            finish_tag=tags[0] if len(tags) == 1 else "",
            flooring_type=ln.flooring_type, recipe="_attic_stock",
            item=f"{ln.item} — attic stock ({_g(req.pct)}%)", role=ln.role,
            product_key=ln.product_key, unit=ln.unit, basis=ln.basis,
            base_qty=round(g["base"], 2), waste_pct=0.0, coverage=ln.coverage, qty=qty,
            sundry=ln.sundry, attic_stock=True, parent_item=ln.item,
            rationale=(f"Attic stock — {what}: {_g(req.pct)}% of the amount INSTALLED across "
                       f"{', '.join(tags) or 'this scope'} (never of the wasted order qty) → "
                       f"furnish {_g(qty)} {ln.unit}. Cost = this quantity × the rate-card unit "
                       "cost (joined at pricing)."),
            notes=([req.source] if req.source else []) + [
                "maintenance material submittal — furnished to the owner in original cartons, "
                "same production run; carries no waste of its own"],
        ))


# ── reading a Stack 'Item Cost By Type' takeoff ──────────────────────────────
# A schedule tag is the leading finish code on a Stack takeoff name: CT-1, VCT-1,
# LVT-2, RB-1, CPT-3, etc. (1–4 letters, dash optional, a number, optional suffix).
_SCHEDULE_TAG = re.compile(r"^([A-Z]{1,4}-?\d+[A-Z]?)\b")

# Keyword → FlooringType, evaluated top-down (transition/base before tile so a
# Schluter edge profile isn't misread as ceramic).
_FLOORING_HINTS = [
    (("stair", "tread", "riser", "nosing", "step"), "stairs"),
    (("vct",), "vct"),
    (("lvt", "luxury vinyl", "lvp"), "lvt"),
    # broadloom before the generic carpet/cpt rule so "broadloom carpet" → the roll-goods
    # type, not modular tile; a bare CPT-# tag is ambiguous and stays carpet_tile.
    (("broadloom", "roll carpet"), "carpet"),
    (("carpet", "cpt"), "carpet_tile"),
    (("rubber",), "rubber"),
    (("sheet vinyl", "sheet-vinyl", "homogeneous"), "sheet_vinyl"),
    (("transition", "rondec", "schiene", "jolly", "reno ", "renoaetk", "ramp", "edge profile", "schluter reno"), "transition"),
    # base before hardwood so "wood base" reads as base (by-others), not a wood floor
    (("wall base", "cove base", "rubber base", "vinyl base", "wood base", "base assembly"), "base"),
    (("hardwood", "engineered wood", "wood plank", "wood flooring", "glue down wood"), "hardwood"),
    (("terrazzo",), "terrazzo"),
    (("porcelain",), "porcelain"),
    (("stone", "granite", "marble", "quartz"), "stone"),
    (("tile", "ceramic", "kerdi", "mapei", "keraflex", "thinset", "grout", "ditra", "mortar"), "ceramic"),
]


_TILE_LABOR_LABEL = {"floor": "Tile Labor", "wall": "Wall Tile Labor", "ceiling": "Specialty Tile Labor"}
# Labor subgroups that are WALL work: the condition's regions are elevation faces, so
# the commit files them under wall_sf as well, and the scope item's surface is "wall".
# One set, imported by main.py (commit) and pipeline.py (scope edit) — never re-listed.
WALL_LABOR_CLASSES = frozenset({"wall", "thin_brick"})
# flooring_type → labor label, for a type whose install is its own rate whatever the
# surface or pattern. Stone needs its own labor amount
# — a stone floor, a stone wall and a stone pattern all book to Stone Labor, and a
# per-project labor override is the lever for a job that runs above the base rate.
_TYPE_LABOR_LABEL = {"stone": "Stone Labor"}
# (flooring_type, labor_class) → labor-line label. Mirrors the frontend LABOR_CLASSES
# taxonomy (TakeoffCanvas/ProjectDetail grouped type select). "wall" tile also sets
# ScopeItem.surface at commit, so the surface mechanism above agrees with this one.
_LABOR_CLASS_LABEL = {
    **{(ft, "wall"): "Wall Tile Labor" for ft in ("ceramic", "porcelain")},
    **{(ft, "pattern"): "Pattern Tile Labor" for ft in ("ceramic", "porcelain")},
    **{(ft, "herringbone"): "Herringbone Tile Labor" for ft in ("ceramic", "porcelain")},
    # stone is one rate on every surface and pattern — see _TYPE_LABOR_LABEL
    **{("stone", lc): "Stone Labor" for lc in ("wall", "pattern", "herringbone")},
    # thin brick: its own install rate, on a wall, whichever
    # tile family the schedule filed it under. The `thin_brick` variant in
    # porcelain.yaml (ceramic/stone reach it via same_as) carries the wall recipe.
    **{(ft, "thin_brick"): "Thin Brick Labor" for ft in ("ceramic", "porcelain", "stone")},
    ("lvt", "pattern"): "Pattern LVT Labor",
    ("lvt", "herringbone"): "Herringbone LVT Labor",
    ("carpet_tile", "broadloom"): "Broadloom Carpet Labor",
    ("sheet_vinyl", "heat_weld"): "Heat-Weld Sheet Vinyl Labor",
    ("sheet_vinyl", "flash_cove"): "Flash-Cove Sheet Vinyl Labor",
    ("rubber", "sheet"): "Rubber Sheet Labor",
    ("rubber", "stair_treads"): "Stair Tread Labor",
    ("base", "millwork"): "Millwork Base Labor",
    # heat-welded sheet flash cove (Protect-All-style) — the sheet SYSTEM's base,
    # formed on a cove stick and capped with a J-channel; its own install rate.
    ("base", "terrazzo_cove"): "Terrazzo cove placement labor",
    ("base", "integral_cove"): "Integral Cove Base Labor",
    # ceramic cove/bullnose base set in thinset — a distinct install from glued
    # resilient base, and its own bid-sheet rate. The `tile` base variant
    # (base.yaml) populates the matching materials (tile base + mortar + grout).
    ("base", "tile"): "Tile Base Labor",
    # Field-cut tile base (ripped from field/wall tile + a capping profile) is a
    # different MATERIAL set — its own base.yaml variant — on deliberately the SAME
    # labor label. Field-cut base labor is NOT charged separately: it is lumped into
    # tile base labor and adjusted for difficulty. So this is not a placeholder awaiting its own rate row — one row is
    # the answer, and the difficulty lands as a per-project
    # `model.labor_rate_overrides["tile base labor"]` (pipeline `labor_override`, which
    # beats the global rate card in pricing.py). Do NOT add a second labor label here.
    ("base", "tile_field_cut"): "Tile Base Labor",
    # glue-down/double-glue broadloom — a distinct install from the default
    # stretch-in-over-pad, and its own bid-sheet rate (#91). The `glue_down`
    # variant (carpet.yaml) populates the matching materials (adhesive, no pad/tack).
    ("carpet", "glue_down"): "Glue-Down Broadloom Labor",
}


def _schedule_tag(takeoff_name: str) -> str:
    m = _SCHEDULE_TAG.match((takeoff_name or "").strip().upper())
    return m.group(1) if m else ""


_BUILDING_RE = re.compile(r"\b(?:bldg|building|bld)\b[\s.\-#]*([0-9]+|[a-z])\b", re.I)


def _infer_building(name: str) -> str:
    """Pull a building token out of a Stack takeoff/area name, e.g. 'BLDG-A LVT-1' →
    'A', 'Building 2 — corridor' → '2'. '' when the name carries no building."""
    m = _BUILDING_RE.search(name or "")
    return m.group(1).upper() if m else ""


def _building_id(token: str) -> str:
    return f"BLDG-{token}" if token else ""


def sync_buildings_from_scope(model: WorksheetModel) -> None:
    """Ensure model.buildings has an entry for every distinct building_id referenced
    by scope items (used by the takeoff-synth path, which has no parsed buildings)."""
    have = {b.id for b in model.buildings}
    for si in model.scope_items:
        bid = getattr(si, "building_id", "")
        if bid and bid not in have:
            model.buildings.append(Building(id=bid, number=bid.replace("BLDG-", "")))
            have.add(bid)


def _infer_surface(name: str) -> str:
    """floor | wall | ceiling — read off the takeoff name (the surface qualifier
    'Walls', 'Ceilings', 'shower floor' the estimator typed in Stack)."""
    n = (name or "").lower()
    if "ceiling" in n or "clng" in n:
        return "ceiling"
    if "wall" in n or "wainscot" in n:
        return "wall"
    return "floor"


def _infer_flooring(*texts) -> str:
    blob = " ".join(str(t) for t in texts if t).lower()
    for keys, ft in _FLOORING_HINTS:
        if any(k in blob for k in keys):
            return ft
    return "other"


def _surface_measures(takeoff: dict | None) -> list[dict]:
    """Collapse a parsed Stack takeoff into one record per *surface* (takeoff
    name). Every component of an assembly (tile + grout + thinset + labor) carries
    the SAME measured quantity, so within a (surface, plan) we take the max — that
    IS the measured area/length, never the material-purchase qty (which is waste-
    loaded) and never material+labor double-counted. Quantities are then summed
    across plans for the same surface. Reads the MEASURED column, not Takeoff Qty."""
    surfaces: dict[str, dict] = {}
    for page in (takeoff or {}).get("pages", []):
        plan = page.get("plan", "")
        for it in page.get("items", []):
            name = (it.get("takeoff") or "").strip()
            if not name:
                continue
            s = surfaces.setdefault(name, {
                "takeoff_name": name,
                "schedule_tag": _schedule_tag(name),
                "ft_texts": [name],
                "plans": {},  # plan -> {"area": max_sf, "lin": max_lf}
            })
            s["ft_texts"].extend([it.get("item", ""), it.get("assembly", "")])
            # Prefer the measured (field-takeoff) column; fall back to the takeoff
            # quantity when a CSV/source doesn't carry a separate measured column.
            meas = _to_float(it.get("meas_qty"))
            unit = (it.get("meas_unit") or "").strip().lower()
            if meas is None:
                meas = _to_float(it.get("qty"))
                unit = (it.get("unit") or "").strip().lower()
            if meas is None or meas <= 0:
                continue
            pl = s["plans"].setdefault(plan, {"area": 0.0, "lin": 0.0})
            unit = norm_unit(unit)
            if unit in _AREA_UNITS:
                pl["area"] = max(pl["area"], meas)
            elif unit in _AREA_UNIT_TO_SF:
                # SY (or any non-SF area unit) → SF, so it lands on the same measure
                # the recipes read. Compared in SF too: max() across an assembly's
                # components must not pick 900 over 100-SY-as-900-SF arbitrarily.
                pl["area"] = max(pl["area"], meas * _AREA_UNIT_TO_SF[unit])
            elif unit in _LINEAR_UNITS:
                pl["lin"] = max(pl["lin"], meas)
    out = []
    for s in surfaces.values():
        area = round(sum(p["area"] for p in s["plans"].values()), 2)
        lin = round(sum(p["lin"] for p in s["plans"].values()), 2)
        out.append({
            "takeoff_name": s["takeoff_name"],
            "schedule_tag": s["schedule_tag"],
            "flooring_type": _infer_flooring(*s["ft_texts"]),
            "surface": _infer_surface(s["takeoff_name"]),
            "area_sf": area or None,
            "perimeter_lf": lin or None,
            "plans": sorted(p for p in s["plans"]),
        })
    out.sort(key=lambda x: (x["schedule_tag"] or "~", x["takeoff_name"]))
    return out


def scope_items_from_takeoff(takeoff: dict | None) -> list[ScopeItem]:
    """Stand up scope items directly from a finished takeoff — one per
    surface, with its measured quantity and an inferred flooring type. This is the
    path when an estimator hands the app a completed takeoff with no planset parsed:
    the assembly engine then explodes each into recipe line items. Quantities only."""
    items: list[ScopeItem] = []
    for i, s in enumerate(_surface_measures(takeoff), 1):
        try:
            ft = FlooringType(s["flooring_type"])
        except ValueError:
            ft = FlooringType.other
        items.append(ScopeItem(
            id=f"SI-{i:03d}",
            building_id=_building_id(_infer_building(s["takeoff_name"])),
            finish_tag=s["takeoff_name"][:60],
            flooring_type=ft,
            surface=s.get("surface", "floor"),
            measure=Measure(area_sf=s["area_sf"], perimeter_lf=s["perimeter_lf"], source="takeoff"),
            status=ScopeStatus.present,
            source_sheet=", ".join(s["plans"])[:90],
        ))
    return items


def join_takeoff_quantities(model: WorksheetModel, takeoff: dict | None) -> int:
    """Fold imported Stack-takeoff quantities into the measures of an EXISTING
    parsed guide. A surface contributes to a scope item when the surface's schedule
    tag (e.g. 'CT-1') equals the scope item's finish_tag. Uses the measured-quantity
    surface roll-up (see _surface_measures) — no waste inflation, no double count.
    Returns the number of scope items that received a quantity."""
    if not takeoff or not takeoff.get("pages"):
        return 0
    tagged = {si.finish_tag.upper(): si for si in model.scope_items if si.finish_tag}
    if not tagged:
        return 0

    by_tag: dict[str, dict[str, float]] = {}
    for s in _surface_measures(takeoff):
        tag = (s["schedule_tag"] or "").upper()
        if not tag:
            continue
        b = by_tag.setdefault(tag, {"area_sf": 0.0, "perimeter_lf": 0.0})
        if s["area_sf"]:
            b["area_sf"] += s["area_sf"]
        if s["perimeter_lf"]:
            b["perimeter_lf"] += s["perimeter_lf"]

    matched = 0
    for tag, si in tagged.items():
        b = by_tag.get(tag)
        if not b:
            continue
        if b["area_sf"]:
            si.measure.area_sf = round(b["area_sf"], 2)
        if b["perimeter_lf"]:
            si.measure.perimeter_lf = round(b["perimeter_lf"], 2)
        si.measure.source = "takeoff"
        matched += 1
    return matched
