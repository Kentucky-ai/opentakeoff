"""Two parse defects found on a live apartment project.

The project had 185 rooms parsed with names, numbers and finish tags — and the in-app assistant
reported it could see no usable scope. Both causes were in `assemble`:

  1. Five scope items arrived from the extraction with an EMPTY finish_tag. Their id is
     `_cid("SI", "")` — the sha1 of the empty string — so they all collided and got suffixed
     `-2 -3 -4 -5`. An untagged scope item cannot reconcile to a condition, cannot be named on a
     bid sheet, and cannot price. Worse: their mere presence BLOCKED the deterministic
     finish-schedule derivation below them, which only ran `if not model.scope_items`. So a
     project with a fully parsed room roster produced five nameless shells and nothing else.

  2. The finish schedule's SHEETVINYL row carried `type: "resilient"`, and the alias table mapped
     resilient → lvt. Sheet vinyl typed as LVT prices 40 bathrooms of heat-weld sheet at LVT
     labor — a wrong bid that looks completely normal on the sheet.

The rule now: an untagged scope item is dropped (and said so in `parse_meta.notes`), and a
GENERIC family word never beats the finish TAG.
"""
import pytest

from modules.estimator_guide import pipeline
from modules.estimator_guide.model import FlooringType


# ── defect 2: a family word must not out-vote the tag ────────────────────────

@pytest.mark.parametrize("tag,expect", [
    ("SHEETVINYL", FlooringType.sheet_vinyl),          # the live row — was lvt
    ("SHEET VINYL", FlooringType.sheet_vinyl),
    ("LAMINATEFLOORINGTRANSITION", FlooringType.transition),   # trim, not a field finish
    ("BROADLOOM", FlooringType.carpet),
    ("WALKOFFCARPET", FlooringType.carpet_tile),
    ("VINYLCOMPOSITIONTILE", FlooringType.vct),
    ("PORCELAINTILE", FlooringType.porcelain),
    ("COVEBASE", FlooringType.base),
])
def test_spelled_out_tags_type_correctly(tag, expect):
    """The prefix regex takes ALL leading capitals, so a spelled-out tag looked up as one token,
    missed, and read `unknown` — which is how the schedule's type field got the last word."""
    assert pipeline._flooring_from_tag(tag) is expect


@pytest.mark.parametrize("tag", ["SV-1", "CPT-1", "LVT-3", "WT-2", "RB-1", "PC-1", "VCT-2", "EP-1"])
def test_coded_tags_are_untouched(tag):
    """Keyword matching runs ONLY after the exact-prefix lookup misses, so every coded tag
    behaves exactly as before."""
    assert pipeline._flooring_from_tag(tag) is not FlooringType.unknown


def test_a_generic_family_word_never_beats_the_tag():
    assert pipeline._flooring_type("resilient", "SHEETVINYL") is FlooringType.sheet_vinyl
    assert pipeline._flooring_type("resilient", "SV-1") is FlooringType.sheet_vinyl
    assert pipeline._flooring_type("flooring", "CPT-1") is FlooringType.carpet_tile
    assert pipeline._flooring_type("material", "WT-1") is FlooringType.ceramic
    # a SPECIFIC type still wins — the tag is the fallback, not the override
    assert pipeline._flooring_type("sheet vinyl", "LVT-1") is FlooringType.sheet_vinyl
    assert pipeline._flooring_type("carpet tile", "CPT-1") is FlooringType.carpet_tile
    # and a tag that says nothing leaves the old alias behaviour alone
    assert pipeline._flooring_type("resilient", "ZZ-9") is FlooringType.lvt
    assert pipeline._flooring_type("resilient", "") is FlooringType.lvt


def test_sealed_concrete_stays_other_and_the_tag_still_wins():
    """`other` is a real answer here, not a shrug: the enum has no sealed_concrete, and
    typing it as the nearest member (polished_concrete) would misdescribe the scope."""
    assert pipeline._flooring_from_tag("SEALEDCONCRETE") is FlooringType.other
    assert pipeline._flooring_type("resilient", "SEALEDCONCRETE") is FlooringType.other
    assert pipeline._flooring_type("other", "SEALEDCONCRETE") is FlooringType.other


# ── defect 1: an untagged scope item is not a scope item ──────────────────────

def _raw(scope_items):
    """The extraction shape `assemble` consumes — a finish schedule and a room roster with tags,
    which is what the project actually had."""
    return {
        "general": {},
        "finish_schedule": [
            {"tag": "LVT", "type": "resilient", "description": "Luxury Vinyl Tile"},
            {"tag": "CARPET", "type": "carpet", "description": "Carpet"},
            {"tag": "SHEETVINYL", "type": "resilient", "description": "Sheet Vinyl"},
        ],
        "rooms": [
            {"number": "101", "name": "LOBBY", "finish_tags": ["LVT"]},
            {"number": "102", "name": "OFFICE", "finish_tags": ["CARPET"]},
            {"number": "103", "name": "BATH", "finish_tags": ["SHEETVINYL"]},
            {"number": "104", "name": "BATH", "finish_tags": ["SHEETVINYL"]},
        ],
        "scope_items": scope_items,
    }


def _assemble(raw):
    return pipeline.assemble(raw, "p1", "Sample Apartments", [])


def test_untagged_scope_items_are_dropped_and_the_schedule_derivation_runs():
    """The live shape exactly: extraction rows with a flooring type but no tag."""
    m = _assemble(_raw([
        {"finish_tag": "", "flooring_type": "resilient"},
        {"finish_tag": "", "flooring_type": "carpet"},
        {"finish_tag": "", "flooring_type": "resilient"},
    ]))
    tags = {si.finish_tag for si in m.scope_items}
    assert "" not in tags, "a nameless scope item cannot reconcile, be named, or price"
    assert tags == {"LVT", "CARPET", "SHEETVINYL"}, tags
    # ids are distinct and content-stable — not five collisions of sha1("")
    ids = [si.id for si in m.scope_items]
    assert len(set(ids)) == len(ids)
    assert not any(i.startswith("SI-da39a3ee5e") for i in ids), "sha1('') means the tag was empty"
    # the derived items are room-linked, which is what makes them usable
    by_tag = {si.finish_tag: si for si in m.scope_items}
    assert len(by_tag["SHEETVINYL"].room_ids) == 2
    # and each one is typed off its TAG, so sheet vinyl is sheet vinyl
    assert by_tag["SHEETVINYL"].flooring_type is FlooringType.sheet_vinyl
    assert by_tag["CARPET"].flooring_type is FlooringType.carpet_tile
    # never silent
    assert any("no finish tag" in n for n in m.parse_meta.notes), m.parse_meta.notes


def test_a_tagged_scope_item_still_wins_over_the_derivation():
    """The extraction's own rows are preferred when they are usable — the per-tag top-up
    adds what the extraction MISSED, it never replaces what it found. And a
    bare family tag ("LVT" while "LVT-1" is scoped) is the canvas's candidate-offer case:
    left for adoption, never minted as a second scope item."""
    m = _assemble(_raw([{"finish_tag": "LVT-1", "flooring_type": "resilient", "area_sf": 900,
                         "room_numbers": ["101"]}]))
    lvt1 = next(si for si in m.scope_items if si.finish_tag == "LVT-1")
    assert lvt1.measure.area_sf == 900                      # the extracted row, untouched
    assert lvt1.flooring_type is FlooringType.lvt
    tags = {si.finish_tag for si in m.scope_items}
    assert "LVT" not in tags, "prefix relation → adoption, not a doppelganger scope item"
    assert {"CARPET", "SHEETVINYL"} <= tags                 # room-placed flooring topped up
    assert not any("no finish tag" in n for n in m.parse_meta.notes)


def test_a_mix_keeps_the_tagged_rows_and_drops_the_rest():
    m = _assemble(_raw([
        {"finish_tag": "SHEETVINYL", "flooring_type": "resilient", "area_sf": 400},
        {"finish_tag": "", "flooring_type": "carpet"},
        {"finish_tag": "   ", "flooring_type": "resilient"},
    ]))
    sv = next(si for si in m.scope_items if si.finish_tag == "SHEETVINYL")
    assert sv.flooring_type is FlooringType.sheet_vinyl, "not lvt"
    assert sv.measure.area_sf == 400                        # the extracted row survived
    assert sum(1 for si in m.scope_items if si.finish_tag == "SHEETVINYL") == 1  # no dupe
    assert any("2 extracted scope item" in n for n in m.parse_meta.notes), m.parse_meta.notes


def test_a_tag_under_an_alternate_key_is_recovered_not_dropped():
    """The extraction has been seen emitting `tag` instead of `finish_tag`; recover rather than
    drop, since the row is otherwise complete."""
    m = _assemble(_raw([{"tag": "CPT-1", "flooring_type": "carpet", "area_sf": 250}]))
    cpt = next(si for si in m.scope_items if si.finish_tag == "CPT-1")
    assert cpt.measure.area_sf == 250
