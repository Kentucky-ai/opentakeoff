"""Corpus examples as the providers deliver them: RFC 822 MIME (what fetch_mime returns), Gmail's metadata view and
Microsoft Graph's message JSON (what the relevance filter reads before the message is downloaded)."""
from __future__ import annotations

import base64
import re
from email.message import EmailMessage
from email.utils import getaddresses

_PDF_CACHE: dict = {}


def pdf_bytes(text: str, *, scanned: bool = False) -> bytes:
    """A small one-page PDF carrying ``text`` (a text layer), or for a scan the same page with no text layer at all."""
    key = (text, scanned)
    if key in _PDF_CACHE:
        return _PDF_CACHE[key]
    import pdf_fixtures
    doc = pdf_fixtures.Document()
    page = doc.new_page(width=612, height=792)
    if scanned:
        y = 60
        for line in (text or "").split("\n")[:40]:
            # pen strokes where the letters would be: the scan has pixels, never characters
            page.draw_line((54, y), (54 + 6 * min(len(line), 80), y), width=4)
            y += 16
    else:
        y = 60
        for line in (text or "").split("\n")[:60]:
            page.insert_text((54, y), line[:110], fontsize=10)
            y += 14
    out = doc.tobytes() if hasattr(doc, "tobytes") else doc.write()
    _PDF_CACHE[key] = out
    return out


def attachment_bytes(a: dict) -> bytes:
    if a.get("content_type") == "application/pdf":
        return pdf_bytes(a.get("text") or "", scanned=bool(a.get("scanned")))
    return (a.get("text") or "").encode()


def to_mime(m: dict) -> bytes:
    msg = EmailMessage()
    msg["From"] = m["from"]
    msg["To"] = ", ".join(m["to"])
    if m.get("cc"):
        msg["Cc"] = ", ".join(m["cc"])
    if m.get("reply_to"):
        msg["Reply-To"] = m["reply_to"]
    msg["Subject"] = m["subject"]
    msg["Date"] = m["date"]
    msg["Message-ID"] = m["message_id"]
    if m.get("in_reply_to"):
        msg["In-Reply-To"] = m["in_reply_to"]
    if m.get("references"):
        msg["References"] = " ".join(m["references"])
    auth = m.get("auth", "pass")
    if auth != "none":
        msg["Authentication-Results"] = f"mx.test; dkim={auth} header.d=x; spf={auth} smtp.mailfrom=x"
    for k, v in (m.get("headers") or {}).items():
        msg[k] = v
    text, html = m.get("text"), m.get("html")
    if text is not None:
        msg.set_content(text)
        if html is not None:
            msg.add_alternative(html, subtype="html")
    elif html is not None:
        msg.set_content(html, subtype="html")
    else:
        msg.set_content("")
    for a in m.get("attachments") or []:
        if a.get("content_type") == "message/rfc822":       # "Forward as attachment": the whole original rides along
            from email import message_from_bytes, policy
            msg.add_attachment(message_from_bytes(to_mime(a["message"]), policy=policy.default))
            continue
        maintype, _, subtype = (a.get("content_type") or "application/octet-stream").partition("/")
        data = attachment_bytes(a)
        if maintype == "text":
            msg.add_attachment(data.decode("utf-8", "replace"), subtype=subtype, filename=a["name"])
        else:
            msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=a["name"])
    return bytes(msg)


def snippet(m: dict) -> str:
    """The provider's short preview: the start of the plain text (Gmail ~200 chars, Graph bodyPreview ~255)."""
    from .generator import _strip
    body = m.get("text") if m.get("text") is not None else _strip(m.get("html") or "")
    return re.sub(r"\s+", " ", body or "").strip()[:200]


def gmail_resource(m: dict, gid: str, thread: str = "") -> dict:
    """users.messages.get(format=full, fields=META_FIELDS) as Gmail answers it."""
    headers = [{"name": "From", "value": m["from"]}, {"name": "To", "value": ", ".join(m["to"])},
               {"name": "Subject", "value": m["subject"]}, {"name": "Date", "value": m["date"]},
               {"name": "Message-ID", "value": m["message_id"]}]
    if m.get("cc"):
        headers.append({"name": "Cc", "value": ", ".join(m["cc"])})
    parts = [{"filename": "", "parts": [{"filename": ""}, {"filename": ""}]}]
    parts += [{"filename": a["name"]} for a in m.get("attachments") or []]
    from datetime import datetime
    ms = int(datetime.fromisoformat(m["date_iso"]).timestamp() * 1000)
    return {"id": gid, "threadId": thread or gid, "labelIds": ["INBOX", "UNREAD"], "snippet": snippet(m),
            "internalDate": str(ms), "sizeEstimate": 4000, "payload": {"headers": headers, "filename": "", "parts": parts}}


def gmail_raw(m: dict, gid: str) -> dict:
    return {"id": gid, "raw": base64.urlsafe_b64encode(to_mime(m)).decode().rstrip("=")}


def graph_message(m: dict, oid: str, conversation: str = "") -> dict:
    def rec(s: str) -> dict:
        (name, addr), = getaddresses([s]) or [("", s)]
        return {"emailAddress": {"name": name or addr, "address": addr}}
    return {"id": oid, "subject": m["subject"], "from": rec(m["from"]), "toRecipients": [rec(a) for a in m["to"]],
            "ccRecipients": [rec(a) for a in m.get("cc") or []], "receivedDateTime": m["date_iso"][:19] + "Z",
            "hasAttachments": bool(m.get("attachments")), "conversationId": conversation or f"conv-{oid}",
            "bodyPreview": snippet(m), "isDraft": False}


def meta(m: dict, pid: str = "p1", thread: str = "") -> dict:
    """The relevance filter's view (gmail.meta / outlook._meta output)."""
    return {"id": pid, "thread_id": thread or pid, "labels": ["INBOX"], "subject": m["subject"], "from": m["from"],
            "to": ", ".join(m["to"]), "cc": ", ".join(m.get("cc") or []), "snippet": snippet(m),
            "attachment_names": [a["name"] for a in m.get("attachments") or []], "received_at": m["date_iso"][:19] + "Z",
            "size": 4000}
