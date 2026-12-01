"""Issue Desk tests — per-sheet grouping, live status, inline correct/dismiss/note,
and correction capture. No Claude, no network.

Verifies the build-order 1–3 surface: GET /issues?group_by=sheet, PATCH /issues/{id}
(resolve via the RFI lifecycle, dismiss, add_note, edit_text, request_reread), and
that every change lands in the training corpus. Pins the don't-break invariant:
resolving an RFI lifts its guardrail (missing scope → present) + re-runs takeoff.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide import export as export_mod
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (
    ComplianceFinding, ComplianceResult, FlooringType, Flag, Measure, RFI, RFIStatus,
    Risk, ScopeItem, ScopeStatus, Severity, WorksheetModel,
)


def _fixture_model() -> WorksheetModel:
    m = WorksheetModel(project_id="p1", project_name="Maple")
    m.scope_items = [
        ScopeItem(id="SI-keep", finish_tag="LVT-1", flooring_type=FlooringType.lvt,
                  status=ScopeStatus.present, measure=Measure(area_sf=1000),
                  source_sheet="A-101 Floor Plan", source_page=1),
        ScopeItem(id="SI-gap", finish_tag="VCT-1", flooring_type=FlooringType.vct,
                  status=ScopeStatus.missing, measure=Measure(area_sf=500),
                  source_sheet="A-160 Finish Schedule", source_page=4),
    ]
    m.rfis = [
        # spec-gap RFI on A-160, holds SI-gap missing
        RFI(id="rfi-1", title="Confirm VCT spec", source="missing_spec",
            status=RFIStatus.open, relates_to={"scope_items": ["SI-gap"]}),
        # plain RFI on A-101
        RFI(id="rfi-2", title="Resolve flooring conflict", source="conflict",
            status=RFIStatus.open, relates_to={"scope_items": ["SI-keep"]}),
    ]
    m.compliance = [
        ComplianceFinding(id="cmp-1", scope_item="SI-keep", check="ibc",
                          result=ComplianceResult.needs_info, detail="Confirm DCOF >= 0.42",
                          standard_refs=["ANSI A326.3", "IBC"]),
    ]
    m.risks = [
        Risk(id="risk-1", category="moisture", severity=Severity.high, title="Moisture risk",
             affects_scope=["SI-gap"], affects_standards=["ASTM F2170"]),
    ]
    m.flags = [
        Flag(id="flag-1", condition="FRP wall panel present", why_out_of_bounds="by others"),
    ]
    takeoff_engine.run_takeoff(m)
    return m


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    (tmp_path / "p1" / "model.json").write_text(
        json.dumps(_fixture_model().model_dump(by_alias=True)))
    return TestClient(main.app), tmp_path


def _sheets(c):
    return {s["sheet"]: s for s in c.get("/api/projects/p1/issues?group_by=sheet").json()["sheets"]}


# ── grouping ─────────────────────────────────────────────────────────────────
def test_groups_by_sheet_unassigned_last(client):
    c, _ = client
    r = c.get("/api/projects/p1/issues?group_by=sheet")
    assert r.status_code == 200
    sheets = [s["sheet"] for s in r.json()["sheets"]]
    assert sheets == ["A-101 Floor Plan", "A-160 Finish Schedule", "Unassigned"]


def test_issue_kinds_and_indicators(client):
    c, _ = client
    sheets = _sheets(c)
    a160 = {i["id"]: i for i in sheets["A-160 Finish Schedule"]["issues"]}
    assert a160["rfi-1"]["kind"] == "spec_gap"      # source=missing_spec
    assert a160["risk-1"]["kind"] == "risk"
    a101 = {i["id"]: i for i in sheets["A-101 Floor Plan"]["issues"]}
    assert a101["rfi-2"]["kind"] == "rfi"
    assert a101["cmp-1"]["kind"] == "code"
    assert a101["cmp-1"]["indicators"] == ["ANSI A326.3", "IBC"]
    assert sheets["Unassigned"]["issues"][0]["id"] == "flag-1"   # no source_sheet


def test_open_counts(client):
    c, _ = client
    sheets = _sheets(c)
    assert sheets["A-160 Finish Schedule"]["open_count"] == 2
    assert sheets["A-160 Finish Schedule"]["cleared_count"] == 0


# ── resolve (RFI lifecycle: lifts guardrail + re-runs takeoff) ───────────────
def test_resolve_rfi_lifts_guardrail(client):
    c, tmp = client
    r = c.patch("/api/projects/p1/issues/rfi-1", json={"action": "resolve", "reason": "spec confirmed"})
    assert r.status_code == 200
    assert r.json()["issue"]["status"] == "resolved"
    # underlying RFI resolved + the scope item it held flips missing -> present
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    rfi = next(x for x in saved["rfis"] if x["id"] == "rfi-1")
    assert rfi["status"] == "resolved" and rfi["resolution_note"] == "spec confirmed"
    sg = next(s for s in saved["scope_items"] if s["id"] == "SI-gap")
    assert sg["status"] == "present"   # guardrail lifted
    # and it drops into the cleared footer
    assert _sheets(c)["A-160 Finish Schedule"]["open_count"] == 1


# ── dismiss (hallucination clear — overlay only, never fakes a resolution) ───
def test_dismiss_flag(client):
    c, tmp = client
    r = c.patch("/api/projects/p1/issues/flag-1", json={"action": "dismiss", "reason": "not in scope"})
    assert r.status_code == 200 and r.json()["issue"]["status"] == "dismissed"
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    assert saved["issue_desk"]["flag-1"]["status"] == "dismissed"
    assert _sheets(c)["Unassigned"]["cleared_count"] == 1


# ── inline correct + note ────────────────────────────────────────────────────
def test_edit_text_preserves_original(client):
    c, _ = client
    r = c.patch("/api/projects/p1/issues/risk-1",
                json={"action": "edit_text", "text": "Reworded moisture note"})
    assert r.status_code == 200
    iss = r.json()["issue"]
    assert iss["text"] == "Reworded moisture note"
    assert iss["original_text"] == "Moisture risk"


def test_add_note(client):
    c, _ = client
    r = c.patch("/api/projects/p1/issues/cmp-1",
                json={"action": "add_note", "note": "DCOF measured 0.6 — OK"})
    assert r.status_code == 200
    notes = r.json()["issue"]["notes"]
    assert len(notes) == 1 and notes[0]["text"] == "DCOF measured 0.6 — OK" and notes[0]["at"]


def test_request_reread_queues(client):
    c, _ = client
    r = c.patch("/api/projects/p1/issues/rfi-2", json={"action": "request_reread"})
    assert r.status_code == 200
    assert r.json()["applied"] is False
    assert r.json()["issue"]["status"] == "in_review"


# ── corrections are captured as training signal ──────────────────────────────
def test_corrections_logged_and_digest(client):
    c, tmp = client
    c.patch("/api/projects/p1/issues/flag-1", json={"action": "dismiss", "reason": "by others"})
    c.patch("/api/projects/p1/issues/cmp-1", json={"action": "add_note", "note": "verified"})
    log = (tmp / "training" / "p1.jsonl").read_text().splitlines()
    recs = [json.loads(x) for x in log if x.strip()]
    actions = {r["action"] for r in recs}
    assert {"dismiss", "add_note"} <= actions
    assert all("issue_id" in r and "kind" in r and "by" in r for r in recs)
    # weekly digest reads the same corpus
    dig = c.get("/api/projects/p1/changes?since=7d").json()
    assert dig["count"] >= 2


def test_digest_survives_a_huge_window_and_older_stamps(client):
    # timedelta(days=10**12) overflowed, and a naive or numeric ts could not compare: both 500s
    c, tmp = client
    (tmp / "training").mkdir(exist_ok=True)
    (tmp / "training" / "p1.jsonl").write_text("\n".join(json.dumps(r) for r in [
        {"ts": "2026-10-16T12:00:00", "action": "dismiss"},
        {"ts": "2001-01-01T00:00:00", "action": "old naive"},
        {"ts": 1760000000, "action": "numeric"},
    ]))
    big = c.get("/api/projects/p1/changes?since=999999999999d")
    assert big.status_code == 200 and big.json()["count"] == 3
    week = c.get("/api/projects/p1/changes?since=36500000d")
    assert week.status_code == 200
    assert "old naive" not in {r["action"] for r in c.get("/api/projects/p1/changes?since=1d").json()["changes"]}


# ── validation / guards ──────────────────────────────────────────────────────
def test_unknown_issue_404(client):
    c, _ = client
    assert c.patch("/api/projects/p1/issues/nope", json={"action": "dismiss"}).status_code == 404


def test_bad_action_400(client):
    c, _ = client
    assert c.patch("/api/projects/p1/issues/flag-1", json={"action": "explode"}).status_code == 400


def test_bad_status_400(client):
    c, _ = client
    r = c.patch("/api/projects/p1/issues/flag-1", json={"action": "set_status", "status": "xyz"})
    assert r.status_code == 400


def test_unknown_project_404(client):
    c, _ = client
    assert c.get("/api/projects/ghost/issues").status_code == 404
