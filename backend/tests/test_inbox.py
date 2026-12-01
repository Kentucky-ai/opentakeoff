"""The Inbox: job mail from connected mailboxes, stored with its attachments, tied to the RFI it answers, read by
job-mail parsing, and served to the page and the agent."""
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

import config
import inbox
import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    return TestClient(main.app)


WAITING = [{"id": 7, "provider_id": "4ef9a417-0000", "from": "PM <pm@gc.example.test>", "to": ["r-abc@inbox.example.test"],
            "cc": [], "subject": "RE: RFI-003 SC-1 sealer", "received_at": "2026-10-20T01:00:00Z",
            "text": "Use Ashford Formula, no moisture mitigation.\n\nOn Mon, Oct 19, 2026 Dana wrote:\n> SC-1 is scheduled with no product",
            "authentication": {"dkim": "pass"}, "thread": {"kind": "rfi", "project_id": "pf-col", "ref_id": "rfi_3"},
            "attachments": [{"id": "att1", "filename": "SC-1 data.pdf", "content_type": "application/pdf", "size": 15, "inline": False},
                            {"id": "logo", "filename": "logo.png", "content_type": "image/png", "size": 900, "inline": True}]}]


def _store(msg: dict, files: dict | None = None) -> str:
    """A message stored as a connected mailbox stores it (mailboxes/sync.store_message's row)."""
    import time
    import uuid
    mid = "msg_" + uuid.uuid4().hex[:16]
    stored = []
    for name, data in (files or {}).items():
        folder = inbox.root() / "files" / mid
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
        stored.append({"name": name, "content_type": "application/pdf", "size": len(data), "stored": name})
    thread = msg.get("thread") or {}
    with inbox.connection() as conn:
        conn.execute("INSERT INTO messages (id, provider_id, received_at, stored_at, from_addr, to_json, cc_json, subject,"
                     " body, thread_kind, project_id, ref_id, files_json, authenticated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (mid, msg["provider_id"], msg["received_at"], time.time(), msg["from"], json.dumps(msg["to"]),
                      json.dumps(msg["cc"]), msg["subject"], msg["text"], thread.get("kind"), thread.get("project_id"),
                      thread.get("ref_id"), json.dumps(stored), 1))
    return mid


def test_stored_mail_is_listed_with_its_files_and_served(client):
    _store(dict(WAITING[0]), {"SC-1 data.pdf": b"%PDF-1.7 data"})
    listing = client.get("/api/inbox").json()
    assert listing["unread"] == 1 and "address" not in listing          # no company inbox address (hidden)
    m = listing["messages"][0]
    assert m["thread"] == {"kind": "rfi", "project_id": "pf-col", "ref_id": "rfi_3"} and m["authenticated"] is True
    assert m["files"] == [{"name": "SC-1 data.pdf", "content_type": "application/pdf", "size": 13}]
    full = client.get(f"/api/inbox/{m['id']}").json()
    assert "Ashford Formula" in full["body"]
    f = client.get(f"/api/inbox/{m['id']}/files/SC-1 data.pdf")
    assert f.status_code == 200 and f.content.startswith(b"%PDF")
    assert client.get(f"/api/inbox/{m['id']}/files/../../inbox.sqlite3").status_code == 404


def test_read_archive_and_the_rfi_replies_view(client, monkeypatch):
    mid = _store(dict(WAITING[0]))
    assert client.patch(f"/api/inbox/{mid}", json={"read": True}).json()["read"] is True
    assert client.get("/api/inbox/unread").json() == {"unread": 0}
    replies = client.get("/api/projects/pf-col/inbox-replies").json()["replies"]
    assert list(replies) == ["rfi_3"] and replies["rfi_3"][0]["id"] == mid
    client.patch(f"/api/inbox/{mid}", json={"archived": True})
    assert client.get("/api/inbox").json()["messages"] == []
    assert len(client.get("/api/inbox?archived=true").json()["messages"]) == 1


def test_the_assistant_reads_new_mail_and_suggests_the_rfi_resolution(client, monkeypatch):
    mid = _store(dict(WAITING[0]))
    seen = {}

    def ask(content, kind="triage", instructions=""):
        seen["content"] = content
        return {"category": "rfi_answer", "summary": "The GC says SC-1 is Ashford Formula with no moisture mitigation.",
                "action": "Apply the answer to RFI-003 and price Ashford Formula.", "resolution": "SC-1: Ashford Formula; no moisture mitigation.",
                "answers_rfi": True}
    monkeypatch.setattr(inbox, "_ask", ask)
    t = inbox.triage(mid)
    assert t["category"] == "rfi_answer" and "Ashford" in t["resolution"]
    assert "SC-1 is scheduled with no product" not in seen["content"]   # the quoted original is cut
    assert inbox.get_message(mid)["triage"]["answers_rfi"] is True


def test_there_is_no_company_inbox_collector():
    """Owner decision: the company inbox is hidden until the platform offers it; no client code calls for it."""
    assert not hasattr(inbox, "sync_once") and not hasattr(inbox, "address")


def test_each_message_read_by_job_mail_ingestion_is_one_billable_event(client, monkeypatch):
    """Priced per message read: a triaged message counts once; reading it again, or mail never read, does not."""
    import kentucky_ai
    mid = _store(dict(WAITING[0]))
    _store({**WAITING[0], "provider_id": "never-read-0001"})
    monkeypatch.setattr(inbox, "_ask", lambda content, kind="triage", instructions="", project_id="": {
        "category": "rfi_answer", "summary": "s", "action": "a", "resolution": "", "answers_rfi": False})
    assert inbox.triage(mid)["category"] == "rfi_answer"
    with inbox.connection() as conn:
        conn.execute("UPDATE messages SET triage_json=NULL WHERE id=?", (mid,))
    inbox.triage(mid)                                            # read again: still one event
    events = [e for e in kentucky_ai.usage_events() if e["feature"] == "mail_ingestion"]
    assert [(e["event"], e["key"]) for e in events] == [("message_read", mid)]
    assert events[0]["message_id"] and events[0]["attachments"] == len(inbox.get_message(mid)["files"])


def test_message_reads_are_sent_to_the_platform_once_and_a_refused_one_waits(client, monkeypatch):
    """POST /v1/mail-ingestion/messages, batched: a billed message is marked sent and never sent again; one refused
    for money (no card, spending limit) stays unsent for a later flush; a whole-call refusal keeps everything."""
    import httpx
    import kentucky_ai
    for i, mid in enumerate(("m-ok", "m-card")):
        kentucky_ai.record_usage("mail_ingestion", "message_read", mid, message_id=f"<{mid}@fictional.test>",
                                 attachments=i)
    sent = []

    def platform(feature, method, path, json_body=None, **k):
        sent.append((method, path, json_body))
        req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
        return httpx.Response(200, json={"object": "list", "data": [
            {"object": "mail_ingestion.message", "duplicate": False, "charge_usd": "0.050000"},
            {"error": {"code": "payment_required", "message": "add a card"}}], "billed": 1, "refused": 1}, request=req)
    monkeypatch.setattr(kentucky_ai, "call", platform)
    got = kentucky_ai.flush_usage()
    assert got == {"pending": 1, "sent": 1, "refused": 1}
    assert sent == [("POST", "/v1/mail-ingestion/messages", {"messages": [
        {"message_id": "<m-ok@fictional.test>", "attachments": 0}, {"message_id": "<m-card@fictional.test>",
                                                                     "attachments": 1}]})]
    by = {e["key"]: e for e in kentucky_ai.usage_events()}
    assert by["m-ok"]["sent"] and by["m-ok"]["charge_usd"] == "0.050000"
    assert not by["m-card"]["sent"] and by["m-card"]["refused"] == "payment_required"
    assert kentucky_ai.flush_usage()["sent"] == 0 and len(sent) == 1      # the refused one waits; the billed one is done
    monkeypatch.setattr(kentucky_ai, "USAGE_RETRY_S", 0)
    monkeypatch.setattr(kentucky_ai, "call", lambda *a, **k: httpx.Response(
        403, json={"error": {"code": "not_added", "message": "add the extension"}},
        request=httpx.Request("POST", "https://ka.example.test/api/ka/v1/mail-ingestion/messages")))
    assert kentucky_ai.flush_usage() == {"pending": 1, "sent": 0, "refused": 0, "error": "not_added"}


def test_a_malformed_message_is_set_aside_and_the_rest_are_billed(client, monkeypatch):
    """A whole-batch 400 names messages[i]: that one is set aside (logged), the others still go, so one bad event never
    blocks every later flush. An over-long Message-ID is replaced by a stable hash before it is ever sent."""
    import httpx
    import kentucky_ai
    kentucky_ai.record_usage("mail_ingestion", "message_read", "m-long", message_id="<" + "x" * 2000 + ">")
    kentucky_ai.record_usage("mail_ingestion", "message_read", "m-bad", message_id="<bad@fictional.test>")
    kentucky_ai.record_usage("mail_ingestion", "message_read", "m-good", message_id="<good@fictional.test>")
    assert len([e for e in kentucky_ai.usage_events() if e["key"] == "m-long"][0]["message_id"]) <= 998
    calls = []

    def platform(feature, method, path, json_body=None, **k):
        calls.append([m["message_id"] for m in json_body["messages"]])
        req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
        if "<bad@fictional.test>" in calls[-1]:
            i = calls[-1].index("<bad@fictional.test>")
            return httpx.Response(400, json={"error": {"code": "invalid", "message": f"messages[{i}].message_id"}},
                                  request=req)
        return httpx.Response(200, json={"data": [{"charge_usd": "0.05"} for _ in calls[-1]]}, request=req)
    monkeypatch.setattr(kentucky_ai, "call", platform)
    assert kentucky_ai.flush_usage() == {"pending": 0, "sent": 2, "refused": 0}
    by = {e["key"]: e for e in kentucky_ai.usage_events()}
    assert by["m-bad"].get("quarantined") and by["m-good"]["charge_usd"] == "0.05"


def test_the_list_says_how_many_there_are_when_it_shows_only_the_newest(client):
    """A page that loads the newest N must be able to say it is N of M, and ask for more (the Inbox's Show older mail)."""
    for i in range(7):
        _store({**WAITING[0], "provider_id": f"bulk-{i}", "received_at": f"2026-10-0{i + 1}T12:00:00Z"})
    shown = client.get("/api/inbox?limit=3").json()
    assert len(shown["messages"]) == 3 and shown["total"] == 7 and shown["unread"] == 7
    assert [m["received_at"][:10] for m in shown["messages"]] == ["2026-10-07", "2026-10-06", "2026-10-05"]   # newest first
    assert client.get("/api/inbox?limit=500").json()["total"] == 7
    inbox.mark(shown["messages"][0]["id"], archived=True)
    assert client.get("/api/inbox?limit=3").json()["total"] == 6                 # archived mail is not in the all-mail count
    assert client.get("/api/inbox?archived=true").json()["total"] == 7           # archived=true ADDS the archived
    only = client.get("/api/inbox?archived_only=true").json()                    # the Archived view: only the archived
    assert only["total"] == 1 and [m["archived"] for m in only["messages"]] == [True]
