"""API tests for the usability overhaul: RFI resolve/remove (1a), the RFI package
(2), and instant suggestion/training capture (4)."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide import export as export_mod
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (
    FlooringType, Measure, RFI, RFIStatus, ScopeItem, ScopeStatus, WorksheetModel,
)


def _fixture_model() -> WorksheetModel:
    m = WorksheetModel(project_id="p1", project_name="Maple")
    m.scope_items = [
        ScopeItem(id="SI-keep", finish_tag="LVT-1", flooring_type=FlooringType.lvt,
                  status=ScopeStatus.present, measure=Measure(area_sf=1000)),
        ScopeItem(id="SI-gap", finish_tag="VCT-1", flooring_type=FlooringType.vct,
                  status=ScopeStatus.missing, measure=Measure(area_sf=500),
                  source_sheet="A-160 Finish Schedule", source_page=4),
    ]
    m.rfis = [
        RFI(id="rfi-1", title="Confirm VCT spec", status=RFIStatus.open,
            relates_to={"scope_items": ["SI-gap"]}),
        RFI(id="rfi-2", title="Confirm VCT subfloor", status=RFIStatus.open,
            relates_to={"scope_items": ["SI-gap"]}),
    ]
    takeoff_engine.run_takeoff(m)
    return m


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    # central logs (suggestions.log / training/) go to the tmp workspace
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(
        json.dumps({"id": "p1", "name": "Maple", "gc": "Turner", "gc_email": "gc@turner.com"}))
    (tmp_path / "p1" / "model.json").write_text(
        json.dumps(_fixture_model().model_dump(by_alias=True)))
    return TestClient(main.app)


def _lines_for(model_json, scope_ref):
    return [l for l in model_json["estimate_lines"] if l["scope_item_ref"] == scope_ref]


# ── 1a. RFI resolve / remove → guardrail lift + re-takeoff ───────────────────

def test_resolve_rfi_held_by_two_keeps_guardrail_until_both_resolved(client):
    # baseline: the gap scope (status=missing) carries its quantities; only its FINISH
    # line is flagged price_tbd (labor/sundries price regardless) — the RFI never
    # zeroes the scope, it marks the one unknowable price TBD.
    def _finish(lines):
        return [l for l in lines if l["role"] == "finish"]
    base = client.get("/api/projects/p1/model").json()
    assert _lines_for(base, "SI-gap")                          # qty flows
    assert all(l["price_tbd"] for l in _finish(_lines_for(base, "SI-gap")))
    assert not any(l["price_tbd"] for l in _lines_for(base, "SI-gap") if l["role"] != "finish")

    # resolving only rfi-1 must NOT lift it — rfi-2 still holds the flag (still TBD)
    r1 = client.patch("/api/projects/p1/rfi/rfi-1", json={"status": "resolved"})
    assert r1.status_code == 200
    assert all(l["price_tbd"] for l in _finish(_lines_for(r1.json(), "SI-gap")))
    gap = next(s for s in r1.json()["scope_items"] if s["id"] == "SI-gap")
    assert gap["status"] == "missing"

    # resolving rfi-2 lifts it → takeoff re-runs and the gap scope is now priced (not TBD)
    r2 = client.patch("/api/projects/p1/rfi/rfi-2",
                      json={"status": "resolved", "resolution_note": "VCT-1 confirmed"})
    body = r2.json()
    gap2 = next(s for s in body["scope_items"] if s["id"] == "SI-gap")
    assert gap2["status"] == "present"
    assert _lines_for(body, "SI-gap")                          # quantities still here
    assert not any(l["price_tbd"] for l in _lines_for(body, "SI-gap"))   # no longer TBD
    rfi2 = next(r for r in body["rfis"] if r["id"] == "rfi-2")
    assert rfi2["resolution_note"] == "VCT-1 confirmed" and rfi2["resolved_at"]


def test_delete_rfi_removes_and_lifts_when_sole_holder(client):
    # delete rfi-1 first so rfi-2 is the only holder, then delete rfi-2 → lift
    client.request("DELETE", "/api/projects/p1/rfi/rfi-1")
    r = client.request("DELETE", "/api/projects/p1/rfi/rfi-2")
    body = r.json()
    assert [x["id"] for x in body["rfis"]] == []            # both gone
    gap = next(s for s in body["scope_items"] if s["id"] == "SI-gap")
    assert gap["status"] == "present" and _lines_for(body, "SI-gap")


def test_resolve_stores_the_answer_as_the_rfis_answer(client):
    # review 2026-12-03: resolve_rfi stored answer "" (the answer went to the note only)
    r = client.patch("/api/projects/p1/rfi/rfi-1", json={"status": "resolved", "answer": "Fictional: VCT-1 is 12x12"})
    assert r.status_code == 200, r.text
    rfi = next(x for x in r.json()["rfis"] if x["id"] == "rfi-1")
    assert rfi["answer"] == "Fictional: VCT-1 is 12x12"
    import agent_tools
    assert "answer" in agent_tools.BY_NAME["resolve_rfi"]["body"]


def test_resolve_unknown_rfi_404(client):
    assert client.patch("/api/projects/p1/rfi/nope", json={"status": "resolved"}).status_code == 404


# ── 2. RFI package with citations ────────────────────────────────────────────

def test_rfi_package_bundles_open_rfis_with_citations(client):
    r = client.get("/api/projects/p1/rfi-package")
    assert r.status_code == 200
    pkg = r.json()
    assert pkg["to"] == "gc@turner.com" and pkg["count"] == 2
    assert "A-160 Finish Schedule, p.4" in pkg["body"]      # dereferenced citation
    assert "Confirm VCT spec" in pkg["body"]


def test_rfi_package_404_when_no_open(client):
    client.patch("/api/projects/p1/rfi/rfi-1", json={"status": "resolved"})
    client.patch("/api/projects/p1/rfi/rfi-2", json={"status": "resolved"})
    assert client.get("/api/projects/p1/rfi-package").status_code == 404


# ── 4. Instant suggestion + training capture ─────────────────────────────────

def test_suggestion_logged_immediately_on_submit(client, tmp_path):
    r = client.post("/api/projects/p1/edit",
                    json={"target": "suggestions", "fields": {"suggestions": "tag wall tile separately"}})
    assert r.status_code == 200
    log = (tmp_path / "suggestions.log")
    assert log.exists()
    text = log.read_text()
    assert "tag wall tile separately" in text and "\tworking\t" in text


def test_training_correction_appended_as_jsonl(client, tmp_path):
    r = client.post("/api/projects/p1/training",
                    json={"field": "area_sf", "was": "588", "should_be": "4704",
                          "scope_item_id": "SI-gap", "note": "8 buildings, only 1 measured"})
    assert r.status_code == 200 and r.json()["ok"] is True
    f = tmp_path / "training" / "p1.jsonl"
    assert f.exists()
    entry = json.loads(f.read_text().splitlines()[0])
    assert entry["field"] == "area_sf" and entry["should_be"] == "4704"
    assert entry["project_name"] == "Maple" and entry["scope_item_id"] == "SI-gap"
