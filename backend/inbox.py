"""The Inbox: job mail from the company's connected mailboxes (mailboxes/), including replies to the RFIs it emailed.

Reading what came in (``triage``: a summary, what kind of mail it is and, for an RFI answer, the resolution it implies)
and auto-import of a bid invite (inbox_actions.auto_import) are automatic job-mail ingestion and parsing, a paid
Kentucky AI feature (``mail_ingestion``). Without it the mail is still stored and readable here.

Storage is one SQLite file and an attachments folder under the workspace directory, so a workspace backup carries
the inbox with everything else.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path

import config

log = logging.getLogger("spline.inbox")
_INIT = threading.Lock()
MAX_FILE_BYTES = 25 * 1024 * 1024           # one attachment kept from a connected mailbox
MAX_MESSAGE_FILES_BYTES = 60 * 1024 * 1024  # all of one message's attachments
SYNC_EVERY_S = 60
MAX_LIST = 500                              # the most messages one list answers


def root() -> Path:
    return Path(config.WORKSPACE_DIR) / "inbox"


def connection() -> sqlite3.Connection:
    d = root()
    d.mkdir(parents=True, exist_ok=True)
    import sqlite_guard
    sqlite_guard.ensure_sound(d / "inbox.sqlite3", what="The Inbox database", consequence=(
        "Mail saved in the Inbox before this is in that file and is not shown; connected mailboxes keep syncing."))
    conn = sqlite3.connect(d / "inbox.sqlite3", timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    with _INIT:
        conn.execute("PRAGMA busy_timeout=30000")
        conn.executescript("""
CREATE TABLE IF NOT EXISTS messages (
  id TEXT PRIMARY KEY,
  provider_id TEXT NOT NULL UNIQUE,
  received_at TEXT NOT NULL,
  stored_at REAL NOT NULL,
  from_addr TEXT NOT NULL,
  to_json TEXT NOT NULL DEFAULT '[]',
  cc_json TEXT NOT NULL DEFAULT '[]',
  subject TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL DEFAULT '',
  thread_kind TEXT,
  project_id TEXT,
  ref_id TEXT,
  files_json TEXT NOT NULL DEFAULT '[]',
  authenticated INTEGER NOT NULL DEFAULT 0,
  read_at REAL,
  archived INTEGER NOT NULL DEFAULT 0,
  triage_json TEXT
);
CREATE INDEX IF NOT EXISTS messages_received ON messages(received_at);
CREATE INDEX IF NOT EXISTS messages_thread ON messages(project_id, ref_id);
""")
        mcols = {r[1] for r in conn.execute("PRAGMA table_info(mailboxes)").fetchall()}
        if mcols and "last_ok" not in mcols:   # when the last GOOD pass ended (last_sync is the last attempt, good or not)
            conn.execute("ALTER TABLE mailboxes ADD COLUMN last_ok REAL")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(messages)").fetchall()}
        if "action_json" not in cols:   # the one-click action a person ran on this message (inbox_actions.py)
            conn.execute("ALTER TABLE messages ADD COLUMN action_json TEXT")
        # Mail from a connected mailbox (mailbox/): where it came from and the provider's ids, so a reply threads in the
        # sender's own mailbox and a vendor/GC answer to something we sent links back to it. Forwarded mail = 'forward'.
        for name, kind in (("source", "TEXT NOT NULL DEFAULT 'forward'"), ("mailbox_id", "TEXT"),
                           ("provider_message_id", "TEXT"), ("provider_thread_id", "TEXT"),
                           ("rfc_message_id", "TEXT"), ("in_reply_to", "TEXT"), ("references_json", "TEXT")):
            if name not in cols:
                conn.execute(f"ALTER TABLE messages ADD COLUMN {name} {kind}")
        conn.executescript("""
CREATE INDEX IF NOT EXISTS messages_provider_thread ON messages(mailbox_id, provider_thread_id);
CREATE TABLE IF NOT EXISTS mailboxes (
  id TEXT PRIMARY KEY,
  provider TEXT NOT NULL,
  address TEXT NOT NULL,
  owner TEXT NOT NULL DEFAULT '',
  owner_name TEXT NOT NULL DEFAULT '',
  shared INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  cursor TEXT NOT NULL DEFAULT '',
  last_sync REAL,
  last_ok REAL,
  last_error TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'connected',
  filter_mode TEXT NOT NULL DEFAULT 'job',
  filter_label TEXT NOT NULL DEFAULT '',
  filter_label_name TEXT NOT NULL DEFAULT '',
  kept INTEGER NOT NULL DEFAULT 0,
  skipped INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS mailbox_oauth_states (
  state TEXT PRIMARY KEY,
  verifier TEXT NOT NULL,
  provider TEXT NOT NULL,
  owner TEXT NOT NULL,
  owner_name TEXT NOT NULL DEFAULT '',
  shared INTEGER NOT NULL DEFAULT 0,
  redirect_uri TEXT NOT NULL,
  created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS outbound (
  id TEXT PRIMARY KEY,
  mailbox_id TEXT,
  via TEXT NOT NULL,
  mode TEXT NOT NULL,
  provider_message_id TEXT,
  provider_thread_id TEXT,
  rfc_message_id TEXT,
  thread_kind TEXT,
  project_id TEXT,
  ref_id TEXT,
  to_json TEXT NOT NULL DEFAULT '[]',
  subject TEXT NOT NULL DEFAULT '',
  by_name TEXT NOT NULL DEFAULT '',
  at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS outbound_rfc ON outbound(rfc_message_id);
CREATE INDEX IF NOT EXISTS outbound_thread ON outbound(mailbox_id, provider_thread_id);
""")
    return conn


def _row(r: sqlite3.Row, *, body: bool = True) -> dict:
    out = {
        "id": r["id"], "received_at": r["received_at"], "from": r["from_addr"], "to": json.loads(r["to_json"]),
        "cc": json.loads(r["cc_json"]), "subject": r["subject"],
        "thread": ({"kind": r["thread_kind"], "project_id": r["project_id"], "ref_id": r["ref_id"]} if r["thread_kind"] else None),
        "files": [{**{k: f[k] for k in ("name", "content_type", "size")}, **({"skipped": f["skipped"]} if f.get("skipped") else {})}
                  for f in json.loads(r["files_json"])],   # skipped: "too large" = listed but not kept, so not downloadable
        "authenticated": bool(r["authenticated"]), "read": r["read_at"] is not None, "archived": bool(r["archived"]),
        "triage": json.loads(r["triage_json"]) if r["triage_json"] else None,
        "action_done": json.loads(r["action_json"]) if r["action_json"] else None,
        "source": r["source"] or "forward", "mailbox_id": r["mailbox_id"] or "",
        "rfc_message_id": (r["rfc_message_id"] if "rfc_message_id" in r.keys() else "") or "",
    }
    if body:
        out["body"] = r["body"]
    else:
        out["preview"] = re.sub(r"\s+", " ", r["body"])[:180]
    return out


def list_messages(*, limit: int = 100, unread_only: bool = False, project_id: str = "", include_archived: bool = False,
                  archived_only: bool = False, query: str = "") -> dict:
    where, args = [], []
    # a search ("the tile quote from Daltile"): every word must appear in the sender, subject, text or a file name
    for word in [w for w in re.findall(r"[\w@.&'-]+", (query or "").lower()) if len(w) >= 2][:8]:
        where.append("(lower(from_addr) LIKE ? OR lower(subject) LIKE ? OR lower(body) LIKE ? OR lower(files_json) LIKE ?)")
        args += [f"%{word}%"] * 4
    if unread_only:
        where.append("read_at IS NULL")
    if project_id:
        where.append("project_id=?")
        args.append(project_id)
    if archived_only:
        where.append("archived=1")
    elif not include_archived:
        where.append("archived=0")
    sql = "SELECT * FROM messages" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY received_at DESC, stored_at DESC LIMIT ?"
    count = "SELECT COUNT(*) FROM messages" + (" WHERE " + " AND ".join(where) if where else "")
    with connection() as conn:
        rows = conn.execute(sql, (*args, max(1, min(limit, MAX_LIST)))).fetchall()
        unread = conn.execute("SELECT COUNT(*) FROM messages WHERE read_at IS NULL AND archived=0").fetchone()[0]
        total = conn.execute(count, args).fetchone()[0]       # how many match, so a page can say it shows only some
    return {"messages": [_row(r, body=False) for r in rows], "unread": int(unread), "total": int(total)}


def get_message(message_id: str) -> dict | None:
    with connection() as conn:
        r = conn.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()
    return _row(r) if r else None


def mark(message_id: str, *, read: bool | None = None, archived: bool | None = None) -> bool:
    sets, args = [], []
    if read is not None:
        sets.append("read_at=?")
        args.append(time.time() if read else None)
    if archived is not None:
        sets.append("archived=?")
        args.append(1 if archived else 0)
    if not sets:
        return False
    with connection() as conn:
        return conn.execute(f"UPDATE messages SET {', '.join(sets)} WHERE id=?", (*args, message_id)).rowcount > 0


def set_action(message_id: str, state: dict) -> None:
    """Record the action a person ran on this message (inbox_actions.execute): it is offered once, never twice."""
    with connection() as conn:
        conn.execute("UPDATE messages SET action_json=? WHERE id=?", (json.dumps(state), message_id))


def file_path(message_id: str, name: str) -> Path | None:
    msg = None
    with connection() as conn:
        r = conn.execute("SELECT files_json FROM messages WHERE id=?", (message_id,)).fetchone()
    if r:
        msg = json.loads(r["files_json"])
    hit = next((f for f in msg or [] if f["name"] == name), None)
    if not hit:
        return None
    p = root() / "files" / message_id / hit["stored"]
    return p if p.is_file() else None


def replies_for_project(project_id: str) -> dict:
    """RFI id → the replies that answer it (newest first), for the RFI cards."""
    with connection() as conn:
        rows = conn.execute("SELECT * FROM messages WHERE project_id=? AND ref_id IS NOT NULL AND ref_id<>''"
                            " AND thread_kind IN ('rfi', 'rfi_package') ORDER BY received_at DESC",
                            (project_id,)).fetchall()
    out: dict = {}
    for r in rows:
        out.setdefault(r["ref_id"], []).append(_row(r, body=False))
    return out


def _safe(name: str) -> str:
    stem = re.sub(r"[^\w .()\-]", "_", Path(name or "attachment").name).strip(" .")[:120]
    return stem or "attachment"


def read_and_route(mid: str) -> dict | None:
    """What happens to new mail on its own: the assistant reads it (``triage``) and, with auto-import on, a bid invite
    carrying plans or specs becomes a project whose documents start reading (inbox_actions.auto_import).

    Mail from a connected mailbox is queued for automatic job-mail ingestion (mail_ingest.pipeline): read once,
    filed to its job or asked about. Only mail without a ledger row (stored before it existed) takes the old path."""
    from mail_ingest import pipeline
    if pipeline.status(mid) is not None:
        try:
            pipeline.process(mid)
        except Exception:  # noqa: BLE001 - locked or failing: it waits in the ledger for the next pass
            log.info("mail ingestion deferred for %s", mid, exc_info=True)
        msg = get_message(mid)
        return msg and msg.get("triage")
    out = triage(mid)
    if out:
        try:
            import inbox_actions
            inbox_actions.auto_import(mid)
        except Exception:  # noqa: BLE001 - the mail is in the Inbox with its one-click action either way
            log.warning("inbox auto-import failed for %s", mid, exc_info=True)
    return out


async def scheduler() -> None:
    """Collect every SYNC_EVERY_S while the server runs: job mail from connected mailboxes (mailboxes/, when an OAuth client is configured); cancelled at shutdown."""
    import asyncio
    from starlette.concurrency import run_in_threadpool
    from mailboxes import sync as mailbox_sync
    await asyncio.sleep(5)
    while True:
        try:
            await run_in_threadpool(mailbox_sync.sync_all)
        except Exception as error:  # noqa: BLE001
            import sqlite_guard
            sqlite_guard.handle(error)   # damaged while running: set aside, the next pass opens a fresh database
            log.warning("mailbox sync failed", exc_info=True)
        try:
            from mail_ingest import pipeline
            await run_in_threadpool(pipeline.resume)    # anything a crash, a restart or an outage left unread
        except Exception as error:  # noqa: BLE001
            import sqlite_guard
            sqlite_guard.handle(error)
            log.warning("mail ingestion resume failed", exc_info=True)
        await asyncio.sleep(SYNC_EVERY_S)


# ── the assistant reads what came in ──────────────────────────────────────────

ATTACHMENT_TEXT_PAGES = 6        # a quote or an addendum narrative is short; a plan set is not read here
ATTACHMENT_TEXT_CHARS = 8000


def _attachment_text(msg: dict) -> str:
    """The text of the message's short PDF attachments (a vendor quote, an addendum narrative), for the triage read: the
    prices and the list of changes are usually in the PDF, not the mail. A plan set (many pages) is named, not read."""
    import pdfdoc
    out = []
    for f in msg.get("files") or []:
        if not str(f.get("name", "")).lower().endswith(".pdf"):
            continue
        path = file_path(msg["id"], f["name"])
        if path is None:
            continue
        try:
            with pdfdoc.open_pdf(path) as doc:
                if doc.page_count > ATTACHMENT_TEXT_PAGES:
                    out.append(f"[{f['name']}: {doc.page_count} pages, not read here]")
                    continue
                out.append(f"[{f['name']}]\n" + "\n".join(p.get_text() for p in doc))
        except Exception:  # noqa: BLE001 - an unreadable attachment is just not read
            continue
    return "\n\n".join(out)[:ATTACHMENT_TEXT_CHARS]


def _context(msg: dict) -> str:
    parts = [f"From: {msg['from']}", f"Subject: {msg['subject']}"]
    thread = msg.get("thread") or {}
    if thread.get("kind") in ("rfi", "rfi_package") and thread.get("project_id"):
        try:
            from modules.estimator_guide import pipeline
            model = pipeline.load_model(thread["project_id"])
            rfis = [r for r in (model.rfis if model else []) if not thread.get("ref_id") or r.id == thread["ref_id"]]
            for r in rfis[:12]:
                parts.append(f"Our RFI {r.id}: {r.title}\n{(r.rationale or '')[:600]}")
        except Exception:  # noqa: BLE001
            pass
    files = ", ".join(f["name"] for f in msg.get("files") or [])
    if files:
        parts.append(f"Attachments: {files}")
    body = msg.get("body") or ""
    # the quoted original under a reply is our own RFI text: the new part is what matters
    cut = re.split(r"\n(?:On .{5,120} wrote:|-{2,} ?Original Message ?-{2,}|From: .+\nSent: )", body, maxsplit=1)[0]
    parts.append("Message:\n" + cut[:12_000])
    text = _attachment_text(msg)
    if text:
        parts.append("Attachment text:\n" + text)
    return "\n\n".join(parts)


TRIAGE_PROMPT = """You read mail that arrived in a construction contractor's estimating inbox (a subcontractor bidding to
general contractors, or a general contractor receiving subs' bids) and tell the estimator what it is and what to do.
Answer with JSON only:
{"category": "bid_invite" | "addendum" | "rfi_answer" | "vendor_quote" | "sub_quote" | "award" | "customer_po" |
             "change_order_request" | "bid_result" | "schedule" | "po_acknowledgement" | "question" | "other",
 "summary": "one or two plain sentences: what the sender says",
 "action": "the one next step for the estimator, plainly",
 "resolution": "only for an rfi_answer: the answer as the RFI's resolution text, quoting the sender's decision; else empty",
 "answers_rfi": true | false,
 "extract": {"project_name": "", "project_number": "", "gc_company": "", "gc_contact": "", "gc_email": "",
             "gc_phone": "", "address": "the jobsite address or empty",
             "bid_due_date": "YYYY-MM-DD or empty", "bid_due_time": "HH:MM 24-hour or empty",
             "bid_packages": ["each trade or bid package the invite asks for, as written"],
             "prebid_meeting": "date, time and place of a pre-bid meeting, as written, or empty",
             "site_walk": "date, time and place of a site walk, as written, or empty",
             "addendum_number": "", "links": ["download links for plans/specs/addenda the mail gives"],
             "vendor_company": "", "quote_lines": [{"item": "product or tag as the vendor wrote it", "price": 0.0,
                                                    "unit": "SF|SY|LF|EA|GAL|..."}],
             "sub_company": "", "trade": "", "base_amount": "the sub's base bid as written, e.g. $48,200, or empty",
             "alternates": [{"label": "the alternate's own numbering, e.g. ALT 1", "description": "",
                             "amount": "as written, e.g. -$2,150, or empty"}],
             "exclusions": ["each exclusion or qualification, as written"], "valid_through": "YYYY-MM-DD or empty",
             "po_number": "the PO or subcontract number, or empty", "contract_amount": "as written, or empty",
             "award_date": "YYYY-MM-DD or empty", "retainage_pct": "a number like 10, or empty",
             "scope_note": "the scope the award, PO or subcontract covers, as written, or empty",
             "co_number": "", "co_kind": "request | pco | co | ccd, or empty", "co_title": "",
             "co_amount": "as written, or empty", "requested_by": "", "respond_by": "YYYY-MM-DD or empty",
             "result": "for a bid_result: lost | cancelled | postponed, or empty", "result_note": "",
             "ship_date": "for a po_acknowledgement: the ship or delivery date it gives, YYYY-MM-DD, or empty",
             "backorders": ["for a po_acknowledgement: each backordered or short item, as written"],
             "events": [{"what": "mobilization, start, inspection, meeting...", "date": "YYYY-MM-DD", "time": "HH:MM or empty"}]}}
category:
- "bid_invite": an invitation to bid (ITB, RFP, bid request) for a project.
- "addendum": an addendum or revised documents for a project.
- "rfi_answer": an answer to an RFI we asked.
- "vendor_quote": a material supplier's quote or pricing to us.
- "sub_quote": a subcontractor's bid or proposal for its trade (we are the general contractor receiving it).
- "award": we were awarded the work, an intent to award, a letter of intent, or "you are the low bidder".
- "customer_po": a purchase order or subcontract agreement issued to us by the GC or owner.
- "change_order_request": a GC's request to price a change, or a PCO / CO / CCD.
- "bid_result": we did not get the job, or the project was cancelled or postponed.
- "schedule": a mobilization, start date, schedule or meeting notice for a job.
- "po_acknowledgement": a vendor confirming a purchase order WE sent them (order acknowledgement, ship date, backorders);
  po_number is the PO it confirms.
- "question": a question to us that is none of the above. "other": anything else.
Fill extract only from what the mail or its attachments say (empty string or empty list otherwise). Every amount and
number must be copied as written in the mail: never compute, total or estimate one, and leave it empty when the mail does
not state it. quote_lines only for a vendor quote, one per priced line, price per unit as a number. Do not invent
anything the mail does not say. If the reply does not actually answer the question, say so in action and leave
resolution empty."""

ATTACHMENT_TEXT_PAGES = 6        # a quote or an addendum narrative is short; a plan set is not read here
ATTACHMENT_TEXT_CHARS = 8000


def _ask(content: str, *, kind: str = "triage", instructions: str = "", project_id: str = "") -> dict | None:
    """Job-mail parsing, in the app on the company's Kentucky AI models (``llm``), behind the paid job-mail ingestion
    extension (``mail_ingestion``): ``triage`` (category, summary, action, resolution, answers_rfi, extract) or
    ``addendum`` (summary and scope_changes, ``instructions`` is the addendum prompt). Raises
    kentucky_ai.PaidFeatureLocked without the extension; None without AI."""
    import ai_context
    import claude
    import kentucky_ai
    import llm
    kentucky_ai.require("mail_ingestion")
    if not claude.is_configured():
        return None
    system = instructions if kind == "addendum" and instructions else TRIAGE_PROMPT
    with ai_context.acting(user="system"):
        resp = llm.complete(llm.Task.SUMMARIZE, system=system, messages=[{"role": "user", "content": content}],
                            max_tokens=1600, project_id=project_id, log_kind="inbox_triage", thinking_off=True)
    text = "".join(getattr(b, "text", "") or "" for b in resp.content if getattr(b, "type", None) == "text")
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0)) if m else None


def triage(mid: str) -> dict | None:
    msg = get_message(mid)
    if not msg or msg.get("triage"):
        return msg and msg.get("triage")
    try:
        out = _ask(_context(msg))
    except Exception as exc:  # noqa: BLE001 - the mail is readable without a summary
        log.info("inbox triage skipped for %s (%s)", mid, type(exc).__name__)
        return None
    if not isinstance(out, dict):
        return None
    import inbox_actions
    clean = {"category": inbox_actions.clean_category(out.get("category")), "summary": str(out.get("summary") or "")[:800],
             "action": str(out.get("action") or "")[:400], "resolution": str(out.get("resolution") or "")[:2000],
             "answers_rfi": bool(out.get("answers_rfi")),
             # amounts are kept only where the mail itself states them (grounded against what the model read)
             "extract": inbox_actions.clean_extract(out.get("extract"), grounding=_context(msg)),
             "at": time.time()}
    with connection() as conn:
        conn.execute("UPDATE messages SET triage_json=? WHERE id=?", (json.dumps(clean), mid))
    # counted once per message read (recorded at $0: mail ingestion is free, owner 2026-12-01)
    import kentucky_ai
    from mail_ingest import pipeline
    if pipeline.status(mid) is None:
        # a message ingestion reads is billed once there (by provider message id); this is the old path's read
        kentucky_ai.record_usage("mail_ingestion", "message_read", mid,
                                 message_id=str(msg.get("rfc_message_id") or "") or f"<{mid}@opentakeoff.local>",
                                 attachments=len(msg.get("files") or []))
    try:
        import contacts
        contacts.learn_from_message(msg, clean)   # who wrote: the directory the inbox matches projects with
    except Exception:  # noqa: BLE001 - the mail is read either way
        log.info("contacts not learned from %s", mid, exc_info=True)
    return clean
