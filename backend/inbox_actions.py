"""Inbox actions: the one step a piece of mail asks the estimating team to take, offered as a single click.

owner 2026-10-20: "people could forward the email to thier workspace emails in the domain so an agebt could kick off a
project or do an addendumn or add rfq and pricing as it comes in". Mail reaches the company inbox (inbox.py); the
assistant's triage reads it and pulls out what the mail says (``extract``). From that, ``propose`` names ONE action:

  start_project  a bid invite: create the project with the GC, contact, bid date and address the mail gives, add the plan
                 and spec files it carries (or links the server can fetch without a sign-in), start reading the plans
  add_addendum   an addendum for a project we have: add its files as documents (a sheet with the same name becomes a new
                 revision), list it on the proposal's acknowledged addenda, and say what changed
  apply_quote    a vendor's quote: each priced line matched to the estimate line it prices, applied as a project price,
                 and the quote PDF kept with the project

owner 2026-10-21: contractors get mail from GCs, subs and vendors, and the app has to handle all of it. Added:

  apply_sub_quote     a sub's bid (a GC user receiving it): a subcontract line on the estimate with the sub's base amount,
                      its alternates on the matching bid alternates, its exclusions as the line's note
  mark_awarded        an award / intent to award / LOI: the project is won (the bid is frozen as awarded, as the Won
                      button does), with the amount and PO number the mail states
  record_customer_po  a PO or subcontract to us: its number, amount, date, retainage and scope on the project, the
                      document kept, and the project marked won if it was not
  log_change_order    a GC's change order request / PCO / CO / CCD: a draft in the project's numbered change-order ledger
                      (change_orders.py, priced on the Estimate tab against the bid as submitted) carrying the GC's
                      number and documents, and the takeoff saved as it stands before the change
  record_bid_result   a lost / cancelled / postponed notice: the result and note on the project (lost sets the status);
                      prices are never touched
  add_schedule_note   a mobilization or schedule notice: its dates on the project's timeline
  acknowledge_po      a vendor confirming a purchase order we sent (purchase_orders.py): that PO becomes acknowledged,
                      with the ship date and backorders the mail states; matched by the reply's thread or the PO number

Amounts come only from what the mail says (``clean_extract`` with ``grounding`` keeps an amount only when the mail's text
states it); a missing amount stays empty for the person to fill.

``propose`` is read-only; ``execute`` runs only on a person's click (the route refuses the assistant), once per message.
RFI answers keep their own path (the Inbox's "Use as the RFI answer").

Owner 2026-10-26: plans and specs emailed in should be read before anyone opens the app. One exception runs on its own,
behind the company switch Settings → Mail → Auto-import (default on): ``auto_import`` starts the project for a bid
invite from a verified sender that carries its documents and matches no existing project. Its files are typed by the
Plan Indexer when it indexes them (its documents[]), so spec books go to the spec reader and drawings to the plan reader,
and the team is told
when both are read (job_alerts "plans"). Every other action still waits for a click.
"""
from __future__ import annotations

import difflib
import ipaddress
import json
import re
import socket
import time
from pathlib import Path
from urllib.parse import urlparse

ACTIONS = ("start_project", "add_addendum", "apply_quote", "apply_sub_quote", "mark_awarded", "record_customer_po",
           "log_change_order", "record_bid_result", "add_schedule_note", "acknowledge_po")
CATEGORIES = ("bid_invite", "addendum", "rfi_answer", "vendor_quote", "sub_quote", "award", "customer_po",
              "change_order_request", "bid_result", "schedule", "po_acknowledgement", "question", "other")
CO_KINDS = ("request", "pco", "co", "ccd")
RESULTS = ("lost", "cancelled", "postponed")
PLAN_EXTS = (".pdf", ".zip", ".png", ".jpg", ".jpeg", ".tif", ".tiff")
LINK_MAX_BYTES = 250 * 1024 * 1024
LINK_TIMEOUT_S = 60.0
LINKS_MAX = 5
MATCH_RATIO = 0.82           # a project name this close to the mail's project name is the same project
QUOTE_CLOSE = 0.75           # a quote line this close to an estimate label is offered, not applied


class ActionError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def _s(v, n: int = 300) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def clean_category(raw) -> str:
    """The triage's category, one of CATEGORIES ("vendor", the name before 2026-10-21, reads as vendor_quote)."""
    cat = str(raw or "").strip().lower()
    cat = "vendor_quote" if cat == "vendor" else cat
    return cat if cat in CATEGORIES else "other"


def _date(v) -> str:
    d = _s(v, 10)
    return d if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) else ""


def _time(v) -> str:
    t = _s(v, 5)
    return t if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) else ""


_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> set:
    out = set()
    for m in _NUM.finditer(text or ""):
        try:
            out.add(round(float(m.group(0).replace(",", "")), 2))
        except ValueError:
            continue
    return out


def amount(v, grounding: str | None = None) -> float | None:
    """A money amount the mail wrote ("$48,200.00", "(2,150)", "-$2,150") as a number, or None. With ``grounding`` (the
    text the model read) the number must appear in it: an amount the mail does not state is never kept."""
    if isinstance(v, bool):
        return None
    text = _s(v, 40)
    m = _NUM.search(text)
    if not m:
        return None
    try:
        value = float(m.group(0).replace(",", ""))
    except ValueError:
        return None
    if grounding is not None and round(value, 2) not in _numbers(grounding):
        return None
    low = text.lower()
    negative = text.lstrip().startswith(("-", "(", "–")) or "deduct" in low or "credit" in low
    return round(-value if negative else value, 2)


def clean_extract(raw, grounding: str | None = None) -> dict:
    """The triage's extract, typed and bounded (it is model output: nothing here is trusted beyond its shape). With
    ``grounding`` (the message and attachment text the model read), an amount is kept only when that text states it."""
    raw = raw if isinstance(raw, dict) else {}
    out = {k: _s(raw.get(k), 300) for k in ("project_name", "project_number", "gc_company", "gc_contact", "gc_email",
                                             "gc_phone", "address", "addendum_number", "vendor_company", "sub_company",
                                             "trade", "po_number", "co_number", "co_title", "requested_by",
                                             "result_note", "prebid_meeting", "site_walk")}
    out["scope_note"] = _s(raw.get("scope_note"), 1200)
    out["bid_due_date"] = _date(raw.get("bid_due_date"))
    out["bid_due_time"] = _time(raw.get("bid_due_time"))
    for key in ("valid_through", "award_date", "respond_by", "ship_date"):
        out[key] = _date(raw.get(key))
    out["backorders"] = [_s(x, 300) for x in (raw.get("backorders") or []) if isinstance(x, str) and _s(x)][:40]
    out["links"] = [u for u in (_s(x, 2000) for x in (raw.get("links") or []) if isinstance(x, str))
                    if re.match(r"^https?://", u)][:LINKS_MAX]
    out["bid_packages"] = [_s(x, 120) for x in (raw.get("bid_packages") or []) if isinstance(x, str) and _s(x)][:30]
    out["exclusions"] = [_s(x, 400) for x in (raw.get("exclusions") or []) if isinstance(x, str) and _s(x)][:40]
    for key in ("base_amount", "contract_amount", "co_amount"):
        out[key] = amount(raw.get(key), grounding)
    try:
        ret = float(str(raw.get("retainage_pct") or "").strip().rstrip("%"))
        out["retainage_pct"] = ret if 0 <= ret <= 100 and (grounding is None or round(ret, 2) in _numbers(grounding)) else None
    except ValueError:
        out["retainage_pct"] = None
    alts = []
    for a in raw.get("alternates") or []:
        if isinstance(a, dict) and (_s(a.get("label")) or _s(a.get("description"))):
            alts.append({"label": _s(a.get("label"), 60), "description": _s(a.get("description"), 300),
                         "amount": amount(a.get("amount"), grounding)})
    out["alternates"] = alts[:20]
    kind = _s(raw.get("co_kind"), 10).lower()
    out["co_kind"] = kind if kind in CO_KINDS else ""
    result = _s(raw.get("result"), 12).lower().replace("_", " ")
    out["result"] = "lost" if result == "not low" else result if result in RESULTS else ""
    events = []
    for e in raw.get("events") or []:
        if isinstance(e, dict) and _s(e.get("what")) and _date(e.get("date")):
            events.append({"what": _s(e.get("what"), 200), "date": _date(e.get("date")), "time": _time(e.get("time"))})
    out["events"] = events[:20]
    lines = []
    for q in raw.get("quote_lines") or []:
        if not isinstance(q, dict):
            continue
        try:
            price = float(q.get("price"))
        except (TypeError, ValueError):
            continue
        if price > 0 and _s(q.get("item")):
            lines.append({"item": _s(q.get("item"), 200), "price": round(price, 4), "unit": _s(q.get("unit"), 8).upper()})
    out["quote_lines"] = lines[:200]
    return out


def enabled() -> bool:
    import settings
    return settings.get_settings().get("inbox_actions", "on") == "on"


# ── which project a message is about ─────────────────────────────────────────

def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _subject_key(subject: str) -> str:
    return _norm(re.sub(r"^\s*((re|fw|fwd|aw|wg)\s*:\s*)+", "", subject or "", flags=re.I))


def _conversation_project(msg: dict) -> str:
    """The project an earlier message of the same conversation (same subject once Re:/Fwd: are gone) was applied to.
    A GC's reply chain about one job keeps landing on that job."""
    import inbox
    key = _subject_key(msg.get("subject") or "")
    if len(key) < 6:
        return ""
    try:
        with inbox.connection() as conn:
            rows = conn.execute("SELECT subject, project_id, action_json FROM messages WHERE id!=? AND "
                                "(action_json IS NOT NULL OR project_id IS NOT NULL) ORDER BY stored_at DESC LIMIT 500",
                                (msg.get("id") or "",)).fetchall()
    except Exception:  # noqa: BLE001 - no history: no conversation match
        return ""
    found = set()
    for r in rows:
        if _subject_key(r["subject"]) != key:
            continue
        done = json.loads(r["action_json"]) if r["action_json"] else {}
        pid = ((done.get("result") or {}).get("project_id")) or r["project_id"] or ""
        if pid:
            found.add(pid)
    return found.pop() if len(found) == 1 else ""


def _company_is_gc(company: dict, rec: dict) -> bool:
    import contacts
    if contacts.norm_name(rec.get("gc") or "") and contacts.norm_name(rec.get("gc") or "") == contacts.norm_name(company.get("name") or ""):
        return True
    dom = contacts.domain_of((rec.get("gc_email") or "").lower())
    return bool(dom) and dom in (company.get("domains") or [])


def _address_key(addr: str) -> str:
    """'100 Maple St, Springfield' -> '100 maple': the street number and the first word of the street name."""
    m = re.match(r"\s*(\d{1,6})\s+([a-z0-9]+)", _norm(addr))
    return f"{m.group(1)} {m.group(2)}" if m else ""


def match_project(msg: dict, ext: dict) -> tuple[str, list[dict]]:
    """(the project the message is about, or "", [{id, name}] the closest candidates). A reply to an email this workspace
    sent (an RFQ or an RFI) names its project, and so does an earlier message of the same conversation that was applied
    to one; otherwise the project number, the jobsite address, the project name in the mail, or the sender (the GC email
    on the project, or a sender whose company is the project's GC in the contacts directory) decides, and only one clear
    match counts."""
    import store
    thread = msg.get("thread") or {}
    if thread.get("project_id") and store.get_project(thread["project_id"]):
        return thread["project_id"], []
    earlier = _conversation_project(msg)
    if earlier and store.get_project(earlier) and not (store.get_project(earlier) or {}).get("archived"):
        return earlier, []
    text = _norm(f"{msg.get('subject', '')} {ext.get('project_name', '')} {msg.get('body', '')[:4000]}")
    sender = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", msg.get("from") or "")
    sender = sender.group(0).lower() if sender else ""
    company = None
    try:
        import contacts
        company = contacts.company_for_email(sender) if sender else None
    except Exception:  # noqa: BLE001 - no directory: name and number still decide
        company = None
    address = _address_key(ext.get("address") or "")
    scored = []
    for rec in store.list_projects():
        if not isinstance(rec, dict) or rec.get("archived"):
            continue
        name = _norm(rec.get("name", ""))
        score = 0.0
        rec_addr = _address_key(rec.get("address") or "")
        if ext.get("project_number") and _norm(ext["project_number"]) and _norm(ext["project_number"]) in _norm(
                f"{rec.get('name', '')} {rec.get('project_number', '')}"):
            score = 1.0
        elif rec_addr and (rec_addr == address or re.search(r"(?<![a-z0-9])" + re.escape(rec_addr) + r"(?![a-z0-9])", text)):
            score = 0.97
        elif name and len(name) >= 5 and re.search(r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])", text):
            score = 0.95
        elif ext.get("project_name"):
            score = difflib.SequenceMatcher(None, _norm(ext["project_name"]), name).ratio()
        if sender and (rec.get("gc_email") or "").lower() == sender:
            score += 0.1
        elif company and company.get("kind") == "gc" and _company_is_gc(company, rec):
            score += 0.08          # the sender works for this project's GC: more likely, never decisive alone
        if score > 0.5:
            scored.append((score, rec))
    scored.sort(key=lambda x: -x[0])
    cands = [{"id": r["id"], "name": r.get("name", "")} for _s_, r in scored[:5]]
    if scored and scored[0][0] >= MATCH_RATIO and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.05):
        return scored[0][1]["id"], cands
    return "", cands


# ── what the message asks for ─────────────────────────────────────────────────

def _plan_files(msg: dict) -> list[str]:
    return [f["name"] for f in msg.get("files") or [] if str(f.get("name", "")).lower().endswith(PLAN_EXTS)]


def _project_name(msg: dict, ext: dict) -> str:
    if ext.get("project_name"):
        return ext["project_name"][:200]
    subject = re.sub(r"^\s*((re|fw|fwd)\s*:\s*)+", "", msg.get("subject") or "", flags=re.I)
    subject = re.sub(r"^\s*(invitation to bid|itb|request for (bid|proposal)s?|bid invite)\s*[:\-–]\s*", "", subject, flags=re.I)
    return _s(subject, 200) or "New project from email"


def propose(msg: dict) -> dict | None:
    """The one action this message offers, or None. Read-only: nothing is created, added or priced here."""
    if not msg or not enabled():
        return None
    done = msg.get("action_done")
    if done:
        return {**done, "state": "done"}
    t = msg.get("triage") or {}
    cat = clean_category(t.get("category"))
    ext = {**clean_extract(None), **(t.get("extract") or {})}   # an extract stored before a field existed reads it empty
    thread = msg.get("thread") or {}
    files = _plan_files(msg)
    if cat == "rfi_answer" or thread.get("kind") in ("rfi", "rfi_package"):
        return None
    if cat == "sub_quote":
        pid, cands = match_project(msg, ext)
        who = ext.get("sub_company") or "the sub"
        alts = ext.get("alternates") or []
        return {"kind": "apply_sub_quote", "state": "proposed", "project_id": pid, "candidates": cands,
                "title": f"Add {who}'s bid to the estimate" + (f" of {_name_of(pid)}" if pid else ""),
                "detail": ("Adds a subcontract line" + (f" for {ext['trade']}" if ext.get("trade") else "") + " at "
                           + (_money(ext.get("base_amount")) if ext.get("base_amount") is not None else
                              "no price (the mail states no base amount: enter it on the Estimate tab)")
                           + (f"; {len(alts)} alternate(s) on the matching bid alternates" if alts else "")
                           + ("; the exclusions go in the line's note" if ext.get("exclusions") else "")
                           + ". The quote file is kept with the project."),
                "sub": {k: ext.get(k) for k in ("sub_company", "trade", "base_amount", "alternates", "exclusions",
                                                "valid_through")}, "files": files}
    if cat in ("award", "customer_po"):
        pid, cands = match_project(msg, ext)
        po = cat == "customer_po"
        amt = ext.get("contract_amount")
        return {"kind": "record_customer_po" if po else "mark_awarded", "state": "proposed", "project_id": pid,
                "candidates": cands,
                "title": ((f"Record PO {ext['po_number']}" if ext.get("po_number") else "Record the PO / subcontract")
                          if po else "Mark the project won") + (f" on {_name_of(pid)}" if pid else ""),
                "detail": (("Records the PO or subcontract on the project (number, amount, date, retainage, scope) and "
                            "keeps the document; marks the project won if it is not yet."
                            if po else "Marks the project won and freezes the bid as awarded, as the Won button does.")
                           + (f" Amount stated: {_money(amt)}." if amt is not None else " The mail states no amount.")),
                "award": {k: ext.get(k) for k in ("po_number", "contract_amount", "award_date", "retainage_pct",
                                                  "scope_note")}, "files": files}
    if cat == "change_order_request":
        pid, cands = match_project(msg, ext)
        label = " ".join(x for x in ((ext.get("co_kind") or "").upper(), ext.get("co_number") or "") if x) or "change order"
        return {"kind": "log_change_order", "state": "proposed", "project_id": pid, "candidates": cands,
                "title": f"Log {label}" + (f" on {_name_of(pid)}" if pid else ""),
                "detail": ("Adds a draft change order with the GC's number to the project's change orders, keeps the "
                           "document, and saves the takeoff as it stands so the change can be measured against it. "
                           "Nothing is priced: price it on the Estimate tab."
                           + (f" Pricing is due {ext['respond_by']}." if ext.get("respond_by") else "")),
                "change_order": {k: ext.get(k) for k in ("co_number", "co_kind", "co_title", "co_amount", "requested_by",
                                                         "respond_by", "scope_note")}, "files": files}
    if cat == "bid_result" and ext.get("result"):
        pid, cands = match_project(msg, ext)
        res = ext["result"]
        return {"kind": "record_bid_result", "state": "proposed", "project_id": pid, "candidates": cands,
                "title": {"lost": "Mark the bid lost", "cancelled": "Record the project as cancelled",
                          "postponed": "Record the project as postponed"}[res] + (f": {_name_of(pid)}" if pid else ""),
                "detail": ("Records the result and the sender's note on the project"
                           + (" and sets its status to lost" if res == "lost" else "") + ". Prices are not touched."),
                "result": {"result": res, "note": ext.get("result_note") or ""}}
    if cat == "schedule" and ext.get("events"):
        pid, cands = match_project(msg, ext)
        return {"kind": "add_schedule_note", "state": "proposed", "project_id": pid, "candidates": cands,
                "title": "Add the dates to the project timeline" + (f" of {_name_of(pid)}" if pid else ""),
                "detail": "; ".join(f"{e['what']}: {e['date']}" + (f" {e['time']}" if e.get("time") else "")
                                    for e in ext["events"]),
                "events": ext["events"]}
    if cat == "po_acknowledgement":
        found = _po_for(msg, ext, thread)
        if found is None:
            return None   # no PO of ours has that number (or two do): the person reads it
        pid, po = found
        ack = {"ship_date": ext.get("ship_date") or "", "backorders": ext.get("backorders") or []}
        return {"kind": "acknowledge_po", "state": "proposed", "project_id": pid, "candidates": [],
                "po_id": po["id"], "po_number": po["number"],
                "title": f"Mark {po['number']} acknowledged" + (f" on {_name_of(pid)}" if pid else ""),
                "detail": (f"{po['vendor']} confirms {po['number']}"
                           + (f", shipping {ack['ship_date']}" if ack["ship_date"] else "; the mail states no ship date")
                           + (f"; backordered: {'; '.join(ack['backorders'])}" if ack["backorders"] else "") + ". "
                           + ("The purchase order becomes acknowledged." if po["status"] in ("draft", "sent") else
                              f"It stays {po['status'].replace('_', ' ')}; the acknowledgement is logged on it.")),
                "ack": ack}
    if thread.get("kind") == "rfq" or (cat == "vendor_quote" and (ext.get("quote_lines") or files)):
        pid, cands = match_project(msg, ext)
        return {"kind": "apply_quote", "state": "proposed", "project_id": pid, "candidates": cands,
                "title": "Apply the quoted prices" + (f" to {_name_of(pid)}" if pid else ""),
                "detail": (f"{len(ext.get('quote_lines') or [])} priced line(s) read from the quote; each is matched to "
                           "the estimate line it prices before anything changes. The quote file is kept with the project."),
                "quote_lines": ext.get("quote_lines") or [], "files": files}
    if cat == "addendum":
        pid, cands = match_project(msg, ext)
        n = ext.get("addendum_number") or ""
        return {"kind": "add_addendum", "state": "proposed", "project_id": pid, "candidates": cands,
                "title": f"Add addendum {n}".rstrip() + (f" to {_name_of(pid)}" if pid else ""),
                "detail": ("Adds its files as documents (a sheet with the same name becomes the new revision), lists it "
                           "on the proposal's acknowledged addenda, and summarizes what changed."),
                "files": files, "links": ext.get("links") or [], "addendum_number": n}
    if cat == "bid_invite":
        name = _project_name(msg, ext)
        pid, cands = match_project(msg, ext)
        return {"kind": "start_project", "state": "proposed", "project_id": "", "candidates": cands,
                "existing": pid, "title": f"Start project {name}",
                "detail": ("Creates the project with the GC, contact, bid date and time, bid packages and address from the "
                           "mail, adds its plan and spec files, and starts reading the plans." + (
                               f" A project that looks like the same job already exists: {_name_of(pid)}." if pid else "")),
                "fields": {"name": name, **{k: ext.get(k, "") for k in (
                    "gc_company", "gc_contact", "gc_email", "gc_phone", "bid_due_date", "bid_due_time", "address",
                    "project_number", "prebid_meeting", "site_walk")}, "bid_packages": ext.get("bid_packages") or []},
                "files": files, "links": ext.get("links") or []}
    return None


def _po_for(msg: dict, ext: dict, thread: dict) -> tuple[str, dict] | None:
    """The purchase order a vendor's mail is about: the PO the reply threads to (we sent it from a connected mailbox),
    else the one PO of ours with the number the mail quotes."""
    import purchase_orders
    from fastapi import HTTPException
    if thread.get("kind") == "po" and thread.get("project_id") and thread.get("ref_id"):
        try:
            return thread["project_id"], purchase_orders.read(thread["project_id"], thread["ref_id"])
        except HTTPException:
            pass
    for number in [ext.get("po_number") or ""] + purchase_orders.numbers_in(f"{msg.get('subject') or ''}\n{msg.get('body') or ''}"):
        if number:
            hit = purchase_orders.find_by_number(number)
            if hit:
                return hit
    return None


def _money(v) -> str:
    if v is None:
        return ""
    return ("\u2212" if v < 0 else "") + f"${abs(v):,.2f}"


def _name_of(project_id: str) -> str:
    import store
    rec = store.get_project(project_id) if project_id else None
    return (rec or {}).get("name") or project_id


# ── fetching a plan link the mail gives ───────────────────────────────────────

class LinkRefused(Exception):
    pass


def _public_host(host: str) -> None:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        raise LinkRefused(f"{host} does not resolve") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise LinkRefused(f"{host} is not a public address")


def _connected_public(response) -> None:
    """The address the request actually connected to is public too. The name is checked before the request, but the
    client resolves it again to connect: a name that answers a public address first and a private one second would
    otherwise reach the private network. No body is read before this check."""
    stream = (getattr(response, "extensions", None) or {}).get("network_stream")
    addr = stream.get_extra_info("server_addr") if stream is not None else None
    if addr:
        try:
            ip = ipaddress.ip_address(addr[0])
        except ValueError:
            return
        if not ip.is_global:
            raise LinkRefused("the link connected to an address that is not public")


def fetch_link(url: str, *, client=None) -> tuple[str, bytes]:
    """(file name, bytes) of a plan/spec link the server can fetch WITHOUT a sign-in: a public http(s) address (every
    redirect re-checked), a PDF or zip body, within LINK_MAX_BYTES. A page that wants a sign-in (HTML back) is refused
    with the reason, for the person to download and forward or upload themselves."""
    import httpx
    own = client is None
    client = client or httpx.Client(timeout=LINK_TIMEOUT_S, follow_redirects=False)
    try:
        for _ in range(4):
            parts = urlparse(url)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise LinkRefused("not an http(s) link")
            _public_host(parts.hostname)
            with client.stream("GET", url) as r:
                _connected_public(r)
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    url = str(httpx.URL(url).join(r.headers["location"]))
                    continue
                if r.status_code != 200:
                    raise LinkRefused(f"the link answered {r.status_code}")
                ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
                if ctype.startswith("text/html"):
                    raise LinkRefused("the link opens a web page (it probably needs a sign-in): download the files "
                                      "and forward or upload them")
                body = bytearray()
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > LINK_MAX_BYTES:
                        raise LinkRefused("the file is larger than the upload limit")
                data = bytes(body)
                if not (data.startswith(b"%PDF") or data.startswith(b"PK")):
                    raise LinkRefused("the link is not a PDF or a zip")
                name = Path(parts.path).name or "download"
                cd = r.headers.get("content-disposition") or ""
                m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', cd)
                if m:
                    name = Path(m.group(1)).name
                if not name.lower().endswith((".pdf", ".zip")):
                    name += ".pdf" if data.startswith(b"%PDF") else ".zip"
                return name, data
        raise LinkRefused("too many redirects")
    finally:
        if own:
            client.close()


def _gather(msg: dict, links: list[str]) -> tuple[list, list[dict]]:
    """[(name, bytes)] of the message's plan files plus the links fetched, and [{link, why}] for the links refused."""
    import inbox
    files = []
    for name in _plan_files(msg):
        path = inbox.file_path(msg["id"], name)
        if path is not None:
            files.append((name, path.read_bytes()))
    refused = []
    for url in links[:LINKS_MAX]:
        try:
            files.append(fetch_link(url))
        except LinkRefused as e:
            refused.append({"link": url, "why": str(e)})
        except Exception as e:  # noqa: BLE001 - one bad link never sinks the action
            refused.append({"link": url, "why": f"could not be fetched ({type(e).__name__})"})
    return files, refused


# ── quotes → estimate prices ──────────────────────────────────────────────────

def _unit(u: str) -> str:
    u = (u or "").strip().lower().rstrip(".")
    return {"sqft": "sf", "sq ft": "sf", "ft2": "sf", "sqyd": "sy", "sq yd": "sy", "yd2": "sy", "lnft": "lf", "lin ft": "lf",
            "each": "ea", "pc": "ea", "pcs": "ea"}.get(u, u)


def map_quote(model, lines: list[dict]) -> list[dict]:
    """Each quote line → the estimate's material label it prices: the label itself, or the one estimate label the line
    names (a finish tag like LVT-1 inside "LVT-1 Mohawk Pivotal 6x48"); a close name is offered for the person to confirm
    and never applied. The price is converted between SY and SF when the line is in the other unit; any other unit
    mismatch is left unapplied with the reason."""
    from agent_runtime import protected_actions
    import pricing
    labels = protected_actions.price_labels(model, "finish_price")
    units: dict = {}
    for ln in getattr(model, "estimate_lines", None) or []:
        if ln.role != "labor":
            units.setdefault(" ".join(str(pricing._price_label(ln)).lower().split()), (ln.unit or "").lower())
    out = []
    for q in lines:
        item = " ".join(q["item"].lower().split())
        label, how = "", ""
        if item in labels:
            label, how = item, "label"
        else:
            named = [l for l in labels if re.search(r"(?<![\w-])" + re.escape(l) + r"(?![\w-])", item)]
            if len(named) == 1:
                label, how = named[0], "tag"
            else:
                close = difflib.get_close_matches(item, labels, n=1, cutoff=QUOTE_CLOSE)
                if close:
                    label, how = close[0], "close"
        row = {**q, "label": label, "how": how, "apply": how in ("label", "tag")}
        if label:
            qu, lu = _unit(q.get("unit")), units.get(label, "")
            price = float(q["price"])
            if qu and lu and qu != lu:
                if (qu, lu) == ("sy", "sf"):
                    price = price / 9.0
                elif (qu, lu) == ("sf", "sy"):
                    price = price * 9.0
                else:
                    row.update(apply=False, why=f"the quote is per {qu.upper()}, the estimate line per {lu.upper()}")
            row["price_per_line_unit"] = round(price, 4)
            row["line_unit"] = lu
        else:
            row["why"] = "no estimate line prices under this name"
        if how == "close":
            row["why"] = f"closest estimate line is {label!r}: confirm it on the Estimate tab"
        out.append(row)
    return out


# ── running an action (a person's click) ──────────────────────────────────────

def execute(message_id: str, kind: str, user: dict, project_id: str = "") -> dict:
    """Run the action a person confirmed. Once per message: a second click returns the first result."""
    import inbox
    if kind not in ACTIONS:
        raise ActionError(422, "unknown action")
    if (user or {}).get("role") in ("agent", "service"):
        raise ActionError(403, "A person confirms inbox actions; the assistant can only propose them.")
    if not enabled():
        raise ActionError(403, "Inbox actions are off for this company (Settings → Mail).")
    msg = inbox.get_message(message_id)
    if msg is None:
        raise ActionError(404, "no such message")
    if msg.get("action_done"):
        return {**msg["action_done"], "replayed": True}
    offered = propose(msg) or {}
    if offered.get("kind") != kind:
        raise ActionError(409, "This message does not offer that action.")
    target = project_id or offered.get("project_id") or ""
    if kind != "start_project" and target:
        # The route is /api/inbox/..., outside the per-project gate: the person who clicks must be able to edit the
        # project the action writes to (a viewer must not mark a job won or add lines to its estimate).
        from project_access import can_access
        if not can_access(target, user or {}, "edit"):
            raise ActionError(403, "You can't change that project; ask its lead to apply this message.")
    if kind == "start_project":
        result = _start_project(msg, offered, user)
    else:
        result = {"add_addendum": _add_addendum, "apply_quote": _apply_quote, "apply_sub_quote": _apply_sub_quote,
                  "mark_awarded": _mark_awarded, "record_customer_po": _record_customer_po,
                  "log_change_order": _log_change_order, "record_bid_result": _record_bid_result,
                  "add_schedule_note": _add_schedule_note, "acknowledge_po": _acknowledge_po}[kind](msg, offered, target, user)
    state = {"kind": kind, "title": offered.get("title", ""), "at": time.time(),
             "by": (user or {}).get("name", ""), "result": result}
    inbox.set_action(message_id, state)
    return state


# ── auto-import: plans and specs read before anyone opens the app ────────────

def auto_import_on() -> bool:
    """Auto-import is automatic job-mail ingestion: a paid Kentucky AI feature (``mail_ingestion``) and a setting."""
    import settings
    if not (enabled() and settings.get_settings().get("inbox_auto_import", "on") == "on"):
        return False
    try:
        import kentucky_ai
        return kentucky_ai.has("mail_ingestion")
    except Exception:  # noqa: BLE001 - an unreadable account reads as off
        return False


def _owner(msg: dict) -> dict:
    """Whose board an auto-imported project lands on: the person whose own mailbox it came to; a shared mailbox and the
    company inbox address leave it unowned (the leads hear about it)."""
    if msg.get("mailbox_id"):
        from mailboxes import store as boxes
        box = boxes.get(msg["mailbox_id"]) or {}
        if not box.get("shared") and box.get("owner_name"):
            return {"name": box["owner_name"]}
    return {}


def auto_import(message_id: str) -> dict | None:
    """With Settings → Mail → Auto-import on, a bid invite that carries its plans or specs becomes a project with no click:
    the same start_project a person runs from the Inbox (inbox_actions.execute), files typed by their pages, both readers
    started. Only mail from a sender that passed SPF or DKIM, never for a job that already looks like a project here (the
    Inbox offers "Start project" with the match named instead), and only when there is something to read. Addenda, quotes
    and awards still wait for a person's click: they change a bid already being worked. None when nothing was done."""
    import inbox
    if not auto_import_on():
        return None
    msg = inbox.get_message(message_id)
    if not msg or msg.get("action_done") or not msg.get("authenticated"):
        return None
    offered = propose(msg) or {}
    if offered.get("kind") != "start_project" or offered.get("existing"):
        return None
    if not offered.get("files") and not offered.get("links"):
        return None
    gathered = _gather(msg, offered.get("links") or [])
    if not gathered[0]:
        return None          # links only, none fetchable without a sign-in: the person starts it and adds the plans
    result = _start_project(msg, offered, _owner(msg), gathered=gathered, auto=True)
    state = {"kind": "start_project", "title": offered.get("title", ""), "at": time.time(), "by": "Auto-import",
             "auto": True, "result": result}
    inbox.set_action(message_id, state)
    return state


def readiness(project_id: str) -> dict:
    """Where the project's reading stands, drawings and spec books together: what the Inbox card, the project's Home and
    the "plans and specs read" alert show. ``ready`` = every reader that has work is finished (a spec book that could not
    be read in full is finished with a note, never a blocker for the takeoff)."""
    import plan_index
    from specifications import intake, storage
    summary = plan_index.summary(project_id, sheets=False)
    plans = {"state": summary["state"], "files": len(summary.get("files") or []),
             "pages_read": int(summary.get("pages_read") or summary.get("pages_indexed") or 0),
             "pages_total": int(summary.get("pages_total") or 0),
             "rooms": int(((summary.get("graph") or {}).get("rooms")) or 0),
             "schedules": int(((summary.get("graph") or {}).get("tables")) or 0),
             # what could not be read, so a "ready" set never hides a failed file or scanned pages (UX audit #9)
             "failed_files": sum(1 for f in summary.get("files") or [] if f.get("error") and not f.get("superseded_by")),
             "scanned_pages": len(summary.get("scanned_pages") or [])}
    specs = []
    for row in storage.source_entries(project_id, specifications_only=True):
        try:
            st = intake.state(project_id, row["sha256"])
        except Exception:   # noqa: BLE001 - an unreadable intake record reads as not started
            st = {}
        cov = st.get("coverage") or {}
        specs.append({"name": row.get("name", ""), "sha256": row["sha256"], "state": st.get("state") or "not_started",
                      "pages_read": int(cov.get("pages_read") or 0), "message": st.get("message", "")})
    plans_done = plans["state"] in ("ready", "empty", "unavailable", "error")
    specs_done = all(s["state"] in ("ready", "partial", "error", "not_started") for s in specs)
    return {"plans": plans, "specifications": specs, "ready": plans_done and specs_done,
            "has_documents": bool(plans["files"] or specs)}


def _need_project(project_id: str) -> dict:
    import store
    rec = store.get_project(project_id) if project_id else None
    if rec is None:
        raise ActionError(422, "Pick the project this message is for.")
    return rec


def _start_project(msg: dict, offered: dict, user: dict, gathered: tuple | None = None, auto: bool = False) -> dict:
    import main
    import store
    from deps import acting_name
    f = offered.get("fields") or {}
    extra = dict(main._company_packages())
    if acting_name(user):
        extra["owner"] = acting_name(user)
    rec = store.create_project(f.get("name") or "New project from email", f.get("gc_company", ""), "",
                               main._iso_bid_date(f.get("bid_due_date", "")), **extra)
    info = {k: v for k, v in (("address", f.get("address")), ("gc_attn", f.get("gc_contact")),
                              ("gc_email", f.get("gc_email")), ("gc_phone", f.get("gc_phone")),
                              ("bid_due_time", f.get("bid_due_time")), ("project_number", f.get("project_number")),
                              ("bid_packages", f.get("bid_packages")), ("prebid_meeting", f.get("prebid_meeting")),
                              ("site_walk", f.get("site_walk"))) if v}
    info["from_inbox"] = {"message_id": msg["id"], "subject": _s(msg.get("subject"), 300), "from": _s(msg.get("from"), 320),
                          "auto": auto, "at": time.time()}
    store.update_project(rec["id"], **info)
    files, refused = gathered if gathered is not None else _gather(msg, offered.get("links") or [])
    got = main.ingest_source_bytes(rec["id"], files, classify=True) if files else None
    return {"project_id": rec["id"], "project_name": rec.get("name", ""), "documents_added": got["added"] if got else 0,
            **_roles(rec["id"]), "links_refused": refused, "auto": auto,
            "filled": sorted(k for k in info if k != "from_inbox") + [k for k in ("gc_company", "bid_due_date") if f.get(k)]}


def _roles(project_id: str) -> dict:
    """The project's current documents by the reader that takes them: {"specifications": [...], "drawings": [...]}."""
    import store
    from specifications.roles import describe
    specs, drawings, split = [], [], {}
    for row in (store.get_project(project_id) or {}).get("source_files", []):
        if not isinstance(row, dict) or row.get("superseded_by") or row.get("kind") == "attachment":
            continue
        role = describe(row)["role"]
        (specs if role == "specification" else drawings).append(row.get("name", ""))
        src = row.get("split_from") or {}
        if src.get("sha256"):
            entry = split.setdefault(src["sha256"], {"name": src.get("name", "")})
            entry["specifications" if role == "specification" else "drawings"] = src.get("pages_here", "")
    return {"specifications": specs, "drawings": drawings, "split": list(split.values())}


ADDENDUM_PROMPT = """You read an addendum a general contractor sent for a construction bid and tell the estimator, who bids
{trades}, what changed, in plain words. Answer with JSON only:
{{"summary": "two or three sentences: what the addendum changes",
 "scope_changes": ["each change that touches {trades} or the schedules and specifications for that work, as written"]}}
Only what the addendum says; never invent a change."""


def addendum_prompt(project_id: str) -> str:
    """The addendum prompt for this project's own trades (owner 2026-10-31: not flooring for every company)."""
    from project_scope import trade_label
    try:
        trades = trade_label(project_id)
    except Exception:  # noqa: BLE001 - a summary never fails the addendum
        trades = "Construction"
    return ADDENDUM_PROMPT.format(trades=trades if trades != "Construction" else "their trades")


def _sheet_numbers(project_id: str, names: list[str]) -> list[str]:
    """The project's sheet numbers the new files print (the sheets this addendum revises or adds over)."""
    import plan_index
    import store
    try:
        known = {str(s.get("sheet_no") or "").strip().upper() for s in plan_index.summary(project_id).get("sheets") or []}
    except Exception:  # noqa: BLE001 - no index yet: no sheet list
        known = set()
    known.discard("")
    if not known:
        return []
    import pdfdoc
    hits = set()
    for name in names:
        path = store.PROJECTS_DIR / project_id / "source" / name
        if not path.is_file() or path.suffix.lower() != ".pdf":
            continue
        try:
            with pdfdoc.open_pdf(path) as doc:
                for page in doc:
                    text = page.get_text().upper()
                    hits |= {k for k in known if re.search(r"(?<![\w.-])" + re.escape(k) + r"(?![\w-]|\.\d)", text)}
        except Exception:  # noqa: BLE001
            continue
    return sorted(hits)


def _add_addendum(msg: dict, offered: dict, project_id: str, user: dict) -> dict:
    import inbox
    import main
    import store
    _need_project(project_id)
    files, refused = _gather(msg, offered.get("links") or [])
    if not files:
        raise ActionError(422, "This message carries no plan or spec files to add" + (
            f" ({refused[0]['why']})" if refused else "") + ".")
    got = main.ingest_source_bytes(project_id, files, classify=True)
    new_names = [s["name"] for s in got["source_files"][-got["added"]:]] if got["added"] else []
    n = offered.get("addendum_number") or ""
    label = f"Addendum {n}".strip() if n else f"Addendum ({time.strftime('%Y-%m-%d')})"
    summary = {}
    try:
        summary = inbox._ask(inbox._context(msg), kind="addendum", instructions=addendum_prompt(project_id)) or {}
    except Exception:  # noqa: BLE001 - the files are in; the summary is a reading aid
        summary = {}
    entry = {"label": label, "at": time.time(), "from": msg.get("from", ""), "subject": msg.get("subject", ""),
             "files": new_names, "revised": [r["name"] + " (revises " + r["revises"] + ")" for r in got["revised"]],
             "sheets": _sheet_numbers(project_id, new_names), "summary": _s(summary.get("summary"), 1200),
             "scope_changes": [_s(c, 400) for c in (summary.get("scope_changes") or []) if _s(c)][:20],
             "message_id": msg["id"]}

    def write(rec):
        # filed only: acknowledging it on the proposal is the estimator's own act (addenda_ack, B07)
        rec["addenda_log"] = (list(rec.get("addenda_log") or []) + [entry])[-50:]
    store.mutate_project(project_id, write)
    return {"project_id": project_id, **{k: entry[k] for k in ("label", "files", "revised", "sheets", "summary",
                                                                  "scope_changes")},
            "documents_added": got["added"], "links_refused": refused}


def _apply_quote(msg: dict, offered: dict, project_id: str, user: dict) -> dict:
    import main
    from deps import actor_fields
    from modules.estimator_guide import pipeline
    from project_lock import project_write_lock
    _need_project(project_id)
    model = pipeline.load_model(project_id)
    if model is None:
        raise ActionError(422, "This project has no estimate yet: build it, then apply the quote.")
    mapped = map_quote(model, offered.get("quote_lines") or [])
    applied = []
    with project_write_lock(project_id):
        try:
            main._guard_locked(project_id, False)
        except Exception as e:  # noqa: BLE001 - a submitted bid is not re-priced from a mail
            raise ActionError(409, getattr(e, "detail", None) or "This bid is locked.") from e
        for row in mapped:
            if not row.get("apply"):
                continue
            pipeline.record_and_project(project_id, {"target": "finish_price", "id": None, "fields": {
                "label": row["label"], "price": row["price_per_line_unit"]}}, actor=actor_fields(user))
            applied.append({"label": row["label"], "price": row["price_per_line_unit"], "unit": row.get("line_unit", "")})
    return {"project_id": project_id, "applied": applied, "not_applied": [r for r in mapped if not r.get("apply")],
            "kept_files": _keep_files(msg, project_id, "vendor quote")}


def _keep_files(msg: dict, project_id: str, role: str) -> list[str]:
    """The message's PDFs kept with the project for the record (never read as drawings)."""
    import inbox
    import main
    kept = []
    for f in msg.get("files") or []:
        if str(f.get("name", "")).lower().endswith(".pdf"):
            path = inbox.file_path(msg["id"], f["name"])
            if path is not None and main.attach_bytes(project_id, f["name"], path.read_bytes(), role=role):
                kept.append(f["name"])
    return kept


def _pdf_names(msg: dict) -> list[str]:
    return [f["name"] for f in msg.get("files") or [] if str(f.get("name", "")).lower().endswith(".pdf")]


def _by(user: dict) -> str:
    from deps import acting_name
    return acting_name(user or {})


def _alt_key(label: str) -> str:
    """'ALT 1', 'Alternate #1', 'Add Alt No. 1' -> 'alt1'; 'VE-2' -> 've2'; anything else by its normalized text."""
    low = (label or "").lower()
    m = re.search(r"\b(ve|alt(?:ernate)?)\b\s*(?:no\.?|#)?\s*-?\s*(\d+)", low)
    if m:
        return ("ve" if m.group(1) == "ve" else "alt") + m.group(2)
    return _norm(low)


def _apply_sub_quote(msg: dict, offered: dict, project_id: str, user: dict) -> dict:
    """A sub's bid onto the estimate: one subcontract line at the base amount the mail states (unpriced when it states
    none), each alternate onto the bid alternate with the same number, exclusions in the line's note. A line per message:
    applying again is the replay of the first click, never a second line."""
    import main
    from deps import actor_fields
    from modules.estimator_guide import pipeline
    from project_lock import project_write_lock
    _need_project(project_id)
    model = pipeline.load_model(project_id)
    if model is None:
        raise ActionError(422, "This project has no estimate yet: build it, then add the sub's bid.")
    sub = offered.get("sub") or {}
    who = sub.get("sub_company") or "Subcontractor"
    trade = sub.get("trade") or ""
    # which addenda the sub says it priced, read from its own words (regex, free: research plan 3.6)
    import addenda_included
    import store as _store
    stated = addenda_included.missing(" ".join(str(x or "") for x in (msg.get("subject"), msg.get("body"),
                                                                       sub.get("scope_note"), sub.get("notes"))),
                                      addenda_included.recorded_numbers(_store.get_project(project_id) or {}))
    note = " ".join(x for x in (
        f"Bid by email from {msg.get('from', '')} ({str(msg.get('received_at') or '')[:10]}).",
        f"Valid through {sub['valid_through']}." if sub.get("valid_through") else "",
        (f"Addenda included: {', '.join(str(n) for n in stated['included']) or 'none'}." if stated["stated"] else
         "Addenda included: not stated.") if stated["recorded"] else "",
        (f"Addendum {', '.join(str(n) for n in stated['missing'])} not confirmed." if stated["missing"] else ""),
        ("Exclusions: " + "; ".join(sub["exclusions"])) if sub.get("exclusions") else "") if x)[:2000]
    alternates = {_alt_key(a.label): a for a in getattr(model, "alternates", None) or [] if _alt_key(a.label)}
    base_id = "sub_" + re.sub(r"[^\w]", "", msg["id"])[-16:]
    name = f"{who} — {trade}" if trade else who
    applied, not_applied = [], []
    with project_write_lock(project_id):
        try:
            main._guard_locked(project_id, False)
        except Exception as e:  # noqa: BLE001 - a submitted bid is not re-priced from a mail
            raise ActionError(409, getattr(e, "detail", None) or "This bid is locked.") from e
        base = sub.get("base_amount")
        fields = {"name": name, "note": note, "unit": "ls", "section": "subcontract", "qty": 1}
        if base is not None and base >= 0:
            fields["unit_cost"] = base
        pipeline.record_and_project(project_id, {"target": "addon_add", "id": base_id, "fields": fields},
                                    actor=actor_fields(user))
        applied.append({"line": name, "amount": fields.get("unit_cost")})
        for i, a in enumerate(sub.get("alternates") or []):
            label = a.get("label") or a.get("description") or f"alternate {i + 1}"
            alt = alternates.get(_alt_key(a.get("label") or ""))
            if alt is None:
                not_applied.append({"item": label, "why": "no bid alternate with that number on this estimate: add it "
                                                          "on the Bid tab, then enter this price"})
                continue
            if a.get("amount") is None:
                not_applied.append({"item": label, "why": "the mail states no amount for it"})
                continue
            amt = a["amount"]
            pipeline.record_and_project(project_id, {"target": "addon_add", "id": f"{base_id}_alt{i}", "fields": {
                "name": f"{who} — {alt.label or label}", "note": a.get("description") or "", "unit": "ls",
                "section": "subcontract", "qty": 1, "credit": amt < 0, "unit_cost": amt, "alternate": alt.id}},
                actor=actor_fields(user))
            applied.append({"line": f"{who} — {alt.label or label}", "amount": amt, "alternate": alt.label or label})
    return {"project_id": project_id, "applied": applied, "not_applied": not_applied, "unpriced": base is None,
            "addenda": stated, "kept_files": _keep_files(msg, project_id, "subcontractor quote")}


def _award_call(project_id: str, user: dict, *, total, award_date, extra: dict) -> dict:
    import main
    from fastapi import HTTPException
    try:
        return main.record_award(project_id, _by(user) or "server",
                                 total=total if total is not None and total >= 0 else None,
                                 award_date=award_date or None, extra=extra)
    except HTTPException as e:
        raise ActionError(e.status_code, str(e.detail)) from None


def _mark_awarded(msg: dict, offered: dict, project_id: str, user: dict) -> dict:
    rec = _need_project(project_id)
    a = offered.get("award") or {}
    kept = _keep_files(msg, project_id, "award")
    if rec.get("status") == "won":
        return {"project_id": project_id, "already_won": True, "award": rec.get("award") or {}, "kept_files": kept}
    award = _award_call(project_id, user, total=a.get("contract_amount"), award_date=a.get("award_date"),
                        extra={"po_number": a.get("po_number") or "", "source": "inbox", "message_id": msg["id"],
                               "documents": _pdf_names(msg)})
    return {"project_id": project_id, "status": "won", "award": award, "kept_files": kept}


def _record_customer_po(msg: dict, offered: dict, project_id: str, user: dict) -> dict:
    import store
    rec = _need_project(project_id)
    a = offered.get("award") or {}
    po = {"number": a.get("po_number") or "", "amount": a.get("contract_amount"),
          "date": a.get("award_date") or time.strftime("%Y-%m-%d"), "retainage_pct": a.get("retainage_pct"),
          "scope_note": a.get("scope_note") or "", "documents": _pdf_names(msg), "from": msg.get("from", ""),
          "message_id": msg["id"], "recorded_at": time.time(), "recorded_by": _by(user)}
    kept = _keep_files(msg, project_id, "customer PO")

    def write(r):
        if r.get("customer_po"):
            r["customer_po_history"] = (list(r.get("customer_po_history") or []) + [r["customer_po"]])[-20:]
        r["customer_po"] = po
    store.mutate_project(project_id, write)
    awarded = None
    if rec.get("status") != "won":
        awarded = _award_call(project_id, user, total=po["amount"], award_date=a.get("award_date"),
                              extra={"po_number": po["number"], "source": "inbox", "message_id": msg["id"],
                                     "documents": po["documents"]})
    return {"project_id": project_id, "customer_po": po, "marked_won": awarded is not None, "kept_files": kept}


def _log_change_order(msg: dict, offered: dict, project_id: str, user: dict) -> dict:
    import change_orders
    import main
    _need_project(project_id)
    co = offered.get("change_order") or {}
    label = " ".join(x for x in ((co.get("co_kind") or "").upper(), co.get("co_number") or "") if x) or "change order"
    kept = _keep_files(msg, project_id, "change order")
    snap = None
    try:
        snap = main._snapshot_takeoff(project_id, f"Before {label} ({time.strftime('%Y-%m-%d')})", auto="change_order")
    except Exception:  # noqa: BLE001 - the register entry does not depend on a takeoff to save
        snap = None
    from fastapi import HTTPException
    title = co.get("co_title") or re.sub(r"^\s*((re|fw|fwd)\s*:\s*)+", "", msg.get("subject") or "", flags=re.I)
    try:
        order = change_orders.create(project_id, {
            "title": (f"{label}: {title}" if co.get("co_number") else title)[:200] or "Change order request",
            "description": co.get("scope_note") or "",
            "client_request_id": "inbox_" + re.sub(r"[^\w-]", "", msg["id"])[-60:],
            "request": {"number": co.get("co_number") or "", "kind": co.get("co_kind") or "request",
                        "requested_by": co.get("requested_by") or msg.get("from", ""),
                        "respond_by": co.get("respond_by") or "",
                        "stated_amount": _money(co.get("co_amount")) if co.get("co_amount") is not None else "",
                        "scope_note": co.get("scope_note") or "", "message_id": msg["id"],
                        "documents": _pdf_names(msg),
                        "baseline": (snap or {}).get("name", "") if isinstance(snap, dict) else ""}},
            actor=_by(user) or "server")
    except HTTPException as e:
        if e.status_code == 409 and "frozen bid" in str(e.detail):
            raise ActionError(409, "Change orders are priced against the bid as submitted: mark this project submitted "
                                   "or won first, then log the request.") from None
        raise ActionError(e.status_code, str(e.detail)) from None
    return {"project_id": project_id, "change_order": {k: order.get(k) for k in ("id", "title", "status", "request")},
            "kept_files": kept}


def _record_bid_result(msg: dict, offered: dict, project_id: str, user: dict) -> dict:
    import main
    import store
    rec = _need_project(project_id)
    res = offered.get("result") or {}
    result = res.get("result")
    if result not in RESULTS:
        raise ActionError(422, "This message states no bid result.")
    if result == "lost" and rec.get("status") == "won":
        raise ActionError(409, "This project is marked won. If the mail is right, change its status on the project.")
    entry = {"result": result, "note": res.get("note") or "", "at": time.time(), "from": msg.get("from", ""),
             "message_id": msg["id"], "by": _by(user)}
    store.mutate_project(project_id, lambda r: r.__setitem__("bid_result", entry))
    if result == "lost" and rec.get("status") != "lost":
        main.set_project_status(project_id, main.ProjectStatusBody(status="lost"), None)
    return {"project_id": project_id, "bid_result": entry,
            "status": "lost" if result == "lost" else rec.get("status", "")}


def _add_schedule_note(msg: dict, offered: dict, project_id: str, user: dict) -> dict:
    import store
    _need_project(project_id)
    added = []

    def write(r):
        timeline = list(r.get("timeline") or [])
        have = {(str(e.get("what", "")).lower(), e.get("date")) for e in timeline}
        for e in offered.get("events") or []:
            if (e["what"].lower(), e["date"]) in have:
                continue
            row = {"what": e["what"], "date": e["date"], "time": e.get("time") or "", "from": msg.get("from", ""),
                   "message_id": msg["id"], "at": time.time()}
            timeline.append(row)
            added.append(row)
        r["timeline"] = sorted(timeline, key=lambda e: (e.get("date") or "", e.get("time") or ""))[-200:]
    store.mutate_project(project_id, write)
    return {"project_id": project_id, "added": added}


def _acknowledge_po(msg: dict, offered: dict, project_id: str, user: dict) -> dict:
    import purchase_orders
    from fastapi import HTTPException
    _need_project(project_id)
    if project_id != offered.get("project_id"):
        raise ActionError(409, f"{offered.get('po_number') or 'This purchase order'} belongs to another project.")
    ack = offered.get("ack") or {}
    note = ((msg.get("triage") or {}).get("summary") or "")[:800]
    try:
        po = purchase_orders.acknowledge(project_id, offered["po_id"], actor=_by(user), message_id=msg["id"],
                                         ship_date=ack.get("ship_date") or "", backorders=ack.get("backorders") or [],
                                         note=note)
    except HTTPException as e:
        raise ActionError(e.status_code, str(e.detail)) from None
    return {"project_id": project_id, "po_id": po["id"], "po_number": po["number"], "status": po["status"],
            "expected_date": po.get("expected_date") or ""}
