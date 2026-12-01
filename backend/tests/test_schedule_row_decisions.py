"""Schedule-row corrections + review verdicts as decisions.

Pins the human-confirm lane's persistence contract: an estimator's fix or verdict on
an extracted finish-schedule row lands in the decision log and re-applies after any
reparse (bound by the content-stable FS-<tag> id). A verdict carries a fingerprint of
the values the reviewer saw, so a reparse that extracts different values voids the
stale verdict and the fresh flags stand. No Claude.
"""
import store
import corrections
from modules.estimator_guide import pipeline as P

_PDFS = [{"name": "a.pdf", "kind": "plan", "sha256": "x"}]


def _raw(mfr="Mohawk", flagged=True):
    return {
        "rooms": [{"number": "101", "name": "Office", "finish_tags": ["LVT-1"]}],
        "products": [{"role": "finish", "tag": "LVT-1", "name": "Mohawk LVT", "manufacturer": mfr}],
        "scope_items": [{"finish_tag": "LVT-1", "room_numbers": ["101"]}],
        "finish_schedule": [
            {"tag": "LVT-1", "description": "Luxury vinyl", "manufacturer": mfr,
             "product": "LVT 100", "color": "Ash", "size": "9x48",
             "needs_review": flagged,
             "review_reasons": ["single_model"] if flagged else [],
             "confidence": "review" if flagged else "high"},
        ],
    }


def _project(decisions, raw=None):
    """A reparse: assemble from raw, then replay the decision log."""
    m = P.assemble(raw or _raw(), "p", "P", _PDFS)
    P._apply_decisions(m, decisions)
    return m


def _row(m):
    return next(r for r in m.finish_schedule if r.tag == "LVT-1")


def _rid():
    return _row(P.assemble(_raw(), "p", "P", _PDFS)).id


# ── field corrections bind by FS id and survive a reparse ────────────────────
def test_correction_survives_reparse():
    d = [{"ts": "1", "target": "schedule_row", "id": _rid(),
          "fields": {"manufacturer": "Shaw", "color": "Slate"}}]
    m = _project(d)
    assert _row(m).manufacturer == "Shaw"
    assert _row(m).color == "Slate"
    assert _row(m).product == "LVT 100"          # untouched fields ride through
    m2 = _project(d)                             # a second reparse replays identically
    assert _row(m2).manufacturer == "Shaw"


def test_correction_ignores_non_editable_fields():
    d = [{"ts": "1", "target": "schedule_row", "id": _rid(),
          "fields": {"tag": "HACK-9", "product": "LVT 200"}}]
    row = _row(_project(d))
    assert row.tag == "LVT-1"                    # identity fields never patched
    assert row.product == "LVT 200"


def test_unknown_row_is_orphaned_not_lost():
    m = _project([{"ts": "1", "target": "schedule_row", "id": "FS-GONE",
                   "fields": {"manufacturer": "Shaw"}}])
    assert len(m.audit.orphaned_decisions) == 1


# ── review verdicts: clear durably, fingerprint voids stale verdicts ─────────
def _fingerprint(product="LVT 100", mfr="Mohawk"):
    return {"manufacturer": mfr, "product": product, "color": "Ash", "size": "9x48"}


def test_confirm_clears_flags_durably():
    d = [{"ts": "1", "target": "schedule_row_review", "id": _rid(),
          "fields": {"action": "confirmed", "fingerprint": _fingerprint()}}]
    row = _row(_project(d))
    assert row.needs_review is False
    assert row.review_reasons == []
    assert row.confidence == "confirmed"


def test_rejected_marks_row():
    d = [{"ts": "1", "target": "schedule_row_review", "id": _rid(),
          "fields": {"action": "rejected", "fingerprint": _fingerprint()}}]
    row = _row(_project(d))
    assert row.needs_review is False
    assert row.confidence == "rejected"


def test_stale_verdict_is_voided_by_changed_extraction():
    # Reviewer confirmed when the sheet read Mohawk; a later reparse extracts a
    # different manufacturer — the old verdict must NOT clear the fresh flag.
    d = [{"ts": "1", "target": "schedule_row_review", "id": _rid(),
          "fields": {"action": "confirmed", "fingerprint": _fingerprint()}}]
    row = _row(_project(d, raw=_raw(mfr="Shaw Contract")))
    assert row.needs_review is True
    assert row.confidence == "review"


def test_correction_then_confirm_replays_in_order():
    # Fix a field, then confirm the (now-corrected) row: the confirm fingerprint is
    # what the reviewer saw post-fix, and replay order makes it match.
    rid = _rid()
    d = [{"ts": "1", "target": "schedule_row", "id": rid, "fields": {"product": "LVT 200"}},
         {"ts": "2", "target": "schedule_row_review", "id": rid,
          "fields": {"action": "confirmed", "fingerprint": _fingerprint(product="LVT 200")}}]
    row = _row(_project(d))
    assert row.product == "LVT 200"
    assert row.needs_review is False and row.confidence == "confirmed"


# ── corrections.jsonl: verdicts + actor land; junk actions never do ──────────
def test_log_verdicts_and_actor(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    n = corrections.log_corrections("p1", [
        {"field": "manufacturer", "tag": "LVT-1",
         "extracted_value": "Mohawk Grp", "corrected_value": "Mohawk", "action": "corrected"},
        {"field": "", "tag": "CPT-1", "action": "confirmed"},
        {"field": "", "tag": "M1", "action": "rejected"},
        {"field": "", "tag": "X1", "action": "exploded"},          # unknown action → dropped
        {"field": "manufacturer", "tag": "LVT-1",
         "extracted_value": "same", "corrected_value": "same"},    # no-op fix → dropped
    ], model="claude-test", actor="Pat Manager")
    assert n == 3
    recs = corrections.read_corrections("p1")
    assert [r["action"] for r in recs] == ["corrected", "confirmed", "rejected"]
    assert all(r["actor"] == "Pat Manager" for r in recs)
    verdict = recs[1]
    assert verdict["field"] == "" and verdict["extracted_value"] is None
    stats = corrections.corpus_stats()
    assert stats["by_field"]["confirmed"] == 1                     # fuel gauge shows positives


# ── endpoint: one POST does jsonl + decisions + re-projection ────────────────
import json as _json

import pytest
from fastapi.testclient import TestClient

import config
import main
from modules.estimator_guide import pipeline as _P


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(_json.dumps({"id": "p1", "name": "Maple"}))
    _P.save_model("p1", _P.assemble(_raw(), "p1", "Maple", _PDFS))
    return TestClient(main.app)


def test_post_corrections_persists_and_reprojects(client):
    rid = _rid()
    r = client.post("/api/projects/p1/corrections", json={"corrections": [
        {"tag": "LVT-1", "row_id": rid, "field": "manufacturer", "action": "corrected",
         "extracted_value": "Mohawk", "corrected_value": "Shaw"},
    ]})
    assert r.status_code == 200
    assert r.json() == {"logged": 1, "applied": 1}
    decs = _json.loads((store.PROJECTS_DIR / "p1" / "decisions.json").read_text())
    assert decs[-1]["target"] == "schedule_row" and "actor" in decs[-1]
    # the served model now carries the fix (and exposes the row id for the UI)
    xr = client.get("/api/projects/p1/cross-reference").json()
    sched = next(t["schedule"] for t in xr["tags"] if t["tag"] == "LVT-1")
    assert sched["manufacturer"] == "Shaw"
    assert sched["id"] == rid


# ── trade-scope verdicts: not_ours / ours (flooring-only scope, 2026-08-05) ──
def test_trade_verdict_survives_changed_extraction():
    """The deliberate difference from schedule_row_review: NO fingerprint. A
    re-extracted manufacturer doesn't change whose trade the row is, so a reparse
    never resurrects a dismissed row."""
    d = [{"ts": "1", "target": "schedule_row_scope", "id": _rid(),
          "fields": {"scope": "other_trade"}}]
    row = _row(_project(d, raw=_raw(mfr="Shaw Contract")))
    assert row.scope == "other_trade"


def test_not_ours_verdict_moves_the_row_and_persists(client):
    raw = _raw(flagged=False)
    raw["finish_schedule"].append({"tag": "MYS-1", "description": "Decorative Something"})
    _P.save_model("p1", _P.assemble(raw, "p1", "Maple", _PDFS))
    xr = client.get("/api/projects/p1/cross-reference").json()
    mys = next(t for t in xr["tags"] if t["tag"] == "MYS-1")
    assert mys["status"] == "scheduled_not_scoped"     # visible gap before the verdict

    r = client.post("/api/projects/p1/corrections", json={"corrections": [
        {"tag": "MYS-1", "row_id": mys["schedule"]["id"], "action": "not_ours"}]})
    assert r.json() == {"logged": 1, "applied": 1}
    dec = _json.loads((store.PROJECTS_DIR / "p1" / "decisions.json").read_text())[-1]
    assert dec["target"] == "schedule_row_scope"
    assert dec["fields"]["scope"] == "other_trade"
    xr = client.get("/api/projects/p1/cross-reference").json()
    assert next(t for t in xr["tags"] if t["tag"] == "MYS-1")["status"] == "other_trade"

    # the restore verb round-trips
    r = client.post("/api/projects/p1/corrections", json={"corrections": [
        {"tag": "MYS-1", "row_id": mys["schedule"]["id"], "action": "ours"}]})
    assert r.json() == {"logged": 1, "applied": 1}
    xr = client.get("/api/projects/p1/cross-reference").json()
    assert next(t for t in xr["tags"] if t["tag"] == "MYS-1")["status"] == "scheduled_not_scoped"


def test_post_verdict_clears_flag_via_api(client):
    rid = _rid()
    r = client.post("/api/projects/p1/corrections", json={"corrections": [
        {"tag": "LVT-1", "row_id": rid, "action": "confirmed"},
    ]})
    assert r.json() == {"logged": 1, "applied": 1}
    xr = client.get("/api/projects/p1/cross-reference").json()
    sched = next(t["schedule"] for t in xr["tags"] if t["tag"] == "LVT-1")
    assert sched["needs_review"] is False and sched["confidence"] == "confirmed"
    dec = _json.loads((store.PROJECTS_DIR / "p1" / "decisions.json").read_text())[-1]
    assert dec["target"] == "schedule_row_review"
    assert dec["fields"]["fingerprint"]["manufacturer"] == "Mohawk"


# ── a product fix reaches model.products, not just the row (2026-08-17) ──────
def test_product_fix_projects_into_products():
    """The Scope tab renders crossref's prod_by_tag (model.products) — a fix
    that stopped at the schedule row left the table showing the misread SKU
    (Restart-3MM standing at 7:34pm after the Retreat-V5057 correction)."""
    d = [{"ts": "1", "target": "schedule_row", "id": _rid(),
          "fields": {"product": "Retreat V5057", "manufacturer": "Shaw"}}]
    m = _project(d)
    (p,) = [p for p in m.products if p.finish_tag == "LVT-1"]
    assert p.name == "Retreat V5057"
    assert p.manufacturer == "Shaw"


def test_color_only_fix_leaves_products_alone():
    d = [{"ts": "1", "target": "schedule_row", "id": _rid(),
          "fields": {"color": "Slate"}}]
    m = _project(d)
    (p,) = [p for p in m.products if p.finish_tag == "LVT-1"]
    assert p.name == "Mohawk LVT" and p.manufacturer == "Mohawk"


def test_product_fix_with_no_matching_product_is_safe():
    raw = _raw()
    raw["products"] = []
    rid = next(r for r in P.assemble(raw, "p", "P", _PDFS).finish_schedule if r.tag == "LVT-1").id
    d = [{"ts": "1", "target": "schedule_row", "id": rid, "fields": {"product": "X"}}]
    m = _project(d, raw)
    assert _row(m).product == "X"
