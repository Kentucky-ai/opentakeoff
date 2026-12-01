"""Connected mailboxes (mailboxes/, mailbox_api.py) and the one outbound path (mail_transport.py), against fake Gmail and
Microsoft Graph servers (httpx.MockTransport). Fictional addresses and fixtures only; no provider is called."""
import base64
import email
import email.policy
import json
import logging
import re
import time
from email.message import EmailMessage
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

import claude
import config
import inbox
import main
import settings
import store
import users
from mailboxes import http as mhttp, oauth, relevance, store as mstore, sync, tokens
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel

ACCESS_1, ACCESS_2, REFRESH = "ya29.FICTIONAL-ACCESS-ONE", "ya29.FICTIONAL-ACCESS-TWO", "1//FICTIONAL-REFRESH-TOKEN"
SECRETS = (ACCESS_1, ACCESS_2, REFRESH, "fictional-google-secret", "fictional-ms-secret")


def _mime(*, frm, to, subject, body, msgid, in_reply_to="", attach=None) -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"] = frm, to, subject, msgid
    m["Date"] = "Tue, 20 Oct 2026 14:00:00 +0000"
    m["Authentication-Results"] = "mx.example; dkim=pass header.d=northside.example; spf=pass"
    if in_reply_to:
        m["In-Reply-To"], m["References"] = in_reply_to, in_reply_to
    m.set_content(body)
    for name, data in attach or []:
        m.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    return bytes(m)


class FakeGmail:
    """Just enough of OAuth + the Gmail API: profile, list, history, metadata/raw reads, drafts, send, revoke."""

    def __init__(self):
        self.messages, self.history, self.calls, self.drafts, self.sent = {}, [], [], [], []
        self.history_id, self.history_gone, self.refresh_ok, self.refreshes, self.revoked = 100, False, True, 0, []

    def add(self, mid, thread, labels, mime, *, announce=False):
        self.messages[mid] = {"thread": thread, "labels": labels, "mime": mime}
        if announce:
            self.history_id += 1
            self.history.append({"id": str(self.history_id), "messagesAdded": [{"message": {"id": mid}}]})

    def _meta(self, mid):
        m = self.messages[mid]
        parsed = email.message_from_bytes(m["mime"], policy=email.policy.default)
        names = [p.get_filename() for p in parsed.iter_attachments() if p.get_filename()]
        return {"id": mid, "threadId": m["thread"], "labelIds": m["labels"], "snippet": parsed.get_body(("plain",)).get_content()[:120],
                "internalDate": "1792512000000", "sizeEstimate": len(m["mime"]),
                "payload": {"headers": [{"name": k, "value": str(v)} for k, v in parsed.items()],
                            "parts": [{"filename": n} for n in names]}}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        q = parse_qs(url.query)
        self.calls.append((request.method, url.path, q))
        if url.netloc == "oauth2.googleapis.com" and url.path == "/token":
            form = parse_qs(request.content.decode())
            if form["grant_type"] == ["authorization_code"]:
                assert form["code"] == ["fictional-code"] and form["code_verifier"][0]
                return httpx.Response(200, json={"access_token": ACCESS_1, "refresh_token": REFRESH, "expires_in": 3600})
            assert form["refresh_token"] == [REFRESH]
            self.refreshes += 1
            if not self.refresh_ok:
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": f"bad {REFRESH}"})
            return httpx.Response(200, json={"access_token": ACCESS_2, "expires_in": 3600})
        if url.netloc == "oauth2.googleapis.com" and url.path == "/revoke":
            self.revoked.append(parse_qs(request.content.decode())["token"][0])
            return httpx.Response(200)
        assert url.netloc == "gmail.googleapis.com"
        assert request.headers["Authorization"] in (f"Bearer {ACCESS_1}", f"Bearer {ACCESS_2}")
        path = url.path.removeprefix("/gmail/v1/users/me")
        if path == "/profile":
            return httpx.Response(200, json={"emailAddress": "Estimator@Fictional-Floors.example", "historyId": str(self.history_id)})
        if path == "/messages" and request.method == "GET":
            return httpx.Response(200, json={"messages": [{"id": i} for i in self.messages if "INBOX" in self.messages[i]["labels"]]})
        if path == "/history":
            if self.history_gone:
                return httpx.Response(404, json={"error": {"code": 404, "status": "NOT_FOUND"}})
            start = int(q["startHistoryId"][0])
            return httpx.Response(200, json={"history": [h for h in self.history if int(h["id"]) > start],
                                             "historyId": str(self.history_id)})
        if path == "/labels":
            return httpx.Response(200, json={"labels": [{"id": "INBOX", "name": "INBOX", "type": "system"},
                                                        {"id": "Label_7", "name": "Bids", "type": "user"}]})
        if path == "/drafts":
            body = json.loads(request.content)
            self.drafts.append(body)
            return httpx.Response(200, json={"id": "r-1", "message": {"id": "draft-msg-1", "threadId": body["message"].get("threadId") or "t-new"}})
        if path == "/messages/send":
            body = json.loads(request.content)
            self.sent.append(body)
            return httpx.Response(200, json={"id": "sent-1", "threadId": body.get("threadId") or "t-sent"})
        m = re.fullmatch(r"/messages/([\w-]+)", path)
        if m:
            if q.get("format") == ["raw"]:
                return httpx.Response(200, json={"raw": base64.urlsafe_b64encode(self.messages[m.group(1)]["mime"]).decode()})
            return httpx.Response(200, json=self._meta(m.group(1)))
        return httpx.Response(404, json={"error": "unexpected"})


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("OTP_SECRET_KEY", "fictional-workspace-secret")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "fictional-google-id")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "fictional-google-secret")
    monkeypatch.setenv("OTP_PUBLIC_URL", "https://acme.example.test")
    monkeypatch.setattr(claude, "hosted_url", lambda: "")      # no control plane: only the mailbox can send
    monkeypatch.setattr(inbox, "triage", lambda mid: None)       # the assistant's read is tested elsewhere
    from conftest import fake_job_mail
    fake_job_mail(monkeypatch)                                   # the Kentucky AI job-mail filter, decided here
    fake = FakeGmail()
    monkeypatch.setattr(mhttp, "TRANSPORT", httpx.MockTransport(fake))
    first_syncs = []
    monkeypatch.setattr(sync, "sync_mailbox", _recording(sync.sync_mailbox, first_syncs))
    return TestClient(main.app), fake, first_syncs


def _recording(real, calls):
    """The callback's background first pass is recorded, not run: each test runs its passes itself, in order."""
    import threading

    def wrapper(mid):
        if threading.current_thread().name.startswith("mailbox-first-sync"):
            calls.append(mid)
            return {"kept": 0, "skipped": 0}
        return real(mid)
    return wrapper


def _connect(client, fake, *, shared=False) -> dict:
    r = client.post("/api/mailbox/connect", json={"provider": "gmail", "shared": shared})
    assert r.status_code == 200, r.text
    url = urlsplit(r.json()["url"])
    q = parse_qs(url.query)
    assert url.netloc == "accounts.google.com" and q["code_challenge_method"] == ["S256"] and q["access_type"] == ["offline"]
    assert q["redirect_uri"] == ["https://acme.example.test/api/mailbox/oauth/callback"]
    assert q["scope"] == [" ".join(oauth.GMAIL_SCOPES)]
    back = client.get(f"/api/mailbox/oauth/callback?code=fictional-code&state={q['state'][0]}", follow_redirects=False)
    assert back.status_code == 303 and "mailbox=connected" in back.headers["location"], back.headers.get("location")
    rows = mstore.all_rows()
    return rows[-1]


def _seed(fake):
    fake.add("m1", "t-1", ["INBOX", "CATEGORY_UPDATES"], _mime(
        frm="Dana PM <dana@northside.example>", to="estimator@fictional-floors.example",
        subject="Invitation to Bid: Maple Clinic Renovation", body="Bids due 11/3. Plans attached.",
        msgid="<itb-1@northside.example>", attach=[("A-101 Floor Plan.pdf", b"%PDF-1.7 fictional")]))
    fake.add("m2", "t-2", ["INBOX"], _mime(
        frm="Pal <pal@gmail.com>", to="estimator@fictional-floors.example", subject="Dinner Saturday?",
        body="Want to grab dinner this weekend?", msgid="<dinner@gmail.com>"))


# ── connecting ───────────────────────────────────────────────────────────────

def test_connecting_stores_encrypted_tokens_and_brings_in_job_mail_only(env):
    client, fake, first = env
    _seed(fake)
    row = _connect(client, fake)
    assert row["address"] == "estimator@fictional-floors.example" and row["owner"] == "name:Pat Manager" and not row["shared"]
    assert first == [row["id"]]                                        # the first pass was started for it
    sealed = (config.WORKSPACE_DIR / "secrets" / "mailboxes" / f"{row['id']}.enc").read_bytes()
    assert REFRESH.encode() not in sealed and ACCESS_1.encode() not in sealed and tokens.load(row["id"])["refresh_token"] == REFRESH
    status = client.get("/api/mailbox")
    assert status.status_code == 200 and not any(s in status.text for s in SECRETS)
    assert status.json()["mine"][0]["address"] == row["address"] and status.json()["providers"]["gmail"]["configured"]

    out = sync.sync_mailbox(row["id"])
    assert out == {"kept": 1, "skipped": 1}
    listed = inbox.list_messages()["messages"]
    assert [m["subject"] for m in listed] == ["Invitation to Bid: Maple Clinic Renovation"]
    msg = inbox.get_message(listed[0]["id"])
    assert msg["source"] == "gmail" and msg["files"][0]["name"] == "A-101 Floor Plan.pdf" and msg["authenticated"]
    assert inbox.file_path(msg["id"], "A-101 Floor Plan.pdf").read_bytes() == b"%PDF-1.7 fictional"
    # the personal message left nothing behind: no row, no body, no file
    with inbox.connection() as conn:
        assert not conn.execute("SELECT 1 FROM messages WHERE subject LIKE '%Dinner%' OR body LIKE '%dinner%'").fetchone()
    raw_reads = [c for c in fake.calls if c[2].get("format") == ["raw"]]
    assert [c[1].rsplit("/", 1)[-1] for c in raw_reads] == ["m1"]   # only job mail is downloaded at all


def test_a_repeated_or_continued_sync_never_stores_a_message_twice(env):
    client, fake, _ = env
    _seed(fake)
    row = _connect(client, fake)
    sync.sync_mailbox(row["id"])
    mstore.update(row["id"], cursor="")                                 # the position is lost: backfill again
    assert sync.sync_mailbox(row["id"])["kept"] == 0
    fake.add("m3", "t-3", ["INBOX"], _mime(frm="Rep <rep@fictional-mills.example>", to="estimator@fictional-floors.example",
                                             subject="Quote Q-4471 for CPT-1", body="Broadloom at $21.50/SY.",
                                             msgid="<q-4471@fictional-mills.example>"), announce=True)
    assert sync.sync_mailbox(row["id"]) == {"kept": 1, "skipped": 0}
    assert sync.sync_mailbox(row["id"]) == {"kept": 0, "skipped": 0}   # history has nothing new
    fake.history_gone = True                                            # Gmail forgot our history id
    assert sync.sync_mailbox(row["id"])["kept"] == 0 and mstore.get(row["id"])["status"] == "connected"
    assert len(inbox.list_messages()["messages"]) == 2


def test_the_sign_in_state_is_single_use_and_belongs_to_whoever_started_it(env):
    client, fake, _ = env
    url = client.post("/api/mailbox/connect", json={"provider": "gmail"}).json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    other = TestClient(main.app)
    other.cookies.set("spline_session", users.make_token("Sam Estimator"))
    hijack = other.get(f"/api/mailbox/oauth/callback?code=fictional-code&state={state}", follow_redirects=False)
    assert "mailbox=error" in hijack.headers["location"] and "someone%20else" in hijack.headers["location"]
    again = client.get(f"/api/mailbox/oauth/callback?code=fictional-code&state={state}", follow_redirects=False)
    assert "mailbox=error" in again.headers["location"] and mstore.all_rows() == []     # used up by the first try
    cancelled = client.get("/api/mailbox/oauth/callback?error=access_denied&state=x", follow_redirects=False)
    assert "mailbox=declined" in cancelled.headers["location"]


def test_only_a_person_connects_and_only_an_admin_connects_the_shared_box(env, monkeypatch):
    client, fake, _ = env
    monkeypatch.setattr(config, "AGENT_TOKEN", "fictional-shared-agent")
    agent = TestClient(main.app)
    agent.cookies.clear()
    agent.headers["X-Spline-Agent-Token"] = "fictional-shared-agent"
    assert agent.post("/api/mailbox/connect", json={"provider": "gmail"}).status_code == 403
    estimator = TestClient(main.app)
    estimator.cookies.set("spline_session", users.make_token("Sam Estimator"))
    assert estimator.post("/api/mailbox/connect", json={"provider": "gmail", "shared": True}).status_code == 403
    assert estimator.post("/api/mailbox/connect", json={"provider": "gmail"}).status_code == 200
    row = _connect(client, fake, shared=True)
    assert row["shared"] and estimator.delete(f"/api/mailbox/{row['id']}").status_code == 403
    assert estimator.get("/api/mailbox").json()["shared"][0]["address"] == row["address"]


def test_without_an_oauth_app_the_buttons_say_an_admin_adds_one(env, monkeypatch):
    client, _fake, _ = env
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID")
    status = client.get("/api/mailbox").json()
    assert status["providers"] == {"gmail": {"configured": False}, "outlook": {"configured": False}}
    r = client.post("/api/mailbox/connect", json={"provider": "gmail"})
    assert r.status_code == 501 and "admin" in r.json()["detail"]


# ── the relevance filter ─────────────────────────────────────────────────────


def test_a_label_filter_brings_in_that_label_only(env):
    client, fake, _ = env
    _seed(fake)
    fake.add("m9", "t-9", ["INBOX", "Label_7"], _mime(frm="Pal <pal@gmail.com>", to="estimator@fictional-floors.example",
                                                       subject="Saturday", body="see you", msgid="<s@gmail.com>"))
    row = _connect(client, fake)
    labels = client.get(f"/api/mailbox/{row['id']}/labels").json()["labels"]
    assert labels[0]["id"] == "INBOX" and {"id": "Label_7", "name": "Bids"} in labels
    assert client.patch(f"/api/mailbox/{row['id']}", json={"filter_mode": "label"}).status_code == 422
    patched = client.patch(f"/api/mailbox/{row['id']}", json={"filter_mode": "label", "filter_label": "Label_7",
                                                             "filter_label_name": "Bids"}).json()
    assert patched["filter_mode"] == "label" and patched["filter_label_name"] == "Bids"
    sync.sync_mailbox(row["id"])
    assert [m["subject"] for m in inbox.list_messages()["messages"]] == ["Saturday"]


# ── sending ──────────────────────────────────────────────────────────────────

def _rfi_project(client):
    pid = client.post("/api/projects", json={"name": "Sample Office RFI send"}).json()["id"]
    pipeline.save_model(pid, WorksheetModel(project_id=pid, project_name="Sample Office RFI send"))
    client.post(f"/api/projects/{pid}/gc-contact", json={"gc_email": "gc@northside.example", "gc": "Northside Builders"})
    body = client.post(f"/api/projects/{pid}/rfi", json={"title": "Wall tile extent", "rationale": "no elevation"}).json()
    rows = body if isinstance(body, list) else body.get("rfis", [])
    return pid, rows[-1]["id"]


def _decoded(raw_b64: str):
    return email.message_from_bytes(base64.urlsafe_b64decode(raw_b64), policy=email.policy.default)


def test_an_rfi_leaves_as_a_draft_in_the_persons_mailbox_and_the_gcs_reply_links_back(env, monkeypatch):
    client, fake, _ = env
    row = _connect(client, fake)
    pid, rid = _rfi_project(client)
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("the control plane must not be used"))
    r = client.post(f"/api/projects/{pid}/rfi/{rid}/send", json={"attach_pdf": False})
    assert r.status_code == 200, r.text
    assert r.json()["drafted"] is True and r.json()["sent"] is False and r.json()["mailbox"] == row["address"]
    assert fake.sent == [] and len(fake.drafts) == 1
    draft = _decoded(fake.drafts[0]["message"]["raw"])
    assert draft["From"].addresses[0].addr_spec == row["address"] and draft["To"] == "gc@northside.example"
    assert "Wall tile extent" in draft.get_body(("plain",)).get_content()

    settings.update_settings(mail_send_mode="send")
    r = client.post(f"/api/projects/{pid}/rfi/{rid}/send", json={"attach_pdf": False})
    assert r.json()["sent"] is True and r.json()["drafted"] is False and len(fake.sent) == 1
    sent = _decoded(fake.sent[0]["raw"])
    # the GC answers in that thread: the reply comes in tied to this RFI
    fake.add("m-reply", "t-sent", ["INBOX"], _mime(frm="Dana PM <dana@northside.example>", to=row["address"],
                                                   subject=f"RE: {sent['Subject']}", body="Tile goes to 48 inches AFF.",
                                                   msgid="<answer-1@northside.example>", in_reply_to=sent["Message-ID"]),
             announce=True)
    sync.sync_mailbox(row["id"])
    replies = inbox.replies_for_project(pid)
    assert list(replies) == [rid] and replies[rid][0]["thread"]["kind"] == "rfi"


def test_a_reply_from_the_inbox_threads_in_the_original_conversation(env):
    import mail_transport
    client, fake, _ = env
    _seed(fake)
    row = _connect(client, fake)
    sync.sync_mailbox(row["id"])
    itb = inbox.list_messages()["messages"][0]
    out = mail_transport.send({"to": ["dana@northside.example"], "subject": "", "text": "We will bid it.",
                               "reply_to_message": itb["id"]}, user={"name": "Pat Manager", "role": "precon_manager"}, mode="draft")
    assert out["drafted"] and fake.drafts[-1]["message"]["threadId"] == "t-1"
    msg = _decoded(fake.drafts[-1]["message"]["raw"])
    assert msg["In-Reply-To"] == "<itb-1@northside.example>" and msg["Subject"] == "Re: Invitation to Bid: Maple Clinic Renovation"


def test_an_rfq_draft_in_your_own_mailbox_is_allowed_while_sending_is_off(env, monkeypatch):
    from test_inbox_actions import _rfq_project
    client, fake, _ = env
    pid = _rfq_project(client)
    vk = client.post(f"/api/projects/{pid}/rfq").json()["vendor_rfq"]["drafts"][0]["vendor_key"]
    assert client.post(f"/api/projects/{pid}/rfq/send", json={"vendor_key": vk, "to": "rep@vendor.example"}).status_code == 403
    _connect(client, fake)
    r = client.post(f"/api/projects/{pid}/rfq/send", json={"vendor_key": vk, "to": "rep@vendor.example"})
    assert r.status_code == 200, r.text
    assert r.json()["drafted"] is True and len(fake.drafts) == 1 and fake.sent == []
    assert store.get_project(pid)["rfq_sent"][-1]["drafted"] is True
    settings.update_settings(mail_send_mode="send")                  # sending still needs the company's yes
    assert client.post(f"/api/projects/{pid}/rfq/send", json={"vendor_key": vk, "to": "rep@vendor.example"}).status_code == 403


def test_settings_accept_only_draft_or_send():
    assert settings.update_settings(mail_send_mode="sometimes")["mail_send_mode"] == "draft"
    assert settings.update_settings(mail_send_mode="send")["mail_send_mode"] == "send"


# ── tokens: refresh, reconnect, disconnect, logs ──────────────────────────────

def test_an_expired_token_refreshes_and_a_revoked_grant_asks_to_reconnect(env, caplog):
    import mail_transport
    caplog.set_level(logging.DEBUG)
    client, fake, _ = env
    row = _connect(client, fake)
    held = tokens.load(row["id"])
    tokens.save(row["id"], {**held, "expires_at": time.time() - 5})
    assert oauth.access_token(row) == ACCESS_2 and fake.refreshes == 1
    assert tokens.load(row["id"])["refresh_token"] == REFRESH                  # Google keeps the refresh token
    tokens.save(row["id"], {**tokens.load(row["id"]), "expires_at": time.time() - 5})
    fake.refresh_ok = False
    with pytest.raises(mail_transport.TransportError) as refused:
        mail_transport.send({"to": ["gc@northside.example"], "subject": "x", "text": "y"},
                            user={"name": "Pat Manager", "role": "precon_manager"})
    assert refused.value.status == 409 and "connecting again" in refused.value.message
    assert mstore.get(row["id"])["status"] == "reconnect"
    assert sync.sync_mailbox(row["id"])["error"] == "not connected"
    shown = client.get("/api/mailbox").text
    assert not any(s in caplog.text or s in shown or s in str(refused.value) for s in SECRETS)


def test_disconnect_revokes_deletes_the_tokens_and_keeps_the_mail(env):
    client, fake, _ = env
    _seed(fake)
    row = _connect(client, fake)
    sync.sync_mailbox(row["id"])
    r = client.delete(f"/api/mailbox/{row['id']}")
    assert r.status_code == 200 and r.json()["revoked_at_provider"] is True and fake.revoked == [REFRESH]
    assert not (config.WORKSPACE_DIR / "secrets" / "mailboxes" / f"{row['id']}.enc").exists()
    assert mstore.all_rows() == [] and len(inbox.list_messages()["messages"]) == 1


# ── Microsoft Graph ──────────────────────────────────────────────────────────

class FakeGraph:
    def __init__(self):
        self.created, self.sent_ids, self.pages = [], [], 0
        self.mime = _mime(frm="Rep <rep@fictional-mills.example>", to="estimator@fictional-floors.example",
                          subject="Quotation 5521", body="CPT-1 at $21.50/SY", msgid="<q-5521@fictional-mills.example>",
                          attach=[("Quote 5521.pdf", b"%PDF-1.7 quote")])

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        if url.netloc == "login.microsoftonline.com":
            claims = base64.urlsafe_b64encode(json.dumps({"email": "Estimator@Fictional-Floors.example"}).encode()).decode().rstrip("=")
            return httpx.Response(200, json={"access_token": ACCESS_1, "refresh_token": REFRESH, "expires_in": 3600,
                                             "id_token": f"e30.{claims}.sig"})
        assert url.netloc == "graph.microsoft.com" and request.headers["Authorization"] == f"Bearer {ACCESS_1}"
        p = url.path.removeprefix("/v1.0")
        if p.endswith("/messages/delta") and "deltatoken" not in url.query:
            self.pages += 1
            if "skiptoken" not in url.query:
                return httpx.Response(200, json={"value": [
                    {"id": "o-1", "subject": "Quotation 5521", "from": {"emailAddress": {"name": "Rep", "address": "rep@fictional-mills.example"}},
                     "toRecipients": [], "hasAttachments": True, "conversationId": "c-1", "bodyPreview": "CPT-1 at $21.50/SY",
                     "receivedDateTime": "2026-10-20T14:00:00Z"}],
                    "@odata.nextLink": "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/delta?$skiptoken=2"})
            return httpx.Response(200, json={"value": [
                {"id": "o-2", "subject": "Family photos", "from": {"emailAddress": {"address": "aunt@gmail.com"}},
                 "hasAttachments": False, "conversationId": "c-2", "bodyPreview": "From the reunion"},
                {"id": "o-3", "@removed": {"reason": "deleted"}}],
                "@odata.deltaLink": "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/delta?$deltatoken=abc"})
        if "deltatoken" in url.query:
            return httpx.Response(200, json={"value": [], "@odata.deltaLink": str(request.url)})
        if p == "/me/messages/o-1/attachments":
            return httpx.Response(200, json={"value": [{"name": "Quote 5521.pdf"}]})
        if p == "/me/messages/o-1/$value":
            return httpx.Response(200, content=self.mime)
        if p == "/me/messages" and request.method == "POST":
            assert request.headers["Content-Type"] == "text/plain"
            self.created.append(base64.b64decode(request.content))
            return httpx.Response(201, json={"id": "d-1", "conversationId": "c-9"})
        if p == "/me/messages/d-1/send":
            self.sent_ids.append("d-1")
            return httpx.Response(202)
        return httpx.Response(404, json={"error": {"code": "unexpected"}})


def test_outlook_delta_sync_and_send(env, monkeypatch):
    import mail_transport
    client, _gmail, _ = env
    monkeypatch.setenv("MS_OAUTH_CLIENT_ID", "fictional-ms-id")
    monkeypatch.setenv("MS_OAUTH_CLIENT_SECRET", "fictional-ms-secret")
    graph = FakeGraph()
    monkeypatch.setattr(mhttp, "TRANSPORT", httpx.MockTransport(graph))
    url = client.post("/api/mailbox/connect", json={"provider": "outlook"}).json()["url"]
    q = parse_qs(urlsplit(url).query)
    assert "Mail.ReadWrite" in q["scope"][0] and "offline_access" in q["scope"][0] and q["code_challenge_method"] == ["S256"]
    back = client.get(f"/api/mailbox/oauth/callback?code=fictional-code&state={q['state'][0]}", follow_redirects=False)
    assert "mailbox=connected" in back.headers["location"]
    row = mstore.all_rows()[-1]
    assert row["provider"] == "outlook" and row["address"] == "estimator@fictional-floors.example"
    assert sync.sync_mailbox(row["id"]) == {"kept": 1, "skipped": 1} and graph.pages == 2
    assert "deltatoken=abc" in mstore.get(row["id"])["cursor"]
    msg = inbox.get_message(inbox.list_messages()["messages"][0]["id"])
    assert msg["source"] == "outlook" and msg["files"][0]["name"] == "Quote 5521.pdf"
    assert sync.sync_mailbox(row["id"]) == {"kept": 0, "skipped": 0}
    out = mail_transport.send({"to": ["rep@fictional-mills.example"], "subject": "PO 7781", "text": "Please confirm.",
                               "attachments": [{"filename": "PO-7781.pdf", "content": b"%PDF-1.7 po"}]},
                              user={"name": "Pat Manager", "role": "precon_manager"}, mode="send")
    assert out["sent"] and graph.sent_ids == ["d-1"]
    made = email.message_from_bytes(graph.created[0], policy=email.policy.default)
    assert [p.get_filename() for p in made.iter_attachments()] == ["PO-7781.pdf"]


def test_the_inbox_scheduler_runs_mailbox_passes_on_a_self_hosted_workspace(env, monkeypatch):
    """With an OAuth app configured and no control plane, the minute loop still collects mailbox mail (it imports the
    `mailboxes` package; `mailbox` is the standard library's)."""
    import asyncio
    passes = []
    monkeypatch.setattr(sync, "sync_all", lambda: passes.append(1) or 0)

    async def stop(_s):
        if passes:
            raise asyncio.CancelledError
    monkeypatch.setattr(asyncio, "sleep", stop)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(inbox.scheduler())
    assert passes == [1]


def test_a_stored_delta_link_never_points_anywhere_but_graph():
    from mailboxes import outlook
    with pytest.raises(mhttp.ProviderError):
        outlook.list_new("t", "https://attacker.example/steal", "")
