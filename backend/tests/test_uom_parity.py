"""Unit-of-measure and spec-seeding tables — the JS/Python copies must agree.

Four tables exist twice on purpose (the canvas needs them synchronously in the
browser; the engine needs them server-side), which is the same "one rule, two copies
that must agree" shape as `lib/tags.js` / `extract_merge.norm_tag`. Every one of them
is keyed on a STRING, and every consumer fails SILENTLY on a miss — an unrecognized
unit doesn't raise, it just skips a conversion, so 900 SF of broadloom carpet orders
as 900 SY and the bid is quietly wrong. These tests are the drift guard:

  1. normUnit / norm_unit          — unit spelling → canonical unit
  2. FINISH_UOM                    — flooring type → its primary line's unit + basis
                                     (doc_conditions.FINISH_UOM; ALSO pinned against
                                     the labor reference recipes)
  3. primaryRole / _PRIMARY_ROLE   — which buildup role carries the spec'd product
  4. SCHEDULE_TYPE_TO_FLOORING     — the extractor's finish category → flooring type

Parsed out of the JS source with regexes rather than a JS runtime: no node needed in
the pytest path, and a reformat that breaks the regex fails loudly instead of quietly
skipping the comparison (test_js_tables_were_actually_found).
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

import main
from modules.estimator_guide import doc_conditions
from modules.estimator_guide.engines import takeoff

BUILDUP_JS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "buildup.js"


def _js() -> str:
    assert BUILDUP_JS.exists(), f"missing {BUILDUP_JS}"
    return BUILDUP_JS.read_text()


def _js_object(name: str) -> str:
    """The body text of a `const <name> = { ... };` object literal in buildup.js."""
    # non-greedy to the first `};` — the nested `{ unit: …, basis: … }` members close
    # with `},` so they can't terminate the match early
    m = re.search(rf"const {re.escape(name)} = \{{(.*?)\}};", _js(), re.S)
    assert m, f"could not locate `const {name} = {{...}}` in buildup.js"
    return m.group(1)


def _js_str_map(name: str) -> dict[str, str]:
    """`{ sf: "sf", "sq ft": "sf" }` → dict. Keys bare or quoted, values quoted."""
    body = _js_object(name)
    return {(k1 or k2): v for k1, k2, v in
            re.findall(r'(?:"([^"]+)"|([A-Za-z_]\w*))\s*:\s*"([^"]*)"', body)}


def _js_finish_uom() -> dict[str, dict[str, str]]:
    body = _js_object("FINISH_UOM")
    return {ft: {"unit": u, "basis": b} for ft, u, b in
            re.findall(r'(\w+):\s*\{\s*unit:\s*"(\w+)",\s*basis:\s*"(\w+)"\s*\}', body)}


# ── 0. the regexes actually matched (a silent no-match would pass every test) ──

def test_js_tables_were_actually_found():
    assert len(_js_str_map("UNIT_ALIASES")) > 20
    assert len(_js_finish_uom()) >= 3
    assert len(_js_str_map("PRIMARY_ROLE_BY_TYPE")) >= 2
    assert len(_js_str_map("SCHEDULE_TYPE_TO_FLOORING")) >= 6


# ── 1. unit spelling → canonical unit ────────────────────────────────────────

def test_unit_alias_tables_are_identical():
    assert _js_str_map("UNIT_ALIASES") == takeoff._UNIT_ALIASES


def test_norm_unit_canonicalizes_the_spellings_a_planset_uses():
    # the SY spellings are the load-bearing ones: an SY quantity that fails to
    # normalize is DROPPED by _surface_measures, not flagged
    for spelling in ("SY", "sy", "S.Y.", "sq yd", "SQ. YDS.", "square yards", "syd", "YD2"):
        assert takeoff.norm_unit(spelling) == "sy", spelling
    for spelling in ("SF", "sq ft", "SQ. FT.", "sqft", "square feet", "SFT"):
        assert takeoff.norm_unit(spelling) == "sf", spelling
    for spelling in ("LF", "ln ft", "LN. FT.", "lin ft", "linear feet", "LFT"):
        assert takeoff.norm_unit(spelling) == "lf", spelling
    for spelling in ("EA", "each", "PCS"):
        assert takeoff.norm_unit(spelling) == "ea", spelling


def test_norm_unit_never_invents_a_unit():
    # an unknown unit passes through cleaned, NOT guessed into a real one — a wrong
    # unit is worse than an unrecognized one
    assert takeoff.norm_unit("bag") == "bag"
    assert takeoff.norm_unit("  Tube ") == "tube"
    assert takeoff.norm_unit("") == ""
    assert takeoff.norm_unit(None) == ""


def test_sy_quantities_convert_to_sf_instead_of_being_dropped():
    """The regression this file exists for: a carpet takeoff quoted in SY used to
    match neither _AREA_UNITS nor _LINEAR_UNITS, so the area silently became None."""
    tk = {"pages": [{"plan": "A-101", "items": [
        {"takeoff": "CPT-1 Broadloom", "meas_qty": 100, "meas_unit": "SY"},
    ]}]}
    surfaces = takeoff._surface_measures(tk)
    assert len(surfaces) == 1
    assert surfaces[0]["area_sf"] == 900.0        # 100 SY × 9
    assert surfaces[0]["perimeter_lf"] is None


def test_sf_and_sy_rows_for_one_surface_compare_in_sf():
    """Assembly components repeat the same measured quantity, so _surface_measures
    takes the max. Mixed units must be compared AFTER conversion — otherwise a bare
    100 (SY) loses to a 900 (SF) or vice versa depending on spelling."""
    tk = {"pages": [{"plan": "A-101", "items": [
        {"takeoff": "CPT-1", "meas_qty": 100, "meas_unit": "SY"},    # = 900 SF
        {"takeoff": "CPT-1", "meas_qty": 900, "meas_unit": "SF"},
    ]}]}
    assert takeoff._surface_measures(tk)[0]["area_sf"] == 900.0


# ── 2. flooring type → primary line's unit + basis ───────────────────────────

def test_finish_uom_tables_are_identical():
    """FINISH_UOM is the canvas's offline copy of "what unit does this type's primary
    row take"; doc_conditions mints the same row server-side. One rule, two copies."""
    py = {ft: {"unit": u, "basis": b} for ft, (u, b) in doc_conditions.FINISH_UOM.items()}
    assert _js_finish_uom() == py


def test_finish_uom_matches_the_labor_reference():
    """A type's labor line is priced in the same unit its primary row is bought in
    (carpet by the yard, base and transitions by the foot), so a recipe unit change
    can't leave the canvas minting the old unit beside it."""
    recipes = takeoff.load_recipes()
    for ft, want in _js_finish_uom().items():
        recipe = recipes.get(ft)
        assert recipe, f"FINISH_UOM names {ft!r} but there is no {ft}.yaml recipe"
        rows = [c for c in recipe.get("components", []) if c.get("role") == "labor"]
        assert rows, f"{ft}.yaml has no labor component"
        got = {"unit": rows[0].get("unit"), "basis": rows[0].get("basis", "area_sf")}
        assert got == want, f"{ft}: recipe says {got}, FINISH_UOM says {want}"


def test_types_absent_from_finish_uom_fall_back_to_square_feet_on_both_sides():
    """An unlisted type mints its primary row in sf/area_sf — in the canvas and on the
    server alike."""
    assert 'FINISH_UOM[ft] || { unit: "sf", basis: "area_sf" }' in _js()
    for ft in ("lvt", "porcelain", "carpet_tile", "vct"):
        assert doc_conditions._uom(ft, "") == ("sf", "area_sf"), ft


# ── 3. which role carries the spec'd product ─────────────────────────────────

def test_primary_role_tables_are_identical():
    assert _js_str_map("PRIMARY_ROLE_BY_TYPE") == main._PRIMARY_ROLE


def test_primary_role_types_have_no_finish_line_to_compete_with():
    """base/transition are listed precisely BECAUSE their assemblies own no finish
    line. If one ever gained a `role: finish` component, the override would be
    picking the wrong row."""
    recipes = takeoff.load_recipes()
    for ft in main._PRIMARY_ROLE:
        comps = recipes.get(ft, {}).get("components", [])
        assert comps, f"{ft} has no recipe"
        assert not any(c.get("role") == "finish" for c in comps), (
            f"{ft}.yaml now HAS a `role: finish` line — drop it from _PRIMARY_ROLE "
            f"/ PRIMARY_ROLE_BY_TYPE or the spec seeds onto the wrong row")


# ── 4. extractor finish category → flooring type ─────────────────────────────

def test_schedule_type_maps_are_identical():
    assert _js_str_map("SCHEDULE_TYPE_TO_FLOORING") == main._SCHED_TYPE_FT


def test_schedule_type_map_targets_are_real_flooring_types():
    recipes = takeoff.load_recipes()
    for cat, ft in main._SCHED_TYPE_FT.items():
        assert ft in recipes, f"schedule category {cat!r} → {ft!r}, which has no recipe"


def test_schedule_type_map_covers_the_extractor_vocabulary():
    """The categories the extraction prompt asks for. paint / wall-panel /
    wall-covering / other are deliberately unmapped (out of Division-9 flooring
    scope, or too vague to pick an assembly) — but carpet/tile/vct/resilient/
    transition/base must all resolve, or an opaque tag falls back to keyword
    guessing on its label and lands on the generic SF assembly."""
    for cat in ("carpet", "tile", "vct", "resilient", "transition", "base"):
        assert main._SCHED_TYPE_FT.get(cat), f"schedule category {cat!r} is unmapped"
    for cat in ("paint", "wall-panel", "wall-covering", "other"):
        assert cat not in main._SCHED_TYPE_FT


def test_extraction_prompt_still_asks_for_these_categories():
    """If the prompt's controlled vocab changes, this map has to change with it."""
    src = (Path(takeoff.__file__).resolve().parents[1] / "pipeline.py").read_text()
    m = re.search(r"finish CATEGORY, one of: ([^\"]+)", src)
    assert m, "could not find the finish-category vocab in pipeline.py"
    vocab = {v.strip() for v in m.group(1).split(",")}
    unknown = set(main._SCHED_TYPE_FT) - vocab
    assert not unknown, f"_SCHED_TYPE_FT keys not in the prompt's vocab: {unknown}"


def test_recipe_units_are_all_canonical_spellings():
    """Every recipe unit must already BE its canonical form — a recipe that wrote
    "SQ YD" would convert correctly through norm_unit but read wrong on the bid
    sheet and the PO, which print the string as-is."""
    for ft, recipe in takeoff.load_recipes().items():
        variants = [c for v in (recipe.get("variants") or {}).values()
                    for c in (v.get("components") or [])]
        for c in recipe.get("components", []) + variants:
            u = c.get("unit", "")
            assert u == takeoff.norm_unit(u), (
                f"{ft} · {c.get('item')}: unit {u!r} is not canonical "
                f"(norm_unit → {takeoff.norm_unit(u)!r})")


def test_recipe_dir_yaml_is_the_source_this_test_read():
    """Cheap sanity check that load_recipes() saw the committed yaml (a stale
    lru_cache or a moved directory would make every assertion above vacuous)."""
    stems = {f.stem for f in takeoff._RECIPE_DIR.glob("*.yaml")}
    assert stems <= set(takeoff.load_recipes()) and "carpet" in stems
    assert yaml.safe_load((takeoff._RECIPE_DIR / "carpet.yaml").read_text())["flooring_type"] == "carpet"


def test_roofing_squares_and_feet_spellings_convert_instead_of_passing_through():
    """'Squares' skipped the SF -> SQ conversion (600 SF ordered as 600 squares, 100x) and 'FT' never matched an LF price."""
    for spelled, canon in (("SQ", "sq"), ("sq.", "sq"), ("Square", "sq"), ("SQUARES", "sq"), ("FT", "lf"), ("feet", "lf"),
                           ("Lineal Ft", "lf"), ("foot", "lf"), ("LF", "lf")):
        assert takeoff.norm_unit(spelled) == canon, spelled
    import price_sources
    assert price_sources._unit_factor("squares", "sf") == 0.01 and price_sources._unit_factor("FT", "lf") == 1.0
