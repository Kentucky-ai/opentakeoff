"""Which messages in a connected mailbox are JOB mail. Job mode (the automatic filter below) is the paid job-mail
ingestion extension (``mail_ingestion``, checked through kentucky_ai.has/require); it runs here, in the app. Label
mode (the label / folder the company picked) is free. Only job mail is stored; for everything else nothing is kept but
the mailbox's sync position. The decision reads headers, the provider's short preview and attachment NAMES only.

A message is job mail when (label mode) it carries the label / sits in the folder the company picked, or (job mode,
the default) it shows any one job signal:
  - a known project's name or number in the subject or preview;
  - a sender at a company the workspace already does job mail with (a domain from stored inbox mail, a sent RFI/RFQ,
    or a project's GC contact; free-mail domains such as gmail.com never count);
  - estimating words in the subject or preview: bid / ITB / addendum / RFQ / RFI / quote / proposal / purchase order /
    subcontract / change order / submittal / plans and specs ...;
  - a plan-room or file-share link (BuildingConnected, PlanHub, iSqFt, SmartBid, Procore, Box, Dropbox ...);
  - a drawing file (.dwg, .dxf, .rvt), or a PDF / spreadsheet whose name reads like plans, specs, a quote or a PO.
Mail the mailbox's own address sent is never job mail here (sent mail is not collected).
"""
from __future__ import annotations

import json
import re
from email.utils import getaddresses

KEYWORDS = re.compile(
    r"\b(bids?|bidding|bidders?|ITB|invitations? to bid|requests? for (?:proposals?|quotes?|quotations?|pricing)|"
    r"RFPs?|RFQs?|RFIs?|IFBs?|RFBs?|IFB-\d+|RFB-\d+|BID-\d+|solicitations?|sealed bids|notice to bidders|"
    r"advertisement for bids|invitación a licitar|licitaci[oó]n|project invitations?|invited (?:you )?to bid|"
    r"invites? you to bid|proposal request|quote request|can (?:you|u) price|price this|bid day|numbers? (?:by|in hand)|addend(?:um|a)|quotes?|quotations?|pricing|proposals?|estimates?|take-?offs?|"
    r"purchase orders?|P\.?O\.? ?(?:#|no\.?|number)|subcontracts?|change orders?|submittals?|scope of work|"
    r"plans (?:and|&) specs|specifications|pre-?bid|bid (?:date|due|form|results?)|award(?:ed)?|"
    r"notice to proceed|lien waivers?|pay app(?:lication)?s?|schedule of values|material order|order confirmation|"
    r"pro-?forma|invoice for (?:job|project)|job #|project #)\b", re.I)
PLAN_ROOMS = re.compile(
    r"(buildingconnected|planhub|isqft|smartbid|bidclerk|constructconnect|procore|plangrid|pipelinesuite|bluebeam|"
    r"dodgedata|bidmail|textura|e-builder|autodesk|acc\.autodesk|box\.com|dropbox\.com|sharefile|wetransfer|"
    r"bidnet|onvia|bidsync|planswift|blueprints?online|reprographics|planroom|plan room)", re.I)
DRAWING_EXT = (".dwg", ".dxf", ".rvt", ".ifc")
DOC_EXT = (".pdf", ".xlsx", ".xls", ".csv", ".docx", ".doc", ".zip")
DOC_NAME = re.compile(r"(plan|spec|addend|bid|quote|quotation|proposal|drawing|sheet|scope|finish|schedule|itb|invit|"
                      r"scan|scanned|^img|^doc|document|attach|letter|untitled|notice|bulletin|asi|^add(?:endum)?[\s_#-]*\d|"
                      r"purchase|order|\bpo\b|subcontract|estimate|takeoff|rfq|rfi|revision|\b[A-Z]{1,2}-?\d{1,3}(?:\.\d+)?\b)", re.I)
FREEMAIL = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com",
            "ymail.com", "aol.com", "icloud.com", "me.com", "mac.com", "proton.me", "protonmail.com", "gmx.com",
            "comcast.net", "att.net", "verizon.net", "sbcglobal.net", "bellsouth.net", "charter.net", "cox.net"}
GENERIC_PROJECT_WORDS = {"project", "test", "new project", "sample", "demo", "untitled", "bid", "job"}


def _domain(address: str) -> str:
    addr = getaddresses([address or ""])
    mail = (addr[0][1] if addr else "") or ""
    return mail.rsplit("@", 1)[-1].strip().lower() if "@" in mail else ""


def _trigrams(s: str) -> set[str]:
    return {s[i:i + 3] for i in range(len(s) - 2)}


def names_project(term: str, low: str, tris: set[str] | None = None) -> bool:
    """A known project's name in the text, allowing typos (Bluebnonet / Bluebonnet, Enclosurre). Names of several words
    only (a short one-word name must be written out); the numbers in the name must be the same. A cheap trigram test
    rules out nearly all text before any comparison is made."""
    if term in low:
        return True
    if len(term) < 12 or " " not in term:
        return False
    tt = _trigrams(term)
    if not tt or len(tt & (tris if tris is not None else _trigrams(low))) / len(tt) < 0.7:
        return False
    import difflib
    n, want = len(term), set(re.findall(r"\d+", term))
    for i in range(0, max(1, len(low) - n + 1)):
        window = low[i:i + n]
        if set(re.findall(r"\d+", window)) != want:
            continue
        if difflib.SequenceMatcher(None, window, term).ratio() >= 0.88:
            return True
    return False


def context(own_address: str = "") -> dict:
    """What the filter matches against, read once per sync pass: project names/numbers and known job domains."""
    import inbox
    import store
    terms = set()
    domains = set()
    for rec in store.list_projects():
        if rec.get("archived"):
            continue
        for key in ("name", "project_number", "number", "job_number"):
            value = str(rec.get(key) or "").strip()
            if len(value) >= 4 and value.lower() not in GENERIC_PROJECT_WORDS:
                terms.add(value.lower())
        for key in ("gc_email", "contact_email"):
            d = _domain(str(rec.get(key) or ""))
            if d:
                domains.add(d)
    with inbox.connection() as conn:
        for r in conn.execute("SELECT from_addr FROM messages ORDER BY stored_at DESC LIMIT 2000").fetchall():
            d = _domain(r["from_addr"])
            if d:
                domains.add(d)
        for r in conn.execute("SELECT to_json FROM outbound ORDER BY at DESC LIMIT 2000").fetchall():
            for a in json.loads(r["to_json"] or "[]"):
                d = _domain(a)
                if d:
                    domains.add(d)
    own = _domain(own_address)
    return {"terms": sorted(terms, key=len, reverse=True), "domains": domains - FREEMAIL - ({own} if own in FREEMAIL else set()),
            "own": (own_address or "").strip().lower()}


def is_job_mail(meta: dict, ctx: dict, *, mode: str = "job", label: str = "") -> tuple[bool, str]:
    """(keep, why). ``meta``: subject, from, to, cc, snippet, attachment_names, labels."""
    sender = (getaddresses([meta.get("from") or ""]) or [("", "")])[0][1].strip().lower()
    if ctx.get("own") and sender == ctx["own"]:
        return False, "sent by this mailbox"
    if mode == "label" and label:
        # Outlook's folder is chosen at the sync source (the delta runs on that folder, so its messages carry no
        # labels); Gmail's label is checked here as well as in the listing.
        if not meta.get("labels") or label in meta["labels"]:
            return True, "in the chosen label/folder"
        return False, "not in the chosen label"
    import kentucky_ai
    kentucky_ai.require("mail_ingestion")   # automatic job-mail ingestion: a paid extension; label mode stays free
    text = f"{meta.get('subject') or ''}\n{meta.get('snippet') or ''}"
    low = text.lower()
    tris = _trigrams(low)
    hit = next((t for t in ctx.get("terms") or [] if names_project(t, low, tris)), None)
    if hit:
        return True, "names a project"
    if _domain(meta.get("from") or "") in (ctx.get("domains") or set()):
        return True, "from a company you do job mail with"
    if KEYWORDS.search(text):
        return True, "estimating words"
    if PLAN_ROOMS.search(text):
        return True, "plan-room or file link"
    own_domain = _domain(ctx.get("own") or "")
    if own_domain and own_domain not in FREEMAIL and _domain(meta.get("from") or "") == own_domain and \
            re.match(r"(?i)^\s*(?:re\s*:\s*)?(fw|fwd)\s*:", meta.get("subject") or ""):
        # a colleague forwarding mail to the company's job mailbox is deliberate: the reader decides what it is
        return True, "a colleague forwarded it"
    if re.search(r"(?i)\b(scan(?:ned)?|scanned from|multifunction printer|message from km_|xerox|attached)\b", text) and \
            meta.get("attachment_names"):
        return True, "a scanned or attached document"
    for name in meta.get("attachment_names") or []:
        n = name.lower()
        if n.endswith(DRAWING_EXT):
            return True, "drawing file"
        if n.endswith(DOC_EXT) and (DOC_NAME.search(name) or any(t in n for t in ctx.get("terms") or [])):
            return True, "plans, specs, quote or PO attached"
    return False, "no job signal"
