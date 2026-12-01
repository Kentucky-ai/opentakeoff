"""One scope item per finish-tag IDENTITY at assemble time.

The extraction routinely names the same tag twice — plan legend + spec book — and a
shared multi-tenant spec book multiplies it. Before this, the second mention minted a
suffixed "SI-…-2" twin and the Scope tab showed duplicate rows.
Rooms merge onto the first row; blank fields fill; nothing is summed.
"""
from modules.estimator_guide import pipeline as P
from modules.estimator_guide.model import FlooringType

_PDFS = [{"name": "a.pdf", "kind": "plan", "sha256": "x"}]


def _raw(scope_items):
    return {
        "rooms": [
            {"number": "101", "name": "Office", "finish_tags": ["LVT-1"]},
            {"number": "102", "name": "Lobby", "finish_tags": ["LVT-1"]},
        ],
        "scope_items": scope_items,
    }


def test_same_tag_twice_merges_instead_of_minting_a_twin():
    m = P.assemble(_raw([
        {"finish_tag": "LVT-1", "flooring_type": "lvt", "room_numbers": ["101"]},
        {"finish_tag": "LVT-1", "flooring_type": "lvt", "room_numbers": ["102"]},
    ]), "p", "P", _PDFS)
    lvt = [s for s in m.scope_items if s.finish_tag == "LVT-1"]
    assert len(lvt) == 1
    assert not lvt[0].id.endswith("-2")
    assert len(lvt[0].room_ids) == 2          # rooms merged, not dropped


def test_tag_identity_not_spelling():
    m = P.assemble(_raw([
        {"finish_tag": "LVT-1", "flooring_type": "lvt"},
        {"finish_tag": "lvt 1", "flooring_type": "lvt"},
    ]), "p", "P", _PDFS)
    assert len([s for s in m.scope_items if s.finish_tag.upper().startswith("LVT")]) == 1


def test_later_mention_fills_an_unknown_type_but_never_overwrites():
    m = P.assemble(_raw([
        {"finish_tag": "XQ-1", "flooring_type": ""},
        {"finish_tag": "XQ-1", "flooring_type": "porcelain"},
    ]), "p", "P", _PDFS)
    (si,) = [s for s in m.scope_items if s.finish_tag == "XQ-1"]
    assert si.flooring_type == FlooringType.porcelain
