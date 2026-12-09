"""Automatic job-mail ingestion in the app: every stored job message is read once, decided (mail_ingest.decide) and
filed, or held as a question for a person, exactly once.

The ledger (inbox.sqlite3 ``ingest``) has one row per incoming message, keyed by the provider's message id
("<provider>:<mailbox>:<id>", the same key the Inbox dedupes on), so a retried sync, a crash or a restart never reads,
or files a message twice:

  pending     stored, not yet read (also after a restart: ``resume`` picks it up)
  processing  claimed under a lease; a crash leaves the lease to expire and the next pass reclaims it
  filed       decided with confidence and applied to its job (``applied`` says how, for undo)
  asked       held for a person: the best guesses are shown, one click files it
  ignored     not job mail (newsletters, marketing, phishing, auto-replies)
  failed      applying raised; retried up to MAX_ATTEMPTS, then left asked
  undone      a person undid the filing; it is asked again

Nothing is charged per message (owner 2026-12-01): a read costs only the model calls it makes, billed as model use. Each read is still
reported once (``message_read``, recorded at $0 by the platform) so a retry or a re-read is never counted twice.
Nothing here sends mail.
"""
from __future__ import annotations

import durable
import json
import logging
import threading
import time

import inbox

log = logging.getLogger("spline.mail_ingest")
LEASE_S = 300
MAX_ATTEMPTS = 4
FEATURE = "mail_ingestion"
_INIT = threading.Lock()


def _conn():
    conn = inbox.connection()
    with _INIT:
        conn.executescript("""
CREATE TABLE IF NOT EXISTS ingest (
  key TEXT PRIMARY KEY,
  message_id TEXT NOT NULL UNIQUE,
  state TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0,
  lease_until REAL,
  decision_json TEXT,
  applied_json TEXT,
  answer_json TEXT,
  billed INTEGER NOT NULL DEFAULT 0,
  error TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL,
  updated REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ingest_state ON ingest(state);
""")
    return conn


def ensure_ledger() -> None:
    """The ledger table exists (mailboxes/sync stores a message and its ledger row in one transaction)."""
    _conn().close()


def enqueue(message_id: str, key: str) -> bool:
    """A stored message waits to be read. Idempotent: the same key is queued once."""
    now = time.time()
    with _conn() as conn:
        return conn.execute("INSERT OR IGNORE INTO ingest (key, message_id, state, created, updated) VALUES (?,?,?,?,?)",
                            (key, message_id, "pending", now, now)).rowcount > 0


def status(message_id: str) -> dict | None:
    with _conn() as conn:
        r = conn.execute("SELECT * FROM ingest WHERE message_id=?", (message_id,)).fetchone()
    if r is None:
        return None
    out = {k: r[k] for k in ("key", "state", "attempts", "billed", "error")}
    for k in ("decision", "applied", "answer"):
        out[k] = json.loads(r[f"{k}_json"]) if r[f"{k}_json"] else None
    return out


def _claim(message_id: str) -> bool:
    now = time.time()
    with _conn() as conn:
        return conn.execute(
            "UPDATE ingest SET state='processing', lease_until=?, attempts=attempts+1, updated=? WHERE message_id=? AND "
            "(state='pending' OR (state='processing' AND lease_until<?) OR (state='failed' AND attempts<?))",
            (now + LEASE_S, now, message_id, now, MAX_ATTEMPTS)).rowcount > 0


def _set(message_id: str, **cols) -> None:
    cols["updated"] = time.time()
    keys = ", ".join(f"{k}=?" for k in cols)
    with _conn() as conn:
        conn.execute(f"UPDATE ingest SET {keys} WHERE message_id=?", (*cols.values(), message_id))


def _bill(message_id: str) -> None:
    """One recorded read per ledger key, at $0 (mail ingestion is free; the platform keeps the count); retried by ``resume`` if the
    usage ledger could not be written."""
    import kentucky_ai
    st = status(message_id) or {}
    if st.get("billed"):
        return
    msg = inbox.get_message(message_id) or {}
    with inbox.connection() as conn:
        r = conn.execute("SELECT rfc_message_id FROM messages WHERE id=?", (message_id,)).fetchone()
    rfc = (r["rfc_message_id"] if r else "") or f"<{message_id}@opentakeoff.local>"
    kentucky_ai.record_usage(FEATURE, "message_read", st.get("key") or message_id, message_id=rfc,
                             attachments=len(msg.get("files") or []))
    if any(e.get("key") == (st.get("key") or message_id) and e.get("feature") == FEATURE
           for e in kentucky_ai.usage_events()):
        _set(message_id, billed=1)


# ── the job list and the message's thread ───────────────────────────────────

def jobs() -> list[dict]:
    import store
    out = []
    rfis: dict = {}
    with inbox.connection() as conn:
        for r in conn.execute("SELECT project_id, ref_id FROM outbound WHERE thread_kind IN ('rfi','rfi_package') "
                              "AND project_id IS NOT NULL").fetchall():
            ref = str(r["ref_id"] or "")
            num = "".join(ch for ch in ref.split("-")[-1] if ch.isdigit())
            if num:
                rfis.setdefault(r["project_id"], []).append(num)
    for rec in store.list_projects():
        if not isinstance(rec, dict) or rec.get("archived"):
            continue
        out.append({"id": rec["id"], "name": rec.get("name") or "", "project_number": rec.get("project_number") or "",
                    "gc": rec.get("gc") or "", "gc_email": rec.get("gc_email") or "", "address": rec.get("address") or "",
                    "refs": list(rec.get("mail_refs") or []), "rfis": rfis.get(rec["id"], [])})
    return out


def thread_of(msg: dict, v) -> tuple[str | None, str]:
    """The job of the thread this message replies in: what OpenTakeoff sent (the stored thread link), or mail already
    filed to a job that the message's In-Reply-To / References name."""
    t = msg.get("thread") or {}
    if t.get("project_id"):
        return t["project_id"], t.get("kind") or ""
    ids = [i for i in [v.in_reply_to, *v.references] if i]
    if not ids:
        return None, ""
    with inbox.connection() as conn:
        r = conn.execute(f"SELECT project_id FROM messages WHERE rfc_message_id IN ({','.join('?' for _ in ids)}) "
                         "AND project_id IS NOT NULL AND id<>? ORDER BY stored_at DESC LIMIT 1",
                         (*ids, msg["id"])).fetchone()
    return (r["project_id"], "") if r else (None, "")


def view_of(msg: dict):
    """The message as mail_ingest reads it: from the raw MIME the mailbox delivered when it was kept, else from the
    stored text."""
    from mail_ingest import text
    raw = inbox.root() / "files" / msg["id"] / RAW
    if raw.is_file():
        try:
            return text.from_mime(raw.read_bytes())
        except Exception:  # noqa: BLE001 - a damaged copy: read what the Inbox stored
            log.info("raw copy unreadable for %s", msg["id"], exc_info=True)
    atts = []
    for f in msg.get("files") or []:
        p = inbox.file_path(msg["id"], f["name"])
        atts.append(text.attachment_from_bytes(f["name"], f.get("content_type") or "", p.read_bytes() if p else b""))
    return text.build(subject=msg.get("subject") or "", sender=msg.get("from") or "", text=msg.get("body") or "",
                      attachments=atts, date=msg.get("received_at") or "")


RAW = ".raw.eml"
RAW_MAX = 30 * 1024 * 1024


def keep_raw(message_id: str, raw: bytes) -> None:
    if len(raw) > RAW_MAX:
        return
    folder = inbox.root() / "files" / message_id
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / (RAW + ".tmp")
    tmp.write_bytes(raw)
    durable.os_replace(tmp, folder / RAW)


def _llm():
    """The model reader for uncertain messages: only with the company's Kentucky AI models and the setting on."""
    try:
        import settings
        if settings.get_settings().get("mail_ingest_model", "on") != "on":
            return None
        import kentucky_ai
        if not kentucky_ai.signed_in_now():
            return None
    except Exception:  # noqa: BLE001
        return None
    from mail_ingest import llm_read
    return llm_read.complete


# ── reading one message ─────────────────────────────────────────────────────

def process(message_id: str, *, llm="auto") -> dict | None:
    """Read, decide and apply one queued message. Returns its ledger status. Safe to call again at any time."""
    import kentucky_ai
    if status(message_id) is None:
        return None
    if not _claim(message_id):
        return status(message_id)
    try:
        kentucky_ai.require(FEATURE)
    except kentucky_ai.PaidFeatureLocked:
        _set(message_id, state="pending", lease_until=None, attempts=0)     # read once the feature is added
        raise
    msg = inbox.get_message(message_id)
    if msg is None:
        _set(message_id, state="ignored", error="message gone")
        return status(message_id)
    try:
        from mail_ingest import decide
        v = view_of(msg)
        tj, tk = thread_of(msg, v)
        d = decide.decide(v, jobs(), thread_job=tj, thread_kind=tk, llm=_llm() if llm == "auto" else llm)
        dec = d.public()
    except Exception as exc:  # noqa: BLE001 - reading failed: retried, then asked
        log.warning("mail ingestion could not read %s", message_id, exc_info=True)
        return _failed(message_id, f"read: {type(exc).__name__}")
    _set(message_id, decision_json=json.dumps(dec, default=str))
    _bill(message_id)
    _triage_record(message_id, msg, dec)
    if dec["kind"] == "other" and not dec["ask"]:
        _set(message_id, state="ignored", lease_until=None)
        return status(message_id)
    import inbox_actions
    from mail_ingest import apply as _apply
    if _apply._project_started_from(message_id):
        # a crash after this message started its job, before the ledger said so: that job is the answer (reused, still
        # the one this message started, so Undo still removes it), never a match against itself
        dec.update(kind="bid_invite", job="new", ask=False)
    elif not inbox_actions.enabled():
        dec["ask"], dec["why"] = True, dec["why"] + "; inbox actions are off for this company"
    elif dec["job"] == "new" and not inbox_actions.auto_import_on():
        dec["ask"], dec["why"] = True, dec["why"] + "; auto-import is off"
    if dec["ask"] or dec["job"] is None:
        _set(message_id, state="asked", lease_until=None, decision_json=json.dumps(dec, default=str))
        return status(message_id)
    try:
        from mail_ingest import apply
        applied = apply.apply(msg, dec, dec["job"], by="Mail ingestion")
    except Exception as exc:  # noqa: BLE001
        log.warning("mail ingestion could not file %s", message_id, exc_info=True)
        return _failed(message_id, f"apply: {type(exc).__name__}")
    _set(message_id, state="filed", applied_json=json.dumps(applied, default=str), lease_until=None, error="")
    return status(message_id)


def _failed(message_id: str, why: str) -> dict:
    st = status(message_id) or {}
    final = int(st.get("attempts") or 0) >= MAX_ATTEMPTS
    _set(message_id, state="asked" if final else "failed", error=why[:300], lease_until=None)
    return status(message_id)


CATEGORY = {"bid_invite": "bid_invite", "addendum": "addendum", "rfi": "rfi_answer", "bid_update": "bid_result",
            "correspondence": "question", "plan_room_notice": "other", "other": "other"}


def _triage_record(message_id: str, msg: dict, dec: dict) -> None:
    """What the Inbox and its one-click actions read (inbox.triage's shape), from the deterministic read; the model
    triage still reads GC correspondence (its quotes, awards, POs and change orders have their own actions)."""
    if msg.get("triage"):
        return
    if dec["kind"] in ("correspondence",) or (dec["kind"] == "other" and dec["confidence"] < 0.9 and not dec["phishing"]):
        try:
            inbox.triage(message_id)
            return
        except Exception:  # noqa: BLE001 - the deterministic record below stands
            log.info("model triage skipped for %s", message_id, exc_info=True)
    f = dec.get("fields") or {}
    due = str(f.get("bid_due") or "")
    loc = f.get("location") or {}
    contact = f.get("contact") or {}
    ext = {"project_name": f.get("project_name") or "", "project_number": f.get("project_number") or "",
           "gc_company": f.get("gc_company") or "", "gc_contact": contact.get("name") or "",
           "gc_email": contact.get("email") or "", "gc_phone": contact.get("phone") or "",
           "address": ", ".join(x for x in (loc.get("street"), loc.get("city"), loc.get("state")) if x),
           "bid_due_date": due[:10], "bid_due_time": due[11:16] if len(due) >= 16 else "",
           "prebid_meeting": f.get("prebid") or "", "addendum_number": f.get("addendum_number") or "",
           "links": f.get("links") or [],
           "result": "cancelled" if f.get("cancelled") else "postponed" if f.get("postponed") else ""}
    import inbox_actions
    clean = {"category": CATEGORY.get(dec["kind"], "other"), "summary": dec.get("why", "")[:800], "action": "",
             "resolution": "", "answers_rfi": dec["kind"] == "rfi", "extract": inbox_actions.clean_extract(ext),
             "at": time.time(), "source": "mail_ingest"}
    with inbox.connection() as conn:
        conn.execute("UPDATE messages SET triage_json=? WHERE id=? AND triage_json IS NULL", (json.dumps(clean), message_id))


# ── a person's answer, and undo ─────────────────────────────────────────────

class AnswerError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def answer(message_id: str, choice: str, user: dict, kind: str = "") -> dict:
    """One click on a held (or undone) message: file it to ``choice`` (a job id), start a job ("new"), or "ignore"."""
    from mail_ingest import apply
    st = status(message_id)
    if st is None:
        raise AnswerError(404, "This message is not in mail ingestion.")
    if st["state"] not in ("asked", "undone", "failed", "ignored"):
        raise AnswerError(409, f"This message is already {st['state']}.")
    if (user or {}).get("role") in ("agent", "service"):
        raise AnswerError(403, "A person answers ingestion questions.")
    if "owner" in ((user or {}).get("role"), (user or {}).get("person_role")):
        raise AnswerError(403, "The read-only seat can't file mail or start jobs.")
    from mail_ingest.classify import KINDS
    if kind and kind not in KINDS:
        raise AnswerError(422, "Unknown kind of mail.")
    msg = inbox.get_message(message_id)
    dec = dict(st.get("decision") or {})
    if kind:
        dec["kind"] = kind
    ans = {"choice": choice, "kind": dec.get("kind"), "by": (user or {}).get("name", ""), "at": time.time()}
    if choice == "ignore":
        _set(message_id, state="ignored", answer_json=json.dumps(ans))
        return status(message_id)
    if choice != "new":
        import store
        if store.get_project(choice) is None:
            raise AnswerError(422, "Pick a job that exists.")
        from project_access import can_access
        if not can_access(choice, user or {}, "edit"):
            raise AnswerError(403, "You can't change that job.")
    if choice == "new":
        dec["kind"] = "bid_invite"
    applied = apply.apply(msg, dec, choice, by=(user or {}).get("name") or "a person")
    _set(message_id, state="filed", answer_json=json.dumps(ans), applied_json=json.dumps(applied, default=str))
    return status(message_id)


def undo(message_id: str, user: dict) -> dict:
    from mail_ingest import apply
    st = status(message_id)
    if st is None or st["state"] != "filed":
        raise AnswerError(409, "Only a filed message can be undone.")
    if (user or {}).get("role") in ("agent", "service"):
        raise AnswerError(403, "A person undoes ingestion.")
    if "owner" in ((user or {}).get("role"), (user or {}).get("person_role")):
        raise AnswerError(403, "The read-only seat can't undo filing.")
    applied = st.get("applied") or {}
    pid = applied.get("project_id")
    import store
    if applied.get("created") and pid and store.get_project(pid) is not None:
        # Undo REMOVES the job it started, and this route sits outside the per-project gate: only someone who may edit
        # the job, or the person who started it from this message, may remove it, and never once real work is in it
        from project_access import can_access
        started_by = str((st.get("answer") or {}).get("by") or "")
        if not (can_access(pid, user or {}, "edit") or (started_by and started_by == str((user or {}).get("name") or ""))):
            raise AnswerError(403, "You can't remove that job.")
        if why := apply.job_work(pid):
            raise AnswerError(409, f"This job has work in it now ({why}), so Undo won't delete it. "
                                   "Delete it from its own page if you don't want it.")
    apply.undo(inbox.get_message(message_id), applied)
    _set(message_id, state="undone", applied_json=None)
    return status(message_id)


def questions(limit: int = 50) -> list[dict]:
    with _conn() as conn:
        rows = conn.execute("SELECT message_id FROM ingest WHERE state IN ('asked','undone') ORDER BY updated DESC LIMIT ?",
                            (limit,)).fetchall()
    return [{"message_id": r["message_id"], **(status(r["message_id"]) or {})} for r in rows]


def resume(limit: int = 200) -> int:
    """After a restart, a crash or an offline spell: read what is still waiting, reclaim expired leases, retry failures
    and any unbilled read. Returns how many messages were processed."""
    import kentucky_ai
    now = time.time()
    with _conn() as conn:
        rows = conn.execute("SELECT message_id FROM ingest WHERE state='pending' OR (state='processing' AND lease_until<?) "
                            "OR (state='failed' AND attempts<?) ORDER BY created LIMIT ?",
                            (now, MAX_ATTEMPTS, limit)).fetchall()
        unbilled = conn.execute("SELECT message_id FROM ingest WHERE billed=0 AND decision_json IS NOT NULL").fetchall()
    n = 0
    for r in rows:
        try:
            process(r["message_id"])
            n += 1
        except kentucky_ai.PaidFeatureLocked:
            break
        except Exception:  # noqa: BLE001 - one message never stops the rest
            log.warning("mail ingestion resume failed for %s", r["message_id"], exc_info=True)
    for r in unbilled:
        _bill(r["message_id"])
    return n
