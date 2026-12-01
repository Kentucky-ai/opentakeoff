"""The company's contacts: the general contractors, subs, vendors, owners and architects it hears from, and their people.

owner 2026-10-21: contractors get email from GCs, subs and vendors and the app has to handle all of it. The inbox
needs to know who a sender is (a GC we bid for, a vendor that quotes us) to put a message on the right project, and
outbound mail needs the people a project's mail goes to. This directory is built on its own from the mail the inbox
reads (``learn_from_message``) and the project records (``learn_from_projects``), and a person can edit and merge it.

A company is matched by an email domain it uses (never a free-mail domain: a gmail address names a person, not a
company) or by its normalized name; a person by email address. Storage is one SQLite file under the workspace directory,
so a workspace backup carries it. Ids are random: no name or address ever goes in a URL.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path

import config

KINDS = ("gc", "sub", "vendor", "owner", "architect", "other")
FREE_MAIL = frozenset({
    "gmail.com", "googlemail.com", "yahoo.com", "ymail.com", "hotmail.com", "outlook.com", "live.com", "msn.com",
    "icloud.com", "me.com", "mac.com", "aol.com", "comcast.net", "att.net", "sbcglobal.net", "verizon.net",
    "protonmail.com", "proton.me", "gmx.com", "mail.com", "zoho.com", "yandex.com", "bellsouth.net", "charter.net",
    "cox.net", "earthlink.net", "frontier.com", "windstream.net"})
# Which kind of company sends each inbox category (inbox.TRIAGE_PROMPT): the GC side sends invites, addenda, awards,
# POs, change orders and results; a vendor quotes materials; a sub bids its trade to a GC.
CATEGORY_KIND = {"bid_invite": "gc", "addendum": "gc", "rfi_answer": "gc", "award": "gc", "customer_po": "gc",
                 "change_order_request": "gc", "bid_result": "gc", "schedule": "gc", "vendor_quote": "vendor",
                 "vendor": "vendor", "sub_quote": "sub"}
# Words a company name carries that do not tell two companies apart ("Fictional Builders, Inc." = "Fictional Builders").
_SUFFIXES = r"\b(inc|incorporated|llc|l\.l\.c|co|corp|corporation|company|ltd|limited|lp|llp|pllc|pc|the)\b"
_INIT = threading.Lock()


def _path() -> Path:
    root = Path(config.WORKSPACE_DIR)
    root.mkdir(parents=True, exist_ok=True)
    return root / "contacts.sqlite3"


def connection() -> sqlite3.Connection:
    import sqlite_guard
    sqlite_guard.ensure_sound(_path(), what="The contacts database", consequence=(
        "Contacts you saved before this are in that file and are not shown."))
    conn = sqlite3.connect(_path(), timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    with _INIT:
        conn.execute("PRAGMA busy_timeout=30000")
        conn.executescript("""
CREATE TABLE IF NOT EXISTS companies (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  norm TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'other',
  domains_json TEXT NOT NULL DEFAULT '[]',
  phone TEXT NOT NULL DEFAULT '',
  notes TEXT NOT NULL DEFAULT '',
  edited INTEGER NOT NULL DEFAULT 0,
  created REAL NOT NULL,
  updated REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS companies_norm ON companies(norm);
CREATE TABLE IF NOT EXISTS people (
  id TEXT PRIMARY KEY,
  company_id TEXT,
  name TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL DEFAULT '',
  phone TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT '',
  edited INTEGER NOT NULL DEFAULT 0,
  created REAL NOT NULL,
  updated REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS people_email ON people(email) WHERE email != '';
CREATE INDEX IF NOT EXISTS people_company ON people(company_id);
""")
    return conn


# ── normalizing what mail and projects say ────────────────────────────────────

def _s(v, n: int = 200) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def norm_name(name: str) -> str:
    n = re.sub(r"[^a-z0-9& ]+", " ", (name or "").lower().replace(".", ""))
    n = re.sub(_SUFFIXES, " ", n)
    return re.sub(r"\s+", " ", n).strip()


def email_of(text: str) -> str:
    m = re.search(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+", text or "")
    return m.group(0).lower() if m else ""


def display_name(text: str) -> str:
    """The name part of 'Dana Reyes <dana@x.test>' (empty for a bare address)."""
    m = re.match(r'^\s*"?([^"<]+?)"?\s*<[^>]+>', text or "")
    return _s(m.group(1), 120) if m else ""


def domain_of(email: str) -> str:
    """The company domain an address shows, or "" for a free-mail address."""
    d = email.rsplit("@", 1)[-1].lower() if "@" in (email or "") else ""
    return "" if not d or d in FREE_MAIL else d


def _company(r: sqlite3.Row) -> dict:
    return {"id": r["id"], "name": r["name"], "kind": r["kind"], "domains": json.loads(r["domains_json"]),
            "phone": r["phone"], "notes": r["notes"], "edited": bool(r["edited"])}


def _person(r: sqlite3.Row) -> dict:
    return {"id": r["id"], "company_id": r["company_id"], "name": r["name"], "email": r["email"], "phone": r["phone"],
            "role": r["role"], "edited": bool(r["edited"])}


# ── finding and learning ──────────────────────────────────────────────────────

def _find_company(conn, *, name: str = "", domain: str = "") -> sqlite3.Row | None:
    if domain:
        for r in conn.execute("SELECT * FROM companies"):
            if domain in json.loads(r["domains_json"]):
                return r
    n = norm_name(name)
    if n:
        return conn.execute("SELECT * FROM companies WHERE norm=? ORDER BY created LIMIT 1", (n,)).fetchone()
    return None


def upsert_company(conn, *, name: str = "", kind: str = "", domain: str = "", phone: str = "") -> str | None:
    """The company's id, created or filled in. Learning never overwrites what a person edited, and never renames."""
    name, domain = _s(name, 160), (domain or "").lower()
    if not name and not domain:
        return None
    now = time.time()
    row = _find_company(conn, name=name, domain=domain)
    if row is None:
        if not name:
            # a domain alone: the company is named after it until someone names it ("fictional-builders.example")
            name = domain
        cid = "co_" + uuid.uuid4().hex[:16]
        conn.execute("INSERT INTO companies (id,name,norm,kind,domains_json,phone,created,updated) VALUES (?,?,?,?,?,?,?,?)",
                     (cid, name, norm_name(name), kind if kind in KINDS else "other",
                      json.dumps([domain] if domain else []), _s(phone, 40), now, now))
        return cid
    domains = json.loads(row["domains_json"])
    sets, args = [], []
    if domain and domain not in domains:
        sets.append("domains_json=?")
        args.append(json.dumps(domains + [domain]))
    if not row["edited"]:
        if kind in KINDS and kind != "other" and row["kind"] == "other":
            sets.append("kind=?")
            args.append(kind)
        if phone and not row["phone"]:
            sets.append("phone=?")
            args.append(_s(phone, 40))
        if name and row["name"] == (domains[0] if domains else "") and norm_name(name) != row["norm"]:
            sets += ["name=?", "norm=?"]       # a company first seen by domain gets its real name
            args += [name, norm_name(name)]
    if sets:
        conn.execute(f"UPDATE companies SET {', '.join(sets)}, updated=? WHERE id=?", (*args, now, row["id"]))
    return row["id"]


def upsert_person(conn, *, email: str = "", name: str = "", phone: str = "", role: str = "",
                  company_id: str | None = None) -> str | None:
    email = (email or "").lower()
    if not email:
        return None
    now = time.time()
    row = conn.execute("SELECT * FROM people WHERE email=?", (email,)).fetchone()
    if row is None:
        pid = "pe_" + uuid.uuid4().hex[:16]
        conn.execute("INSERT INTO people (id,company_id,name,email,phone,role,created,updated) VALUES (?,?,?,?,?,?,?,?)",
                     (pid, company_id, _s(name, 120), email, _s(phone, 40), _s(role, 80), now, now))
        return pid
    if not row["edited"]:
        fill = {k: v for k, v in (("name", _s(name, 120)), ("phone", _s(phone, 40)), ("role", _s(role, 80)),
                                  ("company_id", company_id)) if v and not row[k]}
        if fill:
            conn.execute(f"UPDATE people SET {', '.join(f'{k}=?' for k in fill)}, updated=? WHERE id=?",
                         (*fill.values(), now, row["id"]))
    return row["id"]


def learn_from_message(msg: dict, triage: dict | None) -> dict:
    """Add the sender (and the company the mail names for its side) to the directory. Returns {company_id, person_id}.
    The sender's company comes from the extract for its category (the GC's name on an invite, the sub's on a sub quote)
    or else from the sender's domain."""
    triage = triage or {}
    cat = triage.get("category") or ""
    ext = triage.get("extract") or {}
    kind = CATEGORY_KIND.get(cat, "")
    sender = msg.get("from") or ""
    email = email_of(sender)
    if not email:
        return {}
    company_name = {"sub_quote": ext.get("sub_company"), "vendor_quote": ext.get("vendor_company"),
                    "vendor": ext.get("vendor_company")}.get(cat) or (ext.get("gc_company") if kind == "gc" else "")
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        cid = upsert_company(conn, name=company_name or "", kind=kind, domain=domain_of(email),
                             phone=ext.get("gc_phone") if kind == "gc" else "")
        same = (ext.get("gc_email") or "").lower() == email
        pid = upsert_person(conn, email=email, name=display_name(sender) or (ext.get("gc_contact") if same else ""),
                            phone=ext.get("gc_phone") if same else "", company_id=cid)
        # the GC contact the invite names, when it is someone other than the sender (a bid coordinator forwarding)
        if kind == "gc" and ext.get("gc_email") and not same:
            gc_cid = upsert_company(conn, name=ext.get("gc_company") or "", kind="gc", domain=domain_of(ext["gc_email"]))
            upsert_person(conn, email=ext["gc_email"], name=ext.get("gc_contact") or "", phone=ext.get("gc_phone") or "",
                          company_id=gc_cid)
        conn.execute("COMMIT")
    return {"company_id": cid, "person_id": pid}


def _learn_project(conn, rec: dict) -> bool:
    email = (rec.get("gc_email") or "").lower()
    if not rec.get("gc") and not email:
        return False
    cid = upsert_company(conn, name=rec.get("gc") or "", kind="gc", domain=domain_of(email),
                         phone=rec.get("gc_phone") or "")
    if email:
        upsert_person(conn, email=email, name=rec.get("gc_attn") or "", phone=rec.get("gc_phone") or "",
                      company_id=cid)
    return True


def learn_from_projects() -> int:
    """Every project's GC and GC contact, once (idempotent: a known company or address is only filled in)."""
    import store
    n = 0
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for rec in store.list_projects():
            if isinstance(rec, dict) and _learn_project(conn, rec):
                n += 1
        conn.execute("COMMIT")
    return n


def learn_from_project(rec: dict | None) -> bool:
    """One project's GC and GC contact, as soon as someone fills them in on the project (owner 2026-10-21: contacts
    are added as people go through projects). Same rules as learn_from_projects: a person's own edits are never
    overwritten. Never raises: saving the project must not fail on the directory."""
    if not isinstance(rec, dict):
        return False
    try:
        with connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            learned = _learn_project(conn, rec)
            conn.execute("COMMIT")
        return learned
    except Exception:   # noqa: BLE001
        import logging
        logging.getLogger(__name__).warning("contacts not learned from project %s", rec.get("id"), exc_info=True)
        return False


# ── reading ───────────────────────────────────────────────────────────────────

def directory() -> dict:
    """{companies: [{..., people: [...]}], unassigned: [people with no company]}."""
    with connection() as conn:
        cos = [_company(r) for r in conn.execute("SELECT * FROM companies ORDER BY name COLLATE NOCASE")]
        people = [_person(r) for r in conn.execute("SELECT * FROM people ORDER BY name COLLATE NOCASE, email")]
    by = {c["id"]: {**c, "people": []} for c in cos}
    loose = []
    for p in people:
        (by[p["company_id"]]["people"] if p["company_id"] in by else loose).append(p)
    return {"companies": list(by.values()), "unassigned": loose}


def company_for_email(email: str) -> dict | None:
    """The company an address belongs to: its person's company, else the company using its domain."""
    email = (email or "").lower()
    if not email:
        return None
    with connection() as conn:
        p = conn.execute("SELECT company_id FROM people WHERE email=?", (email,)).fetchone()
        row = conn.execute("SELECT * FROM companies WHERE id=?", (p["company_id"],)).fetchone() if p and p["company_id"] else None
        if row is None and domain_of(email):
            row = _find_company(conn, domain=domain_of(email))
    return _company(row) if row else None


def people_for_project(rec: dict) -> list[dict]:
    """The people a project's mail can go to (to: suggestions): the project's GC contact first, then everyone at its
    GC company."""
    out, seen = [], set()
    email = (rec.get("gc_email") or "").lower()
    with connection() as conn:
        cid = None
        if email:
            p = conn.execute("SELECT * FROM people WHERE email=?", (email,)).fetchone()
            if p:
                out.append(_person(p))
                seen.add(p["email"])
                cid = p["company_id"]
        if cid is None and (rec.get("gc") or email):
            row = _find_company(conn, name=rec.get("gc") or "", domain=domain_of(email))
            cid = row["id"] if row else None
        if cid:
            for p in conn.execute("SELECT * FROM people WHERE company_id=? ORDER BY name", (cid,)):
                if p["email"] not in seen:
                    out.append(_person(p))
                    seen.add(p["email"])
    return out


# ── editing ───────────────────────────────────────────────────────────────────

class ContactError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def update_company(cid: str, fields: dict) -> dict:
    sets, args = [], []
    if "name" in fields:
        name = _s(fields["name"], 160)
        if not name:
            raise ContactError(422, "A company needs a name.")
        sets += ["name=?", "norm=?"]
        args += [name, norm_name(name)]
    if "kind" in fields:
        if fields["kind"] not in KINDS:
            raise ContactError(422, f"kind is one of {', '.join(KINDS)}")
        sets.append("kind=?")
        args.append(fields["kind"])
    if "domains" in fields:
        doms = sorted({d.strip().lower().lstrip("@") for d in fields["domains"] or [] if isinstance(d, str) and d.strip()})
        if any(not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", d) or d in FREE_MAIL for d in doms):
            raise ContactError(422, "A company domain is a company's own mail domain (not a free-mail one).")
        sets.append("domains_json=?")
        args.append(json.dumps(doms))
    for key, n in (("phone", 40), ("notes", 2000)):
        if key in fields:
            sets.append(f"{key}=?")
            args.append(_s(fields[key], n) if key == "phone" else str(fields[key] or "")[:n])
    if not sets:
        raise ContactError(422, "Nothing to change.")
    with connection() as conn:
        n = conn.execute(f"UPDATE companies SET {', '.join(sets)}, edited=1, updated=? WHERE id=?",
                         (*args, time.time(), cid)).rowcount
        row = conn.execute("SELECT * FROM companies WHERE id=?", (cid,)).fetchone()
    if not n or row is None:
        raise ContactError(404, "No such company.")
    return _company(row)


def add_company(fields: dict) -> dict:
    name = _s(fields.get("name"), 160)
    if not name:
        raise ContactError(422, "A company needs a name.")
    with connection() as conn:
        if _find_company(conn, name=name) is not None:
            raise ContactError(409, "A company with that name is already in the directory.")
        cid = upsert_company(conn, name=name, kind=fields.get("kind") or "other")
    return update_company(cid, {k: v for k, v in fields.items() if k in ("kind", "domains", "phone", "notes")}) \
        if any(k in fields for k in ("kind", "domains", "phone", "notes")) else _company_by_id(cid)


def _company_by_id(cid: str) -> dict:
    with connection() as conn:
        row = conn.execute("SELECT * FROM companies WHERE id=?", (cid,)).fetchone()
    if row is None:
        raise ContactError(404, "No such company.")
    return _company(row)


def save_person(pid: str | None, fields: dict) -> dict:
    """Edit a person (pid) or add one (pid None)."""
    email = (fields.get("email") or "").strip().lower() if "email" in fields else None
    if email is not None and email and not re.fullmatch(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+", email):
        raise ContactError(422, "That is not an email address.")
    now = time.time()
    with connection() as conn:
        if "company_id" in fields and fields["company_id"] and conn.execute(
                "SELECT 1 FROM companies WHERE id=?", (fields["company_id"],)).fetchone() is None:
            raise ContactError(422, "No such company.")
        if email and conn.execute("SELECT 1 FROM people WHERE email=? AND id!=?", (email, pid or "")).fetchone():
            raise ContactError(409, "Someone in the directory already has that address.")
        if pid is None:
            if not email and not _s(fields.get("name")):
                raise ContactError(422, "A person needs a name or an email address.")
            pid = "pe_" + uuid.uuid4().hex[:16]
            conn.execute("INSERT INTO people (id,company_id,name,email,phone,role,edited,created,updated) "
                         "VALUES (?,?,?,?,?,?,1,?,?)",
                         (pid, fields.get("company_id") or None, _s(fields.get("name"), 120), email or "",
                          _s(fields.get("phone"), 40), _s(fields.get("role"), 80), now, now))
        else:
            sets, args = [], []
            for key, n in (("name", 120), ("phone", 40), ("role", 80)):
                if key in fields:
                    sets.append(f"{key}=?")
                    args.append(_s(fields[key], n))
            if email is not None:
                sets.append("email=?")
                args.append(email)
            if "company_id" in fields:
                sets.append("company_id=?")
                args.append(fields["company_id"] or None)
            if not sets:
                raise ContactError(422, "Nothing to change.")
            if not conn.execute(f"UPDATE people SET {', '.join(sets)}, edited=1, updated=? WHERE id=?",
                                (*args, now, pid)).rowcount:
                raise ContactError(404, "No such person.")
        row = conn.execute("SELECT * FROM people WHERE id=?", (pid,)).fetchone()
    return _person(row)


def delete_person(pid: str) -> None:
    with connection() as conn:
        if not conn.execute("DELETE FROM people WHERE id=?", (pid,)).rowcount:
            raise ContactError(404, "No such person.")


def merge_companies(keep: str, drop: str) -> dict:
    """``drop`` folds into ``keep``: its people move over, its domains join, and it is gone. Kept fields win."""
    if keep == drop:
        raise ContactError(422, "Pick two different companies.")
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        a = conn.execute("SELECT * FROM companies WHERE id=?", (keep,)).fetchone()
        b = conn.execute("SELECT * FROM companies WHERE id=?", (drop,)).fetchone()
        if a is None or b is None:
            conn.execute("ROLLBACK")
            raise ContactError(404, "No such company.")
        domains = sorted(set(json.loads(a["domains_json"])) | set(json.loads(b["domains_json"])))
        conn.execute("UPDATE companies SET domains_json=?, phone=CASE WHEN phone='' THEN ? ELSE phone END, "
                     "kind=CASE WHEN kind='other' THEN ? ELSE kind END, "
                     "notes=CASE WHEN notes='' THEN ? WHEN ?='' THEN notes ELSE notes || char(10) || ? END, "
                     "edited=1, updated=? WHERE id=?",
                     (json.dumps(domains), b["phone"], b["kind"], b["notes"], b["notes"], b["notes"], time.time(), keep))
        conn.execute("UPDATE people SET company_id=? WHERE company_id=?", (keep, drop))
        conn.execute("DELETE FROM companies WHERE id=?", (drop,))
        conn.execute("COMMIT")
        row = conn.execute("SELECT * FROM companies WHERE id=?", (keep,)).fetchone()
    return _company(row)


def likely_duplicates() -> list[dict]:
    """Pairs a person may want to merge: the same name once suffixes and punctuation are gone, or one name inside the
    other ("Fictional Builders" / "Fictional Builders Southeast"). Offered, never merged on their own."""
    with connection() as conn:
        cos = [_company(r) | {"norm": r["norm"]} for r in conn.execute("SELECT * FROM companies ORDER BY created")]
    pairs = []
    for i, a in enumerate(cos):
        for b in cos[i + 1:]:
            if not a["norm"] or not b["norm"]:
                continue
            short, long_ = sorted((a["norm"], b["norm"]), key=len)
            if a["norm"] == b["norm"] or (len(short) >= 6 and re.search(r"(?<![a-z0-9])" + re.escape(short) + r"(?![a-z0-9])", long_)):
                pairs.append({"keep": a["id"], "drop": b["id"], "names": [a["name"], b["name"]]})
    return pairs[:50]
