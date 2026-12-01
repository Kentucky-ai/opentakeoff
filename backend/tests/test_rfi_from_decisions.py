"""RFIs are a person's (owner 2026-10-21: the automatic ones "assumed things that werent rfis" and "made blockers").

Pins: no engine writes an RFI (each question is a Decision that carries option A); nothing is ever a blocker; a
person turns a Decision into an RFI draft ("Send as RFI"), the two link both ways, and the RFI reads draft → sent;
an engine RFI from before that nobody sent or answered is an old suggestion that never counts or prints; old
projects still load.
"""
import pytest
from fastapi.testclient import TestClient

import config
import main
import readiness
import store
from modules.estimator_guide import export_html
from modules.estimator_guide import pipeline as P
from modules.estimator_guide import questions as Q
from modules.estimator_guide.engines import spec_gaps, verification
from modules.estimator_guide.model import (
    RFI, FinishScheduleRow, Measure, ProductRef, Risk, RFIPriority, RFIStatus, ScopeItem, ScopeStatus,
    WorksheetModel, person_rfis, rfi_suggested,
)
from test_questions import AGENT, _agent, _raise_body


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "AGENT_TOKEN", "tok-agent", raising=False)
    return TestClient(main.app)


def _project(client, name="Maple Clinic RFIs"):
    pid = client.post("/api/projects", json={"name": name}).json()["id"]
    P.save_model(pid, WorksheetModel(project_id=pid, project_name=name))
    return pid


# ── no engine writes an RFI ──────────────────────────────────────────────────

def test_the_deterministic_engines_raise_decisions_never_rfis():
    m = WorksheetModel(project_id="p")
    m.products = [ProductRef(id="P1", role="finish", finish_tag="FLR-X", name="Floor (type unspecified)")]
    m.scope_items = [ScopeItem(id="s1", finish_tag="FLR-X", product_ref="P1", status=ScopeStatus.present,
                               measure=Measure(area_sf=300.0))]
    m.general.unit_count = 40
    m.finish_schedule = [FinishScheduleRow(id="FS-1", tag="CPT-9")]
    spec_gaps.flag_unspecified_finishes(m)
    verification.run_verification(m, market="multifamily")
    verification.reconcile_finish_schedule(m)
    assert m.rfis == []
    assert {q.source for q in m.questions} == {"engine:spec_gaps", "engine:verification", "engine:reconciliation"}
    # each carries option A, so nothing waits on an answer
    assert all(q.status == "open" and q.carried == q.recommended == "A" and len(q.options) == 2 for q in m.questions)


def test_the_risk_assessment_is_turned_into_decisions_and_keeps_a_persons_rfis():
    m = WorksheetModel(project_id="p")
    m.rfis = [RFI(id="R-mine", title="Who furnishes base?", source="manual"),
              RFI(id="R-risk", title="Confirm: slab moisture", source="risk", priority=RFIPriority.blocking,
                  alternative="Carry a moisture-mitigation allowance.")]
    m.risks = [Risk(id="K1", title="Slab moisture", drives_rfi=["R-risk"])]
    assert Q.engine_from_rfis(m, "risk", {"risk", "conflict", "missing_spec"}) == 1
    assert [r.id for r in m.rfis] == ["R-mine"]
    q = next(x for x in m.questions if x.source == "engine:risk")
    assert q.options[0].label == "Carry a moisture-mitigation allowance." and q.carried == "A"
    assert m.risks[0].drives_rfi == [q.id]


def test_a_decided_spec_gap_frees_its_price_tbd_line():
    m = WorksheetModel(project_id="p")
    m.products = [ProductRef(id="P1", role="finish", finish_tag="FLR-X", name="Floor (unspecified)")]
    m.scope_items = [ScopeItem(id="s1", finish_tag="FLR-X", product_ref="P1", status=ScopeStatus.present)]
    spec_gaps.flag_unspecified_finishes(m)
    q = m.questions[0]
    assert m.scope_items[0].status == ScopeStatus.missing
    Q.apply(m, "question_answer", q.id, {"choice": "A", "by": "me", "at": "t"})
    assert m.scope_items[0].status == ScopeStatus.present
    spec_gaps.flag_unspecified_finishes(m)          # a re-assess on the loaded model keeps it freed
    assert m.scope_items[0].status == ScopeStatus.present and len(m.questions) == 1


# ── nothing blocks ───────────────────────────────────────────────────────────

def test_no_blocking_anywhere_and_old_suggestions_never_count():
    m = WorksheetModel(project_id="p", project_name="P", margin_pct=30.0)
    m.scope_items = [ScopeItem(id="s1")]
    m.rfis = [RFI(id="R1", title="Old priority one", priority=RFIPriority.blocking, source="manual"),
              RFI(id="R2", title="Unsent engine one", source="missing_spec"),
              RFI(id="R3", title="Sent engine one", source="reconciliation", sent_at="2026-10-01T00:00:00Z")]
    assert [r.id for r in person_rfis(m)] == ["R1", "R3"] and rfi_suggested(m.rfis[1])
    r = readiness.compute(m, {})
    assert not any(c["status"] in ("warn", "block") for c in r["checks"] if c["key"].startswith("rfi"))
    for mode in ("full", "gc_digest"):
        page = export_html.render_guide_html(m, {"name": "P"}, mode=mode)
        assert "blocking" not in page.lower() and "Unsent engine one" not in page and "Old priority one" in page


def test_an_rfi_created_as_blocking_by_an_old_client_is_an_ordinary_one(client):
    pid = _project(client)
    model = client.post(f"/api/projects/{pid}/rfi", json={"title": "Base height at corridor?", "priority": "blocking"}).json()
    rfi = next(r for r in model["rfis"] if r["title"] == "Base height at corridor?")
    assert rfi["priority"] == "high" and rfi["source"] == "manual" and not rfi["sent_at"]


# ── a person sends a Decision as an RFI ──────────────────────────────────────

def test_send_as_rfi_prefills_links_both_ways_and_is_idempotent(client):
    pid = _project(client)
    qid = client.post(f"/api/projects/{pid}/questions", json=_raise_body()).json()["question"]["id"]
    out = client.post(f"/api/projects/{pid}/questions/{qid}/rfi", json={"recipient": "architect"})
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["created"] is True
    q = next(x for x in body["questions"] if x["id"] == qid)
    assert q["rfi_id"] == body["rfi_id"]
    model = client.get(f"/api/projects/{pid}/model").json()
    rfi = next(r for r in model["rfis"] if r["id"] == body["rfi_id"])
    assert rfi["question_id"] == qid and rfi["source"] == "decision" and rfi["suggested_recipient"] == "architect"
    assert rfi["title"] == q["title"] and "8.5% under" in rfi["rationale"]
    assert rfi["alternative"] == "We carry: Carry the measured SF + 8% waste"
    assert "A100a · A100a floor plan" in rfi["relates_to"]["spec_lines"]
    assert not rfi_suggested(RFI(**{k: v for k, v in rfi.items() if k in RFI.model_fields}))
    again = client.post(f"/api/projects/{pid}/questions/{qid}/rfi").json()
    assert again["created"] is False and again["rfi_id"] == body["rfi_id"]
    assert len(client.get(f"/api/projects/{pid}/model").json()["rfis"]) == 1
    # the link survives a reparse-style replay of the decision log
    replayed = P._apply_decisions(WorksheetModel(project_id=pid), P.load_decisions(pid))
    assert next(r for r in replayed.rfis if r.id == body["rfi_id"]).question_id == qid
    assert next(x for x in replayed.questions if x.id == qid).rfi_id == body["rfi_id"]


def test_the_assistant_cannot_send_a_decision_as_an_rfi(client):
    pid = _project(client)
    qid = client.post(f"/api/projects/{pid}/questions", json=_raise_body()).json()["question"]["id"]
    r = _agent().post(f"/api/projects/{pid}/questions/{qid}/rfi", headers=AGENT)
    assert r.status_code == 403
    assert client.get(f"/api/projects/{pid}/model").json()["rfis"] == []


def test_an_rfi_reads_sent_after_its_email_and_a_mailbox_draft_reads_drafted(client, monkeypatch):
    pid = _project(client)
    rid = next(r["id"] for r in client.post(f"/api/projects/{pid}/rfi", json={"title": "Transition at 104?"}).json()["rfis"])
    main._record_rfi_sent(pid, rid, "pm@gc.example.test", {"sent": True, "drafted": False}, {"name": "Pat"})
    rfi = next(r for r in client.get(f"/api/projects/{pid}/model").json()["rfis"] if r["id"] == rid)
    assert rfi["sent_at"] and rfi["sent_to"] == "pm@gc.example.test"
    rid2 = next(r["id"] for r in client.post(f"/api/projects/{pid}/rfi", json={"title": "Grout color?"}).json()["rfis"]
                if r["title"] == "Grout color?")
    main._record_rfi_sent(pid, rid2, "pm@gc.example.test", {"sent": False, "drafted": True}, {"name": "Pat"})
    rfi2 = next(r for r in client.get(f"/api/projects/{pid}/model").json()["rfis"] if r["id"] == rid2)
    assert rfi2["drafted_at"] and not rfi2["sent_at"]
    # a send that did nothing records nothing
    main._record_rfi_sent(pid, rid2, "x@y.test", {"sent": False, "drafted": False}, {"name": "Pat"})


# ── old projects ─────────────────────────────────────────────────────────────

def test_an_old_model_with_blocking_engine_rfis_still_loads():
    raw = WorksheetModel(project_id="p").model_dump(by_alias=True)
    raw["rfis"] = [{"id": "RFI-1", "priority": "blocking", "source": "missing_spec", "title": "Finish not specified — X",
                    "status": "open"},
                   {"id": "RFI-2", "priority": "high", "source": "manual", "title": "Mine", "status": "open"}]
    m = WorksheetModel.model_validate(raw)
    assert [r.id for r in person_rfis(m)] == ["RFI-2"]
    assert m.rfis[0].question_id == "" and m.rfis[0].sent_at == ""
