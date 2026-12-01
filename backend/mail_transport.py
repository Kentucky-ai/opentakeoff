"""The one way OpenTakeoff email leaves: ``send(message, user=..., mode=...)``.

Every sender (RFIs, RFQs today; estimates, proposals and purchase orders next) builds one message and calls this. It
goes out through:
  1. the person's own connected mailbox (mailboxes/), else the company's shared one: from their address, threaded in
     the original conversation when it answers a message in the Inbox, and recorded so the reply links back;
  2. else nothing: without a connected mailbox the person sends the draft from their own mail app.

``mode`` is "draft" (a draft in the person's mailbox, sent by them from there) or "send". It defaults to the company
setting ``mail_send_mode`` (Settings → Mail), which defaults to "draft": the owner's rule is drafts only. Drafting
and sending need a connected mailbox.

Nothing calls this on its own: each caller is a route a PERSON clicks (an approval card or a button), never the
assistant or a background job.

message: to, cc (lists), subject, text (and optional html), attachments ([{filename, content_b64 | content | path}]),
reply_to, sender_name, idempotency_key, thread ({kind, project_id, ref_id}: what a reply answers), and optionally
reply_to_message (an Inbox message id this answers, to thread in the sender's mailbox).
"""
from __future__ import annotations

import base64
import json
import re
import time
import uuid
from email.message import EmailMessage
from email.utils import formataddr, formatdate, getaddresses, make_msgid
from pathlib import Path

import httpx

MODES = ("draft", "send")
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class TransportError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def mode_for(requested: str | None = None) -> str:
    if requested in MODES:
        return requested
    import settings
    chosen = settings.get_settings().get("mail_send_mode", "draft")
    return chosen if chosen in MODES else "draft"


def mailbox_for(user: dict) -> dict | None:
    from mailboxes import store
    return store.for_sending(user) if store.is_person(user) else None


def available(user: dict) -> bool:
    """Whether this person's email can leave at all (a connected mailbox)."""
    return bool(mailbox_for(user))


def would_draft(user: dict, requested: str | None = None) -> bool:
    """True when send() would leave a draft in the person's mailbox rather than send."""
    return bool(mailbox_for(user)) and mode_for(requested) == "draft"


def _oneline(value: object) -> str:
    """A header value is one line: a pasted title or a name with a line break becomes one space-separated line."""
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _attachment_bytes(a: dict) -> tuple[str, bytes]:
    name = _oneline(Path(str(a.get("filename") or "attachment").replace("\\", "/")).name) or "attachment"
    if a.get("content") is not None:
        return name, bytes(a["content"])
    if a.get("content_b64"):
        return name, base64.b64decode(a["content_b64"])
    if a.get("path"):
        return name, Path(a["path"]).read_bytes()
    raise TransportError(422, f"Attachment {name} has no content")


def _no_mailbox(message: dict) -> dict:
    """Without a connected mailbox there is no mail service in this app: the person sends from their own mail app."""
    raise TransportError(501, "Connect your mailbox (Settings → Mail) to send from OpenTakeoff, or open the draft in "
                              "your mail app instead.")


def _reply_target(message: dict, mailbox_id: str) -> dict:
    """The Inbox message this answers (its RFC Message-ID and, in the same mailbox, the provider's thread)."""
    ref = message.get("reply_to_message")
    if not ref:
        return {}
    import inbox
    with inbox.connection() as conn:
        r = conn.execute("SELECT subject, rfc_message_id, references_json, mailbox_id, provider_thread_id FROM messages WHERE id=?",
                         (ref,)).fetchone()
    if not r:
        return {}
    refs = json.loads(r["references_json"] or "[]")
    return {"in_reply_to": r["rfc_message_id"] or "", "references": [*refs, r["rfc_message_id"]] if r["rfc_message_id"] else refs,
            "thread_id": r["provider_thread_id"] if r["mailbox_id"] == mailbox_id else "", "subject": r["subject"] or ""}


def build_mime(message: dict, *, sender: str, sender_name: str, reply: dict) -> tuple[bytes, str]:
    """The RFC 5322 message (bytes) and its Message-ID."""
    msg = EmailMessage()
    sender_name = _oneline(sender_name)
    msg["From"] = formataddr((sender_name, sender)) if sender_name else sender
    to = [a for a in message.get("to") or [] if a]
    cc = [a for a in message.get("cc") or [] if a and a.lower() != sender.lower() and a.lower() not in {t.lower() for t in to}]
    if not to:
        raise TransportError(422, "No recipient")
    for a in to + cc:
        parsed = getaddresses([a])
        if not _EMAIL.fullmatch(parsed[0][1] if parsed else ""):
            raise TransportError(422, f"{a} is not an email address")
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    subject = _oneline(message.get("subject"))
    if reply.get("subject") and not subject:
        subject = _oneline(reply["subject"])
        subject = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    msg["Subject"] = subject[:300]
    msg["Date"] = formatdate(localtime=False, usegmt=True)
    message_id = make_msgid(domain=sender.rsplit("@", 1)[-1] if "@" in sender else None)
    msg["Message-ID"] = message_id
    if reply.get("in_reply_to"):
        msg["In-Reply-To"] = reply["in_reply_to"]
        msg["References"] = " ".join(reply.get("references") or [reply["in_reply_to"]])[-900:]
    msg.set_content(str(message.get("text") or ""))
    if message.get("html"):
        msg.add_alternative(str(message["html"]), subtype="html")
    for a in message.get("attachments") or []:
        name, data = _attachment_bytes(a)
        maintype, _, subtype = (a.get("content_type") or _guess(name)).partition("/")
        msg.add_attachment(data, maintype=maintype or "application", subtype=subtype or "octet-stream", filename=name)
    return bytes(msg), message_id


def _guess(name: str) -> str:
    import mimetypes
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def _record(*, mailbox_id: str | None, via: str, mode: str, provider: dict, rfc_id: str, message: dict, by: str) -> None:
    import inbox
    thread = message.get("thread") or {}
    with inbox.connection() as conn:
        conn.execute("INSERT INTO outbound (id, mailbox_id, via, mode, provider_message_id, provider_thread_id, rfc_message_id,"
                     " thread_kind, project_id, ref_id, to_json, subject, by_name, at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("out_" + uuid.uuid4().hex[:16], mailbox_id, via, mode, provider.get("id") or "",
                      provider.get("thread_id") or "", rfc_id, thread.get("kind"), thread.get("project_id"), thread.get("ref_id"),
                      json.dumps(list(message.get("to") or []) + list(message.get("cc") or [])),
                      str(message.get("subject") or "")[:300], by[:120], time.time()))


def send(message: dict, *, user: dict, mode: str | None = None) -> dict:
    """Send (or draft) one email for this person. Returns {via, mode, sent, drafted, mailbox?, id?}.
    Raises TransportError(status, message) the route turns into its HTTP answer."""
    from mailboxes import http, oauth
    from mailboxes import gmail, outlook
    box = mailbox_for(user)
    by = str((user or {}).get("name") or "")
    if box is None:
        out = _no_mailbox(message)
        _record(mailbox_id=None, via="control_plane", mode="send", provider={}, rfc_id="", message=message, by=by)
        return out
    own = str((user or {}).get("email") or "").strip().lower()
    if own and not _EMAIL.fullmatch(own):
        # the local app's placeholder account ("local@localhost") is no one's mailbox: "send me a copy" and Reply-To would
        # carry an address that is not one and refuse the whole message. Only the person's own address is dropped; a
        # recipient they typed that is not an address still answers 422.
        message = {**message, "cc": [a for a in message.get("cc") or [] if str(a).strip().lower() != own],
                   "reply_to": "" if str(message.get("reply_to") or "").strip().lower() == own else message.get("reply_to")}
    chosen = mode_for(mode)
    adapter = gmail if box["provider"] == "gmail" else outlook
    reply = _reply_target(message, box["id"])
    name = str(message.get("sender_name") or "").strip() or (box["owner_name"] if not box["shared"] else "")
    mime, rfc_id = build_mime(message, sender=box["address"], sender_name=name, reply=reply)
    try:
        token = oauth.access_token(box)
        made = (adapter.create_draft if chosen == "draft" else adapter.send)(token, mime, reply.get("thread_id") or "")
    except http.ProviderError as error:
        if error.reconnect:
            raise TransportError(409, f"Your mailbox ({box['address']}) needs connecting again: Settings → My account.") from None
        raise TransportError(502, f"{'Gmail' if box['provider'] == 'gmail' else 'Outlook'} refused it: {error}") from None
    except httpx.HTTPError as error:
        raise TransportError(502, f"Mail provider unreachable ({type(error).__name__}); try again.") from None
    _record(mailbox_id=box["id"], via=box["provider"], mode=chosen, provider=made, rfc_id=rfc_id, message=message, by=by)
    return {"via": box["provider"], "mode": chosen, "sent": chosen == "send", "drafted": chosen == "draft",
            "mailbox": box["address"], "id": made.get("id") or ""}
