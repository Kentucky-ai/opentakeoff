"""An attachment too large to keep is listed as such (not as a download that 404s); the rest of the message comes in."""
import inbox
from mailboxes import sync
from test_mailboxes import env, _connect, _mime  # noqa: F401


def test_a_too_large_attachment_is_marked_not_offered_as_a_download(env, monkeypatch):
    client, fake, _ = env
    monkeypatch.setattr(inbox, "MAX_FILE_BYTES", 40)
    fake.add("big", "t-1", ["INBOX"], _mime(
        frm="Dana PM <dana@northside.example>", to="estimator@fictional-floors.example", subject="Invitation to Bid: Maple Clinic",
        body="Bids due 11/3. Plans and the addendum attached.", msgid="<big@northside.example>",
        attach=[("Plans Full Set.pdf", b"%PDF-1.7 " + b"x" * 500), ("Cover.pdf", b"%PDF-1.7 ok")]))
    row = _connect(client, fake)
    assert sync.sync_mailbox(row["id"])["kept"] == 1
    (m,) = inbox.list_messages()["messages"]
    files = {f["name"]: f for f in client.get(f"/api/inbox/{m['id']}").json()["files"]}
    assert files["Plans Full Set.pdf"]["skipped"] == "too large" and files["Plans Full Set.pdf"]["size"] > 500
    assert "skipped" not in files["Cover.pdf"]                                    # kept ones look as before
    assert client.get(f"/api/inbox/{m['id']}/files/Cover.pdf").status_code == 200
    assert client.get(f"/api/inbox/{m['id']}/files/Plans Full Set.pdf").status_code == 404
