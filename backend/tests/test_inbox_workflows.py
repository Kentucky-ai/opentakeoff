"""Inbound job mail beyond invites, addenda and vendor quotes (owner 2026-10-21: contractors get mail from GCs, subs and
vendors, and the app handles all of it): a sub's bid, an award, a PO or subcontract to us, a change order request, a bid
result, a schedule notice. Each is read into a typed extract (amounts only where the mail states them), offered as ONE
action, and run only on a person's click. Plus the contacts directory the inbox learns from and matches projects with.
Fictional mail, companies and projects only."""
import json
import time
import uuid

import pytest

import contacts
import inbox
import inbox_actions
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import BidAlternate, EstimateLine, WorksheetModel
from test_inbox_actions import _agent, _mail, _pdf, client  # noqa: F401  (fixtures and helpers)


# ── reading what a message says ──────────────────────────────────────────────

def test_each_category_reads_into_a_typed_extract():
    ext = inbox_actions.clean_extract({
        "project_name": "Harbor Point Lofts", "bid_due_date": "2026-11-14", "bid_due_time": "14:00",
        "bid_packages": ["09 65 00 Resilient Flooring", "09 30 00 Tiling", ""], "prebid_meeting": "Nov 4, 10am, site trailer",
        "sub_company": "Fictional Tile Co", "trade": "Tile", "base_amount": "$48,200.00",
        "alternates": [{"label": "ALT 1", "description": "porcelain in lieu of ceramic", "amount": "(2,150)"}],
        "exclusions": ["Floor prep beyond 1/8\" in 10'", "Bonds"], "valid_through": "2026-12-31",
        "po_number": "PO-7781", "contract_amount": "$61,500", "retainage_pct": "10%", "award_date": "2026-11-20",
        "co_number": "PCO 14", "co_kind": "PCO", "co_amount": "$3,400", "respond_by": "2026-12-01",
        "result": "not_low", "events": [{"what": "Mobilization", "date": "2027-01-05", "time": "07:00"},
                                         {"what": "no date", "date": "soon"}]})
    assert ext["bid_due_time"] == "14:00" and ext["bid_packages"] == ["09 65 00 Resilient Flooring", "09 30 00 Tiling"]
    assert ext["base_amount"] == 48200.0 and ext["alternates"][0]["amount"] == -2150.0
    assert ext["contract_amount"] == 61500.0 and ext["retainage_pct"] == 10.0 and ext["po_number"] == "PO-7781"
    assert ext["co_amount"] == 3400.0 and ext["co_kind"] == "pco"
    assert ext["result"] == "lost" and ext["events"] == [{"what": "Mobilization", "date": "2027-01-05", "time": "07:00"}]
    assert inbox_actions.clean_extract({"co_kind": "invoice"})["co_kind"] == ""
    assert inbox_actions.clean_category("vendor") == "vendor_quote"     # stored before 2026-10-21
    assert inbox_actions.clean_category("award") == "award" and inbox_actions.clean_category("spam") == "other"
    assert inbox_actions.clean_extract({"bid_due_time": "2pm", "bid_due_date": "Nov 14"})["bid_due_time"] == ""


def test_an_amount_the_mail_does_not_state_is_never_kept():
    text = "Please find our proposal for the tile scope: base bid $48,200.00. Retainage per subcontract."
    ext = inbox_actions.clean_extract({"base_amount": "$48,200", "contract_amount": "$52,000", "retainage_pct": "10",
                                       "alternates": [{"label": "ALT 1", "amount": "$1,900"}]}, grounding=text)
    assert ext["base_amount"] == 48200.0
    assert ext["contract_amount"] is None and ext["retainage_pct"] is None and ext["alternates"][0]["amount"] is None


def test_triage_keeps_only_stated_amounts_and_learns_the_sender(client, monkeypatch):
    mid = "msg_" + uuid.uuid4().hex[:16]
    with inbox.connection() as conn:
        conn.execute("INSERT INTO messages (id, provider_id, received_at, stored_at, from_addr, subject, body, files_json,"
                     " authenticated) VALUES (?,?,?,?,?,?,?,?,1)",
                     (mid, uuid.uuid4().hex, "2026-10-21T15:00:00Z", time.time(),
                      "Lee Park <lee@fictional-tile.example>", "Tile bid - Harbor Point Lofts",
                      "Our base bid is $48,200. Alternate 1 deduct available on request.", "[]"))
    monkeypatch.setattr(inbox, "_ask", lambda *a, **kw: {
        "category": "sub_quote", "summary": "s", "action": "a",
        "extract": {"sub_company": "Fictional Tile Co", "trade": "Tile", "base_amount": "$48,200",
                    "alternates": [{"label": "ALT 1", "amount": "-$2,150"}]}})
    tri = inbox.triage(mid)
    assert tri["category"] == "sub_quote" and tri["extract"]["base_amount"] == 48200.0
    assert tri["extract"]["alternates"][0]["amount"] is None          # the mail never states it
    co = contacts.company_for_email("lee@fictional-tile.example")
    assert co and co["name"] == "Fictional Tile Co" and co["kind"] == "sub" and co["domains"] == ["fictional-tile.example"]


# ── nothing without a person's click ──────────────────────────────────────────

def _won_ready(client, name="Award Job") -> str:
    return client.post("/api/projects", json={"name": name, "gc": "Fictional Builders"}).json()["id"]


def test_proposals_change_nothing_and_the_assistant_cannot_run_them(client, monkeypatch):
    pid = _won_ready(client)
    mid = _mail(subject="Award Job - Notice of Intent to Award", body="We intend to award Award Job to you for $61,500.",
                triage={"category": "award", "extract": {"project_name": "Award Job", "contract_amount": "$61,500"}})
    offered = client.get(f"/api/inbox/{mid}").json()["action"]
    assert offered["kind"] == "mark_awarded" and offered["project_id"] == pid and "$61,500.00" in offered["detail"]
    assert store.get_project(pid)["status"] != "won"
    agent = _agent(client, monkeypatch)
    r = agent.post(f"/api/inbox/{mid}/action", json={"kind": "mark_awarded"})
    assert r.status_code == 403 and store.get_project(pid)["status"] != "won"
    assert client.post(f"/api/inbox/{mid}/action", json={"kind": "log_change_order"}).status_code == 409


# ── each action ───────────────────────────────────────────────────────────────

def test_a_bid_invite_sets_the_due_time_packages_and_meetings(client):
    mid = _mail(subject="ITB: Harbor Point Lofts", body="Bids due 11/14 at 2:00 PM.",
                triage={"category": "bid_invite", "extract": {
                    "project_name": "Harbor Point Lofts", "project_number": "HPL-2201", "gc_company": "Fictional Builders",
                    "gc_email": "est@fictional-builders.example", "bid_due_date": "2026-11-14", "bid_due_time": "14:00",
                    "bid_packages": ["Resilient Flooring", "Tile"], "prebid_meeting": "Nov 4, 10am, site trailer",
                    "site_walk": "Nov 6 by appointment"}})
    result = client.post(f"/api/inbox/{mid}/action", json={"kind": "start_project"}).json()["result"]
    rec = store.get_project(result["project_id"])
    assert rec["bid_due_date"] == "2026-11-14" and rec["bid_due_time"] == "14:00" and rec["project_number"] == "HPL-2201"
    assert rec["bid_packages"] == ["Resilient Flooring", "Tile"] and rec["prebid_meeting"].startswith("Nov 4")
    assert rec["site_walk"] == "Nov 6 by appointment"


def _estimate_with_alternate(client, name="Sub Job") -> str:
    pid = client.post("/api/projects", json={"name": name}).json()["id"]
    model = WorksheetModel(project_id=pid, project_name=name,
                           estimate_lines=[EstimateLine(id="e1", item="LVT-1", role="finish", unit="sf", qty=100)],
                           alternates=[BidAlternate(id="alt-1", label="ALT 1", description="porcelain", kind="deduct")])
    pipeline.save_model(pid, model)
    return pid


def test_a_sub_quote_lands_as_a_subcontract_line_with_its_matching_alternate(client):
    pid = _estimate_with_alternate(client)
    mid = _mail(subject="Sub Job - tile proposal", body="Base $48,200. Alternate #1 deduct (2,150). ALT 3 add $900.",
                files={"Tile proposal.pdf": _pdf("TILE PROPOSAL")}, sender="Lee <lee@fictional-tile.example>",
                triage={"category": "sub_quote", "extract": {
                    "project_name": "Sub Job", "sub_company": "Fictional Tile Co", "trade": "Tile", "base_amount": 48200,
                    "alternates": [{"label": "Alternate #1", "amount": "(2,150)"}, {"label": "ALT 3", "amount": "$900"}],
                    "exclusions": ["Bonds"], "valid_through": "2026-12-31"}})
    offered = client.get(f"/api/inbox/{mid}").json()["action"]
    assert offered["kind"] == "apply_sub_quote" and offered["project_id"] == pid
    result = client.post(f"/api/inbox/{mid}/action", json={"kind": "apply_sub_quote"}).json()["result"]
    addons = {a.name: a for a in pipeline.load_model(pid).addons}
    base = addons["Fictional Tile Co — Tile"]
    assert base.section == "subcontract" and base.unit_cost == 48200 and base.qty == 1 and not base.alternate
    assert "Bonds" in base.note and "2026-12-31" in base.note
    alt = addons["Fictional Tile Co — ALT 1"]
    assert alt.alternate == "alt-1" and alt.credit and alt.unit_cost == -2150
    assert [n["item"] for n in result["not_applied"]] == ["ALT 3"] and result["kept_files"] == ["Tile proposal.pdf"]
    again = client.post(f"/api/inbox/{mid}/action", json={"kind": "apply_sub_quote"}).json()
    assert again["replayed"] and len(pipeline.load_model(pid).addons) == 2


def test_a_sub_quote_with_no_stated_amount_is_added_unpriced(client):
    pid = _estimate_with_alternate(client, "Unpriced Job")
    mid = _mail(subject="Unpriced Job - flooring", body="Pricing to follow.",
                triage={"category": "sub_quote", "extract": {"project_name": "Unpriced Job", "sub_company": "Fictional Floors"}})
    result = client.post(f"/api/inbox/{mid}/action", json={"kind": "apply_sub_quote"}).json()["result"]
    assert result["unpriced"] and pipeline.load_model(pid).addons[0].unit_cost is None


def test_an_award_marks_the_project_won_with_what_the_mail_states(client):
    pid = _won_ready(client)
    mid = _mail(subject="Award Job - LOI", body="Letter of intent attached. PO-7781 to follow. Contract $61,500.",
                files={"LOI.pdf": _pdf("LETTER OF INTENT")},
                triage={"category": "award", "extract": {"project_name": "Award Job", "contract_amount": 61500,
                                                         "po_number": "PO-7781", "award_date": "2026-11-20"}})
    result = client.post(f"/api/inbox/{mid}/action", json={"kind": "mark_awarded"}).json()["result"]
    rec = store.get_project(pid)
    assert rec["status"] == "won" and rec["award"]["total"] == 61500 and rec["award"]["date"] == "2026-11-20"
    assert rec["award"]["po_number"] == "PO-7781" and rec["award"]["source"] == "inbox" and result["kept_files"] == ["LOI.pdf"]
    # a second award mail keeps the first award
    mid2 = _mail(subject="Award Job - award", body="Awarded for $70,000.",
                 triage={"category": "award", "extract": {"project_name": "Award Job", "contract_amount": 70000}})
    r2 = client.post(f"/api/inbox/{mid2}/action", json={"kind": "mark_awarded", "project_id": pid}).json()["result"]
    assert r2["already_won"] and store.get_project(pid)["award"]["total"] == 61500


def test_a_customer_po_is_recorded_and_wins_the_project(client):
    pid = _won_ready(client, "PO Job")
    mid = _mail(subject="PO Job - Purchase Order PO-9902", body="PO-9902 for $58,000, retainage 10%.",
                files={"PO-9902.pdf": _pdf("PURCHASE ORDER")},
                triage={"category": "customer_po", "extract": {
                    "project_name": "PO Job", "po_number": "PO-9902", "contract_amount": 58000, "retainage_pct": 10,
                    "scope_note": "Resilient flooring per bid dated 11/14"}})
    offered = client.get(f"/api/inbox/{mid}").json()["action"]
    assert offered["kind"] == "record_customer_po" and offered["title"].startswith("Record PO PO-9902")
    result = client.post(f"/api/inbox/{mid}/action", json={"kind": "record_customer_po"}).json()["result"]
    rec = store.get_project(pid)
    po = rec["customer_po"]
    assert po["number"] == "PO-9902" and po["amount"] == 58000 and po["retainage_pct"] == 10 and po["documents"] == ["PO-9902.pdf"]
    assert rec["status"] == "won" and rec["award"]["po_number"] == "PO-9902" and result["marked_won"]


def test_a_change_order_request_becomes_a_draft_change_order(client, monkeypatch):
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    pid = client.post("/api/projects", json={"name": "CO Job"}).json()["id"]
    pipeline.save_model(pid, WorksheetModel(project_id=pid, project_name="CO Job", estimate_lines=[
        EstimateLine(id="e1", item="Widget", role="finish", unit="ea", qty=10)]))
    mid = _mail(subject="CO Job - PCO 14 add corridor LVT", body="Please price PCO 14 by 12/1. Owner budget $3,400.",
                files={"PCO 14.pdf": _pdf("PCO 14")},
                triage={"category": "change_order_request", "extract": {
                    "project_name": "CO Job", "co_number": "14", "co_kind": "pco", "co_title": "Add corridor LVT",
                    "co_amount": 3400, "respond_by": "2026-12-01", "requested_by": "Dana Reyes"}})
    # the ledger prices against the bid as submitted: not yet
    early = client.post(f"/api/inbox/{mid}/action", json={"kind": "log_change_order"})
    assert early.status_code == 409 and "submitted" in early.json()["detail"]
    assert client.post(f"/api/projects/{pid}/status", json={"status": "submitted"}).status_code == 200
    result = client.post(f"/api/inbox/{mid}/action", json={"kind": "log_change_order"}).json()["result"]
    co = result["change_order"]
    assert co["status"] == "draft" and co["title"] == "PCO 14: Add corridor LVT"
    assert co["request"]["number"] == "14" and co["request"]["kind"] == "pco" and co["request"]["respond_by"] == "2026-12-01"
    assert co["request"]["stated_amount"] == "$3,400.00" and co["request"]["documents"] == ["PCO 14.pdf"]
    orders = client.get(f"/api/projects/{pid}/change-orders").json()["orders"]
    assert [o["id"] for o in orders] == [co["id"]] and orders[0]["lines"] == []      # nothing priced


def test_a_bid_result_records_lost_and_never_overrides_a_win(client):
    pid = _won_ready(client, "Result Job")
    mid = _mail(subject="Result Job - bid results", body="Thank you for bidding; the work went to another firm.",
                triage={"category": "bid_result", "extract": {"project_name": "Result Job", "result": "lost",
                                                              "result_note": "awarded to another firm"}})
    result = client.post(f"/api/inbox/{mid}/action", json={"kind": "record_bid_result"}).json()["result"]
    rec = store.get_project(pid)
    assert rec["status"] == "lost" and rec["bid_result"]["note"] == "awarded to another firm" and result["status"] == "lost"
    won = _won_ready(client, "Won Job")
    store.update_project(won, status="won")
    mid2 = _mail(subject="Won Job - results", body="Not low.",
                 triage={"category": "bid_result", "extract": {"project_name": "Won Job", "result": "lost"}})
    assert client.post(f"/api/inbox/{mid2}/action", json={"kind": "record_bid_result"}).status_code == 409
    assert store.get_project(won)["status"] == "won"
    pp = _won_ready(client, "Paused Job")
    mid3 = _mail(subject="Paused Job - on hold", body="Owner has postponed the project.",
                 triage={"category": "bid_result", "extract": {"project_name": "Paused Job", "result": "postponed"}})
    client.post(f"/api/inbox/{mid3}/action", json={"kind": "record_bid_result"})
    assert store.get_project(pp)["bid_result"]["result"] == "postponed" and store.get_project(pp)["status"] != "lost"


def test_schedule_dates_land_on_the_timeline_once(client):
    pid = _won_ready(client, "Schedule Job")
    ext = {"project_name": "Schedule Job", "events": [{"what": "Mobilization", "date": "2027-01-05", "time": "07:00"},
                                                      {"what": "Level 2 turnover", "date": "2027-01-19"}]}
    mid = _mail(subject="Schedule Job - mobilization", body="Mobilize 1/5 at 7am.", triage={"category": "schedule", "extract": ext})
    client.post(f"/api/inbox/{mid}/action", json={"kind": "add_schedule_note"})
    mid2 = _mail(subject="Schedule Job - reminder", body="Reminder: mobilize 1/5.", triage={"category": "schedule", "extract": ext})
    again = client.post(f"/api/inbox/{mid2}/action", json={"kind": "add_schedule_note", "project_id": pid}).json()["result"]
    timeline = store.get_project(pid)["timeline"]
    assert [(e["what"], e["date"]) for e in timeline] == [("Mobilization", "2027-01-05"), ("Level 2 turnover", "2027-01-19")]
    assert again["added"] == []


# ── which project ─────────────────────────────────────────────────────────────

def test_the_senders_company_tips_an_ambiguous_project_match(client):
    a = client.post("/api/projects", json={"name": "Riverside Medical Center", "gc": "Fictional Builders"}).json()["id"]
    store.update_project(a, gc_email="dana@fictional-builders.example")
    b = client.post("/api/projects", json={"name": "Riverside Medical Centre", "gc": "Other Fictional GC"}).json()["id"]
    msg = {"id": "m1", "from": "Bob <bob@fictional-builders.example>", "subject": "Schedule", "body": ""}
    ext = {"project_name": "Riverside Medical"}
    pid, cands = inbox_actions.match_project(msg, ext)
    assert pid == "" and {c["id"] for c in cands} == {a, b}
    contacts.learn_from_projects()
    pid, _c = inbox_actions.match_project(msg, ext)
    assert pid == a


def test_the_jobsite_address_and_an_earlier_message_in_the_conversation_match(client):
    pid = client.post("/api/projects", json={"name": "Elm Office Buildout"}).json()["id"]
    store.update_project(pid, address="2200 Elm Street, Suite 4, Springfield")
    assert inbox_actions.match_project({"id": "x", "from": "", "subject": "Mobilization",
                                        "body": "Site: 2200 Elm St."}, {})[0] == pid
    other = client.post("/api/projects", json={"name": "Fictional Plaza"}).json()["id"]
    first = _mail(subject="Bid Package 3 questions", body="See attached.",
                  triage={"category": "question", "extract": {}}, thread={"kind": "rfi", "project_id": other})
    assert first
    reply = {"id": "y", "from": "", "subject": "RE: Bid Package 3 questions", "body": "One more thing."}
    assert inbox_actions.match_project(reply, {})[0] == other


# ── the contacts directory ────────────────────────────────────────────────────

def test_contacts_dedupe_by_domain_and_name_and_skip_free_mail(client):
    tri = {"category": "bid_invite", "extract": {"gc_company": "Fictional Builders, Inc.", "gc_email": "",
                                                 "gc_phone": "555-0100"}}
    contacts.learn_from_message({"from": "Dana Reyes <dana@fictional-builders.example>"}, tri)
    contacts.learn_from_message({"from": "bob@fictional-builders.example"}, {"category": "addendum", "extract": {}})
    contacts.learn_from_message({"from": "Pat <pat.estimator@gmail.com>"},
                                {"category": "bid_invite", "extract": {"gc_company": "Fictional Builders"}})
    d = contacts.directory()
    assert len(d["companies"]) == 1
    co = d["companies"][0]
    assert co["name"] == "Fictional Builders, Inc." and co["kind"] == "gc" and co["domains"] == ["fictional-builders.example"]
    assert sorted(p["email"] for p in co["people"]) == ["bob@fictional-builders.example", "dana@fictional-builders.example",
                                                       "pat.estimator@gmail.com"]
    assert contacts.domain_of("pat.estimator@gmail.com") == ""


def test_contacts_edit_merge_and_suggest_through_the_api(client):
    contacts.learn_from_message({"from": "Ann <ann@fictional-floors.example>"},
                                {"category": "vendor_quote", "extract": {"vendor_company": "Fictional Floors"}})
    contacts.learn_from_message({"from": "Ben <ben@fictionalfloors-se.example>"},
                                {"category": "vendor_quote", "extract": {"vendor_company": "Fictional Floors Southeast"}})
    d = client.get("/api/contacts").json()
    assert len(d["duplicates"]) == 1
    keep, drop = d["duplicates"][0]["keep"], d["duplicates"][0]["drop"]
    merged = client.post(f"/api/contacts/companies/{keep}/merge", json={"drop": drop}).json()
    assert sorted(merged["domains"]) == ["fictional-floors.example", "fictionalfloors-se.example"]
    d = client.get("/api/contacts").json()
    assert len(d["companies"]) == 1 and len(d["companies"][0]["people"]) == 2
    edited = client.patch(f"/api/contacts/companies/{keep}", json={"kind": "vendor", "notes": "Ships Tuesdays"}).json()
    assert edited["edited"] and edited["notes"] == "Ships Tuesdays"
    assert client.patch(f"/api/contacts/companies/{keep}", json={"domains": ["gmail.com"]}).status_code == 422
    person = client.post("/api/contacts/people", json={"name": "Cal", "email": "cal@fictional-floors.example",
                                                        "company_id": keep}).json()
    assert client.post("/api/contacts/people", json={"email": "cal@fictional-floors.example"}).status_code == 409
    assert client.delete(f"/api/contacts/people/{person['id']}").json() == {"deleted": person["id"]}
    pid = client.post("/api/projects", json={"name": "Suggest Job", "gc": "Fictional Builders"}).json()["id"]
    store.update_project(pid, gc_email="dana@fictional-builders.example", gc_attn="Dana Reyes")
    contacts.learn_from_projects()
    contacts.learn_from_message({"from": "Bob <bob@fictional-builders.example>"}, {"category": "addendum", "extract": {}})
    people = client.get(f"/api/projects/{pid}/contacts").json()["people"]
    assert [p["email"] for p in people] == ["dana@fictional-builders.example", "bob@fictional-builders.example"]


def test_learning_never_overwrites_an_edit(client):
    contacts.learn_from_message({"from": "Ann <ann@fictional-floors.example>"},
                                {"category": "vendor_quote", "extract": {"vendor_company": "Fictional Floors"}})
    co = contacts.directory()["companies"][0]
    client.patch(f"/api/contacts/companies/{co['id']}", json={"kind": "sub", "phone": "555-0199"})
    contacts.learn_from_message({"from": "Ann <ann@fictional-floors.example>"},
                                {"category": "vendor_quote", "extract": {"vendor_company": "Fictional Floors"}})
    co = contacts.directory()["companies"][0]
    assert co["kind"] == "sub" and co["phone"] == "555-0199"


def test_a_person_who_cannot_edit_the_project_cannot_apply_its_mail(client):
    """The action route sits outside the per-project gate, so execute checks it: a viewer must not mark a job won."""
    pid = _won_ready(client, "Gate Job")
    mid = _mail(subject="Gate Job - award", body="Awarded for $10,000.",
                triage={"category": "award", "extract": {"project_name": "Gate Job", "contract_amount": 10000}})
    with pytest.raises(inbox_actions.ActionError) as refused:
        inbox_actions.execute(mid, "mark_awarded", {"name": "Someone Else", "role": "estimator"}, pid)
    assert refused.value.status == 403 and store.get_project(pid).get("status") != "won"
    assert not inbox.get_message(mid).get("action_done")


def test_a_gc_typed_on_the_project_joins_contacts_as_it_is_filled_in(client):
    """owner 2026-10-21: contacts live in Settings and are added as people go through projects, not by visiting a page."""
    pid = client.post("/api/projects", json={"name": "Typed GC Job"}).json()["id"]
    assert client.post(f"/api/projects/{pid}/project-info", json={"gc": "Fictional Constructors", "gc_attn": "Rae Lin",
                                                                     "gc_email": "rae@fictional-constructors.example"}).status_code == 200
    with contacts.connection() as conn:
        names = [r["name"] for r in conn.execute("SELECT name FROM companies")]
        emails = [r["email"] for r in conn.execute("SELECT email FROM people")]
    assert "Fictional Constructors" in names and "rae@fictional-constructors.example" in emails
    assert client.post(f"/api/projects/{pid}/gc-contact", json={"gc_email": "sam@fictional-constructors.example"}).status_code == 200
    with contacts.connection() as conn:
        assert conn.execute("SELECT 1 FROM people WHERE email = ?", ("sam@fictional-constructors.example",)).fetchone()
