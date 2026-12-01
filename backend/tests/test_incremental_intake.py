"""Phase 4 — incremental & multi-modal evidence intake.

A new document/recording folds into the existing facts instead of re-extracting
everything. The invariants: merging is order-independent and equals a single-shot
parse of both docs (incremental == batch); pre-existing entities keep their
content-stable ids (so decisions still bind) while new entities appear; and a
structured site-walk finding materializes an RFI idempotently. No Claude.
"""
from modules.estimator_guide import pipeline as P
from modules.estimator_guide.model import rfi_id

_PDFS = [{"name": "a.pdf", "kind": "plan", "sha256": "x"}]


def _doc_a():
    return {
        "rooms": [{"number": "101", "name": "Office", "finish_tags": ["LVT-1"]}],
        "products": [{"role": "finish", "tag": "LVT-1", "name": "Mohawk LVT", "manufacturer": "Mohawk"}],
        "scope_items": [{"finish_tag": "LVT-1", "room_numbers": ["101"]}],
    }


def _doc_b_addendum():
    return {
        "rooms": [{"number": "200", "name": "Corridor", "finish_tags": ["VCT-1"]}],
        "products": [{"role": "finish", "tag": "VCT-1", "name": "Armstrong VCT", "manufacturer": "Armstrong"}],
        "scope_items": [{"finish_tag": "VCT-1", "room_numbers": ["200"]}],
    }


# ── incremental == batch ─────────────────────────────────────────────────────
def test_merge_is_order_independent_and_equals_batch():
    ab = P._merge_raw([_doc_a(), _doc_b_addendum()])
    ba = P._merge_raw([_doc_b_addendum(), _doc_a()])
    # same entities regardless of arrival order (compare by the stable keys)
    assert {r["number"] for r in ab["rooms"]} == {r["number"] for r in ba["rooms"]} == {"101", "200"}

    # assembling the merged raw == assembling a single doc that contained both
    single = {k: _doc_a().get(k, []) + _doc_b_addendum().get(k, []) for k in ("rooms", "products", "scope_items")}
    m_inc = P.assemble(ab, "p", "P", _PDFS)
    m_batch = P.assemble(single, "p", "P", _PDFS)
    assert {s.id for s in m_inc.scope_items} == {s.id for s in m_batch.scope_items}
    assert {r.id for r in m_inc.rooms} == {r.id for r in m_batch.rooms}


def test_addendum_keeps_prior_ids_and_decisions_still_bind():
    # parse A, then fold in B; the LVT scope keeps its id, so a decision on it still binds
    base = P.assemble(_doc_a(), "p", "P", _PDFS)
    lvt_id = next(s.id for s in base.scope_items if s.finish_tag == "LVT-1")

    merged = P._merge_raw([_doc_a(), _doc_b_addendum()])
    after = P.assemble(merged, "p", "P", _PDFS)
    assert lvt_id == P._cid("SI", "LVT-1")
    assert lvt_id in {s.id for s in after.scope_items}             # unchanged id survives
    assert P._cid("SI", "VCT-1") in {s.id for s in after.scope_items}  # new entity appears

    # a reviewed decision recorded against the LVT scope still applies post-ingest
    P._apply_decisions(after, [{"ts": "1", "target": "scope_item", "id": lvt_id,
                                "fields": {"reviewed": True}}])
    assert next(s for s in after.scope_items if s.id == lvt_id).reviewed


# ── structured site-walk facts fold in with no Claude ────────────────────────
def test_site_walk_fact_fragment_merges():
    base_raw = _doc_a()
    fragment = {"rooms": [{"number": "300", "name": "Stair", "finish_tags": ["RB-1"]}],
                "scope_items": [{"finish_tag": "RB-1", "room_numbers": ["300"]}]}
    merged = P._merge_raw([base_raw, fragment])
    m = P.assemble(merged, "p", "P", _PDFS)
    assert P._cid("R", "300") in {r.id for r in m.rooms}
    assert P._cid("SI", "RB-1") in {s.id for s in m.scope_items}


# ── a site-walk finding (decision) materializes an RFI, idempotently ─────────
def test_site_walk_finding_is_idempotent():
    m = P.assemble(_doc_a(), "p", "P", _PDFS)
    title = "Cracked slab observed at corridor"
    finding = {"ts": "1", "target": "site_walk_finding", "id": rfi_id(title),
               "fields": {"title": title, "rationale": "photo on walk", "source": "site_walk"}}
    # apply twice (a re-post / a reparse-replay) → exactly one RFI
    P._apply_decisions(m, [finding, finding])
    matches = [r for r in m.rfis if r.id == rfi_id(title)]
    assert len(matches) == 1 and matches[0].source == "site_walk"
