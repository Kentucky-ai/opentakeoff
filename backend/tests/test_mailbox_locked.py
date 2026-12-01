"""Connected mailboxes while job-mail ingestion (the paid ``mail_ingestion`` add-on) is NOT added: connecting, label
mode, reading and the outbox stay free; automatic job filtering is refused plainly and quietly (no thread crash, no
log spam), and nothing is read or billed. Fake Gmail only; fictional mail."""
import logging
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

import config
import inbox
import kentucky_ai
import main
import store
from mailboxes import http as mhttp, relevance, store as mstore, sync, tokens
from test_mailboxes import FakeGmail, _mime, _seed


@pytest.fixture
def locked(tmp_path, monkeypatch, paid):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("OTP_SECRET_KEY", "fictional-workspace-secret")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "fictional-google-id")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "fictional-google-secret")
    monkeypatch.setenv("OTP_PUBLIC_URL", "https://acme.example.test")
    paid()                                                          # signed in, no paid feature
    monkeypatch.setattr(inbox, "_ask", lambda *a, **k: None)
    fake = FakeGmail()
    monkeypatch.setattr(mhttp, "TRANSPORT", httpx.MockTransport(fake))
    return TestClient(main.app), fake


def _connect(client) -> dict:
    from urllib.parse import parse_qs, urlsplit
    url = client.post("/api/mailbox/connect", json={"provider": "gmail"}).json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    back = client.get(f"/api/mailbox/oauth/callback?code=fictional-code&state={state}", follow_redirects=False)
    assert back.status_code == 303 and "mailbox=connected" in back.headers["location"]
    for t in [t for t in threading.enumerate() if t.name.startswith("mailbox-first-sync")]:
        t.join(10)                                                  # the pass the callback starts has finished
    return mstore.all_rows()[-1]


def test_the_first_pass_after_connecting_does_not_crash_its_thread_when_the_add_on_is_missing(locked, monkeypatch):
    client, fake = locked
    _seed(fake)
    crashed = []
    monkeypatch.setattr(threading, "excepthook", lambda a: crashed.append(a))
    row = _connect(client)
    assert crashed == []                                            # was: an unhandled PaidFeatureLocked in the thread
    shown = mstore.get(row["id"])
    assert shown["status"] == "connected" and "kentucky ai" in shown["last_error"].lower()
    assert inbox.list_messages()["messages"] == []                  # nothing was collected, nothing read


def test_the_scheduled_pass_is_quiet_when_the_add_on_is_missing(locked, caplog):
    client, fake = locked
    _seed(fake)
    row = _connect(client)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="spline.mailbox"):
        assert sync.sync_all() == 0
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []     # was: a traceback every minute
    assert mstore.get(row["id"])["cursor"] == ""                                  # the position is kept for later


def test_check_now_says_the_add_on_is_missing_with_a_402(locked):
    client, fake = locked
    _seed(fake)
    row = _connect(client)
    r = client.post(f"/api/mailbox/{row['id']}/sync")
    assert r.status_code == 402 and r.json()["detail"]["code"] == "paid_feature_locked"
    assert r.json()["detail"]["feature"] == "mail_ingestion"


def test_label_mode_is_free_stores_the_mail_and_reads_and_bills_nothing(locked):
    client, fake = locked
    fake.add("m9", "t-9", ["INBOX", "Label_7"], _mime(
        frm="Dana <dana@northside.example>", to="estimator@fictional-floors.example", subject="Maple Clinic addendum 2",
        body="Addendum 2 attached.", msgid="<add2@northside.example>", attach=[("Addendum 2.pdf", b"%PDF-1.7 fictional")]))
    fake.add("m8", "t-8", ["INBOX"], _mime(
        frm="Pal <pal@gmail.com>", to="estimator@fictional-floors.example", subject="Saturday", body="see you",
        msgid="<s@gmail.com>"))
    row = _connect(client)
    assert client.patch(f"/api/mailbox/{row['id']}", json={"filter_mode": "label", "filter_label": "Label_7",
                                                           "filter_label_name": "Bids"}).status_code == 200
    out = sync.sync_mailbox(row["id"])
    assert out["kept"] == 1 and "error" not in out      # the other message is not in the label: never listed
    (msg,) = inbox.list_messages()["messages"]
    full = inbox.get_message(msg["id"])
    assert full["files"][0]["name"] == "Addendum 2.pdf"
    assert inbox.file_path(msg["id"], "Addendum 2.pdf").read_bytes() == b"%PDF-1.7 fictional"
    inbox.read_and_route(msg["id"])                                  # the reader is locked: the mail just waits
    assert inbox.get_message(msg["id"])["triage"] is None
    assert [e for e in kentucky_ai.usage_events() if e["feature"] == "mail_ingestion"] == []
    # "Read it now" says the add-on is missing (402 + the locked card), not that the assistant "couldn't read" it
    r = client.post(f"/api/inbox/{msg['id']}/triage")
    assert r.status_code == 402 and r.json()["detail"]["feature"] == "mail_ingestion"
    assert inbox.get_message(msg["id"])["triage"] is None


def test_mail_stored_while_locked_is_read_and_billed_once_when_the_add_on_is_added(locked, paid):
    from mail_ingest import pipeline
    client, fake = locked
    for i in range(3):
        fake.add(f"w{i}", f"t-{i}", ["INBOX", "Label_7"], _mime(
            frm="Dana <dana@northside.example>", to="estimator@fictional-floors.example", subject=f"Bid request {i} Maple Clinic",
            body="Bids due 11/3 at 2:00 PM CT. 12 Elm St, Louisville, KY. Plans attached.", msgid=f"<w{i}@northside.example>",
            attach=[("Plans.pdf", b"%PDF-1.7 fictional")]))
    row = _connect(client)
    client.patch(f"/api/mailbox/{row['id']}", json={"filter_mode": "label", "filter_label": "Label_7", "filter_label_name": "Bids"})
    assert sync.sync_mailbox(row["id"])["kept"] == 3
    for t in [t for t in threading.enumerate() if t.name.startswith("inbox-triage-")]:
        t.join(10)                                                         # the reads the pass started on their own threads
    for _ in range(3):
        assert pipeline.resume() == 0                                      # locked: waits, retried each minute, reads nothing
    assert [pipeline.status(m["id"])["state"] for m in inbox.list_messages()["messages"]] == ["pending"] * 3
    assert kentucky_ai.usage_events() == []

    paid("mail_ingestion")                                                 # the company adds job-mail ingestion
    assert pipeline.resume() == 3
    assert pipeline.resume() == 0                                          # nothing is read twice
    reads = [e for e in kentucky_ai.usage_events() if e["feature"] == "mail_ingestion"]
    assert len(reads) == 3 and len({e["key"] for e in reads}) == 3        # exactly one billable read per message
    assert sorted(e["message_id"] for e in reads) == ["<w0@northside.example>", "<w1@northside.example>", "<w2@northside.example>"]
    assert all(e["attachments"] == 1 for e in reads)


def test_a_provider_that_cannot_be_reached_never_breaks_connecting_or_the_label_list(locked, monkeypatch):
    from urllib.parse import parse_qs, urlsplit
    client, fake = locked
    url = client.post("/api/mailbox/connect", json={"provider": "gmail"}).json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]

    def down(request):
        raise httpx.ConnectError("offline")
    monkeypatch.setattr(mhttp, "TRANSPORT", httpx.MockTransport(down))
    back = client.get(f"/api/mailbox/oauth/callback?code=fictional-code&state={state}", follow_redirects=False)
    assert back.status_code == 303 and "mailbox=error" in back.headers["location"] and "could+not+be+reached" in back.headers["location"].replace("%20", "+")
    assert mstore.all_rows() == []                                           # nothing half-connected is left behind
    monkeypatch.setattr(mhttp, "TRANSPORT", httpx.MockTransport(fake))
    row = _connect(client)
    monkeypatch.setattr(mhttp, "TRANSPORT", httpx.MockTransport(down))
    r = client.get(f"/api/mailbox/{row['id']}/labels")
    assert r.status_code == 502 and "could not be reached" in r.json()["detail"]
    assert client.post(f"/api/mailbox/{row['id']}/sync").status_code in (200, 402)   # a pass reports it on the record, no crash
