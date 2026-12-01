"""The bid to the GC by email and purchase orders to vendors (outbound_docs.py, purchase_orders.py, purchasing_api.py).

owner 2026-10-21: contractors send estimates and proposals and handle purchase orders through the mail connection.
Everything here is drafted for a person and sent only on their click (a draft in their own mailbox by default); a bid
that went out is final unless they confirm a revision; POs exist only on a won project and number uniquely. Fictional
companies, people and projects only."""
import threading

import pytest

import bid_gate
import contacts
import mail_transport
import outbound_docs
import po
import purchase_orders
import settings
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, WorksheetModel
from test_inbox_actions import _agent, _mail, client  # noqa: F401  (fixtures and helpers)


GC = {"name": "Maple Street Clinic", "gc": "Fictional Builders"}
GC_INFO = {"gc_email": "dana@fictional-builders.example", "gc_attn": "Dana Reyes"}


def _project(client, **info) -> str:
    pid = client.post("/api/projects", json=GC).json()["id"]
    store.update_project(pid, **{**GC_INFO, **info})
    return pid


@pytest.fixture
def sent(monkeypatch):
    """mail_transport.send recorded instead of run, with the mode the company setting gives it; the documents built as
    small fixtures (the PDF renderer is a host dependency, not what these tests check)."""
    calls = []

    def fake_send(message, *, user, mode=None):
        calls.append({"message": message, "user": user, "mode": mail_transport.mode_for(mode)})
        return {"via": "gmail", "mode": mail_transport.mode_for(mode), "sent": False, "drafted": True,
                "mailbox": "est@fictional-floors.example", "id": "d1"}
    monkeypatch.setattr(mail_transport, "send", fake_send)
    monkeypatch.setattr(mail_transport, "available", lambda user: True)
    monkeypatch.setattr(outbound_docs, "render", lambda pid, key, **kw: (f"{key}.bin", key.encode(), "application/octet-stream"))
    # the readiness gate is its own subject (tests/test_bid_gate.py); these tests send a bid it has cleared
    monkeypatch.setattr(bid_gate, "for_project", lambda pid, **kw: {"blockers": [], "warnings": []})
    monkeypatch.setattr(purchase_orders, "document_pdf", lambda pid, value: b"%PDF-fixture " + value["number"].encode())
    return calls


# ── the proposal to the GC ────────────────────────────────────────────────────

def test_compose_starts_from_the_gc_contact_then_the_gcs_people(client):
    pid = _project(client)
    company = contacts.add_company({"name": "Fictional Builders", "kind": "gc", "domains": ["fictional-builders.example"]})
    contacts.save_person(None, {"name": "Sam Ortiz", "email": "sam@fictional-builders.example", "role": "Estimator",
                                "company_id": company["id"]})
    out = client.get(f"/api/projects/{pid}/proposal/email").json()
    assert out["to"] == ["dana@fictional-builders.example"]
    assert [s["email"] for s in out["suggestions"]] == ["dana@fictional-builders.example", "sam@fictional-builders.example"]
    assert "Maple Street Clinic" in out["subject"] and out["text"].startswith("Hi Dana,")
    assert out["selected"] == ["proposal_pdf"] and {d["key"] for d in out["documents"]} == set(outbound_docs.DOCUMENTS)
    assert out["already_sent"] is None


def test_the_proposal_goes_as_a_draft_with_its_documents_and_is_recorded(client, sent):
    pid = _project(client)
    r = client.post(f"/api/projects/{pid}/proposal/send", json={
        "to": ["dana@fictional-builders.example"], "cc": ["sam@fictional-builders.example"],
        "subject": "Proposal: Maple Street Clinic", "text": "Attached.", "documents": ["proposal_pdf", "estimate_xlsx"]})
    assert r.status_code == 200, r.text
    (call,) = sent
    assert call["mode"] == "draft"                    # the company default: a draft in the person's own mailbox
    assert [a["filename"] for a in call["message"]["attachments"]] == ["proposal_pdf.bin", "estimate_xlsx.bin"]
    assert call["message"]["thread"] == {"kind": "proposal", "project_id": pid, "ref_id": "proposal"}
    log = store.get_project(pid)["proposal_sent"]
    assert log[-1]["to"] == ["dana@fictional-builders.example"] and log[-1]["documents"] == ["proposal_pdf", "estimate_xlsx"]
    assert log[-1]["drafted"] and not log[-1]["sent"] and r.json()["mark_submitted"]
    assert store.get_project(pid).get("status") != "submitted"   # marking submitted is the person's own step


def test_a_bid_that_went_out_needs_the_person_to_confirm_a_revision(client, sent):
    pid = _project(client)
    body = {"to": ["dana@fictional-builders.example"], "documents": ["proposal_pdf"], "text": "x"}
    assert client.post(f"/api/projects/{pid}/proposal/send", json=body).status_code == 200
    again = client.post(f"/api/projects/{pid}/proposal/send", json=body)
    assert again.status_code == 409 and again.json()["detail"]["code"] == "already_sent"
    assert "final" in again.json()["detail"]["message"] and len(sent) == 1
    ok = client.post(f"/api/projects/{pid}/proposal/send", json={**body, "confirm_resend": True})
    assert ok.status_code == 200 and ok.json()["revision_of"] and len(sent) == 2
    # a bid marked submitted outside OpenTakeoff counts as gone out too
    other = _project(client, status="submitted")
    assert client.post(f"/api/projects/{other}/proposal/send", json=body).status_code == 409


def test_the_assistant_drafts_the_proposal_email_and_never_sends_it(client, sent, monkeypatch):
    pid = _project(client)
    agent = _agent(client, monkeypatch)
    r = agent.post(f"/api/projects/{pid}/proposal/email-draft",
                   json={"to": ["sam@fictional-builders.example"], "text": "Our bid, attached.",
                         "documents": ["proposal_pdf", "bid_summary_pdf"]})
    assert r.status_code == 200 and sent == [] and "nothing was sent" in r.json()["next"].lower()
    out = client.get(f"/api/projects/{pid}/proposal/email").json()
    assert out["to"] == ["sam@fictional-builders.example"] and out["selected"] == ["proposal_pdf", "bid_summary_pdf"]
    refused = agent.post(f"/api/projects/{pid}/proposal/send", json={"to": ["sam@fictional-builders.example"]})
    assert refused.status_code == 403 and sent == []
    assert agent.post(f"/api/projects/{pid}/proposal/email-draft", json={"to": ["not-an-address"]}).status_code == 422
    assert agent.post(f"/api/projects/{pid}/proposal/email-draft", json={"bcc": ["x@y.example"]}).status_code == 422


def test_a_person_without_edit_access_cannot_send_the_bid(client, sent, monkeypatch):
    import project_access
    pid = _project(client)
    monkeypatch.setattr(project_access, "can_access", lambda project_id, user, need: need == "read")
    r = client.post(f"/api/projects/{pid}/proposal/send", json={"to": ["dana@fictional-builders.example"]})
    assert r.status_code == 403 and sent == []
    assert client.post(f"/api/projects/{pid}/purchase-orders", json={}).status_code == 403


# ── purchase orders ───────────────────────────────────────────────────────────

def _orders(*vendors):
    return {"orders": [{"vendor": v, "known_cost": "250.00", "total": "250.00", "lines": [
        {"vendor": v, "item": "LVT-1 Fictional Plank", "finish_tag": "LVT-1", "category": "material", "cost_code": "09 65",
         "qty": "100", "unit": "SF", "unit_cost": "2.50", "extended": "250.00", "warning": ""}]} for v in vendors],
            "currency": "USD", "freeze": None}


def _won(client, monkeypatch, *vendors) -> str:
    pid = _project(client, status="won", address="100 Example Ave, Springfield")
    monkeypatch.setattr(po, "build_pos", lambda project_id, **kw: _orders(*vendors))
    return pid


def test_purchase_orders_come_only_from_an_awarded_bid(client, monkeypatch):
    pid = _project(client)
    monkeypatch.setattr(po, "build_pos", lambda project_id, **kw: _orders("Fictional Floor Supply"))
    r = client.post(f"/api/projects/{pid}/purchase-orders", json={})
    assert r.status_code == 409 and "won" in r.json()["detail"]


def test_draft_pos_one_per_vendor_numbered_from_the_company_setting(client, monkeypatch):
    settings.update_settings(po_prefix="FF-", po_start_number=5000)
    pid = _won(client, monkeypatch, "Fictional Floor Supply", "Fictional Tile Supply")
    created = client.post(f"/api/projects/{pid}/purchase-orders", json={}).json()["created"]
    assert [c["number"] for c in created] == ["FF-5000", "FF-5001"]
    assert all(c["status"] == "draft" and c["ship_to"].startswith("100 Example") for c in created)
    assert created[0]["totals"] == {"known_cost": "250.00", "total": "250.00", "unpriced": 0}
    again = client.post(f"/api/projects/{pid}/purchase-orders", json={}).json()
    assert again["created"] == [] and len(again["skipped"]) == 2      # an open PO per vendor is not doubled


def test_po_numbers_are_unique_under_concurrent_creation(client):
    settings.update_settings(po_prefix="PO-", po_start_number=1001)
    numbers, threads = [], []
    lock = threading.Lock()

    def take():
        n = purchase_orders.next_number()
        with lock:
            numbers.append(n)
    for _ in range(40):
        threads.append(threading.Thread(target=take))
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(numbers)) == 40 and sorted(int(n[3:]) for n in numbers) == list(range(1001, 1041))


def test_po_status_moves_only_forward_and_closed_pos_stay_closed(client, monkeypatch):
    pid = _won(client, monkeypatch, "Fictional Floor Supply")
    p = client.post(f"/api/projects/{pid}/purchase-orders", json={}).json()["created"][0]
    url = f"/api/projects/{pid}/purchase-orders/{p['id']}"
    assert client.post(url + "/status", json={"status": "received"}).status_code == 409   # draft cannot be received
    edited = client.patch(url, json={"lines": [{**p["lines"][0], "qty": "120"}], "required_date": "2026-11-20"}).json()
    assert edited["totals"]["total"] == "300.00" and edited["required_date"] == "2026-11-20"
    assert client.post(url + "/status", json={"status": "sent"}).json()["status"] == "sent"
    assert client.patch(url, json={"lines": []}).status_code == 409                       # lines freeze once sent
    assert client.post(url + "/status", json={"status": "acknowledged", "expected_date": "2026-12-01"}).json()["expected_date"] == "2026-12-01"
    assert client.post(url + "/status", json={"status": "partially_received"}).status_code == 200
    assert client.post(url + "/status", json={"status": "received"}).status_code == 200
    assert client.post(url + "/status", json={"status": "cancelled"}).status_code == 409
    assert client.post(url + "/status", json={"status": "shipped"}).status_code == 422
    assert [h["status"] for h in client.get(url).json()["history"]][-4:] == ["sent", "acknowledged", "partially_received", "received"]


def test_a_po_is_sent_by_a_person_with_its_pdf_and_threads_its_reply(client, monkeypatch, sent):
    pid = _won(client, monkeypatch, "Fictional Floor Supply")
    p = client.post(f"/api/projects/{pid}/purchase-orders", json={}).json()["created"][0]
    url = f"/api/projects/{pid}/purchase-orders/{p['id']}"
    assert client.post(url + "/send", json={}).status_code == 422                          # no vendor email yet
    agent = _agent(client, monkeypatch)
    assert agent.post(url + "/send", json={"to": "orders@fictional-supply.example"}).status_code == 403
    assert sent == []
    client.patch(url, json={"vendor_email": "orders@fictional-supply.example"})
    r = client.post(url + "/send", json={}).json()
    (call,) = sent
    assert call["mode"] == "draft" and call["message"]["to"] == ["orders@fictional-supply.example"]
    assert call["message"]["attachments"][0]["filename"] == f"{p['number']}.pdf"
    assert call["message"]["thread"] == {"kind": "po", "project_id": pid, "ref_id": p["id"]}
    assert r["purchase_order"]["status"] == "sent" and r["purchase_order"]["sent"][-1]["drafted"]
    again = client.post(url + "/send", json={})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "already_sent" and len(sent) == 1


def test_a_vendor_acknowledgement_is_one_click_to_the_pos_status(client, monkeypatch, sent):
    pid = _won(client, monkeypatch, "Fictional Floor Supply")
    p = client.post(f"/api/projects/{pid}/purchase-orders", json={}).json()["created"][0]
    client.post(f"/api/projects/{pid}/purchase-orders/{p['id']}/status", json={"status": "sent"})
    mid = _mail(subject=f"RE: Purchase order {p['number']}", sender="Orders <orders@fictional-supply.example>",
                body=f"Confirming {p['number']}. Ships 2026-11-18. Cove base backordered two weeks.",
                triage={"category": "po_acknowledgement", "extract": {
                    "po_number": p["number"], "ship_date": "2026-11-18", "backorders": ["Cove base, two weeks"]}})
    offered = client.get(f"/api/inbox/{mid}").json()["action"]
    assert offered["kind"] == "acknowledge_po" and offered["po_id"] == p["id"] and offered["project_id"] == pid
    assert "2026-11-18" in offered["detail"] and "Cove base" in offered["detail"]
    assert purchase_orders.read(pid, p["id"])["status"] == "sent"                           # nothing until the click
    assert _agent(client, monkeypatch).post(f"/api/inbox/{mid}/action", json={"kind": "acknowledge_po"}).status_code == 403
    result = client.post(f"/api/inbox/{mid}/action", json={"kind": "acknowledge_po"}).json()["result"]
    after = purchase_orders.read(pid, p["id"])
    assert result["status"] == after["status"] == "acknowledged" and after["expected_date"] == "2026-11-18"
    assert after["acknowledgements"][-1]["backorders"] == ["Cove base, two weeks"] and sent == []
    # a number no PO of ours carries offers nothing
    stray = _mail(subject="Order confirmation PO-99999", body="Confirming PO-99999.",
                  triage={"category": "po_acknowledgement", "extract": {"po_number": "PO-99999"}})
    assert client.get(f"/api/inbox/{stray}").json()["action"] is None


def test_a_person_who_cannot_edit_the_project_cannot_acknowledge_its_po(client, monkeypatch):
    import inbox_actions
    pid = _won(client, monkeypatch, "Fictional Floor Supply")
    p = client.post(f"/api/projects/{pid}/purchase-orders", json={}).json()["created"][0]
    mid = _mail(subject=f"Ack {p['number']}", body=f"Confirming {p['number']}.",
                triage={"category": "po_acknowledgement", "extract": {"po_number": p["number"]}})
    with pytest.raises(inbox_actions.ActionError) as refused:
        inbox_actions.execute(mid, "acknowledge_po", {"name": "Someone Else", "role": "estimator"}, pid)
    assert refused.value.status == 403 and purchase_orders.read(pid, p["id"])["status"] == "draft"


def test_the_ack_fields_are_typed(monkeypatch):
    import inbox_actions
    ext = inbox_actions.clean_extract({"ship_date": "Nov 18", "backorders": ["Base", 7, ""]})
    assert ext["ship_date"] == "" and ext["backorders"] == ["Base"]
    assert "PO-1004" in purchase_orders.numbers_in("Re: your P.O. PO-1004, shipping Friday")


def test_a_real_awarded_bid_builds_its_po_lines(client):
    """No po.build_pos stand-in: the bid as frozen at award, through the pricing engine, into a PO."""
    pid = client.post("/api/projects", json={"name": "Real PO Job"}).json()["id"]
    pipeline.save_model(pid, WorksheetModel(project_id=pid, project_name="Real PO Job", estimate_lines=[
        EstimateLine(id="e1", item="Fictional Plank LVT", role="finish", unit="sf", qty=100)]))
    client.post(f"/api/projects/{pid}/accept-bid", json={})
    out = client.post(f"/api/projects/{pid}/purchase-orders", json={}).json()
    assert len(out["created"]) == 1 and out["created"][0]["lines"][0]["item"] == "Fictional Plank LVT"
    assert float(out["created"][0]["lines"][0]["qty"]) == 100 and out["created"][0]["bid_number"] == 1
