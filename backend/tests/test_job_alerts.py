"""Job email alerts (owner 2026-10-21): bid due, plans read / takeoff ready, Inbox items, the daily summary. Each fires
once, a switched-off kind sends nothing, the one-click unsubscribe works signed out for that one kind, and tests never
email anyone. Fictional people and projects only."""
import json
import time
import uuid
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

import inbox
import job_alerts
import main
import store
try:
    from test_mention_unsubscribe import sink  # noqa: F401  (loopback SMTP fixture)
except ImportError:   # the open-source build has no Team code (its tests skip there)
    sink = None

PEOPLE = [{"name": "Pat Manager", "email": "pat@acme.example.test", "role": "precon_manager"},
          {"name": "Sam Estimator", "email": "sam@acme.example.test", "role": "estimator"},
          {"name": "Lee Lead", "email": "lee@acme.example.test", "role": "lead"}]
PAT, SAM, LEE = (p["email"] for p in PEOPLE)
TZ = job_alerts._zone()


@pytest.fixture
def sent(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(job_alerts, "people", lambda: [dict(p) for p in PEOPLE])
    monkeypatch.setenv("OTP_PUBLIC_URL", "https://acme.example.test")
    out = []
    monkeypatch.setattr(job_alerts, "_send", lambda to, subject, text, unsub, key: out.append(
        {"to": to, "subject": subject, "text": text, "unsub": unsub, "key": key}) or "sent")
    return out


def at(y, mo, d, h, mi=0) -> float:
    return datetime(y, mo, d, h, mi, tzinfo=TZ).timestamp()


def project(name="Maple Street Clinic", due="2026-11-12", owner="Sam Estimator", status="in_review", **extra):
    rec = store.create_project(name, gc="Fictional Constructors", bid_due_date=due, owner=owner, **extra)
    if status != "intake":
        store.update_project(rec["id"], status=status)
    return store.get_project(rec["id"])


def mail(category, *, subject="Quote", body="", project_id=None, stored=None):
    mid = "msg_" + uuid.uuid4().hex[:16]
    tri = {"category": category, "summary": "Prices for the flooring scope.", "extract": {}, "at": time.time()}
    with inbox.connection() as conn:
        conn.execute("INSERT INTO messages (id, provider_id, received_at, stored_at, from_addr, subject, body, thread_kind,"
                     " project_id, ref_id, files_json, authenticated, triage_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (mid, uuid.uuid4().hex, "2026-11-10T14:00:00Z", stored or time.time(), "Rep <rep@vendor.example.test>",
                      subject, body, "rfq" if project_id else None, project_id, "", "[]", 1, json.dumps(tri)))
    return mid


# ── bid due ──────────────────────────────────────────────────────────────────

def test_bid_due_fires_the_day_before_and_the_morning_of_once_each(sent):
    rec = project(due="2026-11-12")
    job_alerts.sweep(at(2026, 11, 11, 8))            # the day before, before 9:00: nothing yet
    assert [s for s in sent if "Bid due" in s["subject"]] == []
    job_alerts.sweep(at(2026, 11, 11, 10))
    job_alerts.sweep(at(2026, 11, 11, 10, 5))        # a second sweep (or a second worker) sends nothing more
    eve = [s for s in sent if s["subject"] == f"Bid due tomorrow: {rec['name']}"]
    assert sorted(s["to"] for s in eve) == sorted([SAM, PAT, LEE])   # the owner and the leads, once each
    job_alerts.sweep(at(2026, 11, 12, 7, 30))
    job_alerts.sweep(at(2026, 11, 12, 9))
    day = [s for s in sent if s["subject"] == f"Bid due today: {rec['name']}"]
    assert len(day) == 3 and "/projects/" + rec["id"] in day[0]["text"]
    # a submitted bid is not reminded
    store.update_project(rec["id"], status="submitted")
    sent.clear()
    job_alerts.sweep(at(2026, 11, 12, 10))
    assert sent == []


def test_a_switched_off_kind_sends_nothing_to_that_person_only(sent):
    project(due="2026-11-12")
    job_alerts.set_prefs(SAM, {"bid_due": False})
    job_alerts.sweep(at(2026, 11, 11, 10))
    assert sorted(s["to"] for s in sent) == sorted([PAT, LEE])
    with job_alerts.connection() as conn:
        assert conn.execute("SELECT state FROM sent WHERE person=?", (SAM,)).fetchone()["state"] == "off"


def test_a_failed_send_is_retried_on_the_next_sweep_and_then_stops(sent, monkeypatch):
    project(due="2026-11-12", owner="Sam Estimator")
    calls = []

    def flaky(to, subject, text, unsub, key):
        calls.append(to)
        if to == SAM and calls.count(SAM) == 1:
            raise RuntimeError("mail service answered 502")
        return "sent"
    monkeypatch.setattr(job_alerts, "_send", flaky)
    job_alerts.sweep(at(2026, 11, 11, 10))
    job_alerts.sweep(at(2026, 11, 11, 10, 5))
    job_alerts.sweep(at(2026, 11, 11, 10, 10))
    assert calls.count(SAM) == 2 and calls.count(PAT) == 1


# ── plans read / takeoff ready ───────────────────────────────────────────────

def test_plans_read_and_takeoff_ready_announce_new_events_never_old_ones(sent, monkeypatch):
    import floor_auto
    import plan_index
    rec = project(due="", owner="Sam Estimator")
    now = at(2026, 11, 10, 12)
    states = {"state": "ready", "graph_key": "g1", "finished_at": now - 600, "files": {"a": {"pages": 12}}}
    runs = {}
    monkeypatch.setattr(plan_index, "state", lambda d: dict(states))
    monkeypatch.setattr(floor_auto, "read", lambda pid: runs.get(pid))
    job_alerts.sweep(now)                             # first sweep after this ships: what is there is not news
    assert sent == []
    states.update(graph_key="g2", finished_at=now + 60)   # the plans are read again (an addendum)
    job_alerts.sweep(now + 120)
    job_alerts.sweep(now + 400)
    assert [(s["to"], s["subject"]) for s in sent] == [(SAM, f"Plans read: {rec['name']}")]
    assert "12 pages" in sent[0]["text"]
    runs[rec["id"]] = {"state": "done", "finished_at": now + 500, "index_key": "g2", "person": "Lee Lead",
                       "sheets": [{"sheet_id": "a.pdf#1", "floor": {"status": "done", "proposed_count": 14}}]}
    job_alerts.sweep(now + 600)
    take = [s for s in sent if s["subject"].startswith("Takeoff ready")]
    assert [s["to"] for s in take] == [LEE] and "14 room(s)" in take[0]["text"]   # whoever started it


# ── Inbox ────────────────────────────────────────────────────────────────────

def test_an_inbox_quote_goes_to_the_projects_people_and_the_subject_names_no_price(sent):
    rec = project(owner="Sam Estimator", due="")
    for p in PEOPLE:                                   # this runs on the real clock: keep the morning summary out of it
        job_alerts.set_prefs(p["email"], {"summary": False})
    job_alerts.sweep()                                 # baseline: nothing in the Inbox yet
    mail("vendor_quote", subject="Quote $12,480.00 for LVT", project_id=rec["id"])
    mail("other", subject="Lunch?")
    job_alerts.sweep()
    job_alerts.sweep()
    assert [s["to"] for s in sent] == [SAM]
    assert sent[0]["subject"] == f"Vendor quote in the Inbox on {rec['name']}" and "$" not in sent[0]["subject"]
    # an unmatched award goes to the admins
    mail("award", subject="Award - Lakeview Library")
    job_alerts.sweep()
    assert sorted(s["to"] for s in sent[1:]) == sorted([PAT, LEE])


# ── daily summary ────────────────────────────────────────────────────────────

def test_the_summary_lists_their_bids_due_this_week_what_came_in_and_what_waits():
    today = datetime(2026, 11, 10).date()
    mine = {"id": "p1", "name": "Maple Street Clinic", "owner": "Sam Estimator", "status": "in_review", "bid_due_date": "2026-11-12"}
    theirs = {"id": "p2", "name": "Harbor Offices", "owner": "Pat Manager", "status": "in_review", "bid_due_date": "2026-11-11"}
    late = {"id": "p3", "name": "Far Off School", "owner": "Sam Estimator", "status": "in_review", "bid_due_date": "2026-12-20"}
    msgs = [{"id": "m1", "project_id": "p1", "from_addr": "Rep <rep@vendor.example.test>",
             "triage": {"category": "vendor_quote"}, "action_done": None}]
    sam = PEOPLE[1]
    text = job_alerts.summary_text(sam, [mine, theirs, late], msgs, today)
    assert "Maple Street Clinic" in text and "in 2 days" in text
    assert "Harbor Offices" not in text and "Far Off School" not in text      # not theirs / not this week
    assert "Vendor quote from Rep" in text and "1 of those still need" in text
    lead_text = job_alerts.summary_text(PEOPLE[2], [mine, theirs], [], today)
    assert "Harbor Offices" in lead_text and "tomorrow" in lead_text          # a lead sees every bid
    assert job_alerts.summary_text(sam, [late], [], today) == ""              # nothing to say: no email


def test_the_summary_goes_once_at_each_persons_time(sent):
    project(due="2026-11-12", owner="Sam Estimator")
    job_alerts.set_prefs(PAT, {"summary_time": "06:30"})
    job_alerts.sweep(at(2026, 11, 10, 6, 45))
    assert [s["to"] for s in sent if s["subject"].startswith("Your bids today")] == [PAT]
    job_alerts.sweep(at(2026, 11, 10, 7, 5))
    job_alerts.sweep(at(2026, 11, 10, 7, 30))
    summaries = [s["to"] for s in sent if s["subject"].startswith("Your bids today")]
    assert sorted(summaries) == sorted([PAT, SAM, LEE])


# ── unsubscribe and settings ─────────────────────────────────────────────────

@pytest.mark.anonymous
def test_one_click_unsubscribe_works_signed_out_for_that_one_kind(sent):
    client = TestClient(main.app)
    token = job_alerts.sign(SAM, "summary")
    page = client.get(f"/api/email/alerts/unsubscribe?t={token}")
    assert page.status_code == 200 and "daily summary" in page.text and SAM not in page.text
    p = job_alerts.prefs(SAM)
    assert p["summary"] is False and p["bid_due"] is True and p["inbox"] is True
    # the mail provider's RFC 8058 POST, no cookie, no Origin
    job_alerts.set_prefs(SAM, {"summary": True})
    r = client.post(f"/api/email/alerts/unsubscribe?t={token}", content=b"List-Unsubscribe=One-Click",
                    headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 200 and job_alerts.prefs(SAM)["summary"] is False
    back = client.post(f"/api/email/alerts/unsubscribe?t={token}", data={"action": "resubscribe"})
    assert "back on" in back.text and job_alerts.prefs(SAM)["summary"] is True
    # a forged or foreign token does nothing and says nothing
    assert "no longer valid" in client.get("/api/email/alerts/unsubscribe?t=garbage").text
    assert job_alerts.verify(token.replace("A", "B", 1)) is None


def test_every_email_carries_its_own_unsubscribe(sent):
    project(due="2026-11-12")
    job_alerts.sweep(at(2026, 11, 11, 10))
    s = sent[0]
    assert job_alerts.verify(s["unsub"].split("?t=", 1)[1]) == (s["to"], "bid_due")
    assert s["unsub"] in s["text"] and "/settings#account" in s["text"]


def test_my_alert_switches_save_and_the_assistant_cannot_change_them(sent, monkeypatch):
    client = TestClient(main.app)                      # signed in as Pat Manager
    assert client.get("/api/me/alerts").json() == {"available": True, "bid_due": True, "plans": True, "inbox": True,
                                                   "summary": True, "summary_time": "07:00"}
    r = client.put("/api/me/alerts", json={"inbox": False, "summary_time": "06:15"})
    assert r.status_code == 200 and r.json()["inbox"] is False and job_alerts.prefs(PAT)["summary_time"] == "06:15"
    assert client.put("/api/me/alerts", json={"summary_time": "25:00"}).status_code == 422
    assert client.put("/api/me/alerts", json={"surprise": True}).status_code == 422
    import config
    monkeypatch.setattr(config, "AGENT_TOKEN", "fictional-shared-agent")
    agent = TestClient(main.app)
    agent.cookies.clear()
    agent.headers["X-Spline-Agent-Token"] = "fictional-shared-agent"
    assert agent.put("/api/me/alerts", json={"inbox": True}).status_code == 403


def test_tests_never_email_anyone(monkeypatch):
    """With the real transport in place, a test run sends nothing at all."""
    import httpx

    def boom(*a, **kw):
        raise AssertionError("an alert tried to leave the test")
    monkeypatch.setattr(httpx, "post", boom)
    assert job_alerts.deliver(SAM, "inbox", "Vendor quote in the Inbox", "text", "k1") == "suppressed"


@pytest.mark.skipif(not __import__("collab.team_gate", fromlist=["available"]).available(), reason="Team code (private build)")
def test_self_hosted_smtp_carries_one_click_headers_and_mentions_still_send(sink):
    """Without the control plane, alerts use the mention emails' SMTP settings (notify.py, shared helpers)."""
    import notify
    notify.send_alert(SAM, "Bid due tomorrow: Maple Street Clinic", "Maple Street Clinic is due tomorrow.",
                      "https://acme.example.test/api/email/alerts/unsubscribe?t=sealed", "bid_due:p1|sam")
    notify.send_mention(SAM, {"author_name": "Pat Manager", "anchor_label": "Room 104", "href": "/projects/p1#comments"},
                        "n1", "sam-id")
    alert, mention = sink
    assert alert["Subject"] == "Bid due tomorrow: Maple Street Clinic" and alert["To"] == SAM
    assert alert["List-Unsubscribe"] == "<https://acme.example.test/api/email/alerts/unsubscribe?t=sealed>"
    assert alert["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click" and alert["Message-ID"].startswith("<otp-alert-")
    assert mention["Subject"] == "You were mentioned in OpenTakeoff" and "/api/email/unsubscribe?t=" in mention["List-Unsubscribe"]
