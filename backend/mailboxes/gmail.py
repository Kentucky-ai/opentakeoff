"""Gmail over its REST API (httpx; no Google SDK).

Sync is incremental by history id: the first pass lists the last few days (and remembers where history stood), each
later pass reads history.list from there. A message is first read as headers + attachment names only (the relevance
filter's view); the whole message (raw MIME) is fetched only when it is job mail.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone

from mailboxes import http

API = "https://gmail.googleapis.com/gmail/v1/users/me"
SKIP_LABELS = {"SPAM", "TRASH", "DRAFT", "SENT", "CHAT"}
HEADERS = ("from", "to", "cc", "subject", "date", "message-id")
META_FIELDS = ("id,threadId,labelIds,snippet,internalDate,sizeEstimate,"
               "payload(headers,filename,parts(filename,parts(filename,parts(filename))))")
MAX_PAGES = 5


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _get(token: str, path: str, what: str, **params) -> dict:
    with http.client() as c:
        return http.check(c.get(f"{API}{path}", params=params or None, headers=_auth(token)), what).json()


def address(token: str) -> str:
    return str(_get(token, "/profile", "Reading the Gmail profile").get("emailAddress") or "").strip().lower()


def _names(part: dict) -> list[str]:
    out = [part["filename"]] if part.get("filename") else []
    for child in part.get("parts") or []:
        out += _names(child)
    return out


def meta(token: str, message_id: str) -> dict:
    data = _get(token, f"/messages/{message_id}", "Reading a Gmail message", format="full", fields=META_FIELDS)
    payload = data.get("payload") or {}
    head = {h.get("name", "").lower(): h.get("value", "") for h in payload.get("headers") or []
            if h.get("name", "").lower() in HEADERS}
    try:
        received = datetime.fromtimestamp(int(data.get("internalDate") or 0) / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        received = ""
    return {"id": data.get("id") or message_id, "thread_id": data.get("threadId") or "", "labels": data.get("labelIds") or [],
            "subject": head.get("subject", ""), "from": head.get("from", ""), "to": head.get("to", ""),
            "cc": head.get("cc", ""), "snippet": data.get("snippet") or "", "attachment_names": _names(payload),
            "received_at": received, "size": int(data.get("sizeEstimate") or 0)}


def _keep(m: dict, label: str) -> bool:
    labels = set(m.get("labels") or [])
    return not labels & SKIP_LABELS and (not label or label in labels)


BACKFILL = "bf:"      # a first pass still paging: "bf:<days>:<history id>:<next page token>"


def _metas(token: str, ids) -> list[dict]:
    """The metadata of each message; one deleted since it was listed (a 404) is simply not there any more."""
    out = []
    for i in dict.fromkeys(ids):
        try:
            out.append(meta(token, i))
        except http.ProviderError as error:
            if error.status != 404:
                raise
    return out


def _backfill(token: str, days: int, label: str, history_id: str, page: str | None) -> tuple[list[dict], str]:
    """Up to MAX_PAGES pages of the last ``days`` of mail (newest first). More to list: the position is the page to
    continue from (with the history id the pass began at), so a mailbox with more mail than one pass lists is read in
    full over the next passes; done: the history id, from which later passes continue."""
    ids = []
    for _ in range(MAX_PAGES):
        params = {"q": f"newer_than:{int(days)}d -in:sent -in:drafts -in:chats", "maxResults": 100}
        if label:
            params["labelIds"] = label
        if page:
            params["pageToken"] = page
        data = _get(token, "/messages", "Listing Gmail messages", **params)
        ids += [m["id"] for m in data.get("messages") or [] if m.get("id")]
        page = data.get("nextPageToken")
        if not page:
            break
    metas = [m for m in _metas(token, ids) if _keep(m, label)]
    return metas, (f"{BACKFILL}{int(days)}:{history_id}:{page}" if page else history_id)


def start(token: str, days: int, label: str = "") -> tuple[list[dict], str]:
    """The last ``days`` of mail, and the position from which later passes continue."""
    history_id = str(_get(token, "/profile", "Reading the Gmail profile").get("historyId") or "")
    return _backfill(token, days, label, history_id, None)


def list_new(token: str, cursor: str, label: str = "") -> tuple[list[dict], str]:
    """Messages added since ``cursor`` (or the rest of a first pass still paging). A history id Gmail no longer holds
    (about a week) raises ProviderError 404; the caller then starts over from the last few days."""
    if cursor.startswith(BACKFILL):
        days, history_id, page = cursor[len(BACKFILL):].split(":", 2)
        return _backfill(token, int(days), label, history_id, page)
    ids, page, newest = [], None, cursor
    for _ in range(MAX_PAGES * 4):
        params = {"startHistoryId": cursor, "historyTypes": "messageAdded", "maxResults": 500}
        if label:
            params["labelId"] = label
        if page:
            params["pageToken"] = page
        data = _get(token, "/history", "Reading Gmail history", **params)
        for h in data.get("history") or []:
            ids += [a["message"]["id"] for a in h.get("messagesAdded") or [] if (a.get("message") or {}).get("id")]
        newest = str(data.get("historyId") or newest)
        page = data.get("nextPageToken")
        if not page:
            break
    return [m for m in _metas(token, ids) if _keep(m, label)], newest


def fetch_mime(token: str, message_id: str) -> bytes:
    raw = _get(token, f"/messages/{message_id}", "Downloading a Gmail message", format="raw").get("raw") or ""
    return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))


def labels(token: str) -> list[dict]:
    data = _get(token, "/labels", "Listing Gmail labels")
    out = [{"id": lb["id"], "name": lb.get("name") or lb["id"]} for lb in data.get("labels") or []
           if lb.get("id") and (lb.get("type") == "user" or lb["id"] == "INBOX")]
    return sorted(out, key=lambda lb: (lb["id"] != "INBOX", lb["name"].lower()))


def _post(token: str, path: str, body: dict, what: str) -> dict:
    with http.client() as c:
        return http.check(c.post(f"{API}{path}", json=body, headers=_auth(token)), what).json()


def _raw(mime: bytes, thread_id: str) -> dict:
    body = {"raw": base64.urlsafe_b64encode(mime).decode()}
    if thread_id:
        body["threadId"] = thread_id
    return body


def create_draft(token: str, mime: bytes, thread_id: str = "") -> dict:
    data = _post(token, "/drafts", {"message": _raw(mime, thread_id)}, "Saving the Gmail draft")
    msg = data.get("message") or {}
    return {"id": msg.get("id") or "", "thread_id": msg.get("threadId") or thread_id, "draft_id": data.get("id") or ""}


def send(token: str, mime: bytes, thread_id: str = "") -> dict:
    data = _post(token, "/messages/send", _raw(mime, thread_id), "Sending through Gmail")
    return {"id": data.get("id") or "", "thread_id": data.get("threadId") or thread_id}
