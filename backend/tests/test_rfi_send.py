"""Email to GC sends from the server (through the person's connected mailbox), not a mailto: link that silently does
nothing when the estimator has no desktop mail app."""
import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    return TestClient(main.app)


def _mk(client, gc_email="gc@example.com"):
    pid = client.post("/api/projects", json={"name": "Sample Office RFI send"}).json()["id"]
    pipeline.save_model(pid, WorksheetModel(project_id=pid, project_name="Sample Office RFI send"))
    client.post(f"/api/projects/{pid}/gc-contact", json={"gc_email": gc_email, "gc": "Northside Builders"})
    body = client.post(f"/api/projects/{pid}/rfi", json={"title": "Wall tile extent", "rationale": "no elevation"}).json()
    rows = body if isinstance(body, list) else body.get("rfis", [])
    return pid, rows[-1]["id"]


def _hosted(monkeypatch, answer=(200, {"sent": True, "id": "msg_1"})):
    """A connected mailbox (mail_transport.send), recorded: the only way mail leaves this app."""
    import mail_transport
    sent = []
    monkeypatch.setattr(mail_transport, "available", lambda user: True)

    def send(message, *, user, mode=None):
        sent.append(("mailbox", message))
        if answer[0] != 200:
            raise mail_transport.TransportError(answer[0], answer[1]["detail"])
        return {"via": "mailbox", "mode": "send", "sent": True, "drafted": False, "id": answer[1].get("id")}
    monkeypatch.setattr(mail_transport, "send", send)
    return sent


def test_an_rfi_is_sent_to_the_gc_with_replies_to_the_estimator(client, monkeypatch):
    pid, rid = _mk(client)
    sent = _hosted(monkeypatch)
    r = client.post(f"/api/projects/{pid}/rfi/{rid}/send", json={"attach_pdf": False})
    assert r.status_code == 200, r.text
    url, message = sent[-1]
    assert url == "mailbox"
    assert message["to"] == ["gc@example.com"]
    assert "Wall tile extent" in message["text"] and message["subject"]
    assert r.json()["sent"] is True and r.json()["to"] == "gc@example.com"


def test_the_estimator_can_edit_the_draft_and_address_it(client, monkeypatch):
    pid, rid = _mk(client)
    sent = _hosted(monkeypatch)
    r = client.post(f"/api/projects/{pid}/rfi/{rid}/send",
                    json={"to": "pm@other.example", "subject": "RFI 7", "body": "Edited text", "attach_pdf": False})
    assert r.status_code == 200
    assert sent[-1][1]["to"] == ["pm@other.example"] and sent[-1][1]["text"] == "Edited text"


def test_no_gc_email_says_where_to_add_one(client, monkeypatch):
    pid, rid = _mk(client, gc_email="")
    _hosted(monkeypatch)
    r = client.post(f"/api/projects/{pid}/rfi/{rid}/send", json={"attach_pdf": False})
    assert r.status_code == 422 and "GC contact" in r.json()["detail"]


def test_without_a_connected_mailbox_there_is_no_mailer_and_it_says_so(client, monkeypatch):
    pid, rid = _mk(client)
    assert client.post(f"/api/projects/{pid}/rfi/{rid}/send", json={}).status_code == 501


def test_a_refusal_from_the_mail_service_reaches_the_estimator(client, monkeypatch):
    pid, rid = _mk(client)
    _hosted(monkeypatch, (429, {"detail": "This workspace has sent 200 emails in the last day; try again later."}))
    r = client.post(f"/api/projects/{pid}/rfi/{rid}/send", json={"attach_pdf": False})
    assert r.status_code == 429 and "200 emails" in r.json()["detail"]


def test_the_open_rfis_go_as_one_package(client, monkeypatch):
    pid, _ = _mk(client)
    sent = _hosted(monkeypatch)
    r = client.post(f"/api/projects/{pid}/rfi-package/send", json={"attach_pdf": False})
    assert r.status_code == 200 and "Wall tile extent" in sent[-1][1]["text"]


def test_the_rfi_pdf_rides_along_when_this_host_renders_pdfs(client, monkeypatch):
    import library_api
    pid, rid = _mk(client)
    sent = _hosted(monkeypatch)
    monkeypatch.setattr(library_api, "rfi_pdf", lambda p, r, s: ("RFI-001 Sample.pdf", b"%PDF-1.7 test"))
    r = client.post(f"/api/projects/{pid}/rfi/{rid}/send", json={})
    assert r.status_code == 200 and r.json()["attached"] is True
    assert sent[-1][1]["attachments"][0]["filename"] == "RFI-001 Sample.pdf"
