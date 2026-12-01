"""Tile base: LF ↔ SF, and the consumables that were priced off magic numbers.

Grout and thinset for TILE BASE cannot be figured from LF alone — they follow the base's
face SF and the JOINT the piece size produces. A flat per-LF coverage (200 LF/bag grout,
90 LF/bag mortar) is independent of every variable that decides the answer.

What these tests pin:
  • the base grout rate IS the field-tile formula fed the base PIECE (H × W), divided by
    face SF per LF — no second formula, and it anchors on the same TDS the field rate does;
  • piece WIDTH is the input that moves money, and for field-cut base it is the parent
    tile dimension that was NOT ripped;
  • an unfigurable line returns 0.0 so callers flag, never a coverage of 0 that silently
    zeroes the buy;
  • sealant yield derives from the bead, closing a Sourcebook gap that had no vendor rate;
  • a base-only condition's area_sf is None (not 0.0), so area-basis rows flag instead of
    ordering zero bags.
"""
from __future__ import annotations

import math

import pytest

from modules.estimator_guide.sourcebook import (
    base_grout_coverage_lf_per_bag,
    base_field_tile_coverage_lf_per_sf,
    base_sealant_lf,
    grout_coverage_sf_per_bag,
    mortar_coverage_lf_per_bag,
    rip_yield,
    schluter_profile_height_in,
    sealant_coverage_lf_per_tube,
    SCHLUTER_STICK_LF,
)

SIX_IN = 0.5    # a 6" base is 0.5 ft tall — and 0.5 SF of face per LF of run
FOUR_IN = 1 / 3


# ── the identity that makes this the field formula, not a new one ─────────────

def test_base_grout_is_the_field_formula_fed_the_base_piece():
    """A single course grouted at the floor line has joint density 1/W + 1/H, which IS
    (H+W)/(H·W) — the field term for a tile of H × W. So feeding the piece to the field
    formula and dividing by face SF per LF must equal the base helper exactly."""
    for h_ft, w_in in ((SIX_IN, 6), (SIX_IN, 24), (FOUR_IN, 12), (0.75, 8)):
        via_field = grout_coverage_sf_per_bag(h_ft * 12, w_in, 0.375, 0.125, 25) / h_ft
        assert base_grout_coverage_lf_per_bag(h_ft, w_in, 0.375, 0.125, 25) == pytest.approx(via_field)


def test_base_grout_known_vectors():
    """25 lb bag, 3/8" thick, 1/8" joint. A 6x6 catalog cove piece is 192 sf/bag of face,
    and a 6" base is 0.5 SF of face per LF → 384 LF/bag. The hardcoded 200 LF/bag it
    replaces was 1.9x conservative here and HALF what a 1/4"-joint mosaic base needs."""
    assert base_grout_coverage_lf_per_bag(SIX_IN, 6, 0.375, 0.125, 25) == pytest.approx(384, rel=0.01)
    assert base_grout_coverage_lf_per_bag(FOUR_IN, 12, 0.375, 0.125, 25) == pytest.approx(576, rel=0.01)
    assert base_grout_coverage_lf_per_bag(SIX_IN, 12, 0.3125, 0.0625, 25) == pytest.approx(1229, rel=0.01)


def test_multi_course_base_is_not_one_tall_piece():
    """A 6" band of 2x2 mosaic is THREE courses. Read as a single 6"x2" piece it misses the
    two interior horizontal joints and understates the grout by a third — so a stated
    piece height switches the density to the chip's own. This is the case where the flat
    200 LF/bag the recipe carried UNDER-buys, not over."""
    as_one_piece = base_grout_coverage_lf_per_bag(SIX_IN, 2, 0.25, 0.25, 25)
    as_courses = base_grout_coverage_lf_per_bag(SIX_IN, 2, 0.25, 0.25, 25, piece_h_in=2)
    assert as_one_piece == pytest.approx(144, rel=0.02)
    assert as_courses == pytest.approx(96, rel=0.02)          # < 200: the recipe under-bought
    assert as_courses < as_one_piece
    # a piece as tall as (or taller than) the base is ONE course — the identity holds
    for ph in (6, 6.0, 8, None):
        assert base_grout_coverage_lf_per_bag(SIX_IN, 6, 0.375, 0.125, 25, piece_h_in=ph) \
            == pytest.approx(384, rel=0.01)
    # ...and a junk piece height falls back to one course rather than zeroing the line
    for bad in (0, -2):
        assert base_grout_coverage_lf_per_bag(SIX_IN, 6, 0.375, 0.125, 25, piece_h_in=bad) \
            == pytest.approx(384, rel=0.01)


def test_piece_width_is_the_input_that_moves_money():
    """6" base ripped from a 12x24 is 6H x 24W. Reading 12 there — the parent's OTHER
    dimension — is a 20% over-order; reading it as a 6x6 catalog piece is 60%."""
    at = lambda w: base_grout_coverage_lf_per_bag(SIX_IN, w, 0.375, 0.125, 25)  # noqa: E731
    assert at(24) == pytest.approx(615, rel=0.01)
    assert at(12) == pytest.approx(512, rel=0.01)
    assert at(6) == pytest.approx(384, rel=0.01)
    assert at(24) / at(12) == pytest.approx(1.2, rel=0.02)


def test_taller_base_needs_more_grout_per_lf():
    """Face SF per LF rises with height, so LF/bag must FALL — monotonic, no inversions."""
    rates = [base_grout_coverage_lf_per_bag(h, 6, 0.375, 0.125, 25)
             for h in (1 / 3, 0.5, 2 / 3, 0.75, 1.0)]
    assert rates == sorted(rates, reverse=True)


def test_unfigurable_base_grout_returns_zero_never_a_bad_rate():
    """0.0 means "flag this line". A coverage of 0 would divide LF by nothing; a coverage
    computed off a defaulted height would price a base nobody specified."""
    assert base_grout_coverage_lf_per_bag(0, 6, 0.375, 0.125, 25) == 0.0
    assert base_grout_coverage_lf_per_bag(-1, 6, 0.375, 0.125, 25) == 0.0
    assert base_grout_coverage_lf_per_bag(None, 6, 0.375, 0.125, 25) == 0.0
    for bad in (0, -1, None):
        assert base_grout_coverage_lf_per_bag(SIX_IN, bad, 0.375, 0.125, 25) == 0.0
        assert base_grout_coverage_lf_per_bag(SIX_IN, 6, bad, 0.125, 25) == 0.0
        assert base_grout_coverage_lf_per_bag(SIX_IN, 6, 0.375, bad, 25) == 0.0
        assert base_grout_coverage_lf_per_bag(SIX_IN, 6, 0.375, 0.125, bad) == 0.0


# ── mortar: the same face-SF divisor, plus an explicit vertical derate ────────

def test_mortar_lf_per_bag_from_a_trowel_rate():
    """A 1/4"x1/4" square notch spreads 75-90 SF/bag. On a 6" base that is 150-180 LF/bag
    flat, against the 90 LF/bag the recipe hardcoded — right only for a 6" base combed
    coarse and heavily buttered, and 2-3x over on 4" base."""
    assert mortar_coverage_lf_per_bag(90, SIX_IN) == pytest.approx(180)
    assert mortar_coverage_lf_per_bag(75, SIX_IN) == pytest.approx(150)
    assert mortar_coverage_lf_per_bag(90, FOUR_IN) == pytest.approx(270)
    # the derate is a knob the estimator sets, never a silent fudge
    assert mortar_coverage_lf_per_bag(90, SIX_IN, 0.65) == pytest.approx(117)
    assert mortar_coverage_lf_per_bag(90, SIX_IN, 1.0) == mortar_coverage_lf_per_bag(90, SIX_IN)


def test_mortar_unfigurable_returns_zero():
    assert mortar_coverage_lf_per_bag(90, 0) == 0.0
    assert mortar_coverage_lf_per_bag(0, SIX_IN) == 0.0
    assert mortar_coverage_lf_per_bag(None, SIX_IN) == 0.0
    # a junk derate falls back to 1.0 rather than zeroing the line
    assert mortar_coverage_lf_per_bag(90, SIX_IN, 0) == pytest.approx(180)
    assert mortar_coverage_lf_per_bag(90, SIX_IN, None) == pytest.approx(180)


# ── sealant: a rate derived from the bead, where no vendor rate existed ───────

def test_sealant_yield_anchors_on_a_published_cartridge_table():
    """ladders.yaml carried both caulk entries as `pending` for want of an LF/tube rate.
    It doesn't need one: a cartridge holds a known volume and a W x D bead consumes
    W x D x 12 in3 per LF. 10.1 oz = 18.2 in3 → 97 LF at 1/8"x1/8", against a published
    ~105 LF for a 10.5 oz tube (18.9 in3). Same shape of derivation as the grout rate."""
    assert sealant_coverage_lf_per_tube(10.1, 0.125) == pytest.approx(97, rel=0.02)
    assert sealant_coverage_lf_per_tube(10.5, 0.125) == pytest.approx(101, rel=0.02)
    assert sealant_coverage_lf_per_tube(10.1, 0.25) == pytest.approx(24.3, rel=0.02)
    assert sealant_coverage_lf_per_tube(20, 0.125) == pytest.approx(193, rel=0.02)
    # depth defaults to the width (a tooled sanitary joint is square), and is overridable
    assert sealant_coverage_lf_per_tube(10.1, 0.25, 0.25) == sealant_coverage_lf_per_tube(10.1, 0.25)
    assert sealant_coverage_lf_per_tube(10.1, 0.25, 0.125) == pytest.approx(
        2 * sealant_coverage_lf_per_tube(10.1, 0.25))


def test_sealant_yield_falls_as_the_bead_widens():
    beads = (0.125, 0.1875, 0.25, 0.375)
    lf = [sealant_coverage_lf_per_tube(10.1, b) for b in beads]
    assert lf == sorted(lf, reverse=True)
    for bad in (0, -1, None):
        assert sealant_coverage_lf_per_tube(bad, 0.125) == 0.0
        assert sealant_coverage_lf_per_tube(10.1, bad) == 0.0


def test_base_sealant_lf_counts_the_corner_beads():
    """Sealant at the floor line and every corner: the floor joint is the whole run; each
    corner is a VERTICAL bead the height of the base — small, and currently zero."""
    assert base_sealant_lf(500, SIX_IN, 40) == pytest.approx(520)
    assert math.ceil(520 / sealant_coverage_lf_per_tube(10.1, 0.125)) == 6
    # no corners stated → just the floor line (never an invented count)
    assert base_sealant_lf(500, SIX_IN) == pytest.approx(500)
    assert base_sealant_lf(500, SIX_IN, 0) == pytest.approx(500)
    # the top edge is OFF by default: it is usually left unsealed, and a metal-capped
    # field-cut base has no top joint at all. On, it adds another full run.
    assert base_sealant_lf(500, SIX_IN, 40, seal_top_edge=True) == pytest.approx(1020)
    # a 4" base's corner beads are shorter — the height is not decoration here
    assert base_sealant_lf(500, FOUR_IN, 40) == pytest.approx(500 + 40 / 3, abs=0.02)


# ── FIELD-CUT base: bought as field tile by the SF, and always capped ─────────
# Tile base comes two ways: field-cut from the floor tile and capped with a metal trim, or
# pre-made bullnose / cove pieces. A field-cut strip has a raw top edge, so it always
# needs a cap profile.

def test_rip_yield_orientation_is_a_spec_call_not_an_optimisation():
    """An 8x48 plank ripped across the 8 scraps 2" off every tile (75%); across the 48 it
    yields 100% but every piece comes out 8" wide with the grain running VERTICAL on the
    wall. rip_yield reports both and never picks — maximising yield can violate the spec."""
    across_8 = rip_yield(8, 48, 6, 8)
    across_48 = rip_yield(8, 48, 6, 48)
    assert across_8["yield_pct"] == 75.0
    assert across_8["strips"] == 1 and across_8["strip_w_in"] == 48
    assert across_48["yield_pct"] == 100.0
    assert across_48["strips"] == 8 and across_48["strip_w_in"] == 8
    # a third more tile for the same run
    assert across_8["sf_per_lf"] / across_48["sf_per_lf"] == pytest.approx(4 / 3, rel=0.01)


def test_rip_yield_strip_width_is_the_dimension_NOT_ripped():
    """This is the input that moves the grout: a 6" strip off a 12x24 is 6H x 24W when you
    rip across the 12, and 6H x 12W across the 24. Same yield, different joint density."""
    assert rip_yield(12, 24, 6, 12)["strip_w_in"] == 24
    assert rip_yield(12, 24, 6, 24)["strip_w_in"] == 12
    assert rip_yield(12, 24, 6, 12)["yield_pct"] == 100.0
    assert rip_yield(12, 24, 6, 24)["yield_pct"] == 100.0
    # and the grout follows the width, not the yield
    at = lambda w: base_grout_coverage_lf_per_bag(SIX_IN, w, 0.375, 0.125, 25)  # noqa: E731
    assert at(24) != pytest.approx(at(12), rel=0.05)


def test_rip_yield_non_modular_tile_always_loses():
    """Sizes that don't divide evenly by the base height scrap the remainder."""
    assert rip_yield(20, 20, 6)["yield_pct"] == 90.0    # 3 strips of 6 = 18", 2" scrap
    assert rip_yield(13, 13, 6)["yield_pct"] == pytest.approx(92.3, abs=0.2)
    assert rip_yield(12, 24, 4)["yield_pct"] == 100.0   # 4 divides 12 exactly
    # a parent that can't yield even one strip is not a source for this base
    assert rip_yield(4, 12, 6) is None
    assert rip_yield(0, 12, 6) is None
    assert rip_yield(12, 12, 0) is None
    # an across_in that isn't one of the two dimensions falls back to the first
    assert rip_yield(12, 24, 6, 99) == rip_yield(12, 24, 6, 12)


def test_field_tile_coverage_puts_the_buy_in_SF_without_a_new_engine_path():
    """A coverage DIVIDES (order = basis ÷ coverage), so expressing the buy as LF of base
    per SF of field tile needs no new code: 100 LF at 2.0 lf/sf orders 50 SF."""
    import math
    cov = base_field_tile_coverage_lf_per_sf(SIX_IN, 100)
    assert cov == pytest.approx(2.0)
    assert math.ceil(100 / cov) == 50                     # face SF of a 6" base over 100 LF
    # the yield lands straight on the buy — 75% yield is a third more tile
    cov75 = base_field_tile_coverage_lf_per_sf(SIX_IN, 75)
    assert cov75 == pytest.approx(1.5)
    assert math.ceil(100 / cov75) == 67
    # shorter base, less tile
    assert base_field_tile_coverage_lf_per_sf(FOUR_IN, 100) == pytest.approx(3.0)
    # unfigurable → 0.0 so the line flags; a junk yield falls back to 100%, never zeroes
    assert base_field_tile_coverage_lf_per_sf(0, 100) == 0.0
    assert base_field_tile_coverage_lf_per_sf(SIX_IN, 0) == pytest.approx(2.0)
    assert base_field_tile_coverage_lf_per_sf(SIX_IN, None) == pytest.approx(2.0)


def test_cap_profile_sizes_to_the_tile_and_asks_when_it_cannot():
    """The profile height is sized to the tile, and the tile thickness is already a grout
    parameter. Pick the smallest stock height NOT under the tile — a shorter profile
    leaves the cut edge proud. Above the tabulated range it asks rather than guessing."""
    assert schluter_profile_height_in(0.375) == pytest.approx(0.375)     # 3/8" tile → 3/8"
    assert schluter_profile_height_in(0.3125) == pytest.approx(0.3125)
    assert schluter_profile_height_in(0.4) == pytest.approx(0.5)         # rounds UP, never down
    assert schluter_profile_height_in(1.5) is None                      # a real spec question
    for bad in (0, -1, None):
        assert schluter_profile_height_in(bad) is None
    # 2.5 m sticks
    import math
    assert SCHLUTER_STICK_LF == pytest.approx(8.202, abs=0.001)
    assert math.ceil(500 / SCHLUTER_STICK_LF) == 61


def test_field_cut_variant_books_the_same_tile_base_labor_as_the_catalog_branch():
    """The two branches are different PURCHASES (field tile by the SF + a cap, vs pre-made
    pieces by the LF) — which the documents supply — but the same install labor. Both
    variants exist, measured off the run, and book one labor label: the bid sheet is a
    fixed catalog of rows."""
    import main
    from modules.estimator_guide.engines import takeoff
    for install in ("tile_field_cut", "tile"):
        comps, _groups, _r, _s = main._recipe_components("base", install=install)
        assert [(c["item"], c["unit"], c["basis"]) for c in comps] == \
            [("Tile Base Labor", "lf", "perimeter_lf")], install
        assert takeoff._LABOR_CLASS_LABEL[("base", install)] == "Tile Base Labor"
