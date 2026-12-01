"""Sending and drafting through an Outlook / Microsoft 365 mailbox (a fake Graph outbox, no network): the message goes up as
base64 MIME the way Graph takes it, a send is create-draft then send, a reply carries the original's thread headers."""
import base64
import email
import email.policy
import re
import time
from urllib.parse import urlsplit

import httpx
import pytest

import config
import inbox
import mail_transport
import store
from mailboxes import http as mhttp, store as mstore, tokens


class FakeGraphOutbox:
    def __init__(self):
        self.drafts, self.sent = {}, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        assert url.netloc == "graph.microsoft.com" and request.headers["Authorization"] == "Bearer tok-1"
        path = url.path.removeprefix("/v1.0")
        if path == "/me/messages" and request.method == "POST":
            assert request.headers["Content-Type"].startswith("text/plain")          # Graph takes base64 MIME as text/plain
            raw = base64.b64decode(request.content)
            did = f"AAMk-{len(self.drafts) + 1}"
            self.drafts[did] = email.message_from_bytes(raw, policy=email.policy.default)
            return httpx.Response(201, json={"id": did, "conversationId": f"conv-{did}"})
        m = re.fullmatch(r"/me/messages/([\w-]+)/send", path)
        if m and request.method == "POST":
            self.sent.append(m.group(1))
            return httpx.Response(202)
        return httpx.Response(404, json={"error": {"code": "ErrorItemNotFound"}})


@pytest.fixture
def outbox(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("OTP_SECRET_KEY", "fictional-workspace-secret")
    fake = FakeGraphOutbox()
    monkeypatch.setattr(mhttp, "TRANSPORT", httpx.MockTransport(fake))
    user = {"name": "Pat Manager", "role": "precon_manager", "email": "pat@fictional-floors.example"}
    row = mstore.upsert("outlook", "estimating@fictional-floors.example", owner=mstore.owner_key(user), owner_name="Pat Manager", shared=False)
    tokens.save(row["id"], {"access_token": "tok-1", "refresh_token": "r", "expires_at": time.time() + 3600})
    return fake, user, row


def test_an_outlook_draft_is_saved_unsent_with_its_attachment_and_one_line_headers(outbox):
    fake, user, row = outbox
    out = mail_transport.send({"to": ["gc@northside.example"], "cc": ["pat@fictional-floors.example"],
                               "subject": "RFI-001\nWall tile extent", "text": "Please confirm the tile height.",
                               "attachments": [{"filename": "RFI-001.pdf", "content": b"%PDF-1.7 fictional"}]}, user=user, mode="draft")
    assert out["drafted"] and not out["sent"] and out["via"] == "outlook" and fake.sent == []
    (draft,) = fake.drafts.values()
    assert draft["To"] == "gc@northside.example" and draft["Cc"] == "pat@fictional-floors.example"
    assert draft["Subject"] == "RFI-001 Wall tile extent" and draft["From"].addresses[0].addr_spec == row["address"]
    (att,) = list(draft.iter_attachments())
    assert att.get_filename() == "RFI-001.pdf" and att.get_content() == b"%PDF-1.7 fictional"
    with inbox.connection() as conn:                                    # recorded, so the GC's reply links back
        (rec,) = conn.execute("SELECT * FROM outbound").fetchall()
    assert rec["via"] == "outlook" and rec["mode"] == "draft" and rec["rfc_message_id"] == draft["Message-ID"]


def test_an_outlook_send_creates_the_draft_then_sends_that_draft_once(outbox):
    fake, user, _row = outbox
    out = mail_transport.send({"to": ["gc@northside.example"], "subject": "RFQ", "text": "t"}, user=user, mode="send")
    assert out["sent"] and not out["drafted"]
    assert list(fake.drafts) == fake.sent == ["AAMk-1"]


def test_an_outlook_reply_threads_in_the_original_conversation(outbox):
    fake, user, row = outbox
    with inbox.connection() as conn:
        conn.execute("INSERT INTO messages (id, provider_id, received_at, stored_at, from_addr, subject, body, files_json, rfc_message_id,"
                     " references_json, mailbox_id, provider_thread_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("msg_itb", "outlook:x:1", "2026-11-02T10:00:00Z", time.time(), "dana@northside.example", "ITB Maple Clinic", "b", "[]",
                      "<itb-1@northside.example>", '["<root-1@northside.example>"]', row["id"], "conv-itb"))
    mail_transport.send({"to": ["dana@northside.example"], "subject": "", "text": "We will bid it.", "reply_to_message": "msg_itb"},
                        user=user, mode="draft")
    (draft,) = fake.drafts.values()
    assert draft["In-Reply-To"] == "<itb-1@northside.example>" and draft["References"] == "<root-1@northside.example> <itb-1@northside.example>"
    assert draft["Subject"] == "Re: ITB Maple Clinic"
