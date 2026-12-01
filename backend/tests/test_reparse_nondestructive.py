"""Phase 3 — non-destructive reparse.

The payoff invariant: a reparse regenerates facts (re-assembles the model from the
documents) but preserves all estimator intent (replays the decision log on top). So
reviewed/excluded flags, RFI resolutions, margins and walkthrough notes survive a
reparse — and a decision whose target the documents no longer contain surfaces as an
orphan instead of vanishing. Exercises the same sequence jobs._run runs. No Claude.
"""
from modules.estimator_guide import pipeline as P
from modules.estimator_guide.engines import spec_gaps as spec_gaps_engine
from modules.estimator_guide.model import RFIStatus, ScopeStatus

_PDFS = [{"name": "a.pdf", "kind": "plan", "sha256": "x"}]


def _raw():
    return {
        "general": {"substrate_type": "concrete"},
        "rooms": [{"number": "101", "name": "Office", "finish_tags": ["LVT-1"]},
                  {"number": "102", "name": "Lobby", "finish_tags": ["VCT-1"]}],
        "products": [{"role": "finish", "tag": "LVT-1", "name": "Mohawk LVT", "manufacturer": "Mohawk"}],
        "scope_items": [{"finish_tag": "LVT-1", "room_numbers": ["101"]},
                        {"finish_tag": "VCT-1", "room_numbers": ["102"]}],
    }


def _reparse(raw, decisions):
    """Mirror jobs._run's structure with the deterministic engines only (risk/
    compliance call Claude and are tested separately): assemble → spec_gaps →
    project decisions (which runs the final takeoff)."""
    m = P.assemble(raw, "p", "P", _PDFS)
    spec_gaps_engine.flag_unspecified_finishes(m)
    P._apply_decisions(m, decisions)
    return m


def test_estimator_intent_survives_a_full_reparse():
    lvt = P._cid("SI", "LVT-1")
    decisions = [
        {"ts": "1", "target": "scope_item", "id": lvt, "fields": {"reviewed": True, "excluded": True}},
        {"ts": "2", "target": "margin", "fields": {"labor_margin_pct": 41, "material_margin_pct": 28}},
        {"ts": "3", "target": "notes", "fields": {"notes": "slab moisture flagged on walk"}},
        {"ts": "4", "target": "walkthrough", "id": "substrate", "fields": {"notes": "RH test pending"}},
    ]
    raw = _raw()
    raw["finish_schedule"] = [{"tag": "MYS-1", "description": "Decorative Something"}]
    rid = next(r.id for r in P.assemble(raw, "p", "P", _PDFS).finish_schedule)
    decisions.append({"ts": "5", "target": "schedule_row_scope", "id": rid,
                      "fields": {"scope": "other_trade"}})
    m = _reparse(raw, decisions)
    si = next(s for s in m.scope_items if s.id == lvt)
    assert si.reviewed and si.excluded                       # review/exclude survived
    assert m.labor_margin_pct == 41 and m.material_margin_pct == 28
    assert m.notes == "slab moisture flagged on walk"
    assert m.walkthrough["substrate"]["notes"] == "RH test pending"
    # the trade verdict re-applied onto the freshly assembled row (no fingerprint)
    assert next(r.scope for r in m.finish_schedule if r.id == rid) == "other_trade"


def test_decided_spec_gap_survives_reparse_and_lifts_guardrail():
    # the spec-gap engine raises a "Finish not specified — VCT-1" Decision (VCT has no product), holding the VCT
    # scope missing (price-TBD). Deciding it must survive a reparse and lift the hold. It is never an RFI on its own.
    base = _reparse(_raw(), [])
    assert not base.rfis
    gap = next((q for q in base.questions if "VCT-1" in q.title), None)
    assert gap is not None and any(s.finish_tag == "VCT-1" and s.status == ScopeStatus.missing
                                   for s in base.scope_items)

    decisions = [{"ts": "1", "target": "question_answer", "id": gap.id,
                  "fields": {"choice": "A", "by": "me", "at": "t"}}]
    m = _reparse(_raw(), decisions)
    q = next(x for x in m.questions if x.id == gap.id)       # re-bound by title-hash id
    assert q.status == "decided" and q.choice == "A"
    assert next(s for s in m.scope_items if s.finish_tag == "VCT-1").status == ScopeStatus.present


def test_dropped_scope_decision_becomes_an_orphan():
    # the documents change: VCT-1 is gone in the new raw. A decision on it can't bind.
    raw2 = _raw()
    raw2["rooms"] = [r for r in raw2["rooms"] if r["number"] != "102"]
    raw2["scope_items"] = [s for s in raw2["scope_items"] if s["finish_tag"] != "VCT-1"]
    decisions = [
        {"ts": "1", "target": "scope_item", "id": P._cid("SI", "VCT-1"), "fields": {"reviewed": True}},
        {"ts": "2", "target": "scope_item", "id": P._cid("SI", "LVT-1"), "fields": {"reviewed": True}},
    ]
    m = _reparse(raw2, decisions)
    # the still-valid decision applied; the dropped one is surfaced, not lost
    assert next(s for s in m.scope_items if s.id == P._cid("SI", "LVT-1")).reviewed
    assert [d["id"] for d in m.audit.orphaned_decisions] == [P._cid("SI", "VCT-1")]
