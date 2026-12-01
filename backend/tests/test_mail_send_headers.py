"""Mail leaving through a connected mailbox (fake Gmail outbox only): a header value is one line, whatever was typed.
A pasted multi-line RFI title, or a name with a line break, used to raise ValueError and answer HTTP 500."""
import base64
import email
import email.policy

import pytest

import mail_transport
from test_mailboxes import env, _connect, _rfi_project  # noqa: F401  (the fixture and helpers)


def _drafted(fake):
    return email.message_from_bytes(base64.urlsafe_b64decode(fake.drafts[-1]["message"]["raw"]), policy=email.policy.default)


def test_a_multi_line_rfi_title_leaves_as_a_one_line_subject(env):
    client, fake, _ = env
    _connect(client, fake)
    pid = client.post("/api/projects", json={"name": "Sample Office RFI send"}).json()["id"]
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.model import WorksheetModel
    pipeline.save_model(pid, WorksheetModel(project_id=pid, project_name="Sample Office RFI send"))
    client.post(f"/api/projects/{pid}/gc-contact", json={"gc_email": "gc@northside.example", "gc": "Northside Builders"})
    rows = client.post(f"/api/projects/{pid}/rfi", json={"title": "Wall tile extent\nat the lobby\r\n(A-301)", "rationale": "no elevation"}).json()
    rid = (rows if isinstance(rows, list) else rows.get("rfis", []))[-1]["id"]
    r = client.post(f"/api/projects/{pid}/rfi/{rid}/send", json={"attach_pdf": False})
    assert r.status_code == 200, r.text                                 # was: 500, ValueError in the header
    subject = _drafted(fake)["Subject"]
    assert "\n" not in subject and "\r" not in subject and "Wall tile extent at the lobby (A-301)" in subject


@pytest.mark.parametrize("bad", ["x\r\nBcc: evil@x.test", "a\nb", "  spaced \t out  "])
def test_header_values_are_one_line(bad):
    mime, _ = mail_transport.build_mime(
        {"to": ["gc@northside.example"], "subject": bad, "text": "t",
         "attachments": [{"filename": f"{bad}.pdf", "content": b"%PDF"}]},
        sender="est@fictional-floors.example", sender_name=bad, reply={})
    msg = email.message_from_bytes(mime, policy=email.policy.default)
    assert msg["Bcc"] is None and "\n" not in msg["Subject"] and "\n" not in msg["From"]
    (att,) = list(msg.iter_attachments())
    assert "\n" not in att.get_filename() and att.get_content() == b"%PDF"


def test_an_attachment_name_is_a_file_name_not_a_path():
    mime, _ = mail_transport.build_mime(
        {"to": ["gc@northside.example"], "subject": "s", "text": "t",
         "attachments": [{"filename": "../../etc/plans.pdf", "content": b"1"}, {"filename": "C:\\temp\\spec.pdf", "content": b"2"},
                         {"content": b"3"}]},
        sender="est@fictional-floors.example", sender_name="", reply={})
    names = [a.get_filename() for a in email.message_from_bytes(mime, policy=email.policy.default).iter_attachments()]
    assert names == ["plans.pdf", "spec.pdf", "attachment"]


def test_a_recipient_with_a_line_break_is_refused_not_sent():
    with pytest.raises(mail_transport.TransportError) as refused:
        mail_transport.build_mime({"to": ["gc@northside.example\r\nBcc: evil@x.test"], "subject": "s", "text": "t"},
                                  sender="est@fictional-floors.example", sender_name="", reply={})
    assert refused.value.status == 422



def test_the_local_apps_placeholder_account_does_not_block_sending_with_a_copy_to_me(env):
    """In the local app the signed-in account is local@localhost, which is not an address: "Send me a copy" (on by default)
    used to refuse every RFI, RFQ, proposal and PO sent through a connected mailbox ("local@localhost is not an email address")."""
    import inbox
    from mailboxes import store as mstore
    client, fake, _ = env
    row = _connect(client, fake)
    local = {"name": "Local estimator", "role": "precon_manager", "email": "local@localhost"}
    with inbox.connection() as conn:                                    # the mailbox is the local account's own
        conn.execute("UPDATE mailboxes SET owner=? WHERE id=?", (mstore.owner_key(local), row["id"]))
    out = mail_transport.send({"to": ["gc@northside.example"], "cc": ["local@localhost"], "reply_to": "local@localhost",
                               "subject": "RFI-001", "text": "t"}, user=local, mode="draft")
    assert out["drafted"] and len(fake.drafts) == 1
    sent = _drafted(fake)
    assert sent["Cc"] is None and sent["To"] == "gc@northside.example"
    # a real account address still gets its copy; an address the person typed that is not one is still refused
    real = {**local, "email": "pat@fictional-floors.example"}
    with inbox.connection() as conn:
        conn.execute("UPDATE mailboxes SET owner=? WHERE id=?", (mstore.owner_key(real), row["id"]))
    mail_transport.send({"to": ["gc@northside.example"], "cc": ["pat@fictional-floors.example"], "subject": "s", "text": "t"}, user=real, mode="draft")
    assert _drafted(fake)["Cc"] == "pat@fictional-floors.example"
    with inbox.connection() as conn:
        conn.execute("UPDATE mailboxes SET owner=? WHERE id=?", (mstore.owner_key(local), row["id"]))
    with pytest.raises(mail_transport.TransportError) as refused:
        mail_transport.send({"to": ["gc@northside.example"], "cc": ["typo@localhost"], "subject": "s", "text": "t"}, user=local, mode="draft")
    assert refused.value.status == 422
