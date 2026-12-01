"""What a job message says, read deterministically: the project, the GC, the bid date with its time zone, the
location, the plan and document links, the pre-bid meeting, the contact, the project number; for an update the new
bid date or the cancellation; the addendum or RFI number.

Every value is copied from the message (its subject, body, forwarded originals, attachment text or calendar file):
nothing is computed or guessed. A field the message does not state stays None.
"""
from __future__ import annotations

import re
from datetime import datetime
from email.utils import parseaddr, parsedate_to_datetime

from mail_ingest import platforms, when
from mail_ingest.text import View, ics_events

COMPANY_SUFFIX = (r"(?i:Construction(?: Co\.?| Company| Services| Group| Management)?|Builders(?:,? Inc\.?)?|Contracting|"
                  r"Contractors(?: LLC| Inc\.?)?|General Contractors|Constructors|Building Group|Builders Group|"
                  r"Construction Services|Inc\.?|LLC|Corp\.?|Company)")
COMPANY = re.compile(rf"\b([A-Z][\w&'.-]*(?:[ \t]+[A-Z][\w&'.-]*){{0,4}}[ \t]+{COMPANY_SUFFIX})(?![\w])")
PHONE = re.compile(r"(?<!\d)(\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4})(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
STREET = re.compile(r"\b(\d{2,6}\s+(?:[NSEW]\.?\s+)?[A-Z][\w.'-]*(?:\s+[A-Z][\w.'-]*){0,3}\s+(?:St|Street|Ave|Avenue|Blvd|"
                    r"Boulevard|Rd|Road|Dr|Drive|Pkwy|Parkway|Way|Ln|Lane|Ct|Court|Hwy|Highway|Pl|Place|Cir|Circle|"
                    r"Ter|Terrace|Trl|Trail|Loop|Sq)\b\.?)")
CITY_STATE = re.compile(r"\b([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){0,3}),\s*([A-Z]{2})\b(?:\s+\d{5}(?:-\d{4})?)?")
STATES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH "
             "OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())

ROW = re.compile(r"^[ \t]*([A-Za-z][A-Za-z #/&().-]{1,40}?)[ \t]*(?::|\t| {2,})[ \t]*(\S.*)$", re.M)
KEY_PROJECT = re.compile(r"^(project|project name|project title|solicitation title|job name|job|bid name|opportunity|"
                         r"proyecto)$", re.I)
KEY_NUMBER = re.compile(r"^(project ?#|project no\.?|project number|job ?#|job no\.?|job number|solicitation (?:number|no\.?|#)|"
                        r"bid (?:number|no\.?|#)|reference (?:number|no\.?|#))$", re.I)
KEY_GC = re.compile(r"^(general contractor|gc|contractor|agency|owner|issuing agency|organization|company)$", re.I)
KEY_LOC = re.compile(r"^(location|project location|project address|address|site|jobsite|job site|site address|ubicaci[oó]n)$", re.I)
KEY_DUE = re.compile(r"^(bid due|bids due|bid due date|due date|due date/time|bid date|bid date/time|closing date|due|response due|"
                     r"bid deadline|new bid due|proposals due|fecha l[ií]mite)$", re.I)
KEY_PRE = re.compile(r"^(pre-?bid(?: meeting| conference| walk| walkthrough)?|job walk|site walk|pre-?bid walk|walk-?thru|"
                     r"walk-?through)$", re.I)
KEY_CONTACT = re.compile(r"^(contact|bid contact|estimator|questions|point of contact)$", re.I)

DUE_WORDS = re.compile(
    r"(bids?\s+(?:are\s+)?due|bid\s+due|proposals?\s+(?:are\s+)?due|pricing\s+due|quotes?\s+due|due\s+date|bid\s+date|"
    r"closing\s+date|no\s+later\s+than|(?:received|accept\w*)\b.{0,140}?\buntil|\bdue\s+(?:to us|by|on)\b|number\s+by|"
    r"bid\s+deadline|deadline|fecha\s+l[ií]mite|ofertas\s+vencen|due:|in\s+hand\s+by|bid\s+day|\bdue\b)", re.I | re.S)
PRE_WORDS = re.compile(r"(pre-?\s?bid|job\s?walk|site\s?walk|walk-?\s?through|walk-?\s?thru|mandatory\s+walk|"
                       r"pre-?proposal|site\s+visit)", re.I)
NOT_DUE = re.compile(r"(pre-?\s?bid|job\s?walk|site\s?walk|walk-?\s?through|rfis?\b|questions?\s+(?:are\s+)?due|"
                     r"previous|original(?:ly)?|was\s+due|minutes)", re.I)


def _rows(text: str) -> list[tuple[str, str]]:
    out = []
    for m in ROW.finditer(text or ""):
        k, v = m.group(1).strip(), m.group(2).strip()
        if v and not v.startswith("//"):
            out.append((k, v))
    return out


def _texts(v: View) -> list[str]:
    """Where fields are read, in order: the body (forwarded originals included), attachment text, calendar text."""
    out = [v.body]
    out += [a.text for a in v.attachments if a.text and not a.name.lower().endswith(".ics")]
    return out


def _clean_value(s: str) -> str:
    s = re.sub(r"\s*<https?://[^>]+>", "", s or "")
    s = re.sub(r"\s+", " ", s).strip(" \t-–|:;,.")
    return s


# ── project name ────────────────────────────────────────────────────────────

SUBJ_LEAD = re.compile(
    r"^(?:(?:re|fw|fwd)\s*:\s*)*(?:\[[^\]]*\]\s*)?(?:invitaci[oó]n a licitar\s*/\s*)?"
    r"(?:planhub:\s*itb from .+? - |smartbid itb |reminder:\s*)?"
    r"(?:invitation to bid|invitation for bids|itb|bid invite|bid invitation|bid request|request for proposals?|rfp|rfq|"
    r"new project invitation|new bid opportunity|solicitation notice|advertisement for bids|notice to bidders|"
    r"pricing request|you're invited|invitation|bid opportunity|resent:\s*invitation to bid|second notice\s*-\s*itb|"
    r"bid date change|bid extension|bid cancelled|bid postponed|updated bid date|addendum(?: no\.?| #)?\s*\d*|"
    r"pre-bid meeting|intent to award|bid results|scope clarification|bid form|invitation:\s*pre-bid meeting|"
    r"pricing|proposal request|bid opportunity|quote request|"
    r"updated invitation:)\s*(?:[:\-–|]|\s)\s*", re.I)
SUBJ_TRAIL = re.compile(
    r"\s*(?:[-–|:]\s*(?:request for proposals?|bid request|itb|bid invite|invitation to bid|bid invitation|"
    r"bid due date updated|bid date change|bid cancellation|bid postponement|pre-bid meeting minutes|bid form|"
    r"question on your proposal|pre-bid site walk|pricing needed|quote request|proposal request|pricing)|\s+@\s+\w{3} \w{3} \d{1,2}, \d{4}.*|\bbid invite|\bbid request|\(bids due [^)]*\)|\|\s*bids due .*|\(\d{1,2}/\d{1,2}\))\s*$", re.I)
BODY_NAME = [
    re.compile(r"(?:is (?:also )?bidding|we(?:'re| are) pricing|bidding on|bid on|to bid (?:the |on )?|bids? for the|"
               r"proposals? for the|invite you to bid the|invites? you to bid on)\s+(?:the\s+)?(?P<n>[A-Z0-9](?:[^\n,.;:()]|\.(?= ?\d)){3,80}?)"
               r"(?=\s+(?:project\b|and\b|at\b|located|\(|for\b|in\b(?! [A-Z]{2}\b)|[–—-]\s)|[,.;:\n(])"),
    re.compile(r"Sealed bids for (?:the )?(?P<n>(?:[^\n,]){4,90}?),", re.I),
    re.compile(r"(?:pricing|a proposal|a bid|numbers?|a quote) for (?:the )?(?P<n>[A-Z0-9][^\n,.;:()?]{3,80}?)"
               r"(?=\s+(?:located|at\b|in\b|and\b|project\b)|[,.;:\n?(])", re.I),
    re.compile(r"(?:can (?:you|u)|please) (?:price|quote|bid) (?:the )?(?P<n>[A-Z0-9][^\n,.;:()?]{3,80}?)(?=[?,.;:\n(]|\s+(?:at|located)\b)", re.I),
    re.compile(r"accept sealed bids for (?P<n>[^\n,]{4,90}?) at", re.I),
    re.compile(r"Le invitamos a presentar su oferta para el proyecto (?P<n>[^\n.]{4,90})\.", re.I),
]


def _subject_name(subject: str, gc: str | None) -> str | None:
    s = subject or ""
    m = re.search(r"(?:invited you to bid on|invites you to bid:?|has invited you to bid on)\s+(.+?)\s*(?:\(|$)", s, re.I)
    if m:
        s = m.group(1)
    else:
        s2 = SUBJ_LEAD.sub("", s)
        if s2 == s and not re.search(r"(?:bid|itb|rfp|proposal|pricing|addend|request)", s, re.I):
            return None
        s = s2
    for _ in range(3):
        s = SUBJ_TRAIL.sub("", s).strip()
    if gc:
        short = re.escape(gc.split()[0])
        s = re.sub(rf"\s*[-–|(]\s*(?:{re.escape(gc)}|{short})[^-–|]*\)?\s*$", "", s, flags=re.I).strip()
        s = re.sub(rf"^(?:{re.escape(gc)}|{short}\b[^:]*?)\s*[-–:]\s*(?:invitation to bid\s*[-–:]\s*|itb\s+)?", "", s,
                   flags=re.I).strip()
    s = re.sub(r"\s*[-–|]\s*(?:division \d+.*|flooring|drywall.*|painting|concrete|masonry|electrical|plumbing|hvac|roofing|"
               r"doors.*|glazing.*|casework|earthwork.*|fire protection|structural steel|tile|signage)\s*$", "", s, flags=re.I)
    s = re.sub(r"\s*[-–]\s*documents shared with you$|\s*-\s*action required$", "", s, flags=re.I)
    s = _clean_value(s)
    return s if 3 <= len(s) <= 120 else None


def project_name(v: View, gc: str | None) -> str | None:
    cands: list[tuple[int, str]] = []
    for t in _texts(v):
        for k, val in _rows(t):
            if KEY_PROJECT.match(k):
                cands.append((3, re.sub(r"\s*\((?:job|project) ?#[^)]*\)", "", _clean_value(val), flags=re.I)))
    for subj in [v.subject] + [e.subject for e in v.embedded]:
        n = _subject_name(subj, gc)
        if n:
            cands.append((2, n))
    for rx in BODY_NAME:
        for t in _texts(v):
            m = rx.search(t)
            if m:
                cands.append((1, re.sub(r"\s*\((?:job|project) ?#[^)]*\)", "", _clean_value(m.group("n")), flags=re.I)))
    if not cands:
        return None
    # a candidate other sources agree on wins; then the strongest source
    def norm(s):
        return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    best = None
    for w, c in cands:
        agree = sum(1 for _w, o in cands if norm(o) == norm(c))
        key = (agree, w, len(c))
        if best is None or key > best[0]:
            best = (key, c)
    return best[1]


# ── the GC ──────────────────────────────────────────────────────────────────

DISPLAY_GC = re.compile(r"^(?P<gc>.+?)\s+(?:via\s+(?:BuildingConnected|ConstructConnect|PlanHub|Pipeline|Procore|SmartBid|"
                        r"buildingconnected|constructconnect|planhub|pipeline|procore|smartbid|isqft)\b.*|"
                        r"\(via Procore\)|\(SmartBid\)|Estimating|Purchasing|Bids)$", re.I)
INTRO_GC = [
    re.compile(r"^(?P<gc>[A-Z][\w&'., -]{2,60}?) (?:has invited you|would like you to submit|invites you|is requesting bids|"
               r"uploaded|has published|is (?:also )?bidding|is still waiting|approved your|viewed your|has updated|"
               r"has shared)", re.M),
    re.compile(r"(?:invitation to bid from|itb from|bid invitation from|invitation from|received by) (?:the )?"
               r"(?P<gc>[A-Z][\w&'., -]{2,60}?)(?:\s+at\b|[.\n,:]|$)", re.M),
    re.compile(r"The (?P<gc>[A-Z][\w&'. -]{2,60}?) (?:invites sealed bids|\(\"Owner\"\)|will accept sealed bids)"),
    re.compile(r"Purchasing Agent, (?P<gc>[A-Z][\w&'. -]{2,60})$", re.M),
    re.compile(r"^(?P<gc>[A-Z][\w&'. -]{2,60}?)\s+(?:is pleased to invite|invites your firm)", re.M),
]
PLATFORM_NAMES = re.compile(r"^(buildingconnected|autodesk buildingconnected|planhub(?: notifications)?|constructconnect|"
                            r"isqft(?: bid invitations)?|procore(?: bidding)?|smartbid|bidnet direct|pipeline|team|"
                            r"notifications?)$", re.I)


def _company_from_domain(domain: str, cands: list[str]) -> str | None:
    base = re.sub(r"[^a-z]", "", (domain or "").split(".")[0])
    for c in cands:
        first = re.sub(r"[^a-z]", "", c.lower().split()[0]) if c.split() else ""
        if first and len(first) >= 4 and (base.startswith(first) or first.startswith(base[:6])):
            return c
    return None


def gc_company(v: View, plat: str) -> str | None:
    cands: list[str] = []
    name = v.sender_name
    m = DISPLAY_GC.match(name or "")
    if m and not PLATFORM_NAMES.match(m.group("gc").strip()):
        g = re.sub(r"^.+?\((.+)\)$", r"\1", m.group("gc").strip())           # "Dana Lee (Ashgrove Co.)"
        cands.append(g)
    for t in _texts(v):
        for k, val in _rows(t):
            if KEY_GC.match(k):
                cands.append(_clean_value(val))
        for rx in INTRO_GC:
            mm = rx.search(t)
            if mm:
                g = _clean_value(mm.group("gc"))
                if not re.match(r"^(you|we|all|this|the owner|a general contractor|your|our)\b", g, re.I):
                    cands.append(g)
    for e in v.embedded:
        mm = DISPLAY_GC.match(parseaddr(e.sender)[0].strip('"'))
        if mm and not PLATFORM_NAMES.match(mm.group("gc").strip()):
            cands.append(mm.group("gc").strip())
    sig_cands = []
    for t in [v.body] + [a.text for a in v.attachments if a.text]:
        for mm in COMPANY.finditer(t):
            c = _clean_value(mm.group(1))
            c = re.sub(r"^(?:at|from|by|for|with|and|the|of|to|is|via|\|)\s+", "", c, flags=re.I)
            c = re.sub(r"^.*\|\s*", "", c)
            if not re.match(r"^(our|your|this|the|a|an|all|please|general|estimating)\b", c, re.I):
                sig_cands.append(c)
    cands = [c for c in cands if c and len(c) <= 80]
    if cands:
        # prefer a candidate the signature or the domain confirms
        for c in cands:
            if any(c.lower() in s.lower() or s.lower() in c.lower() for s in sig_cands):
                full = next((s for s in sig_cands if c.lower() in s.lower()), c)
                return full if len(full) <= len(c) + 25 else c
        return cands[0]
    if sig_cands:
        dom = platforms.platform_of_domain(v.sender_domain) and "" or v.sender_domain
        origin = v.origin_sender
        od = origin.rsplit("@", 1)[-1].lower().strip(">") if "@" in origin else ""
        for d in (od, dom):
            hit = _company_from_domain(d, sig_cands)
            if hit:
                return hit
        own = re.compile(r"bluegrass", re.I)
        rest = [s for s in sig_cands if not own.search(s)]
        return rest[0] if rest else None
    return None


# ── dates ───────────────────────────────────────────────────────────────────

def _ref(v: View) -> datetime | None:
    try:
        return parsedate_to_datetime(v.date) if v.date else None
    except (TypeError, ValueError):
        return None


def _due_from(text: str, *, zone: str | None, ref, state: str, city: str, rx=DUE_WORDS, skip=NOT_DUE) -> when.When | None:
    for k, val in _rows(text):
        if KEY_DUE.match(k):
            w = when.parse(val, zone_hint=zone, ref=ref, state=state, city=city)
            if w and w.at is not None:
                return w
    for m in rx.finditer(text):
        start = m.start()
        line_start = text.rfind("\n", 0, start) + 1
        reach = m.end() - start
        seg = text[start:m.end() + 200]
        lead = text[line_start:start]
        if skip and skip.search(lead + m.group(0)):
            continue
        w = when.parse(seg, zone_hint=zone, ref=ref, state=state, city=city)
        if w and w.at is not None and w.span[0] < reach + 120:
            return w
    return None


def bid_due(v: View, zone: str | None, state: str = "", city: str = "") -> when.When | None:
    ref = _ref(v)
    for t in _texts(v):
        w = _due_from(t, zone=zone, ref=ref, state=state, city=city)
        if w:
            return w
    m = re.search(r"\((?:bids? )?due ([^)]+)\)", v.subject, re.I)
    if m:
        w = when.parse(m.group(1), zone_hint=zone, ref=ref, state=state, city=city)
        if w and w.at is not None:
            return w
    return None


def prebid(v: View, zone: str | None, state: str = "", city: str = "") -> when.When | None:
    ref = _ref(v)
    for a in v.attachments:
        if a.name.lower().endswith(".ics") or a.content_type == "text/calendar":
            for ev in ics_events(a.text):
                if PRE_WORDS.search(ev.get("summary", "")) and ev.get("start"):
                    w = _ics_when(ev)
                    if w:
                        return w
    for t in _texts(v):
        for k, val in _rows(t):
            if KEY_PRE.match(k):
                w = when.parse(val, zone_hint=zone, ref=ref, state=state, city=city)
                if w:
                    return w
        for m in PRE_WORDS.finditer(t):
            seg = t[m.start():m.start() + 220]
            if re.search(r"minutes|sign-?in", seg[:60], re.I):
                continue
            w = when.parse(seg, zone_hint=zone, ref=ref, state=state, city=city)
            if w and w.span[0] < 150:
                return w
    return None


def _ics_when(ev: dict) -> when.When | None:
    from datetime import date, time
    m = re.match(r"(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2}))?(Z)?", ev.get("start", ""))
    if not m:
        return None
    y, mo, d, hh, mm, z = m.groups()
    zone = "UTC" if z else ev.get("tzid")
    if zone and when.tz(zone) is None:
        zone = None                                   # a Windows zone name the calendar used: no zone
    return when.When(day=date(int(y), int(mo), int(d)), at=time(int(hh), int(mm)) if hh else None, zone=zone,
                     zone_stated=bool(zone), span=(0, 0))


# ── place ───────────────────────────────────────────────────────────────────

def _addr(s: str) -> dict:
    out = {"street": None, "city": None, "state": None}
    m = STREET.search(s)
    if m:
        out["street"] = _clean_value(m.group(1))
        s = s[m.end():]
    for cm in CITY_STATE.finditer(s):
        if cm.group(2) in STATES:
            city = re.sub(r"^(?:Suite \S+|Ste\.? \S+|Unit \S+)\s*", "", cm.group(1)).strip()
            out["city"], out["state"] = city, cm.group(2)
            break
    return out


def location(v: View) -> dict:
    best = {"street": None, "city": None, "state": None}
    for t in _texts(v):
        for k, val in _rows(t):
            if KEY_LOC.match(k):
                a = _addr(_clean_value(val) + " ")
                if a["city"] or a["street"]:
                    return a
        for rx in (r"(?:located at|site is|work is located at|project site:?|at its office,|jobsite:?)\s+([^\n]{6,120})",
                   r"(?:sealed bids .*? at)\s+([^\n]{6,120}?)\s+until"):
            m = re.search(rx, t, re.I)
            if m:
                a = _addr(m.group(1))
                if a["city"]:
                    return a
        for m in STREET.finditer(t):
            a = _addr(t[m.start():m.start() + 120])
            if a["city"] and not (best["city"]):
                best = a
    if not best["city"]:
        for t in _texts(v) + [v.subject]:
            m = re.search(r"\(([A-Z][A-Za-z .'-]+)(?:,\s*([A-Z]{2}))?\)", t)
            if m and m.group(2) in STATES:
                return {"street": None, "city": m.group(1), "state": m.group(2)}
    return best


# ── links, contact, numbers ─────────────────────────────────────────────────

def plan_links(v: View) -> list[str]:
    out = []
    for url, _text in v.links:
        u = url.strip().rstrip(".,;:)>")
        if platforms.is_plan_link(u) and u not in out:
            out.append(u)
    return out


def contact(v: View, plat: str) -> dict | None:
    name = email = phone = None
    for t in _texts(v):
        for k, val in _rows(t):
            if KEY_CONTACT.match(k):
                em = EMAIL.search(val)
                ph = PHONE.search(val)
                nm = re.split(r"\s*[|,]\s*|\s+-\s+|\s+at\s+|\s{2,}", _clean_value(val))[0]
                nm = nm if nm and "@" not in nm and not re.search(r"\d", nm) else None
                return {"name": nm, "email": em.group(0).lower() if em else None, "phone": ph.group(1) if ph else None}
        m = re.search(r"Questions to ([A-Z][\w.'-]+ [A-Z][\w.'-]+), ([\w.+-]+@[\w.-]+\w), (\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4})", t)
        if m:
            return {"name": m.group(1), "email": m.group(2).lower(), "phone": m.group(3)}
        m = re.search(r"Contact: ([A-Z][\w.'-]+ [A-Z][\w.'-]+) at (\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}) or ([\w.+-]+@[\w.-]+\w)", t)
        if m:
            return {"name": m.group(1), "email": m.group(3).lower(), "phone": m.group(2)}
    if plat:
        if v.reply_to and not platforms.platform_of_domain(v.reply_to.rsplit("@", 1)[-1]):
            return {"name": None, "email": v.reply_to, "phone": None}
        return None
    # direct mail: the person who wrote it (the original sender when forwarded)
    sender = v.sender
    sname = v.sender_name
    body = v.new_part
    for e in reversed(v.embedded):
        if e.sender:
            sname, sender = parseaddr(e.sender)
            sname = sname.strip('"')
            sender = sender.lower()
            body = e.body
            break
    if sender and not sender.endswith("bluegrassfloor.test") and "mailer-daemon" not in sender:
        name, email = sname or None, sender
        if not name or NOT_PERSON.search(name) or "@" in name:
            name = _person_near(body, sender) or _person_near(v.body, sender) or (None if not name or NOT_PERSON.search(name) else name)
        # the phone in the sender's signature: after the name, else the last one in the message
        idx = body.rfind(name) if name else -1
        seg = body[idx:] if idx >= 0 else body
        ph = PHONE.search(seg)
        phone = ph.group(1) if ph else None
        return {"name": name, "email": email, "phone": phone}
    return None


NOT_PERSON = re.compile(r"(purchasing|department|estimating|bids?\b|team|office|city|county|district|authority|"
                        r"college|notifications?|no-?reply|info|admin|procurement|contracts|construction|builders|inc\b|"
                        r"llc|group|company)", re.I)
PERSON = re.compile(r"^([A-Z][a-z]+(?:[-'][A-Z]?[a-z]+)?(?: [A-Z]\.)? [A-Z][A-Za-z]+(?:[-'][A-Z][a-z]+)?)$")


def _person_near(body: str, email: str) -> str | None:
    """The person's name a signature puts just above (or before, on one line) the sender's address or phone."""
    lines = [ln.strip() for ln in (body or "").split("\n")]
    idx = next((i for i, ln in enumerate(lines) if email and email.lower() in ln.lower()), None)
    if idx is None:
        return None
    m = re.search(r"([A-Z][a-z]+(?:-[A-Z][a-z]+)? [A-Z][A-Za-z]+(?:-[A-Z][a-z]+)?),?\s+(?:at\s+)?[\w.+-]*@", lines[idx])
    if m and not NOT_PERSON.search(m.group(1)):
        return m.group(1)
    for j in range(idx - 1, max(-1, idx - 5), -1):
        if PERSON.match(lines[j]) and not NOT_PERSON.search(lines[j]):
            return lines[j]
    return None


def project_number(v: View) -> str | None:
    for t in _texts(v):
        for k, val in _rows(t):
            if KEY_NUMBER.match(k):
                return _clean_value(val).split()[0]
        m = re.search(r"\((?:Job|Project) ?#\s*([A-Za-z0-9.-]+)\)|\b(?:Job|Project) (?:#|No\.?)\s*([A-Za-z0-9.-]*\d[A-Za-z0-9.-]*)", t)
        if m:
            return (m.group(1) or m.group(2)).rstrip(".")
    m = re.search(r"\b((?:RFB|ITB|IFB|BID|RFP|RFQ)-\d{4}-\d{2,4})\b", v.subject + "\n" + v.body)
    return m.group(1) if m else None


ADD_NUM = re.compile(r"\b(?:addend(?:um|a)|bulletin|asi|revision|supplemental instructions|add)\s*(?:no\.?|number|#)?\s*"
                     r"[_ #-]?0*(\d{1,3})(?!\d)", re.I)
RFI_NUM = re.compile(r"\bRFI\s*(?:no\.?|number|#)?\s*0*(\d{1,4})(?!\d)", re.I)


def addendum_number(v: View) -> str | None:
    for t in [v.subject] + [e.subject for e in v.embedded] + [a.name for a in v.attachments] + [v.new_part, v.body] + \
            [a.text[:400] for a in v.attachments if a.text]:
        m = ADD_NUM.search(t or "")
        if m:
            return m.group(1)
    return None


def rfi_number(v: View) -> str | None:
    for t in [v.subject] + [a.name for a in v.attachments] + [v.new_part, v.body]:
        m = RFI_NUM.search(t or "")
        if m:
            return m.group(1)
    return None


CANCEL = re.compile(r"\b(?:cancel+ed|cancel+ation|decided to cancel|bid cancel|has been withdrawn|will not be bid)\b", re.I)
POSTPONE = re.compile(r"\b(?:postpone[sd]?|postponement|on hold until further notice)\b", re.I)
NEW_DUE = re.compile(r"(extended to|new bid (?:date|due)(?: is)?|updated to|pushed\b.{0,160}?\bto\b|moved\b.{0,160}?\bto\b|changed to|"
                     r"postponed to|rescheduled (?:for|to)|delayed (?:to|until)|new due date(?:/time)?|bid day\b.{0,160}?\bis now|"
                     r"(?:bids?|proposals?) (?:are |is )?now due|"
                     r"new bid due|bid date has been (?:changed|moved)|now due)", re.I)


def update(v: View, zone: str | None, state: str = "", city: str = "") -> dict:
    text = v.subject + "\n" + v.new_part
    cancelled = bool(CANCEL.search(text)) and not re.search(r"\bnot (?:been )?cancel", text, re.I)
    due = None
    if not cancelled:
        ref = _ref(v)
        for t in [v.new_part] + _texts(v):
            for k, val in _rows(t):
                if re.match(r"^new bid due|^new bid date|^bid due$|^new due", k, re.I):
                    w = when.parse(val, zone_hint=zone, ref=ref, state=state, city=city)
                    if w and w.at is not None:
                        due = w
                        break
            if due:
                break
            w = _due_from(t, zone=zone, ref=ref, state=state, city=city, rx=NEW_DUE, skip=None)
            if w:
                due = w
                break
    # "postponed to March 3 at 2 PM" moves the date; "postponed until further notice" has none
    postponed = bool(POSTPONE.search(text)) and not cancelled and due is None
    return {"cancelled": cancelled, "postponed": postponed, "due": due}


# ── everything at once ──────────────────────────────────────────────────────

def extract(v: View, plat: str = "", *, zone_from_job: str | None = None, place: dict | None = None) -> dict:
    """The fields of an invite / update / addendum / RFI, as the message states them."""
    gc = gc_company(v, plat)
    loc = location(v)
    if place and not loc.get("city"):
        loc = {**loc, "city": place.get("city"), "state": place.get("state")}
    zone = when.local_zone(loc.get("state") or "", loc.get("city") or "") or zone_from_job
    due = bid_due(v, zone, loc.get("state") or "", loc.get("city") or "")
    pre = prebid(v, zone, loc.get("state") or "", loc.get("city") or "")
    upd = update(v, zone, loc.get("state") or "", loc.get("city") or "")
    return {
        "project_name": project_name(v, gc), "gc_company": gc,
        "bid_due": due.iso() if due else None, "bid_tz": (due.zone if due and due.at else None),
        "bid_tz_stated": bool(due and due.zone_stated),
        # a zone the mail does not state comes from the job's place and is marked so, never assumed silently
        "bid_tz_inferred": bool(due and due.at and due.zone and not due.zone_stated),
        "location": loc, "links": plan_links(v), "prebid": pre.iso() if pre else None,
        "contact": contact(v, plat), "project_number": project_number(v),
        "addendum_number": addendum_number(v), "rfi_number": rfi_number(v),
        "cancelled": upd["cancelled"], "postponed": upd["postponed"],
        "new_bid_due": upd["due"].iso() if upd["due"] else None,
        "new_bid_tz": upd["due"].zone if upd["due"] and upd["due"].at else None,
        "new_bid_tz_inferred": bool(upd["due"] and upd["due"].at and upd["due"].zone and not upd["due"].zone_stated),
    }
