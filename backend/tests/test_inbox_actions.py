"""Inbox actions (inbox_actions.py): mail to the company inbox offers ONE click — start a project from a bid invite, add
an addendum, apply a vendor quote's prices — and nothing runs until a person clicks. Plus vendor RFQ sending behind the
company setting, its reply coming back as a quote, and the RFQ quantity preferences. Fictional mail and projects only."""
import json
import time
import uuid

import pdf_fixtures as fitz
import httpx
import pytest
from fastapi.testclient import TestClient

import claude
import config
import inbox
import inbox_actions
import main
import plan_index
import settings
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, ProductRef, ScopeItem, Measure, WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(plan_index, "schedule", lambda pid: None)     # no background plan read in tests
    return TestClient(main.app)


def _pdf(text: str) -> bytes:
    doc = fitz.open()
    doc.new_page(width=300, height=200).insert_text((20, 40), text, fontsize=9)
    out = doc.tobytes()
    doc.close()
    return out


def _mail(*, subject: str, body: str, triage: dict, files: dict | None = None, thread: dict | None = None,
          sender: str = "PM <pm@gc.example.test>") -> str:
    """A message stored as a connected mailbox stores it, already read by the assistant."""
    mid = "msg_" + uuid.uuid4().hex[:16]
    stored = []
    for name, data in (files or {}).items():
        folder = inbox.root() / "files" / mid
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
        stored.append({"name": name, "content_type": "application/pdf", "size": len(data), "stored": name})
    thread = thread or {}
    tri = {"category": triage.get("category", "other"), "summary": "s", "action": "a", "resolution": "",
           "answers_rfi": False, "extract": inbox_actions.clean_extract(triage.get("extract")), "at": time.time()}
    with inbox.connection() as conn:
        conn.execute("INSERT INTO messages (id, provider_id, received_at, stored_at, from_addr, subject, body, thread_kind,"
                     " project_id, ref_id, files_json, authenticated, triage_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (mid, uuid.uuid4().hex, "2026-10-20T22:00:00Z", time.time(), sender, subject, body,
                      thread.get("kind"), thread.get("project_id"), thread.get("ref_id"), json.dumps(stored), 1,
                      json.dumps(tri)))
    return mid


def _agent(client, monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "fictional-shared-agent")
    agent = TestClient(main.app)
    agent.cookies.clear()
    agent.headers["X-Spline-Agent-Token"] = "fictional-shared-agent"
    return agent


# ── start a project from a bid invite ────────────────────────────────────────

def test_a_bid_invite_offers_start_project_and_only_a_persons_click_runs_it(client, monkeypatch):
    mid = _mail(subject="Invitation to Bid: Maple Street Clinic", body="Bids due Nov 3. Plans attached.",
                files={"A101 Floor Plan.pdf": _pdf("A101 FLOOR PLAN")},
                triage={"category": "bid_invite", "extract": {
                    "project_name": "Maple Street Clinic", "gc_company": "Fictional Builders", "gc_contact": "Dana Reyes",
                    "gc_email": "dana@fictional-builders.example", "gc_phone": "555-0100", "bid_due_date": "2026-11-03",
                    "address": "100 Maple St, Springfield"}})
    offered = client.get(f"/api/inbox/{mid}").json()["action"]
    assert offered["kind"] == "start_project" and offered["title"] == "Start project Maple Street Clinic"
    assert offered["files"] == ["A101 Floor Plan.pdf"] and offered["state"] == "proposed"
    assert store.list_projects() == []                                         # proposing created nothing
    agent = _agent(client, monkeypatch)
    refused = agent.post(f"/api/inbox/{mid}/action", json={"kind": "start_project"})
    assert refused.status_code == 403 and store.list_projects() == []          # the assistant cannot run it
    ran = client.post(f"/api/inbox/{mid}/action", json={"kind": "start_project"})
    assert ran.status_code == 200, ran.text
    pid = ran.json()["result"]["project_id"]
    rec = store.get_project(pid)
    assert rec["name"] == "Maple Street Clinic" and rec["gc"] == "Fictional Builders" and rec["bid_due_date"] == "2026-11-03"
    assert rec["address"] == "100 Maple St, Springfield" and rec["gc_email"] == "dana@fictional-builders.example"
    assert rec["gc_attn"] == "Dana Reyes" and rec["gc_phone"] == "555-0100"
    assert [s["name"] for s in rec["source_files"]] == ["A101 Floor Plan.pdf"]
    again = client.post(f"/api/inbox/{mid}/action", json={"kind": "start_project"}).json()
    assert again["replayed"] is True and len(store.list_projects()) == 1       # once per message
    assert client.get(f"/api/inbox/{mid}").json()["action"]["state"] == "done"


def test_inbox_actions_can_be_turned_off_for_the_company(client):
    mid = _mail(subject="ITB: Fictional Depot", body="", triage={"category": "bid_invite"})
    settings.update_settings(inbox_actions="off")
    assert client.get(f"/api/inbox/{mid}").json()["action"] is None
    assert client.post(f"/api/inbox/{mid}/action", json={"kind": "start_project"}).status_code == 403


def test_end_to_end_a_forwarded_invite_is_collected_read_offered_and_started(client, monkeypatch):
    """The whole path with a fake model: the forwarded invite is stored with its plan PDF (as a connected mailbox stores
    it), triage reads it (the plan's text is not read: a 7-page set), the Inbox offers Start project, a click runs it."""
    plan = fitz.open()
    for i in range(7):
        plan.new_page(width=300, height=200).insert_text((20, 40), f"A10{i} FLOOR PLAN", fontsize=9)
    plan_bytes = plan.tobytes()
    plan.close()
    waiting = [{"id": 11, "provider_id": "fwd-0001", "from": "Est <est@fictional-sub.example>", "to": ["in-xyz@inbox.example.test"],
                "cc": [], "subject": "Fwd: ITB - Fictional Library Renovation", "received_at": "2026-10-20T23:00:00Z",
                "text": "Bids due Nov 10 to Fictional Builders. Plans attached.", "authentication": {"dkim": "pass"},
                "attachments": [{"id": "a1", "filename": "Plans.pdf", "content_type": "application/pdf", "size": len(plan_bytes), "inline": False}]}]
    triage = inbox.triage
    w = waiting[0]
    mid = _mail(subject=w["subject"], body=w["text"], triage={}, files={"Plans.pdf": plan_bytes}, sender=w["from"])
    with inbox.connection() as conn:                             # not read yet: triage runs below
        conn.execute("UPDATE messages SET triage_json=NULL WHERE id=?", (mid,))

    seen = {}

    def ask(content, kind="triage", instructions=""):
        seen["content"] = content
        return {"category": "bid_invite", "summary": "Invitation to bid.", "action": "Start the project.", "resolution": "",
                "answers_rfi": False, "extract": {"project_name": "Fictional Library Renovation", "gc_company": "Fictional Builders",
                                                  "bid_due_date": "2026-11-10"}}
    monkeypatch.setattr(inbox, "_ask", ask)
    assert triage(mid)["extract"]["project_name"] == "Fictional Library Renovation"
    assert "[Plans.pdf: 7 pages, not read here]" in seen["content"]
    offered = client.get(f"/api/inbox/{mid}").json()["action"]
    assert offered["kind"] == "start_project" and offered["files"] == ["Plans.pdf"]
    result = client.post(f"/api/inbox/{mid}/action", json={"kind": "start_project"}).json()["result"]
    rec = store.get_project(result["project_id"])
    assert rec["name"] == "Fictional Library Renovation" and rec["bid_due_date"] == "2026-11-10"
    assert result["documents_added"] == 1 and rec["source_files"][0]["name"] == "Plans.pdf"


# ── an addendum for a project we have ────────────────────────────────────────

def test_an_addendum_matches_its_project_adds_revisions_and_is_acknowledged(client, monkeypatch):
    pid = client.post("/api/projects", json={"name": "Fictional Depot Remodel"}).json()["id"]
    client.post(f"/api/projects/{pid}/upload", files={"files": ("A101.pdf", _pdf("A101 FLOOR PLAN rev 0"), "application/pdf")})
    monkeypatch.setattr(inbox, "_ask", lambda content, kind="triage", instructions="": {
        "summary": "Room 104 changes from VCT to LVT.", "scope_changes": ["Room 104 floor finish VCT-1 to LVT-2"]})
    mid = _mail(subject="Addendum 2 - Fictional Depot Remodel", body="See attached revised A101.",
                files={"A101.pdf": _pdf("A101 FLOOR PLAN rev 1")},
                triage={"category": "addendum", "extract": {"project_name": "Fictional Depot Remodel", "addendum_number": "2"}})
    offered = client.get(f"/api/inbox/{mid}").json()["action"]
    assert offered["kind"] == "add_addendum" and offered["project_id"] == pid
    assert offered["title"] == "Add addendum 2 to Fictional Depot Remodel"
    result = client.post(f"/api/inbox/{mid}/action", json={"kind": "add_addendum"}).json()["result"]
    assert result["label"] == "Addendum 2" and result["documents_added"] == 1
    assert result["revised"] == ["A101-2.pdf (revises A101.pdf)"]
    assert result["summary"] == "Room 104 changes from VCT to LVT."
    rec = store.get_project(pid)
    assert rec["addenda"] == ["Addendum 2"] and rec["addenda_log"][0]["scope_changes"] == ["Room 104 floor finish VCT-1 to LVT-2"]


def test_an_addendum_for_no_known_project_asks_which_one(client):
    mid = _mail(subject="Addendum 1", body="Revised finish plan.", files={"A2.pdf": _pdf("A2")},
                triage={"category": "addendum", "extract": {"project_name": "Some Unknown Job"}})
    offered = client.get(f"/api/inbox/{mid}").json()["action"]
    assert offered["kind"] == "add_addendum" and offered["project_id"] == ""
    bad = client.post(f"/api/inbox/{mid}/action", json={"kind": "add_addendum"})
    assert bad.status_code == 422 and "Pick the project" in bad.json()["detail"]


# ── a vendor quote → estimate prices ─────────────────────────────────────────

def _priced_project(client) -> str:
    pid = client.post("/api/projects", json={"name": "Quote Job"}).json()["id"]
    model = WorksheetModel(project_id=pid, project_name="Quote Job", scope_items=[
        ScopeItem(id="s1", finish_tag="LVT-1", measure=Measure(area_sf=900)),
        ScopeItem(id="s2", finish_tag="CPT-1", measure=Measure(area_sf=1800))])
    model.estimate_lines = [
        EstimateLine(id="e1", item="LVT-1", role="finish", unit="sf", qty=972, base_qty=900, waste_pct=8, scope_item_ref="s1", finish_tag="LVT-1"),
        EstimateLine(id="e2", item="CPT-1", role="finish", unit="sf", qty=1944, base_qty=1800, waste_pct=8, scope_item_ref="s2", finish_tag="CPT-1")]
    pipeline.save_model(pid, model)
    return pid


def test_a_vendor_quote_reply_prices_the_lines_it_names_and_keeps_the_quote(client):
    pid = _priced_project(client)
    mid = _mail(subject="RE: RFQ - Quote Job", body="Pricing attached.", files={"Quote 4471.pdf": _pdf("QUOTE 4471")},
                thread={"kind": "rfq", "project_id": pid, "ref_id": "mfr:fictional"}, sender="Rep <rep@vendor.example>",
                triage={"category": "vendor", "extract": {"quote_lines": [
                    {"item": "LVT-1 Fictional Plank 6x48", "price": 3.15, "unit": "SF"},
                    {"item": "CPT-1", "price": 27.0, "unit": "SY"},
                    {"item": "Mystery adhesive", "price": 120, "unit": "PAIL"}]}})
    offered = client.get(f"/api/inbox/{mid}").json()["action"]
    assert offered["kind"] == "apply_quote" and offered["project_id"] == pid
    result = client.post(f"/api/inbox/{mid}/action", json={"kind": "apply_quote"}).json()["result"]
    assert {a["label"]: a["price"] for a in result["applied"]} == {"lvt-1": 3.15, "cpt-1": 3.0}   # 27/SY = 3/SF
    assert [r["item"] for r in result["not_applied"]] == ["Mystery adhesive"]
    assert pipeline.load_model(pid).finish_price_overrides == {"lvt-1": 3.15, "cpt-1": 3.0}
    kept = [s for s in store.get_project(pid)["source_files"] if s["name"] == "Quote 4471.pdf"]
    assert kept and kept[0]["kind"] == "attachment" and kept[0]["role"] == "vendor quote"


def test_a_close_quote_name_is_offered_never_applied():
    model = WorksheetModel(project_id="p", estimate_lines=[EstimateLine(id="e1", item="Rubber Base RB-1", role="base", unit="lf", qty=10)])
    row = inbox_actions.map_quote(model, [{"item": "Rubber Base RB1", "price": 1.1, "unit": "LF"}])[0]
    assert row["label"] == "rubber base rb-1" and row["how"] == "close" and row["apply"] is False


# ── plan links the mail gives ────────────────────────────────────────────────

def test_a_plan_link_is_fetched_only_from_a_public_address_and_only_as_a_pdf_or_zip(monkeypatch):
    monkeypatch.setattr(inbox_actions.socket, "getaddrinfo", lambda host, port: [(None, None, None, None, (
        "10.0.0.5" if host == "intranet.example" else "93.184.216.34", 0))])
    pages = {"https://plans.example/set.pdf": httpx.Response(200, content=b"%PDF-1.7 x", headers={"content-type": "application/pdf"}),
             "https://plans.example/login": httpx.Response(200, content=b"<html>sign in</html>", headers={"content-type": "text/html"}),
             "https://plans.example/go": httpx.Response(302, headers={"location": "https://intranet.example/set.pdf"})}
    client = httpx.Client(transport=httpx.MockTransport(lambda r: pages[str(r.url)]))
    assert inbox_actions.fetch_link("https://plans.example/set.pdf", client=client) == ("set.pdf", b"%PDF-1.7 x")
    with pytest.raises(inbox_actions.LinkRefused, match="sign-in"):
        inbox_actions.fetch_link("https://plans.example/login", client=client)
    with pytest.raises(inbox_actions.LinkRefused, match="not a public address"):
        inbox_actions.fetch_link("https://plans.example/go", client=client)          # a redirect inward is re-checked
    with pytest.raises(inbox_actions.LinkRefused, match="http"):
        inbox_actions.fetch_link("file:///etc/passwd", client=client)


# ── the assistant proposes; the card opens the Inbox ─────────────────────────

def test_the_assistant_proposes_an_inbox_action_as_a_card_it_cannot_run():
    import agent_tools
    result = {"json": {"message_id": "msg_0123456789abcdef", "action": {"kind": "start_project", "state": "proposed",
                                                                        "title": "Start project Maple"}}}
    assert agent_tools.ui_link("propose_inbox_action", {"message_id": "msg_0123456789abcdef"}, result) == {
        "kind": "inbox_action", "message_id": "msg_0123456789abcdef", "action": "start_project", "title": "Start project Maple"}
    assert agent_tools.BY_NAME["propose_inbox_action"]["method"] == "GET"
    assert agent_tools.BY_NAME["draft_rfqs"]["view"] == "rfq_drafts"


# ── vendor RFQs: drafted with the company's quantity preferences, sent only when the company allows it ──

def _rfq_project(client) -> str:
    pid = _priced_project(client)
    model = pipeline.load_model(pid)
    model.products = [ProductRef(id="p1", role="finish", finish_tag="LVT-1", name="Fictional Plank", manufacturer="Fictional Floors"),
                      ProductRef(id="p2", role="finish", finish_tag="CPT-1", name="Fictional Broadloom Carpet", manufacturer="Fictional Mills")]
    pipeline.save_model(pid, model)
    return pid


def test_rfq_lines_show_net_waste_and_carpet_in_square_yards(client):
    pid = _rfq_project(client)
    model = client.post(f"/api/projects/{pid}/rfq").json()
    bodies = "\n".join(d["body"] for d in model["vendor_rfq"]["drafts"])
    # net, waste, rounding and attic stock each on its own line (review 2026-12-03)
    assert "LVT-1: Fictional Floors Fictional Plank — 972 sf\n    net: 900 sf\n    waste: 72 sf (8%)\n    rounding: 0 sf" in bodies
    assert "CPT-1: Fictional Mills Fictional Broadloom Carpet — 216 SY\n    net: 200 SY\n    waste: 16 SY (8%)" in bodies
    assert "attic stock: 0 sf (none called for" in bodies
    settings.update_settings(rfq_quantity_breakdown="off", rfq_carpet_unit="SF")
    plain = "\n".join(d["body"] for d in client.post(f"/api/projects/{pid}/rfq").json()["vendor_rfq"]["drafts"])
    assert "Fictional Broadloom Carpet — 1944 sf" in plain and "net" not in plain


def test_an_rfq_is_sent_only_when_the_company_allows_it_and_only_by_a_person(client, monkeypatch):
    pid = _rfq_project(client)
    drafts = client.post(f"/api/projects/{pid}/rfq").json()["vendor_rfq"]["drafts"]
    vk = drafts[0]["vendor_key"]
    sent = []
    import mail_transport
    monkeypatch.setattr(mail_transport, "available", lambda user: True)
    monkeypatch.setattr(mail_transport, "send", lambda message, *, user, mode=None: (
        sent.append(message), {"via": "mailbox", "mode": "send", "sent": True, "drafted": False})[1])
    off = client.post(f"/api/projects/{pid}/rfq/send", json={"vendor_key": vk, "to": "rep@vendor.example"})
    assert off.status_code == 403 and "Settings" in off.json()["detail"] and sent == []       # drafts only by default
    settings.update_settings(rfq_send="on")
    agent = _agent(client, monkeypatch)
    assert agent.post(f"/api/projects/{pid}/rfq/send", json={"vendor_key": vk, "to": "rep@vendor.example"}).status_code == 403
    ok = client.post(f"/api/projects/{pid}/rfq/send", json={"vendor_key": vk, "to": "rep@vendor.example"})
    assert ok.status_code == 200, ok.text
    assert sent[-1]["thread"] == {"kind": "rfq", "project_id": pid, "ref_id": vk} and sent[-1]["to"] == ["rep@vendor.example"]
    assert store.get_project(pid)["rfq_sent"][-1]["vendor_key"] == vk
    assert client.post(f"/api/projects/{pid}/rfq/send", json={"vendor_key": "nope", "to": "a@b.example"}).status_code == 404


def test_rfq_replies_are_not_listed_as_rfi_replies(client):
    pid = _priced_project(client)
    _mail(subject="RE: RFQ", body="", triage={"category": "vendor"}, thread={"kind": "rfq", "project_id": pid, "ref_id": "sundries"})
    _mail(subject="RE: RFI-1", body="", triage={"category": "rfi_answer"}, thread={"kind": "rfi", "project_id": pid, "ref_id": "rfi_1"})
    assert list(inbox.replies_for_project(pid)) == ["rfi_1"]


def test_a_link_whose_connection_lands_on_a_private_address_is_refused_before_any_body(monkeypatch):
    """The name is checked before the request, but the client resolves it again to connect (DNS rebinding): the address
    actually connected to is checked too, and nothing of the body is read when it is not public."""
    class Stream:
        def __init__(self, ip):
            self.ip = ip

        def get_extra_info(self, key):
            return (self.ip, 443) if key == "server_addr" else None

    read = []
    monkeypatch.setattr(inbox_actions.socket, "getaddrinfo", lambda host, port: [(None, None, None, None, ("93.184.216.34", 0))])

    def answer(request):
        ip = "10.0.0.5" if request.url.path == "/rebound.pdf" else "93.184.216.34"
        return httpx.Response(200, stream=httpx.ByteStream(b"%PDF-1.7 x"), headers={"content-type": "application/pdf"},
                              extensions={"network_stream": Stream(ip)})
    client = httpx.Client(transport=httpx.MockTransport(answer))
    assert inbox_actions.fetch_link("https://plans.example/ok.pdf", client=client)[1] == b"%PDF-1.7 x"
    with pytest.raises(inbox_actions.LinkRefused, match="not public"):
        inbox_actions.fetch_link("https://plans.example/rebound.pdf", client=client)


# ── the assistant finds a quote in job mail and reads it; applying stays the person's click (2026-12-04) ──

def test_job_mail_search_finds_the_quote_and_its_preview_applies_nothing(client):
    pid = _priced_project(client)
    mid = _mail(subject="RE: RFQ - Quote Job", body="Tile pricing from Fictional Tile Co attached.",
                files={"Quote 4471.pdf": _pdf("QUOTE 4471")},
                thread={"kind": "rfq", "project_id": pid, "ref_id": "mfr:fictional"}, sender="Rep <rep@vendor.example>",
                triage={"category": "vendor", "extract": {"quote_lines": [
                    {"item": "LVT-1 Fictional Plank 6x48", "price": 3.15, "unit": "SF"}]}})
    _mail(subject="Lunch", body="no pricing here", triage={"category": "other"})
    hits = client.get("/api/inbox", params={"q": "fictional tile"}).json()["messages"]
    assert [m["id"] for m in hits] == [mid]
    assert client.get("/api/inbox", params={"q": "4471.pdf"}).json()["messages"][0]["id"] == mid   # attachment name
    assert client.get("/api/inbox", params={"q": "tile", "project_id": "other-job"}).json()["messages"] == []
    q = client.get(f"/api/inbox/{mid}/quote").json()
    assert q["status"] == "quote" and q["project_id"] == pid
    assert [r["label"] for r in q["matched"] if r.get("apply")] == ["lvt-1"]
    assert pipeline.load_model(pid).finish_price_overrides == {}                 # read-only: nothing applied
    assert inbox.get_message(mid)["action_done"] is None


def test_the_mail_tools_are_read_only_and_the_assistant_cannot_apply():
    import agent_tools
    from agent_runtime import agent_routes
    for name in ("search_job_mail", "read_mail_quote"):
        spec = agent_tools.BY_NAME[name]
        assert spec["method"] == "GET" and spec["kind"] == "read"
    allowed = agent_routes.ALLOWED
    assert "/api/inbox/{x}/quote" in allowed
    assert not any("mailboxes" in p for p in allowed)          # never connect or manage a mailbox
    with pytest.raises(inbox_actions.ActionError) as e:
        inbox_actions.execute("msg_0000000000000000", "apply_quote", {"role": "agent"})
    assert e.value.status == 403
