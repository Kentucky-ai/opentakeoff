"""Fixes for help-desk feedback bugs:
  1. tile finish misrouted to the sundries vendor (grout in the name)
  2. WOC / generic TILE flagged "finish not specified" (tag → unknown → false RFI)
"""
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import rfq
from modules.estimator_guide.engines import spec_gaps
from modules.estimator_guide.model import FlooringType, ScopeItem


# ── tags: WOC = walk-off carpet, generic TILE = floor tile (not "unknown") ──────
def test_tag_map_recognizes_woc_and_generic_tile():
    f = pipeline._flooring_from_tag
    assert f("WOC-1") == FlooringType.carpet_tile      # walk-off carpet, in scope
    assert f("TILE") == FlooringType.ceramic           # generic tile = floor tile
    assert f("TILE-3") == FlooringType.ceramic
    assert f("CARPET-1") == FlooringType.carpet_tile
    # unchanged: still 'other'/'unknown' where appropriate
    assert f("WO-1") == FlooringType.other
    assert f("ZZ-9") == FlooringType.unknown


def test_specified_tile_not_flagged_unspecified():
    # A floor tile with a real flooring_type must NOT read as an unspecified gap.
    si = ScopeItem(id="s1", finish_tag="TILE", flooring_type=FlooringType.ceramic)
    assert spec_gaps.is_unspecified(si, ["SLC Urbanist Porcelain Tile"]) is False
    woc = ScopeItem(id="s2", finish_tag="WOC-1", flooring_type=FlooringType.carpet_tile)
    assert spec_gaps.is_unspecified(woc, ["Walk-off carpet"]) is False
    # a genuinely unknown finish still flags
    gap = ScopeItem(id="s3", finish_tag="FLR", flooring_type=FlooringType.unknown)
    assert spec_gaps.is_unspecified(gap, []) is True


# ── RFQ routing: a finish is never a sundry ───────────────────────────────────
def test_finish_with_grout_in_name_is_not_a_sundry():
    # "Porcelain Tile, Charcoal Grout" must NOT route to the sundries vendor (it is a finish).
    assert rfq._is_sundry("finish", "SLC Urbanist 12x24 Porcelain Tile, Charcoal Grout") is False
    assert rfq._is_sundry("base", "Roppe rubber base") is False
    # real sundries still route to the sundries vendor
    assert rfq._is_sundry("adhesive", "Mapei tile adhesive") is True
    assert rfq._is_sundry("", "Ardex self-leveler") is True


