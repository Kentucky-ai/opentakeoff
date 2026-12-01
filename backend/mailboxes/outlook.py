"""Microsoft 365 / Outlook.com over Microsoft Graph (httpx; no Microsoft SDK).

Sync is a message delta on one folder (the Inbox by default, or the folder the company picked): the first pass asks
for the last few days and pages through to a delta link, each later pass follows that link. Message headers come
with the delta; attachment names are listed only for a message that has attachments; the whole message (MIME,
``/$value``) is fetched only when it is job mail. Drafts and sends are made from MIME too, so a reply carries the
same In-Reply-To / References headers as a Gmail one and threads in the recipient's mail.
"""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from mailboxes import http

GRAPH = "https://graph.microsoft.com/v1.0"
SELECT = "id,subject,from,toRecipients,ccRecipients,receivedDateTime,hasAttachments,conversationId,bodyPreview,isDraft"
MAX_PAGES = 20


def _auth(token: str, **extra) -> dict:
    return {"Authorization": f"Bearer {token}", **extra}


def _get_url(token: str, url: str, what: str) -> dict:
    if urlsplit(url).netloc != "graph.microsoft.com":   # a stored delta link only ever points back at Graph
        raise http.ProviderError(f"{what}: unexpected host", 400)
    with http.client() as c:
        return http.check(c.get(url, headers=_auth(token, Prefer='odata.maxpagesize=50')), what).json()


def address(token: str) -> str:
    """The mailbox address when the ID token did not carry one (oauth.finish). /me needs User.Read, which a tenant
    grants by default; without it this answers '' and the connection is refused with a clear message."""
    try:
        data = _get_url(token, f"{GRAPH}/me?$select=mail,userPrincipalName", "Reading the mailbox")
    except http.ProviderError:
        return ""
    return str(data.get("mail") or data.get("userPrincipalName") or "").strip().lower()


def _addr(entry) -> str:
    e = (entry or {}).get("emailAddress") or {}
    name, mail = e.get("name") or "", e.get("address") or ""
    return f"{name} <{mail}>" if name and name != mail else mail


def _meta(token: str, m: dict) -> dict:
    names = []
    if m.get("hasAttachments"):
        try:
            data = _get_url(token, f"{GRAPH}/me/messages/{m['id']}/attachments?$select=name", "Listing attachments")
            names = [a.get("name") or "" for a in data.get("value") or [] if a.get("name")]
        except http.ProviderError:
            names = ["(attachment)"]
    return {"id": m["id"], "thread_id": m.get("conversationId") or "", "labels": [],
            "subject": m.get("subject") or "", "from": _addr(m.get("from")),
            "to": ", ".join(_addr(r) for r in m.get("toRecipients") or []),
            "cc": ", ".join(_addr(r) for r in m.get("ccRecipients") or []),
            "snippet": m.get("bodyPreview") or "", "attachment_names": names,
            "received_at": (m.get("receivedDateTime") or "").replace(".0000000", ""), "size": 0}


def _walk(token: str, url: str) -> tuple[list[dict], str]:
    """(messages, where to continue). A pass that reads MAX_PAGES pages and has more to go hands back the next page's
    link: the mail already listed is kept, the next pass carries on from there, so a mailbox with more mail than one
    pass pages through is read in full (never the same first pages again)."""
    metas, delta = [], ""
    for _ in range(MAX_PAGES):
        data = _get_url(token, url, "Reading Outlook mail")
        for m in data.get("value") or []:
            if m.get("@removed") or m.get("isDraft") or not m.get("id"):
                continue
            metas.append(_meta(token, m))
        if data.get("@odata.nextLink"):
            url = data["@odata.nextLink"]
            delta = url
            continue
        delta = data.get("@odata.deltaLink") or ""
        break
    return metas, delta


def _folder(label: str) -> str:
    return label or "inbox"


def start(token: str, days: int, label: str = "") -> tuple[list[dict], str]:
    since = (datetime.now(timezone.utc) - timedelta(days=int(days))).strftime("%Y-%m-%dT%H:%M:%SZ")
    url = (f"{GRAPH}/me/mailFolders/{_folder(label)}/messages/delta?$select={SELECT}"
           f"&$filter=receivedDateTime+ge+{since}")
    metas, delta = _walk(token, url)
    return metas, delta


def list_new(token: str, cursor: str, label: str = "") -> tuple[list[dict], str]:
    """Messages since the stored delta link. An expired link (410 / syncStateNotFound) raises ProviderError; the caller
    starts over from the last few days."""
    metas, delta = _walk(token, cursor)
    return metas, delta or cursor


def fetch_mime(token: str, message_id: str) -> bytes:
    with http.client() as c:
        return http.check(c.get(f"{GRAPH}/me/messages/{message_id}/$value", headers=_auth(token)),
                          "Downloading an Outlook message").content


def labels(token: str) -> list[dict]:
    data = _get_url(token, f"{GRAPH}/me/mailFolders?$top=100&$select=id,displayName", "Listing Outlook folders")
    out = [{"id": f["id"], "name": f.get("displayName") or f["id"]} for f in data.get("value") or [] if f.get("id")]
    return sorted(out, key=lambda f: (f["name"].lower() != "inbox", f["name"].lower()))


def create_draft(token: str, mime: bytes, thread_id: str = "") -> dict:
    """A draft from MIME (Graph accepts base64 MIME as text/plain); it threads by its In-Reply-To / References."""
    with http.client() as c:
        r = http.check(c.post(f"{GRAPH}/me/messages", content=base64.b64encode(mime),
                              headers=_auth(token, **{"Content-Type": "text/plain"})), "Saving the Outlook draft")
    data = r.json()
    return {"id": data.get("id") or "", "thread_id": data.get("conversationId") or thread_id}


def send(token: str, mime: bytes, thread_id: str = "") -> dict:
    draft = create_draft(token, mime, thread_id)
    with http.client() as c:
        http.check(c.post(f"{GRAPH}/me/messages/{draft['id']}/send", headers=_auth(token)), "Sending through Outlook")
    return draft
