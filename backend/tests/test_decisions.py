"""Phase 2 — the decision layer.

Pins the invariant that makes reparse non-destructive: estimator intent lives in
an append-only decision log and is replayed onto the model as a projection. So a
reparse (which rebuilds the model from facts) followed by replay reproduces every
human edit — and a double re-projection (a normal edit) is idempotent. No Claude.
"""
from modules.estimator_guide import pipeline as P
from modules.estimator_guide.migrate import seed_decisions
from modules.estimator_guide.model import (
    RFI, Flag, RFIStatus, ScopeStatus, WorksheetModel, flag_id, rfi_id,
)

_PDFS = [{"name": "a.pdf", "kind": "plan", "sha256": "x"}]


def _raw():
    return {
        "rooms": [{"number": "101", "name": "Office", "finish_tags": ["LVT-1"]},
                  {"number": "102", "name": "Lobby", "finish_tags": ["VCT-1"]}],
        "products": [{"role": "finish", "tag": "LVT-1", "name": "Mohawk LVT", "manufacturer": "Mohawk"}],
        "scope_items": [{"finish_tag": "LVT-1", "room_numbers": ["101"]},
                        {"finish_tag": "VCT-1", "room_numbers": ["102"]}],
    }


def _fresh_model():
    """A reparse: assemble from raw, no decisions applied yet."""
    return P.assemble(_raw(), "p", "P", _PDFS)


def _project(decisions):
    m = _fresh_model()
    P._apply_decisions(m, decisions)
    return m


# ── set-style targets survive a reparse ──────────────────────────────────────
def test_notes_margin_travel_survive_reparse():
    decisions = [
        {"ts": "1", "target": "notes", "fields": {"notes": "watch the slab"}},
        {"ts": "2", "target": "margin", "fields": {"labor_margin_pct": 42}},
        {"ts": "3", "target": "travel", "fields": {"miles": 120}},
    ]
    m = _project(decisions)
    assert m.notes == "watch the slab"
    assert m.labor_margin_pct == 42
    assert m.travel.miles == 120


def test_scope_review_and_exclude_survive_reparse():
    sid = P._cid("SI", "LVT-1")
    m = _project([{"ts": "1", "target": "scope_item", "id": sid,
                   "fields": {"reviewed": True, "excluded": True, "exclude_reason": "by others"}}])
    si = next(s for s in m.scope_items if s.id == sid)
    assert si.reviewed and si.excluded and si.exclude_reason == "by others"


# ── idempotency: re-projecting the same log is a no-op (a normal edit) ────────
def test_double_reprojection_is_idempotent():
    decisions = [
        {"ts": "1", "target": "notes", "fields": {"notes": "n"}},
        {"ts": "2", "target": "issue", "id": None, "fields": {}},  # ignored (no such issue)
        {"ts": "3", "target": "margin", "fields": {"material_margin_pct": 33}},
    ]
    m = _project(decisions)
    once = m.model_dump(by_alias=True)
    # re-project the same log onto the already-projected model (what a normal edit
    # does live) — must be a no-op on the same model object.
    P._apply_decisions(m, decisions)
    assert m.model_dump(by_alias=True) == once


def test_issue_notes_do_not_duplicate_under_reprojection():
    # an Issue-Desk note targets a risk/rfi id; here target an existing scope-gap RFI
    m0 = _fresh_model()
    # force a spec-gap RFI to exist by referencing a known rfi id via a created RFI
    create = {"ts": "1", "target": "rfi_create", "id": rfi_id("Q"),
              "fields": {"title": "Q", "source": "manual"}}
    note = {"ts": "2", "target": "issue", "id": rfi_id("Q"),
            "fields": {"action": "add_note", "note": "saw water stain", "by": "me", "at": "t"}}
    m = _project([create, note])
    overlay = m.issue_desk[rfi_id("Q")]
    assert len(overlay["notes"]) == 1
    # re-project the same two decisions again — still exactly one note
    P._apply_decisions(m, [create, note])
    assert len(m.issue_desk[rfi_id("Q")]["notes"]) == 1


# ── RFI resolution re-binds by title-hash after re-assemble ──────────────────
def test_rfi_resolution_rebinds_after_reassemble():
    # an engine RFI keyed by title-hash; resolving it must bind after a fresh parse
    m = _fresh_model()
    title = "Confirm VCT spec"
    m.rfis.append(RFI(id=rfi_id(title), title=title, status=RFIStatus.open,
                      relates_to={"scope_items": [P._cid("SI", "VCT-1")]}))
    # mark the VCT scope missing (a guardrail the RFI holds)
    next(s for s in m.scope_items if s.finish_tag == "VCT-1").status = ScopeStatus.missing
    resolve = {"ts": "1", "target": "rfi_resolve", "id": rfi_id(title),
               "fields": {"status": "resolved", "by": "me", "at": "t"}}
    P._apply_decisions(m, [resolve])
    rfi = next(r for r in m.rfis if r.id == rfi_id(title))
    assert rfi.status == RFIStatus.resolved
    # guardrail lifted: the VCT scope is present again
    assert next(s for s in m.scope_items if s.finish_tag == "VCT-1").status == ScopeStatus.present


# ── manual RFI is rematerialized by its decision after a reparse ─────────────
def test_manual_rfi_survives_reparse():
    title = "Verify expansion joint detail"
    create = {"ts": "1", "target": "rfi_create", "id": rfi_id(title),
              "fields": {"title": title, "rationale": "not shown", "priority": "high",
                         "source": "manual", "suggested_recipient": "architect"}}
    m = _project([create])          # fresh parse has no manual RFI; replay re-adds it
    rfi = next((r for r in m.rfis if r.id == rfi_id(title)), None)
    assert rfi is not None and rfi.title == title and rfi.suggested_recipient == "architect"
    # and a later delete decision removes it
    delete = {"ts": "2", "target": "rfi_delete", "id": rfi_id(title), "fields": {}}
    m2 = _project([create, delete])
    assert not any(r.id == rfi_id(title) for r in m2.rfis)


# ── an unbindable decision is surfaced, not silently dropped ─────────────────
def test_orphaned_decision_surfaces():
    m = _project([
        {"ts": "1", "target": "notes", "fields": {"notes": "kept"}},
        {"ts": "2", "target": "scope_item", "id": "SI-does-not-exist",
         "fields": {"reviewed": True}},
    ])
    assert m.notes == "kept"                                   # the good one applied
    orphans = m.audit.orphaned_decisions
    assert len(orphans) == 1 and orphans[0]["id"] == "SI-does-not-exist"


# ── migration bridge: existing issue_desk overlay → decisions → survives reparse ─
def test_migration_translates_overlay_to_durable_decisions():
    cond = "FRP wall panel present"
    fid = flag_id(cond)
    # an existing model with an overlay the estimator built (dismiss + a note)
    old = WorksheetModel(project_id="p", project_name="P")
    old.flags = [Flag(id=fid, condition=cond)]
    old.issue_desk = {fid: {"status": "dismissed",
                            "notes": [{"text": "by others", "by": "me", "at": "t"}]}}
    seeded = seed_decisions(old)
    assert any(d["target"] == "issue" and d["fields"]["action"] == "dismiss" for d in seeded)

    # a reparse rebuilds the flag (same content-stable id) with an empty overlay;
    # replaying the seeded decisions must reconstruct the overlay exactly.
    reparsed = WorksheetModel(project_id="p", project_name="P")
    reparsed.flags = [Flag(id=fid, condition=cond)]
    P._apply_decisions(reparsed, seeded)
    assert reparsed.issue_desk[fid]["status"] == "dismissed"
    assert reparsed.issue_desk[fid]["notes"][0]["text"] == "by others"
