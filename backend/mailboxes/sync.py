"""New job mail from connected mailboxes into the company Inbox (inbox.py).

Each pass, per connected mailbox: list what arrived since the stored position (the first pass: the last BACKFILL_DAYS
days), keep only job mail (relevance.py), download each kept message's MIME, and store it like forwarded mail:
attachments under the Inbox folder, then the same assistant triage and one-click actions (inbox_actions.propose) as
mail sent to the inbox address. A message replying to something OpenTakeoff sent (In-Reply-To / References, or the
same provider thread) is tied to that RFI / RFQ / project, as the control plane ties replies to its reply addresses.

Dedupe is by "<provider>:<mailbox>:<provider message id>", so a pass that repeats (a provider retry, a reset sync
position) never stores a message twice.
"""
from __future__ import annotations

import email
import email.policy
import json
import logging
import re
import threading
import time
import uuid
from datetime import timezone
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path

import httpx

import inbox
import kentucky_ai
from mailboxes import http, oauth, relevance, store, tokens

log = logging.getLogger("spline.mailbox")
_LOCK = threading.Lock()
BACKFILL_DAYS = 14
RESTART_DAYS = 3


MAX_BACKFILL_DAYS = 45


def backfill_days(row: dict) -> int:
    """Days to read back after the provider dropped our sync position: since the last good pass (plus a day), at
    least RESTART_DAYS, at most MAX_BACKFILL_DAYS."""
    last = float(row.get("last_ok") or row.get("last_sync") or 0)    # the last GOOD pass; failed attempts do not move it
    if not last:
        return BACKFILL_DAYS
    days = int((time.time() - last) // 86400) + 2
    return max(RESTART_DAYS, min(MAX_BACKFILL_DAYS, days))


def _adapter(provider: str):
    from mailboxes import gmail, outlook
    return gmail if provider == "gmail" else outlook


def _text(msg: email.message.EmailMessage) -> str:
    body = msg.get_body(preferencelist=("plain", "html"))
    if body is None:
        return ""
    try:
        content = body.get_content()
    except (LookupError, ValueError):
        content = (body.get_payload(decode=True) or b"").decode("utf-8", "replace")
    if body.get_content_type() == "text/html":
        content = re.sub(r"(?is)<(script|style).*?</\1>", " ", content)
        content = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", content)
        content = re.sub(r"<[^>]+>", " ", content)
        import html as _html
        content = _html.unescape(content)
    return re.sub(r"[ \t]+", " ", content).strip()


def _auth_pass(msg) -> bool:
    results = " ".join(str(v) for v in msg.get_all("Authentication-Results") or [])
    return bool(re.search(r"\b(dkim|spf)=pass\b", results, re.I))


def _ids(value: str) -> list[str]:
    return re.findall(r"<[^<>\s]+>", value or "")


MAX_EML_DEPTH = 3     # a forward of a forward of a forward; anything deeper is kept as the file only


def _forwarded_block(inner: dict) -> str:
    """An attached message, written the way a mail program writes an inline forward (the reader knows this shape)."""
    head = [f"From: {inner['from']}"] + ([f"Date: {inner['date']}"] if inner["date"] else []) + [f"Subject: {inner['subject']}"]
    if inner["to"]:
        head.append("To: " + ", ".join(inner["to"]))
    return "\n\n---------- Forwarded message ---------\n" + "\n".join(head) + "\n\n" + inner["text"]


def parse(raw: bytes, _depth: int = 0) -> dict:
    """The parts of one MIME message the Inbox keeps. A message attached to it ("Forward as attachment", an .eml) is kept
    as a file, its text reads as a forwarded message and its own attachments come along."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    files, forwarded = [], []
    for part in msg.iter_attachments():
        name = part.get_filename() or ""
        if part.get_content_type() == "message/rfc822":
            try:
                inner_raw = part.get_content().as_bytes()
            except Exception:   # noqa: BLE001 - a damaged inner message is skipped, the outer one still comes in
                continue
            inner = parse(inner_raw, _depth + 1) if _depth < MAX_EML_DEPTH else None
            files.append({"name": name or f"{(inner or {}).get('subject') or 'forwarded message'}"[:80] + ".eml",
                          "content_type": "message/rfc822", "data": inner_raw})
            if inner:
                files.extend(inner["files"])
                forwarded.append(_forwarded_block(inner))
            continue
        if not name and part.get_content_disposition() != "attachment":
            continue
        if part.get_content_disposition() == "inline" and not part.get_content_type().startswith("application/"):
            continue   # signature logos and tracking pixels
        try:
            data = part.get_payload(decode=True) or b""
        except Exception:   # noqa: BLE001 - a damaged part is skipped, the message still comes in
            continue
        files.append({"name": name or "attachment", "content_type": part.get_content_type(), "data": data})
    try:
        received = parsedate_to_datetime(msg.get("Date")).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if msg.get("Date") else ""
    except (TypeError, ValueError):
        received = ""
    return {"from": str(msg.get("From") or ""), "to": [a for _n, a in getaddresses(msg.get_all("To") or []) if a],
            "cc": [a for _n, a in getaddresses(msg.get_all("Cc") or []) if a], "subject": str(msg.get("Subject") or ""),
            "text": _text(msg) + "".join(forwarded), "files": files, "message_id": (_ids(str(msg.get("Message-ID") or "")) or [""])[0],
            "in_reply_to": (_ids(str(msg.get("In-Reply-To") or "")) or [""])[0],
            "references": _ids(str(msg.get("References") or "")), "authenticated": _auth_pass(msg), "date": received}


def _save_files(files: list[dict], mid: str) -> list[dict]:
    out, total, used = [], 0, set()
    folder = inbox.root() / "files" / mid
    for f in files:
        size = len(f["data"])
        name = inbox._safe(f["name"])
        if size > inbox.MAX_FILE_BYTES or total + size > inbox.MAX_MESSAGE_FILES_BYTES:
            out.append({"name": name, "content_type": f["content_type"], "size": size, "stored": "", "skipped": "too large"})
            continue
        stored, n = name, 2
        while stored in used:
            stored = f"{Path(name).stem} ({n}){Path(name).suffix}"
            n += 1
        used.add(stored)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / stored).write_bytes(f["data"])
        total += size
        out.append({"name": stored, "content_type": f["content_type"], "size": size, "stored": stored})
    return out


def _thread_link(conn, mailbox_id: str, parsed: dict, provider_thread: str) -> dict:
    """The RFI / RFQ / project an incoming reply answers, from what OpenTakeoff sent (the `outbound` table)."""
    refs = [r for r in [parsed["in_reply_to"], *parsed["references"]] if r]
    row = None
    if refs:
        row = conn.execute(f"SELECT * FROM outbound WHERE rfc_message_id IN ({','.join('?' for _ in refs)}) "
                           "AND thread_kind IS NOT NULL ORDER BY at DESC LIMIT 1", refs).fetchone()
    if row is None and provider_thread:
        row = conn.execute("SELECT * FROM outbound WHERE mailbox_id=? AND provider_thread_id=? AND thread_kind IS NOT NULL "
                           "ORDER BY at DESC LIMIT 1", (mailbox_id, provider_thread)).fetchone()
    return {"kind": row["thread_kind"], "project_id": row["project_id"], "ref_id": row["ref_id"]} if row else {}


def store_message(row: dict, meta: dict, raw: bytes) -> str | None:
    """Store one job message; None when it is already here."""
    provider_id = f"{row['provider']}:{row['id']}:{meta['id']}"
    with inbox.connection() as conn:
        if conn.execute("SELECT 1 FROM messages WHERE provider_id=?", (provider_id,)).fetchone():
            return None
    parsed = parse(raw)
    if parsed["message_id"]:
        with inbox.connection() as conn:
            # the same message reaching a second connected mailbox (a personal box and the shared estimating@, a CC)
            # is the one already here: never stored, read, billed or filed twice
            if conn.execute("SELECT 1 FROM messages WHERE rfc_message_id=?", (parsed["message_id"],)).fetchone():
                return None
    mid = "msg_" + uuid.uuid4().hex[:16]
    files = _save_files(parsed["files"], mid)
    from mail_ingest import pipeline
    pipeline.ensure_ledger()
    with inbox.connection() as conn:
        thread = _thread_link(conn, row["id"], parsed, meta.get("thread_id") or "")
        # the message and its place in the reading ledger are ONE transaction: a crash between them would leave mail that
        # is stored but never read (a later pass skips it as already here)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT OR IGNORE INTO messages (id, provider_id, received_at, stored_at, from_addr, to_json, cc_json, subject, body,"
            " thread_kind, project_id, ref_id, files_json, authenticated, source, mailbox_id, provider_message_id,"
            " provider_thread_id, rfc_message_id, in_reply_to, references_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, provider_id, meta.get("received_at") or parsed["date"] or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             time.time(), parsed["from"][:320], json.dumps(parsed["to"]), json.dumps(parsed["cc"]), parsed["subject"][:500],
             parsed["text"][:200_000], thread.get("kind"), thread.get("project_id"), thread.get("ref_id"), json.dumps(files),
             1 if parsed["authenticated"] else 0, row["provider"], row["id"], meta["id"], meta.get("thread_id") or "",
             parsed["message_id"], parsed["in_reply_to"], json.dumps(parsed["references"][-20:])))
        now = time.time()
        conn.execute("INSERT OR IGNORE INTO ingest (key, message_id, state, created, updated) VALUES (?,?,?,?,?)",
                     (provider_id, mid, "pending", now, now))     # read once, by provider message id
        conn.execute("COMMIT")
    pipeline.keep_raw(mid, raw)                 # the message as delivered, so a re-read (or a crash) reads it the same
    return mid


_BOXES: dict[str, threading.Lock] = {}
_RETRIED: dict[str, float] = {}


def retried_401(mailbox_id: str) -> bool:
    """True when this mailbox already had its one refresh-and-retry in the last minute (a second 401 is real)."""
    now = time.time()
    if now - _RETRIED.get(mailbox_id, 0) < 60:
        return True
    _RETRIED[mailbox_id] = now
    return False


def sync_mailbox(mailbox_id: str) -> dict:
    """One pass for one mailbox: {"kept", "skipped"} or {"error"}. A pass already running for it (Check now while the
    scheduler runs) answers at once instead of fetching the same mail twice."""
    lock = _BOXES.setdefault(mailbox_id, threading.Lock())
    if not lock.acquire(blocking=False):
        return {"kept": 0, "skipped": 0, "busy": True}
    try:
        out = _pass(mailbox_id)
        if out.get("status") == 401:
            # the provider refused an access token before its expiry (revoked early, a password change elsewhere):
            # one refresh and one more pass before anyone is asked to reconnect
            held = tokens.load(mailbox_id)
            if held.get("refresh_token"):
                tokens.save(mailbox_id, {**held, "expires_at": 0})
                out = _pass(mailbox_id)
        out.pop("status", None)
        return out
    finally:
        lock.release()


def _pass(mailbox_id: str) -> dict:
    row = store.get(mailbox_id)
    if row is None or row["status"] != "connected":
        return {"kept": 0, "skipped": 0, "error": "not connected"}
    adapter = _adapter(row["provider"])
    label = row["filter_label"] if row["filter_mode"] == "label" else ""
    stored: list[str] = []
    skipped = 0
    try:
        token = oauth.access_token(row)
        if not row["cursor"]:
            metas, cursor = adapter.start(token, BACKFILL_DAYS, label)
        else:
            try:
                metas, cursor = adapter.list_new(token, row["cursor"], label)
            except http.ProviderError as error:
                if error.status not in (400, 404, 410):
                    raise
                # the provider forgot our position (Gmail keeps history about a week): read back to the last good
                # pass, so an offline spell loses nothing (dedupe keeps what is already here once)
                metas, cursor = adapter.start(token, backfill_days(row), label)
        ctx = relevance.context(row["address"])
        for meta in metas:
            keep, _why = relevance.is_job_mail(meta, ctx, mode=row["filter_mode"], label=label)
            if not keep:
                skipped += 1
                continue
            try:
                raw = adapter.fetch_mime(token, meta["id"])
            except http.ProviderError as error:
                if error.status in (404, 410):
                    skipped += 1            # deleted or moved since it was listed: nothing to read, keep going
                    continue
                raise
            mid = store_message(row, meta, raw)
            if mid:
                stored.append(mid)
        now = time.time()
        store.update(row["id"], cursor=cursor, last_sync=now, last_ok=now, last_error="",
                     kept=int(row["kept"] or 0) + len(stored), skipped=int(row["skipped"] or 0) + skipped)
        return {"kept": len(stored), "skipped": skipped}
    except kentucky_ai.PaidFeatureLocked as error:
        # automatic job-mail ingestion is a paid feature: nothing is collected, the position is kept, the person is told
        store.update(row["id"], last_error=f"{error.title}: {error.message}"[:300], last_sync=time.time())
        raise
    except httpx.HTTPError as error:   # unreachable: the next pass retries from the same position (dedupe keeps one copy)
        store.update(row["id"], last_error=f"Provider unreachable ({type(error).__name__}); retrying.", last_sync=time.time())
        return {"kept": len(stored), "skipped": skipped, "error": "unreachable"}
    except http.ProviderError as error:
        if error.status == 401 and not retried_401(row["id"]):
            store.update(row["id"], last_error="The provider refused the access token; refreshing.")
            return {"kept": len(stored), "skipped": skipped, "error": str(error), "status": 401}
        store.update(row["id"], last_error=str(error)[:300], last_sync=time.time(),
                     **({"status": "reconnect"} if error.reconnect else {}))
        log.info("mailbox %s sync stopped: %s", row["id"], error)
        return {"kept": len(stored), "skipped": skipped, "error": str(error)}
    finally:
        # what was stored before any failure is read by the assistant all the same
        for mid in stored:
            threading.Thread(target=inbox.read_and_route, args=(mid,), name=f"inbox-triage-{mid}", daemon=True).start()


def first_sync(mailbox_id: str) -> None:
    """The pass that runs right after a mailbox connects, on its own thread. Whatever stops it is already on the mailbox's
    record (``last_error``: the paid job-mail ingestion not added, the provider unreachable), so nothing is raised."""
    try:
        sync_mailbox(mailbox_id)
    except kentucky_ai.PaidFeatureLocked:
        pass
    except Exception:   # noqa: BLE001 - the next scheduled pass retries from the same position
        log.warning("mailbox %s first sync failed", mailbox_id, exc_info=True)


def sync_all() -> int:
    """Every connected mailbox, one at a time; a second caller while a pass runs returns 0 at once."""
    if not _LOCK.acquire(blocking=False):
        return 0
    try:
        kept = 0
        for row in store.connected():
            try:
                kept += sync_mailbox(row["id"]).get("kept", 0)
            except kentucky_ai.PaidFeatureLocked:
                log.debug("mailbox %s: job-mail ingestion is not added; nothing collected", row["id"])   # the record says so
            except Exception:   # noqa: BLE001 - one mailbox's failure never stops the others
                log.warning("mailbox %s sync failed", row["id"], exc_info=True)
        return kept
    finally:
        _LOCK.release()
