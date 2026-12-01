"""Setting-materials Sourcebook — vendor product identities + TDS trowel/coverage rows.

The Sourcebook is the dollar-free layer of MATERIALS_DESIGN.md: product names,
package sizes, and coverage ranges straight off the TDS sheets, git-tracked in
sourcebook/*.yaml. Prices never live here — they stay in the gitignored catalog
feed (backend/data/*_catalog.json). "Specing" a Sourcebook product onto a
condition's buildup row fills item/unit/coverage; the takeoff engine keeps
reading the single `coverage` float it always has.
"""
from __future__ import annotations

import functools
from pathlib import Path

import yaml

import config as _config

# A tenant starts with a BLANK library: its Sourcebook is whatever the company keeps in
# its own workspace (the shipped sourcebook/ directory holds only the template).
# None = resolve against the workspace at read time; tests may pin a directory here.
_SOURCEBOOK_DIR = None


def _sourcebook_dir() -> Path:
    directory = _SOURCEBOOK_DIR or Path(_config.WORKSPACE_DIR) / "library" / "sourcebook"
    from collab import workspace
    if workspace.enabled() and _SOURCEBOOK_DIR is None: workspace.hydrate(directory)
    return directory

# Grout consumption, imperial form of the Mapei-published formula
# kg/m² = (A+B)/(A×B) × C × D × 1.6 (dims in mm). Unit-converted with dims in
# inches: lbs/sf = ((L+W)/(L×W)) × thickness × joint × 8.33. Validated against the
# Ultracolor Plus FA TDS table (12×24×3/8" @ 1/8" → 204.9 sf/10 lb vs printed 207,
# −1.0%). Linear in joint width, so it stays exact across the 1/32"–1/2" input
# range even below the TDS-tabulated 1/16".
GROUT_DENSITY = 8.33


def grout_coverage_sf_per_bag(
    tile_l_in: float, tile_w_in: float, tile_t_in: float,
    joint_in: float, bag_lbs: float, density: float = GROUT_DENSITY,
) -> float:
    """Coverage in sf per bag for a grout joint around tile_l × tile_w tile.
    Returns 0.0 for any non-positive parameter (blank/mid-edit row inputs)."""
    dims = (tile_l_in, tile_w_in, tile_t_in, joint_in, bag_lbs)
    if any(not isinstance(v, (int, float)) or v <= 0 for v in dims):
        return 0.0
    lbs_per_sf = ((tile_l_in + tile_w_in) / (tile_l_in * tile_w_in)) * tile_t_in * joint_in * density
    return bag_lbs / lbs_per_sf


def base_grout_coverage_lf_per_bag(
    height_ft: float, piece_w_in: float, tile_t_in: float,
    joint_in: float, bag_lbs: float, density: float = GROUT_DENSITY,
    piece_h_in: float | None = None,
) -> float:
    """Coverage in LF per bag for TILE BASE — the same formula, on a row measured in
    linear feet. Mirrors frontend lib/buildup.js groutCoverageForRow (basis
    perimeter_lf); tests/test_grout_parity.py executes the JS and pins the two numerically.

    Two things make this the field formula rather than a new one:

    • A SINGLE COURSE of base grouted at the floor line has joint density
      1/W + 1/H per inch of face — which IS (H+W)/(H·W), the field term for a tile
      of dimensions H × W. So the "tile" fed to the formula is the BASE PIECE:
      long dimension = the piece height (which for a single course IS the base
      height, hence the `piece_h_in` default below), short = the piece width. (The
      floor line is grouted at full rate even though it is ALSO sealed:
      belt-and-suspenders, and it costs at most one extra bag per 500 LF.)
    • A spread rate is consumed per SF of the surface set, and a base row is
      measured in LF, so the SF rate divides by the base's face SF per LF — which
      is its height IN FEET (a 6" base is 0.5 SF of face per LF of run).

    `piece_w_in` is the installed width of one piece. For FIELD-CUT base it is the
    parent tile dimension that was NOT ripped: 6" base off a 12×24 is 6H × 24W, and
    reading 12 there is a 20% over-order.

    `piece_h_in` is the piece's own height, and it exists because MULTI-COURSE base
    breaks the single-course identity above. A 6" band of 2×2 mosaic is THREE courses,
    not one 6"-tall piece: it has two interior horizontal joints the single-course
    model doesn't know about, and reading it as one 6×2 piece understates the grout by
    a third: 144 LF/bag against the true 96, which on 500 LF buys 4 bags where 6 are
    needed. Given, the "tile" is the piece as it actually is and the plain field
    density applies across the whole face. Omitted (or ≥ the base height) means one
    course spans the height — the catalog-cove and field-cut case.

    Returns 0.0 for any non-positive input — callers must flag rather than write a
    coverage of 0, which silently zeroes the buy.
    """
    if not isinstance(height_ft, (int, float)) or height_ft <= 0:
        return 0.0
    height_in = height_ft * 12.0
    # multi-course only when the piece is genuinely shorter than the base it builds
    ph = piece_h_in if isinstance(piece_h_in, (int, float)) and 0 < piece_h_in < height_in else height_in
    sf_per_bag = grout_coverage_sf_per_bag(ph, piece_w_in, tile_t_in, joint_in, bag_lbs, density)
    return sf_per_bag / height_ft if sf_per_bag else 0.0


def mortar_coverage_lf_per_bag(sf_per_bag: float, height_ft: float,
                               vertical_derate: float = 1.0) -> float:
    """A trowel's SF/bag spread rate as LF/bag on a tile-base row — same face-SF-per-LF
    divisor as the grout. `vertical_derate` is the fraction of the flat-work rate a
    VERTICAL application actually achieves: base is back-buttered and the mortar is
    combed onto a wall, so the TDS flat number is optimistic. Default 1.0 = take the
    TDS rate as printed and let the estimator derate; it is a knob, never a silent
    fudge. 0.0 / non-positive inputs return 0.0 so the line flags instead of pricing."""
    if not isinstance(height_ft, (int, float)) or height_ft <= 0:
        return 0.0
    if not isinstance(sf_per_bag, (int, float)) or sf_per_bag <= 0:
        return 0.0
    d = vertical_derate if isinstance(vertical_derate, (int, float)) and vertical_derate > 0 else 1.0
    return (sf_per_bag * d) / height_ft


# ── FIELD-CUT base: the buy is FIELD TILE by the SF, never base by the LF ─────
# Two branches occur — pre-made bullnose/cove pieces, and
# base ripped out of field or wall tile and capped with a Schluter trim (JOLLY is
# the house profile). The second branch is a different purchase entirely: you buy
# the field tile, rip it, and the ripping wastes whatever doesn't divide evenly.
#
# `across_in` is the parent dimension being cut ACROSS (so the strips come out as
# height × the OTHER dimension). Which way you rip is the estimator's call, not an
# optimisation: an 8x48 plank ripped across the 8 yields 75% (one 6" strip, 2" of
# scrap per tile) while ripping across the 48 yields 100% — but every piece then
# comes out 8" wide with the grain running VERTICAL on the wall. Maximising yield
# can violate the spec, so this reports both and never picks.
#
# Kerf is deliberately ignored: floor(across/H) is the real strip count because the
# cut edge is hidden under the cap, so a last strip 1/8" shy of height is invisible.


def rip_yield(parent_a_in: float, parent_b_in: float, height_in: float,
              across_in: float | None = None) -> dict | None:
    """{strips, strip_w_in, lf_per_tile, sf_per_lf, yield_pct} for ripping a
    parent_a × parent_b tile into `height_in` base strips. `across_in` picks the
    orientation (defaults to parent_a); it must be one of the two dimensions.
    None when the geometry can't produce a strip at all."""
    dims = (parent_a_in, parent_b_in, height_in)
    if any(not isinstance(v, (int, float)) or v <= 0 for v in dims):
        return None
    across = across_in if across_in in (parent_a_in, parent_b_in) else parent_a_in
    other = parent_b_in if across == parent_a_in else parent_a_in
    strips = int(across // height_in)
    if strips < 1:
        return None
    lf_per_tile = strips * other / 12.0
    sf_tile = parent_a_in * parent_b_in / 144.0
    sf_per_lf = sf_tile / lf_per_tile
    face_sf_per_lf = height_in / 12.0
    return {
        "strips": strips,
        "strip_w_in": other,
        "lf_per_tile": round(lf_per_tile, 3),
        "sf_per_lf": round(sf_per_lf, 4),
        "yield_pct": round(face_sf_per_lf / sf_per_lf * 100, 1),
    }


def base_field_tile_coverage_lf_per_sf(height_ft: float, yield_pct: float = 100.0) -> float:
    """Coverage for a field-cut base's MATERIAL row: LF of base per SF of field tile.
    A coverage divides (order = basis ÷ coverage), so expressing the buy this way needs
    no new engine path — 100 LF at 2.0 lf/sf orders 50 SF of tile. Face SF per LF is the
    height in feet, so the rate is yield ÷ height_ft: a 6" base at 100% yield is
    2.0 lf/sf, and at the 8x48-ripped-the-wrong-way 75% it is 1.5 — a third more tile.
    0.0 on bad input so the line flags."""
    if not isinstance(height_ft, (int, float)) or height_ft <= 0:
        return 0.0
    y = yield_pct if isinstance(yield_pct, (int, float)) and yield_pct > 0 else 100.0
    return (y / 100.0) / height_ft


# Schluter profile heights are sized to the TILE, and the tile thickness is already a
# grout parameter — one number, two jobs. Standard aluminium JOLLY/RONDEC heights;
# pick the smallest that is not under the tile, because a profile shorter than the tile
# leaves the cut edge proud. Returns None above the tabulated range so the line asks
# rather than silently specifying a profile that doesn't cover the tile.
SCHLUTER_PROFILE_HEIGHTS_IN = (3 / 16, 1 / 4, 5 / 16, 3 / 8, 1 / 2, 11 / 16, 7 / 8)
# 2.5 m sticks — the length every one of these profiles ships in.
SCHLUTER_STICK_LF = 2.5 / 0.3048


def schluter_profile_height_in(tile_t_in: float) -> float | None:
    """The stock profile height for a tile of this thickness, or None when the tile is
    thicker than any tabulated size (a real spec question, not a rounding problem)."""
    if not isinstance(tile_t_in, (int, float)) or tile_t_in <= 0:
        return None
    return next((h for h in SCHLUTER_PROFILE_HEIGHTS_IN if h >= tile_t_in - 1e-9), None)


# Sealant (silicone / sanded caulk) yield, derived the same way a grout rate is —
# from the JOINT the bead fills, not from a vendor table. sealant runs at the
# floor line and at every corner, and the Sourcebook's caulk
# entries carry no LF/tube rate at all (ladders.yaml has both as `pending`), so the
# rate is computed: a cartridge holds a known volume, a bead of W × D consumes
# W × D × 12 in³ per LF. Anchors at 97 LF/tube for 1/8"×1/8" out of a 10.1 oz
# cartridge vs Mapesil T's published ~105 LF for its 10.5 oz — 18.2 in³ vs 18.9.
FL_OZ_IN3 = 1.80469


def sealant_coverage_lf_per_tube(cartridge_fl_oz: float, bead_w_in: float,
                                 bead_d_in: float | None = None) -> float:
    """LF of bead per cartridge. `bead_d_in` defaults to a square bead (depth = width),
    which is what a tooled sanitary joint at a change of plane actually is. 0.0 on any
    non-positive input."""
    d = bead_d_in if isinstance(bead_d_in, (int, float)) and bead_d_in > 0 else bead_w_in
    for v in (cartridge_fl_oz, bead_w_in, d):
        if not isinstance(v, (int, float)) or v <= 0:
            return 0.0
    return (cartridge_fl_oz * FL_OZ_IN3) / (bead_w_in * d * 12.0)


def base_sealant_lf(run_lf: float, height_ft: float, corner_count: float = 0,
                    seal_top_edge: bool = False) -> float:
    """Sealant LF for a tile-base run: the floor-line joint is the whole run, and each
    corner is a VERTICAL bead the height of the base. The top edge is off by default —
    The floor joint and the corners are sealed, and a field-cut
    base capped with a Schluter profile has no top joint to seal at all. Turning it on
    adds another full run, which roughly doubles the tube count."""
    run = float(run_lf or 0.0)
    h = float(height_ft or 0.0)
    n = float(corner_count or 0.0)
    total = run + max(0.0, n) * max(0.0, h)
    if seal_top_edge:
        total += run
    return round(total, 2)


@functools.lru_cache(maxsize=1)
def load_sourcebook() -> dict:
    """{"vendors": [{vendor, products: [...]}, ...]} from sourcebook/*.yaml,
    sorted by filename for a stable order. Missing dir → empty (feature absent,
    never an error)."""
    vendors = []
    d = _sourcebook_dir()
    if d.exists():
        for f in sorted(d.glob("*.yaml")):
            data = yaml.safe_load(f.read_text()) or {}
            if data.get("products"):
                vendors.append({"vendor": data.get("vendor", f.stem), "products": data["products"]})
    return {"vendors": vendors}


def all_products() -> list[dict]:
    return [p for v in load_sourcebook()["vendors"] for p in v["products"]]


def load_ladders() -> dict:
    """The company's preference ladders (sourcebook/ladders.yaml): per flooring-type, per
    support category, the ordered Sourcebook keys the company actually runs — first key is
    the default, the rest are the choose-one alternates ahead of catalog fill.
    Missing file → empty (feature absent, never an error)."""
    f = _sourcebook_dir() / "ladders.yaml"
    if not f.exists():
        return {"version": 0, "ladders": []}
    data = yaml.safe_load(f.read_text()) or {}
    return {"version": data.get("version", 0), "ladders": data.get("ladders", [])}
