"""Bid-document header fields — /project-info + the parse's title-block promotion.

The extraction has filled model.project_meta (architect / plan_date / address) on every
parse since the union rollout, and nothing downstream ever read it: the bid sheet's
Architect cell stayed blank while the answer sat in the model. These pin the two halves
of the fix — the endpoint (manual entry, always wins) and _promote_project_meta
(copy-if-empty into project.json after every parse).
"""
import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import ProjectMeta, WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects").mkdir()
    return TestClient(main.app)


def test_project_info_round_trip(client):
    rec = store.create_project("Sample Office Building", gc="Northside Builders")
    r = client.post(f"/api/projects/{rec['id']}/project-info", json={
        "architect": "Example Architects LLC",
        "building_owner": "Sample Office Building",
        "plan_date": "2026-06-26",
    })
    assert r.status_code == 200
    saved = store.get_project(rec["id"])
    assert saved["architect"] == "Example Architects LLC"
    assert saved["building_owner"] == "Sample Office Building"
    assert saved["plan_date"] == "2026-06-26"
    # partial update: touching one field leaves the others alone
    r = client.post(f"/api/projects/{rec['id']}/project-info", json={"plan_date": "2026-07-01"})
    assert r.status_code == 200
    saved = store.get_project(rec["id"])
    assert saved["plan_date"] == "2026-07-01"
    assert saved["architect"] == "Example Architects LLC"
    # building_owner is its own field — the estimator assignment is untouched
    assert saved.get("owner") != saved["building_owner"] or saved.get("owner") is None


def test_project_info_addenda_and_empty_body(client):
    rec = store.create_project("P")
    r = client.post(f"/api/projects/{rec['id']}/project-info",
                    json={"addenda": ["Addendum 1 — 2026-07-10", "  ", "Addendum 2"]})
    assert r.status_code == 200
    assert store.get_project(rec["id"])["addenda"] == ["Addendum 1 — 2026-07-10", "Addendum 2"]
    assert client.post(f"/api/projects/{rec['id']}/project-info", json={}).status_code == 400
    assert client.post("/api/projects/nope/project-info", json={"architect": "A"}).status_code == 404


def _meta_model(pid, **meta):
    m = WorksheetModel(project_id=pid)
    m.project_meta = ProjectMeta(**meta)
    return m


def test_promote_fills_only_blanks(tmp_path, monkeypatch):
    """A reparse pre-fills empty record fields from the title block and NEVER clobbers a
    manual correction — the record, not the model, is where a typed value lives."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    rec = store.create_project("P")
    model = _meta_model(rec["id"], architect="Example Architects LLC",
                        plan_date="2026-06-26", address="100 Main Street, Springfield, ST")
    pipeline._promote_project_meta(rec["id"], model)
    saved = store.get_project(rec["id"])
    assert saved["architect"] == "Example Architects LLC"
    assert saved["plan_date"] == "2026-06-26"
    # never the address: the title block's is as often the architect's office (tester 2026-12-15)
    assert not saved.get("address")

    # the estimator corrects the architect; a second parse reads something else — the fix stays
    store.update_project(rec["id"], architect="Corrected Architects LLC")
    pipeline._promote_project_meta(rec["id"], _meta_model(rec["id"], architect="Wrong Extraction Inc"))
    assert store.get_project(rec["id"])["architect"] == "Corrected Architects LLC"

    # blank extraction never blanks the record
    pipeline._promote_project_meta(rec["id"], _meta_model(rec["id"]))
    assert store.get_project(rec["id"])["plan_date"] == "2026-06-26"


# ── who it goes to, and who sends it ─────────────────────────────────────────

def test_the_gc_contact_and_the_sending_estimator_round_trip(client):
    """A Bid Submittal Form addresses a person at a company and is signed by the
    estimator who sent it. `gc` is the SAME field the bid board and the bid sheet's A5
    cell read, so correcting it here corrects it everywhere."""
    rec = store.create_project("Maple Clinic", gc="old name")
    r = client.post(f"/api/projects/{rec['id']}/project-info", json={
        "gc": "Northside Builders Inc", "gc_attn": "Jordan Example",
        "gc_address": "100 Main St, Springfield, ST 00000",
        "gc_email": "jordan@northside.example", "gc_phone": "(555) 010-2222",
        "estimator": "Sam Estimator",
    })
    assert r.status_code == 200
    saved = store.get_project(rec["id"])
    assert saved["gc"] == "Northside Builders Inc"
    assert saved["gc_attn"] == "Jordan Example"
    assert saved["gc_phone"] == "(555) 010-2222"
    assert saved["estimator"] == "Sam Estimator"
    # one field at a time — correcting the phone never blanks the rest
    client.post(f"/api/projects/{rec['id']}/project-info", json={"gc_phone": "(555) 010-0100"})
    saved = store.get_project(rec["id"])
    assert saved["gc_phone"] == "(555) 010-0100" and saved["gc_attn"] == "Jordan Example"


def test_the_estimator_must_be_someone_on_the_roster(client):
    """That name prints on a client document and signs for the work. A blank clears it
    back to the company representative; anything else has to be a real person here."""
    rec = store.create_project("Maple Clinic", gc="Northside")
    assert client.post(f"/api/projects/{rec['id']}/project-info",
                       json={"estimator": "Somebody Else"}).status_code == 400
    assert store.get_project(rec["id"]).get("estimator") is None
    assert client.post(f"/api/projects/{rec['id']}/project-info",
                       json={"estimator": "Sam Estimator"}).status_code == 200
    assert client.post(f"/api/projects/{rec['id']}/project-info",
                       json={"estimator": ""}).status_code == 200
    assert store.get_project(rec["id"])["estimator"] == ""


def test_a_gc_email_that_is_not_an_address_is_refused(client):
    """Doors trade check 2026-11-21: "not-an-email" was saved, printed in the proposal's To: block beside the phone and
    counted as the client contact. Refused with the reason; a real address and a blank (clears it) are kept."""
    rec = store.create_project("Fictional openings job", gc="Example Builders")
    for url, body in ((f"/api/projects/{rec['id']}/project-info", {"gc_email": "not-an-email"}),
                      (f"/api/projects/{rec['id']}/gc-contact", {"gc_email": "estimating@example"})):
        r = client.post(url, json=body)
        assert r.status_code == 400 and "is not an email address" in r.json()["detail"]
    assert not store.get_project(rec["id"]).get("gc_email")
    assert client.post(f"/api/projects/{rec['id']}/project-info", json={"gc_email": " sam@example.test "}).status_code == 200
    assert store.get_project(rec["id"])["gc_email"] == "sam@example.test"
    assert client.post(f"/api/projects/{rec['id']}/gc-contact", json={"gc_email": ""}).status_code == 200
    assert store.get_project(rec["id"])["gc_email"] == ""
