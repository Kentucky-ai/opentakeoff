"""Job email alerts to the workspace's own people (owner 2026-10-21: "maybe get email updates on the job").

Four kinds, each a per-person switch (default on) with a one-click unsubscribe in every email (RFC 8058):
  bid_due   the day before a project's bid due date (from 9:00) and the morning of it (from 7:00), workspace time
  plans     the plans (and the job's spec books) finished reading, and the automatic floor takeoff is ready to review
  inbox     a vendor or sub quote, RFI answer, award, PO or PO confirmation landed in the Inbox
  summary   one morning email: bids due this week, what came in, what is waiting on the person

A sweep (``sweep``) runs every few minutes from the app's lifespan (``scheduler``). It reads what already exists (the
projects, the plan index state, the automatic takeoff record, the Inbox) and never hooks the hot paths. Every event has
a dedupe key claimed in this module's SQLite file before anything is sent, so a restart or a second worker never sends
twice; the first sweep after this ships only records what is already there (``baseline``), so nobody is emailed about
last week's plans.

Mail goes through the SMTP settings the mention emails use (notify.py), else nothing (the alert is still recorded). These are notifications to the
company's people, never mail on someone's behalf, so a connected mailbox is never used. Prices never go in a subject.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

import config
import store

log = logging.getLogger("spline.job_alerts")

KINDS = ("bid_due", "plans", "inbox", "summary")
KIND_LABEL = {"bid_due": "bid due reminders", "plans": "plans-and-specs-read and takeoff-ready emails",
              "inbox": "Inbox emails (quotes, answers, awards, POs)", "summary": "the daily summary"}
DEFAULT_SUMMARY_TIME = "07:00"
SWEEP_EVERY_S = 300
EVENT_MAX_AGE_S = 48 * 3600        # an event older than this is never announced (a late first sweep, a restored backup)
MAX_ATTEMPTS = 3
SPEC_WAIT_S = 3 * 3600             # the plans-read alert waits this long at most for the job's spec books
BIDDING = ("intake", "generating", "parsed", "in_review", "exported", "error")   # lib/bidBoard.js WORKING
INBOX_KINDS = {"vendor_quote": "Vendor quote", "vendor": "Vendor quote", "sub_quote": "Sub's bid",
               "rfi_answer": "RFI answer", "award": "Award", "customer_po": "Purchase order",
               "po_acknowledgement": "PO confirmation"}
LEAD_ROLES = ("precon_manager", "lead")
_INIT = threading.Lock()
_SWEEP = threading.Lock()


# ── storage ──────────────────────────────────────────────────────────────────

def _path() -> Path:
    return Path(config.WORKSPACE_DIR) / "job_alerts.sqlite3"


@contextmanager
def connection():
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    import sqlite_guard
    sqlite_guard.ensure_sound(p, what="The job alerts database", consequence=(
        "Alert preferences are back to their defaults."))
    conn = sqlite3.connect(p, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        with _INIT:
            conn.executescript("""
              CREATE TABLE IF NOT EXISTS prefs (person TEXT PRIMARY KEY, bid_due INTEGER NOT NULL DEFAULT 1,
                plans INTEGER NOT NULL DEFAULT 1, inbox INTEGER NOT NULL DEFAULT 1, summary INTEGER NOT NULL DEFAULT 1,
                summary_time TEXT NOT NULL DEFAULT '07:00', updated REAL NOT NULL DEFAULT 0);
              CREATE TABLE IF NOT EXISTS events (key TEXT PRIMARY KEY, kind TEXT NOT NULL, project_id TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL, at REAL NOT NULL);
              CREATE TABLE IF NOT EXISTS sent (key TEXT PRIMARY KEY, event TEXT NOT NULL, person TEXT NOT NULL,
                kind TEXT NOT NULL, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, at REAL NOT NULL);
              CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
            """)
        yield conn
        conn.commit()
    finally:
        conn.close()


# ── people and their switches ────────────────────────────────────────────────

def people() -> list[dict]:
    """Every active seat with an email address: {name, email, role}: the app's local seats (otp_users)."""
    out = []
    try:
        import otp_users
        rows = [r for r in otp_users.load() if not r.get("disabled")]
    except Exception:   # noqa: BLE001 - no roster means no recipients, never a failed sweep
        log.warning("job alerts: roster unavailable", exc_info=True)
        return []
    for r in rows:
        email = str(r.get("email") or "").strip().lower()
        if email and "@" in email:
            out.append({"name": str(r.get("name") or ""), "email": email, "role": r.get("role") or "estimator"})
    return out


def person_key(user: dict) -> str:
    """The stable key a person's switches live under: their email address (never shown in a URL; tokens are sealed)."""
    email = str((user or {}).get("email") or "").strip().lower()
    if email:
        return email
    name = str((user or {}).get("name") or "")
    hit = next((p for p in people() if p["name"] == name), None)
    return hit["email"] if hit else ""


def prefs(person: str) -> dict:
    with connection() as conn:
        row = conn.execute("SELECT * FROM prefs WHERE person=?", (person,)).fetchone()
    out = {k: True for k in KINDS}
    out["summary_time"] = DEFAULT_SUMMARY_TIME
    if row:
        out.update({k: bool(row[k]) for k in KINDS})
        out["summary_time"] = row["summary_time"] or DEFAULT_SUMMARY_TIME
    return out


def set_prefs(person: str, fields: dict) -> dict:
    if not person:
        raise ValueError("no email address on this seat")
    cur = prefs(person)
    for k in KINDS:
        if k in fields and isinstance(fields[k], bool):
            cur[k] = fields[k]
    t = fields.get("summary_time")
    if t is not None:
        if not isinstance(t, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t):
            raise ValueError("summary_time is HH:MM")
        cur["summary_time"] = t
    with connection() as conn:
        conn.execute("""INSERT INTO prefs(person,bid_due,plans,inbox,summary,summary_time,updated) VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(person) DO UPDATE SET bid_due=excluded.bid_due,plans=excluded.plans,inbox=excluded.inbox,
            summary=excluded.summary,summary_time=excluded.summary_time,updated=excluded.updated""",
                     (person, int(cur["bid_due"]), int(cur["plans"]), int(cur["inbox"]), int(cur["summary"]),
                      cur["summary_time"], time.time()))
    return cur


# ── one-click unsubscribe tokens ─────────────────────────────────────────────

def _fernet():
    from cryptography.fernet import Fernet
    secret = os.getenv("OTP_SECRET_KEY", "").strip() or config.SESSION_SECRET
    key = hmac.new(secret.encode(), b"otp-job-alert-unsubscribe-v1", hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _tenant() -> str:
    import product
    return product.TENANT_NAME


def sign(person: str, kind: str) -> str:
    payload = json.dumps({"l": f"alert:{kind}", "t": _tenant(), "u": person}, separators=(",", ":"))
    return _fernet().encrypt(payload.encode()).decode()


def verify(token: str) -> tuple[str, str] | None:
    """(person, kind) the token was minted for, or None. No expiry: a mail can sit in an inbox for years, and the only
    thing the token can do is switch that one person's one kind of alert off or back on."""
    from cryptography.fernet import InvalidToken
    if not token or len(token) > 1024:
        return None
    try:
        data = json.loads(_fernet().decrypt(token.encode()))
    except (InvalidToken, ValueError, UnicodeError):
        return None
    if not isinstance(data, dict) or data.get("t") != _tenant():
        return None
    kind = str(data.get("l") or "").removeprefix("alert:")
    person = data.get("u")
    if kind not in KINDS or not isinstance(person, str) or not person:
        return None
    return person, kind


def _base() -> str:
    return (os.getenv("OTP_PUBLIC_URL", "").strip() or getattr(config, "PUBLIC_URL", "") or "").rstrip("/")


def unsubscribe_url(person: str, kind: str) -> str:
    return f"{_base()}/api/email/alerts/unsubscribe?t={sign(person, kind)}"


# ── sending ──────────────────────────────────────────────────────────────────

_RESERVED = re.compile(r"\.(invalid|test|example|localhost)$|@example\.(com|org|net)$")


def _test_mode() -> bool:
    return "pytest" in sys.modules and os.getenv("OTP_ALERTS_ALLOW_SEND") != "1"


def _send(to: str, subject: str, text: str, unsub: str, key: str) -> str:
    """Hand one alert to the workspace's mail service. "sent", or "none" when this workspace has no mail service.
    Raises on a refused send so the sweep can retry it."""
    import notify
    if notify.smtp_enabled():
        notify.send_alert(to, subject, text, unsub, key)
        return "sent"
    return "none"


_REAL_SEND = _send


def deliver(person: str, kind: str, subject: str, text: str, key: str) -> str:
    """One alert to one person. Never sends in tests (unless a test patches ``_send``), nor to a reserved address."""
    if _test_mode() and globals()["_send"] is _REAL_SEND:
        return "suppressed"
    if _RESERVED.search(person) and not _test_mode():
        return "suppressed"
    unsub = unsubscribe_url(person, kind)
    footer = (f"\n\n—\nYou get this email because it is switched on in your OpenTakeoff settings.\n"
              f"Turn off {KIND_LABEL[kind]}: {unsub}\nChange all email alerts: {_base()}/settings#account\n")
    return _send(person, subject, text + footer, unsub, key)


def _live_event(key: str, kind: str, project_id: str, baseline: bool = False) -> bool:
    """Record the event (once) and say whether it is announced: never when the first sweep found it already there.
    An announced event is offered again on later sweeps, and ``_send_once`` keeps each person to one email, so a send
    that failed is retried rather than lost."""
    with connection() as conn:
        conn.execute("INSERT OR IGNORE INTO events(key,kind,project_id,state,at) VALUES (?,?,?,?,?)",
                     (key, kind, project_id, "baseline" if baseline else "announced", time.time()))
        row = conn.execute("SELECT state FROM events WHERE key=?", (key,)).fetchone()
    return row is not None and row["state"] == "announced"


def _send_once(event: str, person: str, kind: str, subject: str, text: str) -> str:
    """Send ``event`` to ``person`` at most once. A failed send is retried by later sweeps, up to MAX_ATTEMPTS."""
    key = f"{event}|{person}"
    with connection() as conn:
        row = conn.execute("SELECT state, attempts FROM sent WHERE key=?", (key,)).fetchone()
        if row and (row["state"] in ("sent", "none", "suppressed", "off") or row["attempts"] >= MAX_ATTEMPTS):
            return row["state"]
        if not prefs(person).get(kind, True):
            conn.execute("INSERT OR REPLACE INTO sent(key,event,person,kind,state,attempts,at) VALUES (?,?,?,?,?,?,?)",
                         (key, event, person, kind, "off", 0, time.time()))
            return "off"
        attempts = (row["attempts"] if row else 0) + 1
        conn.execute("INSERT OR REPLACE INTO sent(key,event,person,kind,state,attempts,at) VALUES (?,?,?,?,?,?,?)",
                     (key, event, person, kind, "sending", attempts, time.time()))
    try:
        state = deliver(person, kind, subject, text, key)
    except Exception as e:   # noqa: BLE001 - one person's refused mail never stops the sweep
        log.warning("job alert %s to one recipient failed: %s", kind, type(e).__name__)
        state = "failed"
    with connection() as conn:
        conn.execute("UPDATE sent SET state=?, at=? WHERE key=?", (state, time.time(), key))
    return state


def _bell(person: str, project_id: str, event: str, title: str, href: str) -> None:
    """The alert in the bell too, where the workspace keeps team storage (collab); a no-op otherwise. The bell shows it
    whatever the person's email switches say: those decide email only."""
    try:
        from collab import config as collab_config
        if not collab_config.enabled() or not project_id:
            return
        import uuid
        import db
        from psycopg.types.json import Jsonb
        from collab import identity
        from collab.team_gate import team
        notifications = team("notifications")
        uid = next((p["user_id"] for p in identity.people() if str(p.get("email") or "").strip().lower() == person), "")
        if not uid:
            return
        nid = uuid.uuid5(uuid.NAMESPACE_URL, f"otp:alert:{event}:{uid}").hex
        ref = {"title": title, "href": href}
        with db.transaction() as conn:
            row = conn.execute("""insert into notifications(user_id,id,project_id,kind,ref,email_state)
                values (%s,%s,%s,'job_alert',%s,'cancelled') on conflict(user_id,id) do nothing returning id""",
                               (uid, nid, project_id, Jsonb(ref))).fetchone()
            if row:
                notifications.wake(conn, uid)
    except Exception:   # noqa: BLE001 - the bell is a courtesy; the email decision stands on its own
        log.warning("job alert bell row failed", exc_info=True)


def _announce(event: str, kind: str, project_id: str, recipients: list[str], subject: str, text: str, href: str) -> int:
    n = 0
    for person in recipients:
        _bell(person, project_id, event, subject, href)
        n += _send_once(event, person, kind, subject, text) == "sent"
    return n


# ── who hears about a project ────────────────────────────────────────────────

def _project_people(rec: dict, everyone: list[dict], *, leads: bool) -> list[str]:
    names = {rec.get("owner"), rec.get("assigned_to"), (rec.get("bid") or {}).get("claimed_by")} - {None, ""}
    out = [p["email"] for p in everyone if p["name"] in names]
    if leads or not out:
        out += [p["email"] for p in everyone if p["role"] in LEAD_ROLES]
    return list(dict.fromkeys(out))


def _url(project_id: str, tab: str = "") -> str:
    return f"{_base()}/projects/{project_id}" + (f"#{tab}" if tab else "")


def _zone():
    from zoneinfo import ZoneInfo
    import settings
    try:
        return ZoneInfo(str(settings.get_settings().get("time_zone") or "America/New_York"))
    except Exception:   # noqa: BLE001
        return ZoneInfo("America/New_York")


def _due(rec: dict) -> date | None:
    raw = str(rec.get("bid_due_date") or (rec.get("bid") or {}).get("bid_due_date") or "")[:10]
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


# ── the four alert kinds ─────────────────────────────────────────────────────

def _bid_due(now_local: datetime, projects: list[dict], everyone: list[dict]) -> int:
    n = 0
    today = now_local.date()
    for rec in projects:
        due = _due(rec)
        if not due or rec.get("status") not in BIDDING:
            continue
        if due == today + timedelta(days=1) and now_local.hour >= 9:
            when, subject = "tomorrow", f"Bid due tomorrow: {rec.get('name')}"
        elif due == today and now_local.hour >= 7:
            when, subject = "today", f"Bid due today: {rec.get('name')}"
        else:
            continue
        event = f"bid_due:{rec['id']}:{due.isoformat()}:{when}"
        _live_event(event, "bid_due", rec["id"])
        time_note = f" at {rec['bid_due_time']}" if rec.get("bid_due_time") else ""
        text = (f"{rec.get('name')}{' for ' + rec['gc'] if rec.get('gc') else ''} is due {when}, "
                f"{due:%A %B} {due.day}{time_note}.\n\nOpen the project: {_url(rec['id'], 'home')}")
        n += _announce(event, "bid_due", rec["id"], _project_people(rec, everyone, leads=True), subject, text,
                       f"/projects/{rec['id']}#home")
    return n


def _spec_books(pid: str) -> list[dict]:
    """The project's spec books and where the spec reader is on each (specifications/intake.py)."""
    try:
        from specifications import intake, storage
        rows = storage.source_entries(pid, specifications_only=True)
    except Exception:   # noqa: BLE001 - no spec books
        return []
    out = []
    for row in rows:
        try:
            st = intake.state(pid, row["sha256"]) or {}
        except Exception:   # noqa: BLE001
            st = {}
        out.append({"name": row.get("name", ""), "sha": row["sha256"], "state": st.get("state") or "not_started",
                    "pages": int((st.get("coverage") or {}).get("pages_read") or 0),
                    "at": float(st.get("requested_at") or 0)})
    return out


def _specs_line(books: list[dict]) -> str:
    done = [b for b in books if b["state"] == "ready" or (b["state"] == "partial" and b["pages"])]
    pages = sum(b["pages"] for b in done)
    line = (f" The spec book{'s' if len(done) != 1 else ''} {', '.join(b['name'] for b in done)} "
            f"{'are' if len(done) != 1 else 'is'} indexed{f' ({pages} pages)' if pages else ''}, so every section can be "
            "looked up from the takeoff.") if done else ""
    partial = [b["name"] for b in books if b["state"] == "partial" and b["pages"]]
    failed = [b["name"] for b in books if b["state"] == "error" or (b["state"] == "partial" and not b["pages"])]
    if partial:
        line += f" Some pages of {', '.join(partial)} could not be read; the project's Specs list shows which."
    if failed:
        line += f" {', '.join(failed)} could not be indexed; retry it from the project's Specs list."
    return line


def _from_mail(rec: dict) -> str:
    src = rec.get("from_inbox") or {}
    if not src:
        return ""
    sender = re.sub(r"\s*<[^>]*>", "", str(src.get("from") or "")).strip()
    how = "came in by email and was set up for you" if src.get("auto") else "was started from the Inbox"
    return f"{rec.get('name')} {how}{f' (from {sender})' if sender else ''}. "


def _plans(now: float, projects: list[dict], everyone: list[dict], baseline: bool) -> int:
    import plan_index
    n = 0
    for rec in projects:
        pid = rec["id"]
        try:
            st = plan_index.state(store.PROJECTS_DIR / pid)
        except Exception:   # noqa: BLE001
            continue
        books = _spec_books(pid)
        # One alert for the documents: while a spec book is still being read the plans' alert waits for it, up to
        # SPEC_WAIT_S after the plans finished (a spec reader that never gets to it never silences the plans).
        specs_busy = (any(b["state"] in ("waiting", "queued", "running") for b in books)
                      and now - float(st.get("finished_at") or now) < SPEC_WAIT_S)
        specs_done = [b for b in books if b["state"] in ("ready", "partial", "error")]
        if (st.get("state") == "ready" and st.get("graph_key") and not specs_busy
                and now - float(st.get("finished_at") or 0) < EVENT_MAX_AGE_S):
            event = f"plans:{pid}:{st['graph_key']}"
            pages = sum(int((f or {}).get("pages") or 0) for f in (st.get("files") or {}).values())
            if _live_event(event, "plans", pid, baseline):
                whose = "the" if rec.get("from_inbox") else f"{rec.get('name')}'s"
                if specs_done:
                    text = (f"{_from_mail(rec)}Every page of {whose} plans has been read"
                            f"{f' ({pages} pages)' if pages else ''}.{_specs_line(specs_done)} The drawings are ready for takeoff."
                            f"\n\nOpen the project: {_url(pid, 'home')}")
                    subject = f"Plans and specs read: {rec.get('name')}"
                else:
                    text = (f"{_from_mail(rec)}Every page of {whose} plans has been read"
                            f"{f' ({pages} pages)' if pages else ''}. "
                            f"{'It is ready for takeoff.' if rec.get('from_inbox') else 'The next step is the scope.'}"
                            f"\n\nOpen the project: {_url(pid, 'home')}")
                    subject = f"Plans read: {rec.get('name')}"
                n += _announce(event, "plans", pid, _project_people(rec, everyone, leads=False),
                               subject, text, f"/projects/{pid}#home")
        elif (rec.get("from_inbox") and specs_done and not specs_busy and not plan_index.plan_files(store.PROJECTS_DIR / pid, rec)
              and now - max(b["at"] for b in specs_done) < EVENT_MAX_AGE_S):
            # Mail that carried spec books and no drawings: the specs are the whole read.
            event = "specs:" + pid + ":" + ",".join(sorted(b["sha"][:12] for b in specs_done))
            if _live_event(event, "plans", pid, baseline):
                text = (f"{_from_mail(rec)}{_specs_line(specs_done).strip()} No drawings came with it yet; add them on "
                        f"the project's Documents tab.\n\nOpen the project: {_url(pid, 'home')}")
                n += _announce(event, "plans", pid, _project_people(rec, everyone, leads=False),
                               f"Specs read: {rec.get('name')}", text, f"/projects/{pid}#home")
        try:
            import floor_auto
            run = floor_auto.read(pid) or {}
        except Exception:   # noqa: BLE001
            run = {}
        if run.get("state") == "done" and now - float(run.get("finished_at") or 0) < EVENT_MAX_AGE_S:
            sheets = [s for s in run.get("sheets") or [] if (s.get("floor") or {}).get("status") == "done"]
            if not sheets:
                continue
            rooms = sum(int((s.get("floor") or {}).get("proposed_count") or 0) for s in sheets)
            event = f"takeoff:{pid}:{run.get('index_key') or ''}:{int(float(run.get('finished_at') or 0))}"
            if _live_event(event, "plans", pid, baseline):
                text = (f"The automatic floor takeoff on {rec.get('name')} is ready to review: {len(sheets)} sheet(s), "
                        f"{rooms} room(s) proposed. Nothing is accepted until someone reviews it.\n\n"
                        f"Open the takeoff: {_url(pid, 'takeoff')}")
                starter = [p["email"] for p in everyone if run.get("person") and p["name"] == run.get("person")]
                n += _announce(event, "plans", pid, starter or _project_people(rec, everyone, leads=False),
                               f"Takeoff ready to review: {rec.get('name')}", text, f"/projects/{pid}#takeoff")
    return n


def _inbox_rows(since: float) -> list[dict]:
    """Inbox messages stored since ``since``: {id, stored_at, from_addr, subject, project_id, triage, action_done}."""
    import inbox
    try:
        with inbox.connection() as conn:
            rows = conn.execute("SELECT id, stored_at, from_addr, subject, project_id, triage_json, action_json FROM messages"
                                " WHERE stored_at >= ? AND archived=0 ORDER BY stored_at DESC LIMIT 500", (since,)).fetchall()
    except Exception:   # noqa: BLE001 - no inbox yet
        return []
    return [{"id": r["id"], "stored_at": r["stored_at"], "from_addr": r["from_addr"], "subject": r["subject"],
             "project_id": r["project_id"] or "", "triage": json.loads(r["triage_json"]) if r["triage_json"] else {},
             "action_done": json.loads(r["action_json"]) if r["action_json"] else None} for r in rows]


def _inbox(now: float, by_id: dict, everyone: list[dict], baseline: bool) -> int:
    import inbox
    n = 0
    for m in _inbox_rows(now - EVENT_MAX_AGE_S):
        tri = m.get("triage") or {}
        label = INBOX_KINDS.get(tri.get("category") or "")
        if not label:
            continue
        event = f"inbox:{m['id']}"
        if not _live_event(event, "inbox", m.get("project_id") or "", baseline):
            continue
        pid = m.get("project_id") or ""
        if not pid:
            try:
                import inbox_actions
                full = inbox.get_message(m["id"]) or m
                pid = (inbox_actions.propose(full) or {}).get("project_id") or ""
            except Exception:   # noqa: BLE001
                pid = ""
        rec = by_id.get(pid)
        where = f" on {rec.get('name')}" if rec else ""
        subject = f"{label} in the Inbox{where}"
        sender = re.sub(r"\s*<[^>]*>", "", str(m.get("from_addr") or "")).strip() or "Someone"
        text = (f"{sender} sent a {label.lower()}{where}.\n\n{tri.get('summary') or m.get('subject') or ''}\n\n"
                f"Open it in the Inbox: {_base()}/inbox")
        recipients = _project_people(rec, everyone, leads=False) if rec else [p["email"] for p in everyone if p["role"] in LEAD_ROLES]
        n += _announce(event, "inbox", pid if rec else "", recipients, subject, text, "/inbox")
    return n


def summary_text(person: dict, projects: list[dict], msgs: list[dict], today: date) -> str:
    """The morning summary for one person, or "" when there is nothing to say (no email then)."""
    mine = projects if person["role"] in LEAD_ROLES else [
        r for r in projects if person["name"] in (r.get("owner"), r.get("assigned_to"), (r.get("bid") or {}).get("claimed_by"))]
    ids = {r["id"] for r in mine}
    due = sorted(((d, r) for r in mine if r.get("status") in BIDDING and (d := _due(r)) and today <= d <= today + timedelta(days=7)),
                 key=lambda x: x[0])
    came = [m for m in msgs if INBOX_KINDS.get((m.get("triage") or {}).get("category") or "")
            and (person["role"] in LEAD_ROLES or m.get("project_id") in ids)]
    waiting = [m for m in came if not m.get("action_done")]
    if not due and not came and not waiting:
        return ""
    lines = ["Where your bids stand this morning.", ""]
    if due:
        lines.append("Bids due this week:")
        for d, r in due:
            days = (d - today).days
            lines.append(f"  • {r.get('name')} — {d:%a %b} {d.day} ({'today' if days == 0 else 'tomorrow' if days == 1 else f'in {days} days'})"
                         f"  {_url(r['id'], 'home')}")
        lines.append("")
    if came:
        lines.append("Came in since yesterday:")
        for m in came[:15]:
            label = INBOX_KINDS[(m.get("triage") or {}).get("category")]
            sender = re.sub(r"\s*<[^>]*>", "", str(m.get("from_addr") or "")).strip()
            lines.append(f"  • {label} from {sender or 'someone'}")
        lines.append("")
    if waiting:
        lines.append(f"Waiting on you: {len(waiting)} of those still need someone to apply them.  {_base()}/inbox")
    return "\n".join(lines).rstrip()


def _summaries(now_local: datetime, projects: list[dict], everyone: list[dict]) -> int:
    n = 0
    msgs = _inbox_rows(now_local.timestamp() - 24 * 3600)
    for person in everyone:
        p = prefs(person["email"])
        hh, mm = (int(x) for x in p["summary_time"].split(":"))
        if (now_local.hour, now_local.minute) < (hh, mm) or now_local.hour >= hh + 3:
            continue     # a summary past three hours late is skipped, not sent at lunch
        text = summary_text(person, projects, msgs, now_local.date())
        if not text:
            continue
        event = f"summary:{now_local.date().isoformat()}"
        n += _send_once(event, person["email"], "summary", f"Your bids today, {now_local:%a %b} {now_local.day}", text) == "sent"
    return n


def sweep(now: float | None = None) -> dict:
    """One pass over every alert kind. Safe to call often and from several workers."""
    if not _SWEEP.acquire(blocking=False):
        return {"skipped": "busy"}
    try:
        now = time.time() if now is None else now
        now_local = datetime.fromtimestamp(now, _zone())
        projects = [r for r in store.list_projects() if not r.get("archived") and store.is_safe_id(r.get("id") or "")]
        by_id = {r["id"]: r for r in projects}
        everyone = people()
        with connection() as conn:
            baseline = conn.execute("SELECT 1 FROM meta WHERE k='baseline'").fetchone() is None
        out = {"bid_due": _bid_due(now_local, projects, everyone), "plans": _plans(now, projects, everyone, baseline),
               "inbox": _inbox(now, by_id, everyone, baseline), "summary": _summaries(now_local, projects, everyone)}
        if baseline:
            with connection() as conn:
                conn.execute("INSERT OR REPLACE INTO meta(k,v) VALUES ('baseline',?)", (str(now),))
            out["baseline"] = True
        return out
    finally:
        _SWEEP.release()


async def scheduler() -> None:
    """Sweep every SWEEP_EVERY_S while the server runs; cancelled at shutdown."""
    import asyncio
    from starlette.concurrency import run_in_threadpool
    if os.getenv("OTP_JOB_ALERTS", "on") == "off":
        return
    await asyncio.sleep(30)
    while True:
        try:
            await run_in_threadpool(sweep)
        except Exception:  # noqa: BLE001
            log.warning("job alert sweep failed", exc_info=True)
        await asyncio.sleep(SWEEP_EVERY_S)
