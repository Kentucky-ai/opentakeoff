"""Auto-import (owner 2026-10-26): plans and specs emailed to the company come into a project and are read before anyone
opens the app, behind a company switch, and the team is told when both are read. The pieces already existed (the Inbox,
its triage and start_project, the plan reader, the spec reader, the job alerts); these tests hold the chain that
connects them. Fictional mail, companies and projects only."""
import json
import time
import uuid

import pdf_fixtures as fitz
import pytest

import inbox
import inbox_actions
import job_alerts
import settings
import store
from specifications import intake
from test_inbox_actions import _mail, _pdf, client  # noqa: F401  (fixtures and helpers)


def _spec_book(pages: int = 6) -> bytes:
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page(width=612, height=792)
        lines = [f"SECTION 09 65 1{i} - RESILIENT FLOORING", "", "PART 1 - GENERAL", "1.1 SUMMARY",
                 "A. Section includes vinyl composition tile.", "PART 2 - PRODUCTS", "2.1 MANUFACTURERS",
                 f"FICTIONAL CLINIC 09 65 1{i} - {i + 1}", "END OF SECTION"]
        page.insert_text((54, 72), "\n".join(lines), fontsize=10)
    out = doc.tobytes()
    doc.close()
    return out


def _plan_set(pages: int = 4) -> bytes:
    doc = fitz.open()
    for i in range(pages):
        doc.new_page(width=1224, height=792).insert_text(
            (40, 60), f"A10{i} FLOOR PLAN - LEVEL {i + 1}\nSCALE 1/8\" = 1'-0\"\nFINISH: SEE SECTION 09 65 13\nROOM 10{i} OFFICE",
            fontsize=12)
    out = doc.tobytes()
    doc.close()
    return out


INVITE = {"category": "bid_invite", "extract": {"project_name": "Fictional Harbor Clinic", "gc_company": "Fictional Builders",
                                                "bid_due_date": "2026-11-20", "address": "1 Pier Rd, Springfield"}}


@pytest.fixture(autouse=True)
def _ingestion_on(paid):
    paid("mail_ingestion")      # auto-import is automatic job-mail ingestion, a paid Kentucky AI feature


@pytest.fixture
def queued(monkeypatch):
    """The spec reader's queue, recorded instead of run."""
    calls = []
    monkeypatch.setattr(intake, "request", lambda pid, sha, **kw: calls.append((pid, sha)) or {"state": "waiting"})
    return calls


def _project_for(mid: str) -> dict:
    done = inbox.get_message(mid)["action_done"]
    return store.get_project(done["result"]["project_id"])


# ── which reader takes a file ────────────────────────────────────────────────

# ── the import ───────────────────────────────────────────────────────────────

def test_a_verified_bid_invite_becomes_a_project_with_both_readers_started(client, queued):
    mid = _mail(subject="ITB: Fictional Harbor Clinic", body="Bids due Nov 20. Plans and specs attached.",
                files={"Harbor Plans.pdf": _plan_set(), "Project Manual.pdf": _spec_book()}, triage=INVITE)
    state = inbox_actions.auto_import(mid)
    assert state["auto"] and state["by"] == "Auto-import"
    rec = _project_for(mid)
    assert rec["name"] == "Fictional Harbor Clinic" and rec["bid_due_date"] == "2026-11-20"
    assert rec["from_inbox"]["auto"] is True and rec["from_inbox"]["message_id"] == mid
    # imported whole, typed by nobody: the Plan Indexer says which file is which when it indexes the set
    assert {r["name"]: r.get("document_role") for r in rec["source_files"]} == {
        "Harbor Plans.pdf": None, "Project Manual.pdf": None}
    assert queued == []
    import plan_index
    plan_index.build(rec["id"])
    rows = {r["name"]: r for r in store.get_project(rec["id"])["source_files"]}
    assert rows["Project Manual.pdf"]["document_role"] == "specification"
    assert rows["Project Manual.pdf"]["document_role_origin"] == "content"
    assert rows["Harbor Plans.pdf"]["document_role"] == "drawing"   # its title blocks and sheet sizes say so
    assert queued == [(rec["id"], rows["Project Manual.pdf"]["sha256"])]   # the spec reader was asked once
    assert inbox_actions.auto_import(mid) is None                   # once per message
    assert len(store.list_projects()) == 1
    # the Inbox shows it as done, with where the reading stands
    shown = client.get(f"/api/inbox/{mid}").json()
    assert shown["action"]["state"] == "done" and shown["action"]["auto"] is True
    assert {s["name"] for s in shown["action"]["readiness"]["specifications"]} == {"Project Manual.pdf"}


def test_a_click_on_start_project_types_the_files_the_same_way(client, queued):
    mid = _mail(subject="ITB: Fictional Harbor Clinic", body="", triage=INVITE,
                files={"Harbor Plans.pdf": _plan_set(), "Book.pdf": _spec_book()})
    settings.update_settings(inbox_auto_import="off")
    assert inbox_actions.auto_import(mid) is None and store.list_projects() == []
    result = client.post(f"/api/inbox/{mid}/action", json={"kind": "start_project"}).json()["result"]
    rec = store.get_project(result["project_id"])
    assert result["auto"] is False and rec["from_inbox"]["auto"] is False
    import plan_index
    plan_index.build(rec["id"])
    rec = store.get_project(result["project_id"])
    assert {r["name"]: r.get("document_role") for r in rec["source_files"]} == {"Harbor Plans.pdf": "drawing", "Book.pdf": "specification"}
    assert len(queued) == 1


@pytest.mark.parametrize("case", ["unverified", "existing", "no_files", "not_an_invite", "actions_off"])
def test_auto_import_leaves_the_click_to_a_person_when_it_should(client, queued, case):
    triage = INVITE if case != "not_an_invite" else {"category": "vendor_quote"}
    files = {} if case == "no_files" else {"Harbor Plans.pdf": _plan_set()}
    if case == "existing":
        store.create_project("Fictional Harbor Clinic", "Fictional Builders", "", "2026-11-20")
    if case == "actions_off":
        settings.update_settings(inbox_actions="off")
    mid = _mail(subject="ITB: Fictional Harbor Clinic", body="Plans attached.", triage=triage, files=files)
    if case == "unverified":
        with inbox.connection() as conn:
            conn.execute("UPDATE messages SET authenticated=0 WHERE id=?", (mid,))
    before = len(store.list_projects())
    assert inbox_actions.auto_import(mid) is None
    assert len(store.list_projects()) == before and inbox.get_message(mid)["action_done"] is None
    shown = client.get(f"/api/inbox/{mid}").json()
    if case in ("unverified", "existing", "no_files"):
        assert shown["action"]["kind"] == "start_project" and shown["auto_import"] is True


def test_new_mail_is_read_then_routed_and_a_failed_read_imports_nothing(client, queued, monkeypatch):
    mid = _mail(subject="ITB: Fictional Harbor Clinic", body="Plans attached.", triage=INVITE,
                files={"Harbor Plans.pdf": _plan_set()})
    with inbox.connection() as conn:
        conn.execute("UPDATE messages SET triage_json=NULL WHERE id=?", (mid,))
    monkeypatch.setattr(inbox, "_ask", lambda *a, **k: None)          # the model could not read it
    assert inbox.read_and_route(mid) is None and store.list_projects() == []
    monkeypatch.setattr(inbox, "_ask", lambda *a, **k: {"category": "bid_invite", "summary": "ITB.", "action": "Start it.",
                                                         "extract": INVITE["extract"]})
    assert client.post(f"/api/inbox/{mid}/triage").json()["triage"]["category"] == "bid_invite"   # "Read it now"
    assert _project_for(mid)["name"] == "Fictional Harbor Clinic"


def test_a_personal_mailbox_puts_the_project_on_its_owners_board(client, queued, monkeypatch):
    from mailboxes import store as boxes
    mid = _mail(subject="ITB: Fictional Harbor Clinic", body="", triage=INVITE, files={"Harbor Plans.pdf": _plan_set()})
    with inbox.connection() as conn:
        conn.execute("UPDATE messages SET mailbox_id='mbx_1', source='gmail' WHERE id=?", (mid,))
    monkeypatch.setattr(boxes, "get", lambda box: {"id": box, "shared": 0, "owner_name": "Sam Estimator"})
    inbox_actions.auto_import(mid)
    assert _project_for(mid)["owner"] == "Sam Estimator"


# ── ready for takeoff ────────────────────────────────────────────────────────

def test_documents_ready_reports_both_readers_and_waits_for_the_spec_book(client, queued, monkeypatch):
    import plan_index
    mid = _mail(subject="ITB", body="", triage=INVITE, files={"Harbor Plans.pdf": _plan_set(), "Specs.pdf": _spec_book()})
    pid = inbox_actions.auto_import(mid)["result"]["project_id"]
    summary = {"state": "ready", "files": [{"name": "Harbor Plans.pdf"}], "pages_read": 4, "pages_total": 4,
               "graph": {"rooms": 4, "tables": 1}}
    monkeypatch.setattr(plan_index, "summary", lambda p, sheets=True: dict(summary))
    spec_state = {"state": "running"}
    monkeypatch.setattr(intake, "state", lambda p, sha: dict(spec_state))
    got = client.get(f"/api/projects/{pid}/documents-ready").json()
    assert got["ready"] is False and got["plans"]["rooms"] == 4 and got["specifications"][0]["state"] == "running"
    assert got["from_inbox"]["auto"] is True
    spec_state.update(state="partial", coverage={"pages_read": 5})
    got = client.get(f"/api/projects/{pid}/documents-ready").json()
    assert got["ready"] is True and got["specifications"][0]["pages_read"] == 5
    assert got["plans"]["failed_files"] == 0 and got["plans"]["scanned_pages"] == 0
    # a "ready" set never hides what could not be read (UX audit #9): the card lists it with Re-read / Open page
    summary.update(files=[{"name": "Harbor Plans.pdf"}, {"name": "Broken.pdf", "error": "cannot open"},
                          {"name": "Old.pdf", "error": "cannot open", "superseded_by": "x"}], scanned_pages=["Harbor Plans.pdf#3"])
    got = client.get(f"/api/projects/{pid}/documents-ready").json()
    assert got["plans"]["failed_files"] == 1 and got["plans"]["scanned_pages"] == 1
    assert client.get("/api/projects/nope/documents-ready").status_code == 404


def test_one_alert_says_the_plans_and_specs_are_read(client, queued, monkeypatch):
    import plan_index
    people = [{"name": "Pat Manager", "email": "pat@acme.example.test", "role": "precon_manager"}]
    monkeypatch.setattr(job_alerts, "people", lambda: people)
    sent = []
    monkeypatch.setattr(job_alerts, "_send", lambda to, subject, text, unsub, key: sent.append((to, subject, text)) or "sent")
    mid = _mail(subject="ITB", body="", triage=INVITE, files={"Harbor Plans.pdf": _plan_set(), "Specs.pdf": _spec_book()},
                sender="Dana Reyes <dana@fictional-builders.example>")
    now = time.time()
    job_alerts.sweep(now - 3600)                    # the first sweep only records what is there
    pid = inbox_actions.auto_import(mid)["result"]["project_id"]
    plans = {"state": "ready", "graph_key": "g1", "finished_at": now, "files": {"a": {"pages": 4}}}
    spec_state = {"state": "running", "requested_at": now}
    monkeypatch.setattr(plan_index, "state", lambda d: dict(plans) if d.name == pid else {})
    monkeypatch.setattr(intake, "state", lambda p, sha: dict(spec_state))
    job_alerts.sweep(now + 60)
    assert [s for s in sent if "read" in s[1]] == []                 # the plans are read, the spec book is not yet
    spec_state.update(state="ready", coverage={"pages_read": 6})
    job_alerts.sweep(now + 120)
    job_alerts.sweep(now + 180)
    mine = [s for s in sent if "read" in s[1]]
    assert [(to, subject) for to, subject, _ in mine] == [("pat@acme.example.test", "Plans and specs read: Fictional Harbor Clinic")]
    text = mine[0][2]
    assert "came in by email and was set up for you (from Dana Reyes)" in text
    assert "4 pages" in text and "Specs.pdf is indexed (6 pages)" in text and "ready for takeoff" in text


def test_a_spec_book_never_started_does_not_hold_the_plans_alert(client, monkeypatch):
    import plan_index
    monkeypatch.setattr(job_alerts, "people", lambda: [{"name": "Pat", "email": "pat@acme.example.test", "role": "lead"}])
    sent = []
    monkeypatch.setattr(job_alerts, "_send", lambda to, subject, text, unsub, key: sent.append(subject) or "sent")
    now = time.time()
    job_alerts.sweep(now - 3600)
    rec = store.create_project("Fictional Depot", "Fictional Builders", "", "")
    store.update_project(rec["id"], source_files=[{"name": "Depot specs.pdf", "sha256": "a" * 64, "kind": "spec"}])
    monkeypatch.setattr(plan_index, "state", lambda d: {"state": "ready", "graph_key": "g", "finished_at": now, "files": {}})
    job_alerts.sweep(now + 60)
    assert sent == ["Plans read: Fictional Depot"]


def test_a_spec_book_with_no_pages_read_is_never_called_indexed():
    line = job_alerts._specs_line([{"name": "Manual.pdf", "state": "partial", "pages": 0},
                                   {"name": "Div 9.pdf", "state": "partial", "pages": 40}])
    assert "Manual.pdf could not be indexed" in line and "Div 9.pdf is indexed (40 pages)" in line
    assert "Some pages of Div 9.pdf could not be read" in line
