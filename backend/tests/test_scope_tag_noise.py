"""The Scope tab's noise classes — Kilwins, 2026-08-18.

Three defects put 24 rows in a 13-row schedule, 9 of them garbage:

  1. a tag field answered with a bare STRING was iterated character by character,
     so "WC-3" became four finish tags (`W`, `C`, `-`, `3`) on every room;
  2. the bare-tag prefix test threw out WC-3 — Daltile 0100 3x6 subway TILE, our
     scope — because "WC" reads as wall covering, without ever looking at the
     schedule row that says category `tile`;
  3. supporting materials named by ROLE ("GROUT", "MEMBRANE") and reviewer-rejected
     duplicate rows (GPT-1, a second read of SPT-1) each claimed a row of their own.
"""
from types import SimpleNamespace

from modules.estimator_guide import trade
from modules.estimator_guide.engines import crossref
from modules.estimator_guide.extract_merge import (
    as_tag_list, merge_extractions, repair_tag_list,
)


# ---------------------------------------------------------------- 1. characters
def test_a_bare_string_tag_field_is_one_tag_not_four_characters():
    assert as_tag_list("WC-3") == ["WC-3"]
    assert as_tag_list(["SPT-1", "RB-1"]) == ["SPT-1", "RB-1"]
    assert as_tag_list(None) == []
    assert as_tag_list(["  RB-1  ", "RB-1", ""]) == ["RB-1"]


def test_the_union_merge_never_shatters_a_string_leg():
    """The exact Kilwins shape: one backend answered with a string, the other a list."""
    a = {"rooms": [{"number": "101", "name": "SALES", "finish_floor": "SPT-1"}]}
    b = {"rooms": [{"number": "101", "name": "SALES", "finish_floor": ["SPT-1"]}]}
    room = merge_extractions(a, b)["rooms"][0]
    assert room["finish_floor"] == ["SPT-1"]


def test_an_already_exploded_legacy_list_is_repaired():
    assert repair_tag_list(["S", "P", "T", "-", "1", "SPT-1"]) == ["SPT-1"]
    assert repair_tag_list(["R", "B", "-", "1", "RB-1"]) == ["RB-1"]


def test_wreckage_is_repaired_even_after_a_fragment_was_filtered_out():
    """Kilwins as it actually sits: the "P" fragment was already dropped by the
    paint-prefix rule, so the run no longer spells its own tag exactly."""
    assert repair_tag_list(["S", "T", "-", "1", "SPT-1"]) == ["SPT-1"]


def test_several_shattered_tags_in_one_run_all_go():
    """Kilwins room 101 finish_tags verbatim — two real tags and nine fragments."""
    assert repair_tag_list(
        ["SPT-1", "RB-1", "S", "T", "-", "1", "R", "B", "W", "C", "3"]
    ) == ["SPT-1", "RB-1"]


def test_a_field_that_is_nothing_but_wreckage_is_rejoined():
    """finish_wall: "WC-3" iterated in full — the run IS the tag, so put it back."""
    assert repair_tag_list(["W", "C", "-", "3"]) == ["WC-3"]


def test_repair_keeps_a_genuinely_single_character_tag():
    """"T" (transition) standing on its own is a real tag — only fragments that
    SPELL another entry in the same list are dropped."""
    assert repair_tag_list(["T", "SPT-1"]) == ["T", "SPT-1"]
    assert repair_tag_list(["SPT-1", "RB-1"]) == ["SPT-1", "RB-1"]


# ------------------------------------------------------- 2. WC-3 is our tile
def test_a_schedule_row_categorized_tile_outranks_the_wall_covering_prefix():
    rows = [{"tag": "WC-3", "type": "tile",
             "description": "Subway Tile", "manufacturer": "Daltile",
             "product": "DALTILE 0100 / WHITE / SEMIGLOSS / 3\" X 6\""},
            {"tag": "WC-2", "type": "wall-covering",
             "description": "Vinyl Wall Covering", "manufacturer": "Kilwins",
             "product": "998281"}]
    ours = trade.affirmed_ours(rows)
    assert "WC-3" in ours          # tile — ours, whatever the prefix says
    assert "WC-2" not in ours      # actual wall covering — still another trade


def test_affirmed_ours_reads_model_rows_too():
    row = SimpleNamespace(tag="WC-3", type="tile", description="Subway Tile",
                          product="", manufacturer="Daltile", scope="")
    assert trade.affirmed_ours([row]) == {"WC-3"}


# ------------------------------------------- 3. pseudo-tags and rejected rows
def _model(*, schedule=(), rooms=(), scope=(), products=()):
    return SimpleNamespace(finish_schedule=list(schedule), rooms=list(rooms),
                           scope_items=list(scope), products=list(products))


def _sched(tag, **kw):
    base = dict(tag=tag, type="tile", description="", manufacturer="", product="",
                color="", size="", location="", remarks="", source_sheet="",
                source_page=None, id=f"FS-{tag}", needs_review=False,
                review_reasons=[], confidence="high", scope="")
    base.update(kw)
    return SimpleNamespace(**base)


def test_a_role_named_supporting_material_does_not_claim_a_schedule_row():
    prods = [SimpleNamespace(id="P1", finish_tag="GROUT", name="", manufacturer="TEC",
                             role="", owner_furnished=False),
             SimpleNamespace(id="P2", finish_tag="MEMBRANE", name="", manufacturer="TEC",
                             role="", owner_furnished=False),
             SimpleNamespace(id="P3", finish_tag="SPT-1", name="Hex mosaic",
                             manufacturer="Home Depot", role="finish", owner_furnished=False)]
    out = crossref.build_cross_reference(
        _model(schedule=[_sched("SPT-1")], products=prods))
    assert {t["tag"] for t in out["tags"]} == {"SPT-1"}


def test_a_reviewer_rejected_duplicate_stops_reading_as_missing_scope():
    out = crossref.build_cross_reference(
        _model(schedule=[_sched("SPT-1"), _sched("GPT-1", confidence="rejected")]))
    tags = {t["tag"]: t for t in out["tags"]}
    assert "GPT-1" not in tags
    assert tags["SPT-1"]["status"] == "scheduled_not_scoped"


def test_a_rejected_row_someone_is_actually_bidding_stays_visible():
    """The Oakwood limit: never hide a finish that is measurable/in the bid."""
    room = SimpleNamespace(id="R1", number="101", name="SALES", area_sf=100.0,
                           finish_tags=["GPT-1"])
    out = crossref.build_cross_reference(
        _model(schedule=[_sched("GPT-1", confidence="rejected")], rooms=[room]))
    assert "GPT-1" in {t["tag"] for t in out["tags"]}


def test_a_stray_removed_from_the_bid_stops_reading_as_a_gap():
    """SB Holding's unit-price strays (BPT-1, LVT-1) carry a schedule row of their
    own, so they stayed chipped amber "Not in takeoff" — reading as missing scope the
    estimator had already answered by removing them. The row is kept (it IS a line on
    a real document) and grades `removed`, which the UI mutes and folds."""
    gone = SimpleNamespace(id="SI1", finish_tag="BPT-1", room_ids=[], excluded=True,
                           flooring_type=None, measure=SimpleNamespace(area_sf=None))
    out = crossref.build_cross_reference(
        _model(schedule=[_sched("SPT-1"), _sched("BPT-1")], scope=[gone]))
    tags = {t["tag"]: t for t in out["tags"]}
    assert tags["BPT-1"]["status"] == "removed"
    assert tags["SPT-1"]["status"] == "scheduled_not_scoped"


def test_but_a_removed_tag_still_placed_in_rooms_still_reads_as_a_gap():
    """The Oakwood limit again — room placement means measurable, so it is a real gap."""
    gone = SimpleNamespace(id="SI1", finish_tag="BPT-1", room_ids=[], excluded=True,
                           flooring_type=None, measure=SimpleNamespace(area_sf=None))
    room = SimpleNamespace(id="R1", number="101", name="SALES", area_sf=100.0,
                           finish_tags=["BPT-1"])
    out = crossref.build_cross_reference(
        _model(schedule=[_sched("BPT-1")], scope=[gone], rooms=[room]))
    (t,) = out["tags"]
    assert t["tag"] == "BPT-1" and t["status"] == "scheduled_not_scoped"
