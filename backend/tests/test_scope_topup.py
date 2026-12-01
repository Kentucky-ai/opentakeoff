"""Per-tag scope top-up: a PARTIAL extracted scope list no longer hides what it
skipped — room-placed tags that affirmatively read as the flooring trade
(flooring / base / transition / wall tile) are minted; everything else on the schedule
(paint, casework, ceiling grid, wall protection…) is NEVER auto-scoped and stays one
click away in the canvas's add-condition picker."""
from modules.estimator_guide import pipeline as P
from modules.estimator_guide.model import FlooringType, ScopeStatus

_PDFS = [{"name": "a.pdf", "kind": "plan", "sha256": "x"}]


def _raw(rooms, scope_items, schedule=None, products=None):
    return {
        "rooms": rooms,
        "products": products or [],
        "scope_items": scope_items,
        "finish_schedule": schedule or [],
    }


def _assemble(raw):
    return P.assemble(raw, "p", "P", _PDFS)


def test_partial_scope_tops_up_flooring_and_leaves_other_trades():
    # The Oakwood shape: extraction enumerated LVT-1 only; rooms also carry porcelain
    # wall tile (ours), a ceiling tile whose prefix LIES (CT → carpet_tile), a casework
    # laminate, and a tag nothing can classify.
    m = _assemble(_raw(
        rooms=[{"number": "101", "name": "Toilet",
                "finish_tags": ["LVT-1", "PTW-1", "CT-1", "PL-1", "ZZ-9"]}],
        scope_items=[{"finish_tag": "LVT-1", "flooring_type": "lvt"}],
        schedule=[
            {"tag": "PTW-1", "type": "tile", "description": "Porcelain Wall Tile 12x24"},
            {"tag": "CT-1", "type": "other", "description": "Acoustical Ceiling Tile 2x2"},
            {"tag": "PL-1", "type": "other", "description": "Plastic Laminate Casework"},
        ],
    ))
    tags = {s.finish_tag for s in m.scope_items}
    assert "PTW-1" in tags                       # topped up — porcelain wall tile is ours
    assert "CT-1" not in tags                    # ceiling tile: prefix lies, text tells
    assert "PL-1" not in tags                    # casework — never flooring scope
    assert "ZZ-9" not in tags                    # unclassifiable — adoption, not scope
    ptw = next(s for s in m.scope_items if s.finish_tag == "PTW-1")
    assert ptw.flooring_type == FlooringType.porcelain
    assert ptw.room_ids and ptw.measure.source == "derived"
    notes = " ".join(m.parse_meta.notes)
    assert "PTW-1" in notes and "adoption" in notes


def test_topup_respects_norm_tag_identity():
    # `PTW1` extracted and `PTW-1` on the plan are the SAME finish — no duplicate scope.
    m = _assemble(_raw(
        rooms=[{"number": "101", "name": "A", "finish_tags": ["PTW-1"]}],
        scope_items=[{"finish_tag": "PTW1", "flooring_type": "porcelain"}],
    ))
    assert sum(1 for s in m.scope_items if s.finish_tag.replace("-", "") == "PTW1") == 1


def test_description_speaks_when_tag_says_nothing():
    # "CWB1" means nothing to the prefix ladder; the printed description says base.
    m = _assemble(_raw(
        rooms=[{"number": "101", "name": "A", "finish_tags": ["LVT-1", "CWB1"]}],
        scope_items=[{"finish_tag": "LVT-1", "flooring_type": "lvt"}],
        schedule=[{"tag": "CWB1", "type": "other",
                   "description": 'Contour Wall Base - 5.25" High'}],
    ))
    cwb = next((s for s in m.scope_items if s.finish_tag == "CWB1"), None)
    assert cwb is not None and cwb.flooring_type == FlooringType.base


def test_flooring_generic_category_mints_as_unknown():
    # A row the schedule itself calls "resilient" is OUR TRADE even though nothing can
    # pick between LVT and heat-weld sheet — scope it type-unknown so the
    # Finish-not-specified RFI fires (flags, never holds).
    m = _assemble(_raw(
        rooms=[{"number": "101", "name": "A", "finish_tags": ["LVT-1", "F-2"]}],
        scope_items=[{"finish_tag": "LVT-1", "flooring_type": "lvt"}],
        schedule=[{"tag": "F-2", "type": "resilient", "description": "Resilient Flooring"}],
    ))
    f2 = next((s for s in m.scope_items if s.finish_tag == "F-2"), None)
    assert f2 is not None and f2.flooring_type == FlooringType.unknown
    assert f2.status == ScopeStatus.missing      # no product backs it — gap stays visible


def test_empty_extraction_rescue_unchanged():
    # Total miss: room tags still mint, unknown types included (a DD set's
    # unspecified finishes must still produce scope + RFIs). No longer
    # unconditional: a tag whose TEXT reads as another trade is left out —
    # pinned in test_other_trades.test_total_rescue_never_mints_another_trade.
    m = _assemble(_raw(
        rooms=[{"number": "101", "name": "A", "finish_tags": ["LVT-1", "ZZ-9"]}],
        scope_items=[],
    ))
    tags = {s.finish_tag for s in m.scope_items}
    assert tags == {"LVT-1", "ZZ-9"}
    zz = next(s for s in m.scope_items if s.finish_tag == "ZZ-9")
    assert zz.flooring_type == FlooringType.unknown


def test_other_trade_keywords_excluded_everywhere():
    # The extended exclusion vocabulary: schedule passengers never classify as ours.
    for text in ("Plastic Laminate Casework", "Corner Guard - Stainless",
                 "Roller Shade, Manual", "Hollow Metal Frame, Painted",
                 "Solid Surface Countertop", "Vinyl Wallcovering Type II"):
        assert P._trade_flooring_type("XX-1", "other", text) is None, text
    # …and flooring text still classifies even when it shares a word with them:
    # "vinyl" appears in excluded "vinyl wallcovering" above, but vinyl BASE is ours.
    assert P._trade_flooring_type("XX-2", "", "Vinyl Base 4in") == FlooringType.base


def test_family_tag_prefix_relation_goes_to_adoption_not_scope():
    # "LVT" on a plan while "LVT-1" is scoped = possibly the same finish → the canvas's
    # candidate-offer case, never an auto-minted doppelganger. Numbered tags are exempt:
    # CPT-10 is a DIFFERENT finish from CPT-1 and must never be held back by the rule.
    m = _assemble(_raw(
        rooms=[{"number": "101", "name": "A", "finish_tags": ["LVT", "CPT-10"]}],
        scope_items=[{"finish_tag": "LVT-1", "flooring_type": "lvt"},
                     {"finish_tag": "CPT-1", "flooring_type": "carpet_tile"}],
    ))
    tags = {s.finish_tag for s in m.scope_items}
    assert "LVT" not in tags
    assert "CPT-10" in tags
    notes = " ".join(m.parse_meta.notes)
    assert "LVT" in notes and "adoption" in notes
