"""Assembly recipes — structural validation.

The shipped recipes are the LABOR reference only: a condition's materials come from
the project documents and the company's own library, never from a shipped default.
Guards the recipe layer so it stays reliable as it scales to the full Division-9
finish set: labor-only, the load-bearing **waste-is-a-fraction** rule (a stray `10` instead of
`0.10` would explode a Stack takeoff at 1000% waste), plus enum/vocab integrity and
`same_as` resolution. No Claude, no network.
"""
from pathlib import Path

import yaml

from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import FlooringType, STAIR_FIELDS

RECIPE_DIR = takeoff._RECIPE_DIR

# Recipe component vocab — the union of what recipes use today and the build-up
# roles the canvas understands (frontend BUILDUP_ROLES + finish/labor).
VALID_ROLES = {
    "finish", "labor", "adhesive", "primer", "prep", "base", "trim",
    "transition", "membrane", "moisture_barrier", "self_leveler", "weld_rod", "sundry",
    # sealant — its own role, not a sundry: at a change of plane (floor-to-base, corners)
    # ANSI/TCNA call for a movement joint, so it is specified material with a color match
    # and a bead-derived coverage. _ROLE_GROUPS maps it to a choose-one category, which a
    # sundry never gets, so a recipe without explicit `groups` still offers alternates.
    "sealant",
}
# "pail" — pail-native sundries: a company that buys whole pails rounds by the pail, the
# rung's ceil(area/coverage-per-pail) IS the waste rounding, and the line prices per pail.
VALID_UNITS = {"sf", "lf", "ea", "gal", "bag", "box", "qt", "tube", "sy", "roll", "case", "step", "unit", "ls", "pail"}
# + the stair measures a flight drawn on the plan figures (Measure.treads … — model.STAIR_FIELDS)
VALID_BASES = {"area_sf", "perimeter_lf", "wall_sf", "seam_lf", "count", "joint_lf", "steps", "manual"} | set(STAIR_FIELDS)
VALID_STEMS = {ft.value for ft in FlooringType} | {"_default"}


def _recipe_files():
    # load_recipes() globs *.yaml; *.yaml.example isn't matched.
    return sorted(RECIPE_DIR.glob("*.yaml"))


def test_every_recipe_file_is_valid():
    files = _recipe_files()
    assert files, "no assembly recipes found"
    for f in files:
        data = yaml.safe_load(f.read_text()) or {}
        if "same_as" in data:                       # alias file — just points elsewhere
            assert data["same_as"] in VALID_STEMS, f"{f.name}: same_as → {data['same_as']!r}"
            continue
        assert f.stem in VALID_STEMS, f"{f.name}: stem is not a FlooringType value"
        assert data.get("flooring_type") == f.stem, f"{f.name}: flooring_type ≠ filename stem"
        comps = data.get("components", [])
        assert comps, f"{f.name}: no components"
        # Validate the base components AND every install variant's components — a
        # variant swaps in its own set (base→tile, hardwood→sleepers…), so the
        # fraction/enum guards must reach them too, not just the top-level list.
        variant_comps = [c for v in (data.get("variants") or {}).values() for c in (v.get("components") or [])]
        for c in comps + variant_comps:
            where = f"{f.name} · {c.get('item', '?')}"
            assert c.get("role") in VALID_ROLES, f"{where}: role {c.get('role')!r}"
            assert c.get("unit") in VALID_UNITS, f"{where}: unit {c.get('unit')!r}"
            assert c.get("basis", "area_sf") in VALID_BASES, f"{where}: basis {c.get('basis')!r}"
            # THE load-bearing guard: waste is a FRACTION (0.10 = 10%), never 10.
            w = c.get("waste", 0.0)
            assert isinstance(w, (int, float)) and 0 <= w < 1.0, \
                f"{where}: waste {w!r} must be a fraction in [0, 1) — did you mean {w}%?"
            cov = c.get("coverage")
            assert cov is None or (isinstance(cov, (int, float)) and cov > 0), \
                f"{where}: coverage {cov!r}"


def test_shipped_recipes_are_labor_only():
    """No product, vendor or material row ships: every component of every recipe and
    every variant is a labor line, and nothing carries notes or choose-one groups."""
    for f in _recipe_files():
        data = yaml.safe_load(f.read_text()) or {}
        if "same_as" in data:
            continue
        assert "groups" not in data and "notes" not in data, f.name
        variants = (data.get("variants") or {}).values()
        for c in data["components"] + [c for v in variants for c in (v.get("components") or [])]:
            assert c["role"] == "labor", f"{f.name} · {c['item']} is a {c['role']} row"
            assert "coverage" not in c and "waste" not in c, f"{f.name} · {c['item']}"


def test_same_as_targets_resolve():
    recipes = takeoff.load_recipes()
    for f in _recipe_files():
        data = yaml.safe_load(f.read_text()) or {}
        if "same_as" in data:
            assert recipes.get(f.stem, {}).get("components"), \
                f"{f.name}: same_as did not resolve to components"


def test_tile_base_condition():
    """The standalone Tile Base condition: a `tile` labor subgroup on the `base`
    type that populates its OWN labor line, distinct from the resilient/vinyl base
    default. Its materials (cove/bullnose, mortar, grout, sealant) come from the
    documents, not the recipe."""
    import main

    # The subgroup labels the labor line for the pricing join (mirrors the
    # frontend LABOR_CLASSES `base: [..., ["tile", "tile base"]]`).
    assert takeoff._LABOR_CLASS_LABEL[("base", "tile")] == "Tile Base Labor"

    # Populating a base condition WITH the tile subgroup swaps in the tile labor line,
    # keyed off the base perimeter (LF). Populate forces waste to 0 by policy, so a
    # waste number is always a deliberate choice.
    comps, groups, _recipe, _sub = main._recipe_components("base", install="tile")
    assert [c["item"] for c in comps] == ["Tile Base Labor"]
    assert comps[0]["basis"] == "perimeter_lf" and comps[0]["unit"] == "lf"
    assert comps[0]["waste_pct"] == 0.0
    assert [g["name"] for g in groups] == ["Labor"]

    # Regression: a base condition WITHOUT the tile subgroup still gets the
    # resilient default (vinyl base labor), not the tile set.
    default_items = [c["item"] for c in main._recipe_components("base")[0]]
    assert "Vinyl Base Labor" in default_items
    assert "Tile Base Labor" not in default_items


# ── the wall branch: wall tile prices off the WALL, and its waterproofing has
#    its own labor line ──────────────────────────────────────────────────────────

def _wall_variant():
    return takeoff.load_recipes()["porcelain"]["variants"]["wall"]


def test_wall_variant_every_measured_row_rides_wall_sf():
    """A wall-tile condition's only measure is the wall SF its Surface runs make.
    A row on area_sf here would price off a floor the condition does not have."""
    for c in _wall_variant()["components"]:
        assert c.get("basis") in ("wall_sf", "manual"), f"{c['item']} is on {c.get('basis')}"
    # ceramic and stone reach it through same_as — the twin types must not diverge
    for ft in ("ceramic", "stone"):
        assert "wall" in takeoff.load_recipes()[ft].get("variants", {}), ft


def test_wall_variant_waterproofing_carries_its_own_labor():
    """The membrane's labor is its own bid-sheet line at the tile's square footage —
    never folded into Wall Tile Labor, which is a different rate for different work."""
    comps = _wall_variant()["components"]
    labor = [c for c in comps if c.get("role") == "labor"]
    assert [c["item"] for c in labor] == ["Wall tile labor", "Waterproofing labor"]
    wp = next(c for c in labor if c["item"] == "Waterproofing labor")
    assert wp["basis"] == "wall_sf" and wp["unit"] == "sf"
    # no rate is seeded anywhere in the recipe layer — the bid sheet writes the line
    # into a blank labor row for the estimator to price
    assert "coverage" not in wp


def test_measured_waterproofing_labor_suppresses_the_shower_allowance():
    """The each-count allowance exists because nothing measured the work. Once the
    assembly measures it, sprouting the allowance beside it would bill it twice."""
    from modules.estimator_guide.model import BuildupComponent, ScopeItem

    def si(rows):
        return ScopeItem(id="SI-1", finish_tag="CT shower", buildup=rows or None)

    assert takeoff._has_waterproofing_labor(
        si([BuildupComponent(item="Waterproofing labor", role="labor", unit="sf", basis="wall_sf")]))
    # the MATERIAL alone is not the labor — a membrane with no labor line still needs the allowance
    assert not takeoff._has_waterproofing_labor(
        si([BuildupComponent(item="Liquid waterproofing membrane", role="membrane", unit="gal", basis="wall_sf")]))
    assert not takeoff._has_waterproofing_labor(si([]))
