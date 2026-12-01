"""Team feedback store + risk→RFI text backfill — both pure/deterministic, no network."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide.engines import risk as risk_engine
from modules.estimator_guide.model import (
    FlooringType, RFIStatus, Risk, ScopeItem, ScopeStatus, Severity, WorksheetModel,
)


# ── feedback ────────────────────────────────────────────────────────────────
@pytest.fixture
def client(tmp_path, monkeypatch):
    import config
    import feedback as feedback_store
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(feedback_store, "_PATH", tmp_path / "feedback.jsonl")
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    return TestClient(main.app)


def test_feedback_round_trip_and_status(client):
    r = client.post("/api/feedback", json={"kind": "bug", "message": "hatch flicker", "page": "/projects/x/canvas"})
    assert r.status_code == 200
    fid = r.json()["id"]
    items = client.get("/api/feedback").json()["items"]
    assert len(items) == 1 and items[0]["kind"] == "bug" and items[0]["status"] == "open"
    r2 = client.patch(f"/api/feedback/{fid}", json={"status": "triaged"})
    assert r2.status_code == 200 and r2.json()["item"]["status"] == "triaged"
    assert client.get("/api/feedback").json()["items"][0]["status"] == "triaged"


def test_feedback_empty_message_rejected(client):
    assert client.post("/api/feedback", json={"kind": "bug", "message": "  "}).status_code == 400


def test_feedback_bad_status_rejected(client):
    fid = client.post("/api/feedback", json={"kind": "question", "message": "q"}).json()["id"]
    assert client.patch(f"/api/feedback/{fid}", json={"status": "bogus"}).status_code == 404


# ── risk → RFI text backfill ──────────────────────────────────────────────────
def _model_with_risk(detail: str, mitigation: str = "") -> WorksheetModel:
    m = WorksheetModel(project_id="p1", project_name="Maple")
    m.scope_items = [ScopeItem(id="SI-1", finish_tag="LVT-1", flooring_type=FlooringType.lvt, status=ScopeStatus.present)]
    m.risks = [Risk(id="RISK-001", category="moisture", severity=Severity.high, likelihood="likely",
                    title="Slab moisture unverified", detail=detail, affects_scope=["SI-1"],
                    mitigation=mitigation, drives_rfi=[], residual_severity=Severity.low)]
    return m


def test_backfill_creates_rfi_when_text_requires_one():
    m = _model_with_risk("No RH data; this requires an RFI to the architect.")
    created = risk_engine.backfill_text_rfis(m)
    assert created == 1 and len(m.rfis) == 1
    assert m.rfis[0].source == "risk" and m.risks[0].drives_rfi == [m.rfis[0].id]
    assert m.rfis[0].relates_to.get("scope_items") == ["SI-1"]


def test_backfill_priority_high_when_mitigation_present():
    m = _model_with_risk("Submit an RFI for clarification.", mitigation="Carry a mitigation allowance.")
    risk_engine.backfill_text_rfis(m)
    assert m.rfis[0].priority.value == "high" and m.rfis[0].alternative == "Carry a mitigation allowance."


def test_backfill_skips_risk_without_rfi_language():
    m = _model_with_risk("Substrate is concrete, flat, and dry. No action needed.")
    assert risk_engine.backfill_text_rfis(m) == 0 and m.rfis == []


def test_backfill_idempotent_and_no_double_link():
    m = _model_with_risk("Requires an RFI.")
    risk_engine.backfill_text_rfis(m)
    again = risk_engine.backfill_text_rfis(m)
    assert again == 0 and len(m.rfis) == 1


def test_status_change_never_shows_a_reader_a_half_written_log(tmp_path, monkeypatch):
    """set_status rewrites the log while all_items() reads it without the lock; the rewrite is swapped in whole, so a
    reader in the middle of it still sees every item (it used to see an empty or partial list)."""
    import config
    import feedback as feedback_store
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(feedback_store, "_PATH", tmp_path / "feedback.jsonl")
    ids = [feedback_store.add(kind="question", message=f"Fictional note {i}", page="/", by="Dana", role="estimator")["id"] for i in range(3)]
    seen, real_dumps = [], feedback_store.json.dumps

    def dumps_and_read(obj, *a, **k):
        if isinstance(obj, dict) and "status" in obj:
            seen.append(len(feedback_store.all_items()))   # a reader mid-rewrite
        return real_dumps(obj, *a, **k)

    monkeypatch.setattr(feedback_store.json, "dumps", dumps_and_read)
    assert feedback_store.set_status(ids[1], "done")["status"] == "done"
    monkeypatch.setattr(feedback_store.json, "dumps", real_dumps)
    assert seen and all(n == 3 for n in seen), seen
    assert {e["id"]: e["status"] for e in feedback_store.all_items()}[ids[1]] == "done"
    assert not list(tmp_path.glob("feedback.jsonl.*.tmp"))
