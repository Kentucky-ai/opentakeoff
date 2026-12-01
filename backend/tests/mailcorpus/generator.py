"""A labelled, synthetic job-mail corpus for measuring automatic job-mail ingestion.

Each example is one incoming message plus the workspace it arrives in (the jobs that already exist, the mail already
filed and what we sent) and its label: what kind of mail it is, which job it belongs to ("new" for a bid invite that
should start one, None for mail to ignore) and the fields a correct read gets out of it.

Kinds (the filing classes):
  bid_invite        an invitation to bid on a project (a new job, or another GC inviting us to a job we have)
  bid_update        the bid date moved, the bid was re-sent, cancelled or postponed (an existing job)
  addendum          an addendum, bulletin, ASI or revised documents (an existing job)
  rfi               an RFI or its answer (an existing job)
  correspondence    other GC mail about a job: clarifications, bid forms, results, award, meeting notes, pre-bid invite
  plan_room_notice  a bid platform's notice about one job: reminder, intent-to-bid receipt, NDA approved, submitted
  other             everything else: newsletters, digests, marketing, phishing, personal, auto-replies, bounces

Splits draw on disjoint company, person, city and project pools, and the test split also uses template variants and
date styles train/dev never contain (``heldout``), so it measures what tuning did not see.

All companies, people and projects are fictional; addresses use the reserved ``.test`` domain except the bid
platforms' own sender domains, which are what their real notices come from.
"""
from __future__ import annotations

import hashlib
import random
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from zoneinfo import ZoneInfo

from . import dates
from .entities import (BUILDING, CITIES, FIRST, GC_SUFFIX, GC_WORDS, LAST, OWN_ADDRESS, OWN_PEOPLE, OWNERS, PLACE,
                       STREET_KIND, STREETS, SUB_COMPANY, TRADES, slug, split_pool)

KINDS = ("bid_invite", "bid_update", "addendum", "rfi", "correspondence", "plan_room_notice", "other")
START = datetime(2026, 9, 1, tzinfo=timezone.utc)
SPAN_DAYS = 200                               # across both DST changes


# ── entities ─────────────────────────────────────────────────────────────────

class Pools:
    def __init__(self, split: str):
        self.split = split
        self.gc_words = split_pool(GC_WORDS, split)
        self.first = split_pool(FIRST, split)
        self.last = split_pool(LAST, split)
        self.cities = split_pool(CITIES, split)
        self.place = split_pool(PLACE, split)
        self.building = BUILDING                # building types are shared; names combine place + type


def person(rng: random.Random, P: Pools, domain: str) -> dict:
    f, l = rng.choice(P.first), rng.choice(P.last)
    style = rng.choice(["{f}.{l}", "{fi}{l}", "{f}", "{f}{li}"])
    local = style.format(f=f.lower(), l=slug(l), fi=f[0].lower(), li=l[0].lower())
    area = rng.choice(["502", "859", "615", "614", "317", "312", "303", "602", "208", "503", "916", "512", "404", "919",
                       "402", "801", "505", "813", "313", "414", "816", "509", "702", "907", "808", "804", "205", "918"])
    phone = rng.choice([f"({area}) 555-{rng.randint(100, 199):04d}", f"{area}-555-{rng.randint(100, 199):04d}",
                        f"{area}.555.{rng.randint(100, 199):04d}"])
    return {"name": f"{f} {l}", "email": f"{local}@{domain}", "phone": phone,
            "title": rng.choice(["Senior Estimator", "Estimator", "Preconstruction Manager", "Project Manager",
                                 "Chief Estimator", "Estimating Coordinator", "Project Engineer"])}


def gc(rng: random.Random, P: Pools, word: str | None = None) -> dict:
    word = word or rng.choice(P.gc_words)
    name = f"{word} {rng.choice(GC_SUFFIX)}"
    domain = slug(word) + rng.choice(["", "builds", "co", "construction", "gc"]) + ".test"
    people = [person(rng, P, domain) for _ in range(2)]
    return {"name": name, "short": word, "domain": domain, "people": people}


def address(rng: random.Random, city) -> dict:
    c, st, zone = city
    return {"street": f"{rng.randint(100, 9899)} {rng.choice(STREETS)} {rng.choice(STREET_KIND)}", "city": c,
            "state": st, "zip": f"{rng.randint(10000, 99899)}", "zone": zone}


def project_name(rng: random.Random, P: Pools, place: str | None = None, kind: str | None = None) -> str:
    place = place or rng.choice(P.place)
    kind = (kind or rng.choice(P.building)).format(n=rng.randint(2, 19))
    return f"{place} {kind}"


def bid_time(rng: random.Random, sent: datetime, zone: str, *, days=(6, 30)) -> datetime:
    local = sent.astimezone(ZoneInfo(zone)) + timedelta(days=rng.randint(*days))
    hh, mm = rng.choice([(14, 0), (14, 0), (10, 0), (11, 0), (15, 0), (12, 0), (13, 30), (16, 0), (9, 0), (17, 0), (11, 30)])
    return dates.aware(local.year, local.month, local.day, hh, mm, zone)


def job(rng: random.Random, P: Pools, sent: datetime, key: str, *, name: str | None = None, city=None,
        the_gc: dict | None = None, platform: str = "") -> dict:
    city = city or rng.choice(P.cities)
    addr = address(rng, city)
    g = the_gc or gc(rng, P)
    due = bid_time(rng, sent, addr["zone"])
    pre = None
    if rng.random() < 0.55:
        p = due - timedelta(days=rng.randint(3, 9))
        hh, mm = rng.choice([(10, 0), (9, 0), (13, 0), (14, 0), (8, 30)])
        pre = dates.aware(p.year, p.month, p.day, hh, mm, addr["zone"])
    number = rng.choice(["", "", f"{rng.randint(23, 26)}-{rng.randint(100, 999)}", f"P{rng.randint(10000, 99999)}",
                         f"{rng.randint(2600, 2699)}.{rng.randint(10, 99)}"])
    pid = hashlib.sha1(f"{key}{rng.random()}".encode()).hexdigest()
    return {"key": key, "name": name or project_name(rng, P), "number": number, "gc": g, "address": addr,
            "bid_due": due, "prebid": pre, "prebid_where": rng.choice(["the project site", "the jobsite trailer",
                                                                      f"{g['name']} main office", "the main entrance"]),
            "platform": platform, "pid": pid, "trades": rng.sample(TRADES, rng.randint(1, 3)),
            "owner": f"{rng.choice(P.place)} {rng.choice(OWNERS)}"}


def world_job(j: dict) -> dict:
    """What the workspace already knows about a job (store.list_projects() shape the harness builds)."""
    a = j["address"]
    return {"key": j["key"], "name": j["name"], "number": j["number"], "gc": j["gc"]["name"],
            "gc_email": j["gc"]["people"][0]["email"], "address": f"{a['street']}, {a['city']}, {a['state']}",
            "bid_due": j["bid_due"].isoformat(), "links": list(j.get("links_known") or []),
            "gcs": [j["gc"]["name"]] + [x for x in j.get("other_gcs", [])]}


# ── links ────────────────────────────────────────────────────────────────────

def platform_link(j: dict, platform: str) -> str:
    p = j["pid"]
    return {
        "buildingconnected": f"https://app.buildingconnected.com/goto/{p[:24]}",
        "planhub": f"https://app.planhub.com/project/{int(p[:7], 16) % 900000 + 100000}",
        "constructconnect": f"https://app.isqft.com/services/Access/ProjectInvitation?projectId={int(p[:8], 16) % 9000000}",
        "smartbid": f"https://www.smartbidnet.com/ProjectSummary.aspx?InviteID={p[:16].upper()}",
        "procore": f"https://app.procore.com/{int(p[:6], 16) % 900000 + 100000}/company/bidding/bid_packages/{int(p[6:12], 16) % 99999}",
        "pipeline": f"https://{slug(j['gc']['short'])}.pipelinesuite.com/ehome/ITB/{int(p[:6], 16) % 99999}",
        "bidnet": f"https://www.bidnetdirect.com/solicitations/open-bids/{int(p[:9], 16)}",
    }[platform]


def share_link(rng: random.Random, j: dict) -> str:
    p = j["pid"]
    return rng.choice([f"https://www.dropbox.com/scl/fo/{p[:20]}/plans?dl=0",
                       f"https://{slug(j['gc']['short'])}.box.com/s/{p[:28]}",
                       f"https://{slug(j['gc']['short'])}.sharefile.com/d-s{p[:16]}",
                       f"https://drive.google.com/drive/folders/{p[:28]}",
                       f"https://we.tl/t-{p[:10]}"])


UNSUB = "https://email.example.test/unsubscribe?u="


# ── messages ─────────────────────────────────────────────────────────────────

def mid(rng: random.Random, domain: str) -> str:
    return f"<{rng.getrandbits(64):016x}.{rng.getrandbits(32):08x}@{domain}>"


def msg(rng, *, frm: str, subject: str, sent: datetime, text: str | None = None, html: str | None = None,
        to=None, cc=None, attachments=None, in_reply_to: str = "", references=None, auth: str = "pass",
        domain: str = "mail.test", headers=None, reply_to: str = "") -> dict:
    return {"from": frm, "reply_to": reply_to, "to": to or [OWN_ADDRESS], "cc": cc or [], "subject": subject,
            "date": format_datetime(sent), "date_iso": sent.isoformat(), "message_id": mid(rng, domain),
            "in_reply_to": in_reply_to, "references": references or ([in_reply_to] if in_reply_to else []),
            "auth": auth, "headers": headers or {}, "text": text, "html": html, "attachments": attachments or []}


def html_doc(rows: list[tuple[str, str]], *, title: str, intro: str, button: tuple[str, str] | None = None,
             footer: str = "", brand: str = "") -> str:
    trs = "".join(f'<tr><td style="color:#666;padding:4px 12px 4px 0"><b>{k}</b></td><td style="padding:4px 0">{v}</td></tr>'
                  for k, v in rows)
    btn = (f'<p><a href="{button[1]}" style="background:#0a66c2;color:#fff;padding:10px 18px;border-radius:4px;'
           f'text-decoration:none">{button[0]}</a></p>') if button else ""
    return (f'<html><head><style>td{{font-family:Arial}}</style></head><body><div style="max-width:600px">'
            f'{f"<div><img src=cid:logo alt={brand!r}></div>" if brand else ""}<h2>{title}</h2><p>{intro}</p>'
            f'<table>{trs}</table>{btn}<hr><p style="font-size:11px;color:#999">{footer}</p>'
            f'<img src="https://email.example.test/open.gif?id=1" width="1" height="1"></div></body></html>')


def html_to_plain(rows: list[tuple[str, str]], intro: str, button=None, footer: str = "") -> str:
    lines = [intro, ""] + [f"{k}: {v}" for k, v in rows]
    if button:
        lines += ["", f"{button[0]}: {button[1]}"]
    if footer:
        lines += ["", footer]
    return "\n".join(lines)


def sig(rng, p: dict, company: str, *, disclaimer: bool | None = None) -> str:
    lines = ["", rng.choice(["Thanks,", "Thank you,", "Regards,", "Best,", "Thanks!", "--"]), p["name"]]
    if rng.random() < 0.8:
        lines.append(f"{p['title']} | {company}" if rng.random() < 0.5 else f"{p['title']}\n{company}")
    if rng.random() < 0.85:
        lines.append(rng.choice([f"O: {p['phone']}", f"Direct {p['phone']}", p["phone"], f"Cell: {p['phone']}"]))
    if rng.random() < 0.5:
        lines.append(p["email"])
    if disclaimer or (disclaimer is None and rng.random() < 0.35):
        lines += ["", rng.choice(DISCLAIMERS)]
    return "\n".join(lines)


DISCLAIMERS = [
    "CONFIDENTIALITY NOTICE: This e-mail, including any attachments, is intended only for the addressee and may contain "
    "confidential or privileged information. Bid results, pricing and proposals transmitted herein are not an offer. If "
    "you received this in error, notify the sender and delete it.",
    "This message and any attachments are confidential. Any review, retransmission, dissemination or other use of this "
    "information by persons other than the intended recipient is prohibited. We do not accept liability for any bid or "
    "quote not confirmed in writing.",
    "Please consider the environment before printing this email. Our company does not accept bids, invoices or change "
    "orders by email unless confirmed by a signed contract.",
    "AVISO DE CONFIDENCIALIDAD: Este mensaje es confidencial. Si usted no es el destinatario, por favor elimínelo.",
]

SPANISH_INVITES = [
    "Invitación a licitar: {name}. Fecha límite de ofertas: {due}. Ubicación: {city}, {state}. Planos: {link}",
    "Le invitamos a presentar su oferta para el proyecto {name}. Las ofertas vencen el {due}.",
]
FRENCH_SNIPPETS = ["Merci de confirmer votre intention de soumissionner.", "Veuillez trouver ci-joint les documents."]


# ── the corpus ───────────────────────────────────────────────────────────────

class Ctx:
    def __init__(self, split: str, seed: int):
        self.split = split
        self.rng = random.Random(seed)
        self.P = Pools(split)
        self.n = 0

    def heldout(self, variants: list) -> object:
        """Pick a template variant: the last one is test-only (half the test draws use it)."""
        if self.split == "test" and self.rng.random() < 0.5:
            return variants[-1]
        return self.rng.choice(variants[:-1])

    def sent(self) -> datetime:
        base = START + timedelta(days=self.rng.randint(0, SPAN_DAYS), minutes=self.rng.randint(0, 24 * 60))
        return base

    def distractors(self, sent: datetime, n: int, near: dict | None = None) -> list[dict]:
        out = []
        for i in range(n):
            if near and i < 2 and self.rng.random() < 0.6:
                out.append(job(self.rng, self.P, sent, f"D{i}", name=similar_name(self.rng, near["name"], self.P)))
            elif near and i == 2 and self.rng.random() < 0.3:
                # the same project name in another city (a chain build or a common school name)
                city = self.rng.choice([c for c in self.P.cities if c[0] != near["address"]["city"]] or self.P.cities)
                out.append(job(self.rng, self.P, sent, f"D{i}", name=near["name"], city=city))
            else:
                out.append(job(self.rng, self.P, sent, f"D{i}"))
        return out


def similar_name(rng: random.Random, name: str, P: Pools) -> str:
    """A different job whose name looks like ``name``."""
    import re
    m = re.search(r"\d+", name)
    choices = []
    if m:
        n = int(m.group(0))
        choices.append(name[:m.start()] + str(n + rng.choice([1, 10, -1 if n > 2 else 2])) + name[m.end():])
    words = name.split()
    choices.append(" ".join(words[:2] + [rng.choice(["Annex", "Phase II", "Site Work", "Demolition"])]))
    choices.append(name.replace("Elementary", "Middle").replace("Renovation", "Addition").replace("Addition", "Expansion")
                   if any(w in name for w in ("Elementary", "Renovation", "Addition")) else f"{name} - Phase 2")
    choices.append(f"{rng.choice(P.place)} {' '.join(words[-2:])}")
    out = rng.choice(choices)
    return out if out != name else f"{name} II"


def label(kind: str, job_key, **fields) -> dict:
    return {"kind": kind, "job": job_key, "fields": fields}


def invite_fields(j: dict, *, links: list[str], with_prebid: bool = True, tz_named: bool = True,
                  contact: dict | None = None, gc_name: str | None = None, visible: set | None = None) -> dict:
    a = j["address"]
    f = {"project_name": j["name"], "gc_company": gc_name or j["gc"]["name"], "bid_due": j["bid_due"].isoformat(),
         "bid_tz": a["zone"], "location": {"street": a["street"], "city": a["city"], "state": a["state"]},
         "links": links, "prebid": (j["prebid"].isoformat() if (with_prebid and j["prebid"]) else None),
         "contact": ({"name": contact["name"], "email": contact["email"], "phone": contact["phone"]} if contact else None),
         "project_number": j["number"] or None}
    if visible is not None:
        f = {k: (v if k in visible else None) for k, v in f.items()}
    return f


# Each scenario returns (message, label, world) ------------------------------------------------------------

def _common_world(c: Ctx, sent, target: dict | None, n=(2, 7), include_target=False, history=None) -> dict:
    jobs = c.distractors(sent, c.rng.randint(*n), near=target)
    if include_target and target:
        jobs.insert(c.rng.randint(0, len(jobs)), target)
    return {"jobs": [world_job(j) for j in jobs], "history": history or []}


def _tz_style(c: Ctx, j: dict, *, style=None) -> str:
    text, _st = dates.write(j["bid_due"], j["address"]["zone"], c.rng, c.split, style=style)
    return text


def _pre_text(c: Ctx, j: dict) -> str:
    p = j["prebid"]
    zone = j["address"]["zone"]
    return f"{p:%A}, {p:%B} {p.day}, {p.year} at {dates._h12(p, c.rng)} {dates.abbr(p, zone, c.rng)} at {j['prebid_where']}"


def _loc(j: dict) -> str:
    a = j["address"]
    return f"{a['street']}, {a['city']}, {a['state']} {a['zip']}"


def sc_platform_invite(c: Ctx, platform: str):
    r = c.rng
    sent = c.sent()
    j = job(r, c.P, sent, "J1", platform=platform)
    contact = j["gc"]["people"][0]
    link = platform_link(j, platform)
    due = _tz_style(c, j)
    rows = [("Project", j["name"]), ("Bid Due", due), ("Location", _loc(j)),
            ("Bid Package" if platform in ("buildingconnected", "procore") else "Trades", ", ".join(j["trades"]))]
    if j["number"]:
        rows.insert(1, ("Project #", j["number"]))
    if j["prebid"]:
        rows.append(("Pre-Bid Meeting", _pre_text(c, j)))
    rows.append(("Contact", f"{contact['name']} | {contact['email']} | {contact['phone']}"))
    g = j["gc"]["name"]
    variants = {
        "buildingconnected": [
            (f"{g} has invited you to bid on {j['name']}", "notifications@buildingconnected.com",
             f"{g} via BuildingConnected", "You've been invited to bid", "View Bid Invite"),
            (f"Invitation to Bid: {j['name']}", "team@buildingconnected.com", "BuildingConnected",
             f"{g} would like you to submit a bid", "Will You Bid?"),
            (f"Bid Invite - {j['name']} - {g}", "notifications@buildingconnected.com",
             f"{contact['name']} ({g}) via BuildingConnected", f"{contact['name']} at {g} invited your company to bid",
             "Open in BuildingConnected"),
            (f"You're invited: {j['name']} (bids due {j['bid_due'].month}/{j['bid_due'].day})", "noreply@buildingconnected.com",
             "Autodesk BuildingConnected", f"New invitation from {g}", "Respond to invite"),
        ],
        "planhub": [
            (f"New Project Invitation: {j['name']}", "noreply@planhub.com", "PlanHub",
             f"{g} has invited you to bid on a project on PlanHub", "View Project"),
            (f"You have been invited to bid on {j['name']}", "notifications@planhub.com", "PlanHub Notifications",
             "A general contractor has invited you to bid", "View Project Details"),
            (f"PlanHub: ITB from {g} - {j['name']}", "invites@planhub.com", f"{g} via PlanHub",
             "Project invitation", "Bid this project"),
        ],
        "constructconnect": [
            (f"Invitation to Bid: {j['name']} - {g}", "bidinvites@isqft.com", f"{g} via ConstructConnect",
             f"{g} invites you to bid the following project", "View Project and Documents"),
            (f"ITB - {j['name']}", "projectinvite@constructconnect.com", "ConstructConnect",
             f"You have received an Invitation to Bid from {g}", "Click here to view the project"),
            (f"[iSqFt] {g} Bid Invitation: {j['name']}", "noreply@isqft.com", "iSqFt Bid Invitations",
             "Bid Invitation", "Access Bid Documents"),
        ],
        "smartbid": [
            (f"ITB: {j['name']}", "noreply@smartbidnet.com", f"ITB from {g}", "Invitation to Bid", "View Project / Download Plans"),
            (f"{g} - Invitation to Bid - {j['name']}", "itb@smartbidnet.com", f"{g} (SmartBid)",
             f"{g} is requesting bids for", "Click to Respond"),
            (f"SmartBid ITB {j['name']} | Bids due {j['bid_due']:%m/%d/%Y}", "noreply@smartbidnet.com", "SmartBid",
             "You have been invited", "Open Invitation"),
        ],
        "procore": [
            (f"Bid Invitation: {j['name']} - {j['trades'][0]}", "no-reply@procore.com", f"{g} (via Procore)",
             f"You have been invited to bid on {j['name']}", "View Bid Package"),
            (f"{g} invites you to bid: {j['name']}", "bidding@procore.com", "Procore",
             f"{contact['name']} invited you to bid", "Bid Now"),
            (f"Invitation to Bid | {j['name']} | {g}", "notifications@procoretech.com", "Procore Bidding",
             "Invitation to bid", "Review and Respond"),
        ],
        "pipeline": [
            (f"Invitation to Bid - {j['name']}", "noreply@pipelinesuite.com", g, f"{g} invites you to bid",
             "Go to ePlanroom"),
            (f"{g}: ITB {j['name']}", "itb@pipelinesuite.com", f"{g} Estimating",
             "You are invited to submit a proposal for", "View Plans & Specs"),
            (f"Bid Request: {j['name']} ({j['bid_due']:%m/%d})", "noreply@pipelinesuite.com", f"{g} via Pipeline",
             "Bid request", "Open Planroom"),
        ],
    }[platform]
    subject, addr, display, intro, button = c.heldout(variants)
    footer = (f"You are receiving this email because {g} added you to their bidders list. Manage notifications or "
              f"unsubscribe: {UNSUB}{r.getrandbits(32)}")
    html = html_doc(rows, title=intro, intro=f"{intro}: <b>{j['name']}</b>", button=(button, link), footer=footer,
                    brand=platform)
    text = html_to_plain(rows, f"{intro}: {j['name']}", (button, link), footer) if r.random() < 0.7 else None
    m = msg(r, frm=f'"{display}" <{addr}>', subject=subject, sent=sent, text=text, html=html,
            domain=addr.split("@")[1], reply_to=contact["email"] if r.random() < 0.6 else "",
            headers={"List-Unsubscribe": f"<{UNSUB}x>"})
    world = _common_world(c, sent, j)
    lab = label("bid_invite", "new", **invite_fields(j, links=[link], contact=contact))
    return m, lab, world


def sc_bidnet(c: Ctx, direct: bool = False):
    """A public agency's solicitation: through BidNet Direct, or the agency's own Advertisement for Bids."""
    r = c.rng
    sent = c.sent()
    j = job(r, c.P, sent, "J1", platform="bidnet")
    agency = j["owner"]
    j["gc"] = {"name": agency, "short": agency.split()[0], "domain": slug(agency) + ".gov.test",
               "people": [person(r, c.P, slug(agency) + ".gov.test")]}
    j["gc"]["people"][0]["title"] = "Purchasing Agent"
    sol = f"{r.choice(['RFB', 'ITB', 'IFB', 'BID'])}-{j['bid_due'].year}-{r.randint(10, 999):03d}"
    j["number"] = sol
    contact = j["gc"]["people"][0]
    zone = j["address"]["zone"]
    if direct:
        link = f"https://{slug(agency)}.gov.test/purchasing/bids/{sol}"
        due = _tz_style(c, j, style=r.choice([dates.s_local, dates.s_legal if c.split == "test" else dates.s_long]))
        pre = (f"A {'mandatory' if r.random() < 0.5 else 'non-mandatory'} pre-bid conference will be held on "
               f"{_pre_text(c, j)}." if j["prebid"] else "")
        body = c.heldout([
            (f"ADVERTISEMENT FOR BIDS\n\nSealed bids for the {j['name']}, {sol}, will be received by the {agency} at "
             f"{_loc(j)} until {due}, at which time they will be publicly opened and read aloud. {pre}\n\nBidding "
             f"documents may be obtained at {link}. Bid security of 5% is required.\n\n{contact['name']}\n"
             f"Purchasing Agent, {agency}\n{contact['phone']}\n{contact['email']}"),
            (f"NOTICE TO BIDDERS\n{agency}\nProject: {j['name']}\nSolicitation No.: {sol}\n\nThe {agency} invites "
             f"sealed bids. Bids are due no later than {due}. Work is located at {_loc(j)}. {pre}\nDocuments: {link}\n"
             f"Questions to {contact['name']}, {contact['email']}, {contact['phone']}."),
            (f"INVITATION FOR BIDS ({sol})\n\nThe {agency} (\"Owner\") will accept sealed bids for {j['name']} at its "
             f"office, {_loc(j)}, until {due}. {pre} Copies of the Contract Documents are on file at {link}. The Owner "
             f"reserves the right to reject any and all bids.\nContact: {contact['name']} at {contact['phone']} or {contact['email']}"),
        ])
        m = msg(r, frm=f'"{agency} Purchasing" <{contact["email"]}>', subject=r.choice(
            [f"Advertisement for Bids - {j['name']}", f"{sol} {j['name']}", f"Notice to Bidders: {j['name']}"]),
            sent=sent, text=body, domain=j["gc"]["domain"])
    else:
        link = platform_link(j, "bidnet")
        due = _tz_style(c, j)
        rows = [("Solicitation Title", j["name"]), ("Solicitation Number", sol), ("Agency", agency),
                ("Closing Date", due), ("Location", f"{j['address']['city']}, {j['address']['state']}")]
        if j["prebid"]:
            rows.append(("Pre-Bid Conference", _pre_text(c, j)))
        rows.append(("Contact", f"{contact['name']}, {contact['email']}"))
        subject = c.heldout([f"New Bid Opportunity: {j['name']}", f"BidNet Direct - {sol} - {j['name']}",
                             f"Solicitation Notice: {j['name']} ({agency})"])
        html = html_doc(rows, title="A new solicitation matches your profile", intro=f"{agency} has published a solicitation",
                        button=("View Solicitation", link), footer=f"BidNet Direct. Unsubscribe: {UNSUB}1")
        m = msg(r, frm='"BidNet Direct" <notifications@bidnetdirect.com>', subject=subject, sent=sent, html=html,
                text=html_to_plain(rows, "A new solicitation", ("View Solicitation", link)), domain="bidnetdirect.com")
    fields = invite_fields(j, links=[link], contact=contact, gc_name=agency)
    if direct:
        fields["location"] = {"street": j["address"]["street"], "city": j["address"]["city"], "state": j["address"]["state"]}
    else:
        fields["location"] = {"street": None, "city": j["address"]["city"], "state": j["address"]["state"]}
        fields["contact"]["phone"] = None
    return m, label("bid_invite", "new", **fields), _common_world(c, sent, j)


def sc_gc_direct_invite(c: Ctx, *, html_only=False, spanish=False):
    r = c.rng
    sent = c.sent()
    j = job(r, c.P, sent, "J1")
    p = j["gc"]["people"][0]
    link = share_link(r, j)
    style = r.choice(dates.styles_for(c.split))
    due = _tz_style(c, j, style=style)
    pre = f"\nPre-bid walk: {_pre_text(c, j)}" if j["prebid"] else ""
    hi = r.choice(["Hi all,", "Good morning,", "Hello,", "All,", f"Hi {SUB_COMPANY} team,", "Greetings,"])
    body = c.heldout([
        f"{hi}\n\n{j['gc']['name']} is bidding {j['name']} and we would like your pricing for {', '.join(j['trades'])}."
        f"\n\nBids due: {due}\nLocation: {_loc(j)}{pre}\nPlans and specs: {link}\n\nPlease confirm if you will be bidding.",
        f"{hi}\nWe are pleased to invite you to bid the {j['name']} project located at {_loc(j)}. Proposals are due "
        f"{due}.{pre}\nDrawings can be downloaded here: {link}\nScope: {', '.join(j['trades'])}",
        f"{hi}\n\nPlease see the invitation to bid below.\n\nPROJECT: {j['name']}\nADDRESS: {_loc(j)}\nBID DATE: {due}"
        f"{pre.upper()}\nDOCUMENTS: {link}\nTRADES: {', '.join(j['trades'])}",
        f"{hi} quick one - we're pricing {j['name']} ({j['address']['city']}) and need a {j['trades'][0].lower()} "
        f"number by {due}. Site is {_loc(j)}.{pre} Docs are on our share: {link} . Let me know if you're in.",
    ])
    if j["number"]:
        body = body.replace(j["name"], f"{j['name']} (Job #{j['number']})", 1)
    if spanish:
        body = r.choice(SPANISH_INVITES).format(name=j["name"], due=due, city=j["address"]["city"],
                                                 state=j["address"]["state"], link=link) + "\n\n" + body
    body += sig(r, p, j["gc"]["name"])
    subj = r.choice([f"ITB - {j['name']}", f"Invitation to Bid: {j['name']}", f"{j['name']} - Request for Proposal",
                     f"Bid Request {j['name']}", f"RFP: {j['name']} - {j['trades'][0]}", f"{j['name']} bid invite",
                     f"Pricing request - {j['name']}"])
    if spanish:
        subj = f"Invitación a licitar / {subj}"
    html = None
    text = body
    if html_only:
        html = "<html><body>" + "".join(f"<p>{line}</p>" if line else "<br>" for line in body.split("\n")) + "</body></html>"
        text = None
    m = msg(r, frm=f'"{p["name"]}" <{p["email"]}>', subject=subj, sent=sent, text=text, html=html,
            domain=j["gc"]["domain"], cc=[j["gc"]["people"][1]["email"]] if r.random() < 0.3 else None)
    fields = invite_fields(j, links=[link], contact=p)
    if style in dates.NO_ZONE:
        fields["bid_tz"] = j["address"]["zone"]         # unstated: the job's own zone
    return m, label("bid_invite", "new", **fields), _common_world(c, sent, j)


def _forward(c: Ctx, inner: dict, depth: int, *, who=None) -> dict:
    """Forward ``inner`` ``depth`` times (a colleague, then the chief estimator...)."""
    r = c.rng
    cur = inner
    for d in range(depth):
        name, addr = who or r.choice(OWN_PEOPLE)
        body = cur["text"] if cur["text"] is not None else _strip(cur["html"] or "")
        quoted = (f"---------- Forwarded message ---------\nFrom: {cur['from']}\nDate: {cur['date']}\n"
                  f"Subject: {cur['subject']}\nTo: {', '.join(cur['to'])}\n\n{body}")
        if r.random() < 0.4:
            quoted = (f"From: {cur['from']}\nSent: {cur['date']}\nTo: {', '.join(cur['to'])}\nSubject: {cur['subject']}"
                      f"\n\n{body}")
        note = r.choice(["FYI - can you look at this one?", "Forwarding, please add to the bid board.", "",
                         "See below.", "Can we bid this?", "fyi"])
        sent = datetime.fromisoformat(cur["date_iso"]) + timedelta(hours=r.randint(1, 30))
        nxt = msg(r, frm=f'"{name}" <{addr}>', subject=f"{r.choice(['Fwd', 'FW', 'Fw'])}: {cur['subject']}", sent=sent,
                  text=f"{note}\n\n{quoted}", to=[OWN_ADDRESS if d else r.choice(OWN_PEOPLE)[1]],
                  attachments=cur["attachments"], domain="bluegrassfloor.test")
        cur = nxt
    return cur


def _strip(html: str) -> str:
    import html as h
    import re
    t = re.sub(r"(?i)<br\s*/?>|</p>|</tr>|</h2>", "\n", html)
    t = re.sub(r'<a [^>]*href="([^"]+)"[^>]*>([^<]*)</a>', r"\2 <\1>", t)
    t = re.sub(r"<[^>]+>", " ", t)
    return h.unescape(re.sub(r"[ \t]+", " ", t))


def sc_forwarded_invite(c: Ctx):
    base = c.rng.choice([lambda: sc_gc_direct_invite(c), lambda: sc_platform_invite(c, c.rng.choice(PLATFORMS)),
                         lambda: sc_bidnet(c, direct=True)])
    m, lab, world = base()
    depth = c.rng.choice([1, 1, 2, 3])
    return _forward(c, m, depth), lab, world


def sc_attachment_invite(c: Ctx, scanned=False):
    r = c.rng
    sent = c.sent()
    j = job(r, c.P, sent, "J1")
    p = j["gc"]["people"][0]
    due = _tz_style(c, j, style=r.choice([dates.s_long, dates.s_slash, dates.s_ordinal]))
    pdf_text = (f"{j['gc']['name'].upper()}\nINVITATION TO BID\n\nProject: {j['name']}\n"
                + (f"Project No.: {j['number']}\n" if j["number"] else "")
                + f"Location: {_loc(j)}\nBid Date: {due}\n"
                + (f"Pre-Bid Meeting: {_pre_text(c, j)}\n" if j["prebid"] else "")
                + f"Scope: {', '.join(j['trades'])}\nContact: {p['name']}, {p['email']}, {p['phone']}\n"
                  "Bid documents are available from our office upon request.")
    fname = r.choice([f"ITB - {j['name']}.pdf", "Invitation to Bid.pdf", f"{slug(j['name'])[:12]}_ITB.pdf",
                      "Bid Invitation Letter.pdf", "scan0001.pdf" if scanned else "ITB.pdf"])
    att = [{"name": fname, "content_type": "application/pdf", "text": pdf_text, "scanned": scanned}]
    body = r.choice(["Please see attached invitation to bid.", "See attached.", "", "Attached is our ITB for the "
                     "above referenced project. Please confirm receipt.", "Please review the attached and let us know."])
    subj = r.choice(["Invitation to Bid", f"ITB {j['name']}", "Bid Invitation", "Scanned document",
                     f"{j['gc']['short']} ITB", "Attached"])
    if scanned and r.random() < 0.5:
        subj = r.choice(["Scanned from a Xerox multifunction printer", "Message from KM_C450i", "Scan"])
        body = "Please open the attached document. It was scanned and sent to you using a Xerox multifunction printer."
    m = msg(r, frm=f'"{p["name"]}" <{p["email"]}>', subject=subj, sent=sent,
            text=body + ("\n" + sig(r, p, j["gc"]["name"], disclaimer=False) if body else ""), attachments=att,
            domain=j["gc"]["domain"])
    if scanned:
        # what is readable without reading the scan: the sender and whatever the subject/body name
        vis = {"gc_company", "contact"} | ({"project_name"} if j["name"] in subj else set())
        fields = invite_fields(j, links=[], contact=p, visible=vis)
    else:
        fields = invite_fields(j, links=[], contact=p)
    return m, label("bid_invite", "new", **fields, scanned=scanned), _common_world(c, sent, j)


PLATFORMS = ["buildingconnected", "planhub", "constructconnect", "smartbid", "procore", "pipeline"]


def _existing(c: Ctx, platform: str = "", *, other_gc=False):
    """A job already in the workspace (created from an earlier invite) and the context to mail about it."""
    r = c.rng
    first = c.sent()
    j = job(r, c.P, first, "J1", platform=platform)
    j["links_known"] = [platform_link(j, platform)] if platform else []
    sent = first + timedelta(days=r.randint(1, 5), hours=r.randint(0, 20))
    if sent > j["bid_due"]:
        sent = j["bid_due"] - timedelta(days=1)
    orig_mid = mid(r, j["gc"]["domain"])
    history = [{"message_id": orig_mid, "subject": f"ITB - {j['name']}", "job": "J1", "kind": "inbound"}]
    return j, sent, history


def sc_same_project_other_gc(c: Ctx):
    """Another GC invites us to a job we already have (from the first GC): it files to that job, not a new one."""
    r = c.rng
    j, sent, history = _existing(c, r.choice(PLATFORMS + [""]))
    g2 = gc(r, c.P)
    while g2["name"] == j["gc"]["name"]:
        g2 = gc(r, c.P)
    j2 = dict(j)
    j2["gc"] = g2
    p = g2["people"][0]
    link = share_link(r, j2) if r.random() < 0.5 else platform_link(j2 | {"pid": j["pid"][::-1]}, r.choice(PLATFORMS))
    due = _tz_style(c, j2)
    body = (f"Hello,\n\n{g2['name']} is also bidding {j['name']} at {_loc(j)} and invites your firm to submit pricing "
            f"for {', '.join(j['trades'])}. Bids are due to us {due}.\nDocuments: {link}" + sig(r, p, g2["name"]))
    m = msg(r, frm=f'"{p["name"]}" <{p["email"]}>', subject=r.choice([f"ITB - {j['name']}", f"Invitation to Bid: {j['name']}",
            f"{j['name']} - {g2['short']} bid request"]), sent=sent, text=body, domain=g2["domain"])
    fields = invite_fields(j2, links=[link], contact=p, gc_name=g2["name"], with_prebid=False)
    return m, label("bid_invite", "J1", **fields), _common_world(c, sent, j, include_target=True, history=history)


def sc_resend(c: Ctx):
    """The same invite re-sent (a reminder, or the platform's second notice): files to the existing job."""
    r = c.rng
    plat = r.choice(PLATFORMS)
    j, sent, history = _existing(c, plat)
    link = platform_link(j, plat)
    g = j["gc"]["name"]
    due = _tz_style(c, j)
    subj = c.heldout([f"Reminder: {g} has invited you to bid on {j['name']}", f"Invitation to Bid: {j['name']}",
                      f"RESENT: Invitation to Bid - {j['name']}", f"Still interested? {j['name']} bids due soon",
                      f"Second notice - ITB {j['name']}"])
    rows = [("Project", j["name"]), ("Bid Due", due), ("Location", _loc(j))]
    html = html_doc(rows, title="You haven't responded yet", intro=f"{g} is still waiting for your response",
                    button=("Respond", link), footer=f"Unsubscribe {UNSUB}2", brand=plat)
    m = msg(r, frm=f'"{g} via {plat.title()}" <notifications@{_pdomain(plat)}>', subject=subj, sent=sent, html=html,
            domain=_pdomain(plat))
    fields = invite_fields(j, links=[link], with_prebid=False, contact=None)
    return m, label("bid_invite", "J1", **fields), _common_world(c, sent, j, include_target=True, history=history)


def _pdomain(plat: str) -> str:
    return {"buildingconnected": "buildingconnected.com", "planhub": "planhub.com", "constructconnect": "isqft.com",
            "smartbid": "smartbidnet.com", "procore": "procore.com", "pipeline": "pipelinesuite.com",
            "bidnet": "bidnetdirect.com"}[plat]


def sc_bid_date_change(c: Ctx, *, cancel=False, postpone=False):
    r = c.rng
    plat = r.choice(PLATFORMS + ["", ""])
    j, sent, history = _existing(c, plat)
    g = j["gc"]["name"]
    new_due = j["bid_due"] + timedelta(days=r.choice([2, 3, 5, 7, 7, 14]))
    new_due = new_due.replace(hour=r.choice([10, 14, 14, 15]), minute=0)
    new_due = new_due.astimezone(ZoneInfo(j["address"]["zone"])).replace(tzinfo=None).replace(tzinfo=ZoneInfo(j["address"]["zone"]))
    jj = dict(j)
    jj["bid_due"] = new_due
    due_txt = _tz_style(c, jj)
    p = j["gc"]["people"][0]
    if cancel or postpone:
        what = "cancelled" if cancel else "postponed until further notice"
        body = c.heldout([f"All,\n\nPlease be advised the bid for {j['name']} has been {what}. We will notify you if "
                          f"the project is re-bid.", f"The owner has decided to {'cancel' if cancel else 'postpone'} "
                          f"the {j['name']} project. No bids will be accepted on the original date.",
                          f"Bid {what.split()[0].upper()}: {j['name']}. Thank you for your time and interest."])
        subj = r.choice([f"Bid {'Cancelled' if cancel else 'Postponed'} - {j['name']}",
                         f"{j['name']} - bid {'cancellation' if cancel else 'postponement'}",
                         f"RE: ITB - {j['name']}"])
        fields = {"cancelled": cancel, "postponed": postpone, "bid_due": None}
    else:
        body = c.heldout([f"All,\n\nThe bid date for {j['name']} has been extended to {due_txt}. All other "
                          "information remains the same.", f"Please note the new bid date for {j['name']}: {due_txt}.",
                          f"Bid due date updated\n\nProject: {j['name']}\nNew Bid Due: {due_txt}\nPrevious: "
                          f"{j['bid_due']:%m/%d/%Y}", f"Heads up - owner pushed {j['name']} to {due_txt}."])
        subj = r.choice([f"Bid Date Change - {j['name']}", f"{j['name']}: bid due date updated",
                         f"Bid Extension: {j['name']}", f"RE: Invitation to Bid: {j['name']}",
                         f"UPDATED BID DATE {j['name']}"])
        fields = {"cancelled": False, "postponed": False, "bid_due": new_due.isoformat()}
    if plat and r.random() < 0.6:
        link = platform_link(j, plat)
        html = html_doc([("Project", j["name"])], title=subj, intro=body.replace("\n", "<br>"),
                        button=("View Project", link), footer=f"Unsubscribe {UNSUB}3", brand=plat)
        m = msg(r, frm=f'"{g} via {plat}" <notifications@{_pdomain(plat)}>', subject=subj, sent=sent, html=html,
                domain=_pdomain(plat))
    else:
        reply = subj.startswith("RE:")
        m = msg(r, frm=f'"{p["name"]}" <{p["email"]}>', subject=subj, sent=sent, text=body + sig(r, p, g),
                domain=j["gc"]["domain"], in_reply_to=history[0]["message_id"] if reply else "")
    return m, label("bid_update", "J1", **fields), _common_world(c, sent, j, include_target=True, history=history)


def sc_addendum(c: Ctx, *, revision=False):
    r = c.rng
    plat = r.choice(PLATFORMS + ["", "", ""])
    j, sent, history = _existing(c, plat)
    g = j["gc"]["name"]
    p = j["gc"]["people"][r.randint(0, 1)]
    n = r.randint(1, 6)
    word = r.choice(["Bulletin", "ASI", "Revision", "Supplemental Instructions"]) if revision else r.choice(
        ["Addendum", "Addendum No.", "ADDENDUM #", "Addendum"])
    num = f"{n}" if r.random() < 0.8 else f"{n:02d}"
    tag = f"{word} {num}".replace("No. ", "No. ").replace("# ", "#")
    files = [{"name": r.choice([f"{tag}.pdf", f"{j['name'][:20]} - {tag}.pdf", f"ADD{n:02d}_{slug(j['name'])[:10]}.pdf",
                                f"{word}_{n}_Narrative.pdf"]), "content_type": "application/pdf",
              "text": f"{tag.upper()}\nProject: {j['name']}\nDate: {sent:%m/%d/%Y}\n1. Revise finish schedule on A601.\n"
                      f"2. Replace Section 09 65 19 in its entirety.", "scanned": False}]
    if r.random() < 0.4:
        files.append({"name": f"A{r.randint(100, 699)}.pdf", "content_type": "application/pdf",
                      "text": "FLOOR FINISH PLAN", "scanned": False})
    ref_name = j["name"] if r.random() < 0.75 else (j["number"] or j["name"])
    if plat and r.random() < 0.55:
        link = platform_link(j, plat)
        intro = c.heldout([f"{tag} has been posted for {ref_name}", f"New files have been added to {ref_name}",
                           f"{g} uploaded {tag} to {ref_name}", f"Project documents updated: {ref_name} ({tag})"])
        subj = r.choice([intro, f"{tag} - {ref_name}", f"Updated documents: {ref_name}"])
        html = html_doc([("Project", ref_name), ("Files", tag)], title=intro, intro=intro, button=("View files", link),
                        footer=f"Unsubscribe {UNSUB}4", brand=plat)
        m = msg(r, frm=f'"{g} via {plat}" <notifications@{_pdomain(plat)}>', subject=subj, sent=sent, html=html,
                domain=_pdomain(plat))
        links = [link]
        if plat == "buildingconnected" and "files" in intro.lower():
            pass
    else:
        reply = r.random() < 0.35
        subj = (f"RE: ITB - {j['name']}" if reply else
                r.choice([f"{tag} - {ref_name}", f"{ref_name} {tag}", f"{tag} Issued: {ref_name}",
                          f"{ref_name} - {tag} and revised drawings"]))
        body = c.heldout([f"All,\n\nAttached is {tag} for {ref_name}. Please acknowledge receipt on your bid form.",
                          f"Please find {tag} attached. Bid date remains unchanged.",
                          f"{tag} for the above project is attached; it revises the finish schedule and replaces "
                          "section 09 65 19.", f"See attached {tag.lower()}. Thanks"])
        m = msg(r, frm=f'"{p["name"]}" <{p["email"]}>', subject=subj, sent=sent, text=body + sig(r, p, g),
                attachments=files, domain=j["gc"]["domain"],
                in_reply_to=history[0]["message_id"] if reply else "")
        links = []
    fields = {"addendum_number": str(n), "links": links}
    return m, label("addendum", "J1", **fields), _common_world(c, sent, j, include_target=True, history=history)


def sc_rfi(c: Ctx):
    r = c.rng
    j, sent, history = _existing(c)
    p = j["gc"]["people"][0]
    n = r.randint(1, 40)
    topic = r.choice(["Flooring transition at corridor", "Base type in restrooms", "Moisture mitigation scope",
                      "Ceiling height in Room 104", "Tile pattern at lobby", "Door hardware set 3"])
    ours = mid(r, "bluegrassfloor.test")
    history.append({"message_id": ours, "subject": f"RFI #{n} - {topic}", "job": "J1", "kind": "outbound_rfi",
                    "ref": f"RFI-{n}"})
    reply = r.random() < 0.7
    if reply:
        subj = r.choice([f"RE: RFI #{n} - {topic}", f"Re: RFI {n:03d} {topic}", f"RE: {j['name']} RFI #{n}"])
        body = (r.choice([f"Response from the architect: provide {r.choice(['rubber', 'vinyl'])} base throughout.",
                          "Per the design team, moisture mitigation is by the GC; exclude from your bid.",
                          "Answer: use the transition strip shown in detail 4/A501."])
                + sig(r, p, j["gc"]["name"]) + f"\n\nOn {sent - timedelta(days=2):%a, %b %d, %Y} Terry Ballard wrote:\n> "
                f"RFI #{n}: {topic}. Please clarify.")
        m = msg(r, frm=f'"{p["name"]}" <{p["email"]}>', subject=subj, sent=sent, text=body, domain=j["gc"]["domain"],
                in_reply_to=ours if r.random() < 0.85 else "", references=[ours])
    else:
        subj = r.choice([f"RFI #{n} Response - {j['name']}", f"{j['name']} - RFI Log Update", f"RFI {n}: {topic}"])
        body = (f"Attached is the response to RFI #{n} ({topic}) for {j['name']}." + sig(r, p, j["gc"]["name"]))
        m = msg(r, frm=f'"{p["name"]}" <{p["email"]}>', subject=subj, sent=sent, text=body, domain=j["gc"]["domain"],
                attachments=[{"name": f"RFI {n:03d} Response.pdf", "content_type": "application/pdf",
                              "text": f"RFI {n} RESPONSE\n{topic}", "scanned": False}])
    return m, label("rfi", "J1", rfi_number=str(n)), _common_world(c, sent, j, include_target=True, history=history)


def sc_correspondence(c: Ctx):
    r = c.rng
    j, sent, history = _existing(c)
    p = j["gc"]["people"][r.randint(0, 1)]
    g = j["gc"]["name"]
    kind = r.choice(["bid_form", "clarify", "results", "award", "minutes", "confirm", "thanks", "scope"])
    subj, body = {
        "bid_form": (f"{j['name']} - Bid Form", f"Please use the attached bid form for {j['name']}. Include alternates 1-3."),
        "clarify": (f"Scope clarification - {j['name']}", f"For {j['name']}, please include the stair treads in your "
                                                          "flooring scope and carry an allowance for floor prep."),
        "results": (f"Bid Results: {j['name']}", f"Thank you for bidding {j['name']}. The project was awarded to "
                                                 "another contractor. We appreciate your effort."),
        "award": (f"Intent to Award - {j['name']}", f"We intend to award {g}'s subcontract for {j['trades'][0]} on "
                                                    f"{j['name']} to your firm. Please send your insurance certificate."),
        "minutes": (f"{j['name']} Pre-Bid Meeting Minutes", f"Attached are the minutes and sign-in sheet from the "
                                                            f"pre-bid meeting for {j['name']}."),
        "confirm": (f"Are you bidding {j['name']}?", f"Please confirm by Friday whether you will submit a bid for "
                                                     f"{j['name']}."),
        "thanks": (f"RE: ITB - {j['name']}", "Got it, thanks for the confirmation. Looking forward to your number."),
        "scope": (f"{j['name']} - question on your proposal", f"Does your proposal for {j['name']} include the "
                                                              "moisture testing? Please clarify before Tuesday."),
    }[kind]
    reply = subj.startswith("RE:")
    m = msg(r, frm=f'"{p["name"]}" <{p["email"]}>', subject=subj, sent=sent, text=body + sig(r, p, g),
            domain=j["gc"]["domain"], in_reply_to=history[0]["message_id"] if reply else "")
    if kind in ("bid_form", "minutes"):
        m["attachments"] = [{"name": "Bid Form.pdf" if kind == "bid_form" else "Pre-Bid Minutes.pdf",
                             "content_type": "application/pdf", "text": f"{j['name']}\n{kind.upper()}", "scanned": False}]
    return m, label("correspondence", "J1", sub=kind), _common_world(c, sent, j, include_target=True, history=history)


def sc_calendar(c: Ctx):
    """A pre-bid meeting calendar invite for a job we have."""
    r = c.rng
    j, sent, history = _existing(c)
    if not j["prebid"]:
        p = j["bid_due"] - timedelta(days=5)
        j["prebid"] = dates.aware(p.year, p.month, p.day, 10, 0, j["address"]["zone"])
    p = j["gc"]["people"][0]
    pre = j["prebid"]
    ics = ("BEGIN:VCALENDAR\r\nPRODID:-//Fictional Mail//EN\r\nVERSION:2.0\r\nMETHOD:REQUEST\r\nBEGIN:VEVENT\r\n"
           f"DTSTART;TZID={j['address']['zone']}:{pre:%Y%m%dT%H%M%S}\r\n"
           f"DTEND;TZID={j['address']['zone']}:{pre + timedelta(hours=1):%Y%m%dT%H%M%S}\r\n"
           f"SUMMARY:Pre-Bid Meeting - {j['name']}\r\nLOCATION:{_loc(j)}\r\n"
           f"ORGANIZER;CN={p['name']}:mailto:{p['email']}\r\nUID:{r.getrandbits(64):x}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    subj = r.choice([f"Invitation: Pre-Bid Meeting - {j['name']} @ {pre:%a %b %d, %Y} {dates._h12(pre, r)}",
                     f"Pre-Bid Meeting - {j['name']}", f"Updated invitation: {j['name']} pre-bid site walk"])
    m = msg(r, frm=f'"{p["name"]}" <{p["email"]}>', subject=subj, sent=sent,
            text=f"You have been invited to the following event.\n\nPre-Bid Meeting - {j['name']}\nWhen: "
                 f"{pre:%A %b %d, %Y %I:%M %p} {pre.tzname()}\nWhere: {_loc(j)}",
            attachments=[{"name": "invite.ics", "content_type": "text/calendar", "text": ics, "scanned": False}],
            domain=j["gc"]["domain"])
    return m, label("correspondence", "J1", sub="prebid_calendar", prebid=pre.isoformat()), _common_world(
        c, sent, j, include_target=True, history=history)


def sc_platform_notice(c: Ctx):
    r = c.rng
    plat = r.choice(PLATFORMS)
    j, sent, history = _existing(c, plat)
    link = platform_link(j, plat)
    g = j["gc"]["name"]
    days = max(1, (j["bid_due"] - sent).days)
    intro = c.heldout([f"Reminder: bids for {j['name']} are due in {days} days",
                       f"Your intent to bid on {j['name']} has been received by {g}",
                       f"{g} approved your NDA request for {j['name']}",
                       f"Your bid for {j['name']} was submitted successfully",
                       f"{g} viewed your proposal for {j['name']}",
                       f"Bid due tomorrow: {j['name']}"])
    html = html_doc([("Project", j["name"]), ("General Contractor", g)], title=intro, intro=intro,
                    button=("Open project", link), footer=f"Notification settings: {UNSUB}5", brand=plat)
    m = msg(r, frm=f'"{plat.title()}" <notifications@{_pdomain(plat)}>', subject=intro, sent=sent, html=html,
            text=html_to_plain([("Project", j["name"])], intro, ("Open project", link)) if r.random() < 0.5 else None,
            domain=_pdomain(plat))
    return m, label("plan_room_notice", "J1"), _common_world(c, sent, j, include_target=True, history=history)


# ── mail to ignore ───────────────────────────────────────────────────────────

def sc_digest(c: Ctx):
    """A platform's digest of many open projects: bid words, links, dates, but no invitation to us."""
    r = c.rng
    sent = c.sent()
    plat = r.choice(PLATFORMS + ["bidnet"])
    jobs = [job(r, c.P, sent, f"X{i}") for i in range(r.randint(3, 8))]
    rows = [(x["name"], f"{x['address']['city']}, {x['address']['state']} - Bid Date {x['bid_due']:%m/%d/%Y}") for x in jobs]
    subj = c.heldout([f"{len(jobs)} new projects match your trades", f"Projects bidding near {jobs[0]['address']['city']}",
                      "Your weekly bid opportunities", f"New public bids this week ({len(jobs)})",
                      "Don't miss these upcoming bid dates", "Leads you may have missed"])
    html = html_doc(rows, title=subj, intro="Upgrade to see full project details and documents.",
                    button=("See all projects", f"https://app.{_pdomain(plat)}/discover"),
                    footer=f"Marketing email. Unsubscribe {UNSUB}6", brand=plat)
    m = msg(r, frm=f'"{plat.title()} Leads" <marketing@{_pdomain(plat)}>', subject=subj, sent=sent, html=html,
            domain=_pdomain(plat), headers={"List-Unsubscribe": f"<{UNSUB}d>", "Precedence": "bulk"})
    return m, label("other", None, sub="digest"), _common_world(c, sent, None)


def sc_marketing(c: Ctx):
    r = c.rng
    sent = c.sent()
    vendor = r.choice(["Takeoff Pro Software", "BidWinner CRM", "Floorstar Distributors", "EstimatorAI Webinar",
                       "Concrete Expo 2027", "SafetyFirst Training", "Tile Supply Co.", "Contractor Leads Weekly"])
    dom = slug(vendor) + ".test"
    subj = c.heldout(["Win more bids in 2027 - free webinar Thursday", "Your invitation to our bid-day open house",
                      "Bid smarter: 30% off estimating software", "New LVT collections - request a quote today!",
                      "Invitation: Construction Leadership Summit", "Are you bidding on the projects your competitors are?",
                      "Last chance: proposal templates that win jobs"])
    body = (f"{subj}\n\nJoin thousands of contractors who submit more bids with {vendor}. Request pricing, download "
            f"our proposal template, or register for the event on December {r.randint(1, 28)}.\n"
            f"https://www.{dom}/promo\nUnsubscribe: {UNSUB}m")
    m = msg(r, frm=f'"{vendor}" <news@{dom}>', subject=subj, sent=sent, text=body,
            html="<html><body>" + body.replace("\n", "<br>") + "</body></html>", domain=dom,
            headers={"List-Unsubscribe": f"<{UNSUB}m>", "Precedence": "bulk"})
    return m, label("other", None, sub="marketing"), _common_world(c, sent, None)


def sc_phish(c: Ctx):
    r = c.rng
    sent = c.sent()
    g = gc(r, c.P)
    look = r.choice(["buildingconnected-docs.test", "planhub-secure.test", "procore-bids.test", "docusign-share.test",
                     "isqft-portal.test", slug(g["short"]) + "-bids.test"])
    p = person(r, c.P, look)
    name = project_name(r, c.P)
    subj = c.heldout([f"Invitation to Bid: {name} - documents shared with you", "You have received a secure bid document",
                      f"ITB {name} - action required", "Bid Proposal: View Document (DocuSign)",
                      f"Urgent: Updated bid package for {name}"])
    body = (f"{g['name']} has shared bid documents with you.\n\nProject: {name}\nBid Due: within 48 hours\n\n"
            f"To view the documents you must verify your email account: https://{look}/login?verify="
            f"{r.getrandbits(40):x}\n\nThis link expires in 24 hours.")
    m = msg(r, frm=f'"{g["name"]} Bids" <{p["email"]}>', subject=subj, sent=sent, text=body, auth="fail", domain=look,
            html=f"<html><body><p>{body.replace(chr(10), '<br>')}</p><a href='https://{look}/login'>VIEW DOCUMENT</a></body></html>")
    if r.random() < 0.3:
        m["attachments"] = [{"name": "Bid_Documents.html", "content_type": "text/html", "text": "<form>password</form>",
                             "scanned": False}]
    return m, label("other", None, sub="phishing"), _common_world(c, sent, None)


def sc_personal(c: Ctx):
    r = c.rng
    sent = c.sent()
    p = person(r, c.P, r.choice(["gmail.test", "familymail.test", "outlook.test"]))
    subj, body = r.choice([
        ("Dinner Saturday?", "Are we still on for dinner Saturday? Bring the kids."),
        ("Soccer schedule", "Practice moved to 6pm. The tournament bid for state is due Friday!"),
        ("Re: fantasy league", "Your bid on the free agent didn't go through, try again."),
        ("Your order has shipped", "Your order #44512 has shipped and will arrive Tuesday."),
        ("Benefits enrollment", "Open enrollment for 2027 benefits closes December 4."),
        ("Payroll schedule change", "Payroll will process on Wednesday due to the holiday."),
    ])
    m = msg(r, frm=f'"{p["name"]}" <{p["email"]}>', subject=subj, sent=sent, text=body, domain=p["email"].split("@")[1])
    return m, label("other", None, sub="personal"), _common_world(c, sent, None)


def sc_autoreply(c: Ctx):
    r = c.rng
    j, sent, history = _existing(c)
    p = j["gc"]["people"][0]
    if r.random() < 0.5:
        subj = r.choice([f"Automatic reply: RFI #3 - {j['name']}", f"Out of Office: RE: ITB - {j['name']}"])
        body = f"I am out of the office until {sent + timedelta(days=4):%m/%d} with limited access to email."
        frm = f'"{p["name"]}" <{p["email"]}>'
        headers = {"Auto-Submitted": "auto-replied"}
    else:
        subj = "Undeliverable: " + r.choice([f"RFI #3 - {j['name']}", f"Proposal - {j['name']}"])
        body = f"Delivery has failed to these recipients or groups: {p['email']}. The recipient's mailbox is full."
        frm = '"Mail Delivery System" <mailer-daemon@bluegrassfloor.test>'
        headers = {"Auto-Submitted": "auto-generated"}
    m = msg(r, frm=frm, subject=subj, sent=sent, text=body, domain="mail.test", headers=headers)
    return m, label("other", None, sub="auto"), _common_world(c, sent, j, include_target=True, history=history)


def sc_vendor(c: Ctx):
    """Supplier mail unrelated to a specific job (a price increase letter): the existing app reads quotes, but a
    general supplier letter is not job mail."""
    r = c.rng
    sent = c.sent()
    vendor = r.choice(["Midstate Flooring Supply", "Keystone Tile Distribution", "Prairie Adhesives"])
    dom = slug(vendor) + ".test"
    subj = r.choice(["Price increase effective January 1", "Holiday shipping schedule", "Updated credit application"])
    m = msg(r, frm=f'"{vendor}" <sales@{dom}>', subject=subj, sent=sent,
            text=f"Dear valued customer,\n{subj}. Please see the attached letter.", domain=dom,
            attachments=[{"name": "Letter.pdf", "content_type": "application/pdf", "text": subj, "scanned": False}])
    return m, label("other", None, sub="vendor_letter"), _common_world(c, sent, None)


def sc_orphan_notice(c: Ctx):
    """A plan-room reminder for a job that is not in the workspace (never imported): it must not start a job."""
    r = c.rng
    sent = c.sent()
    plat = r.choice(PLATFORMS)
    j = job(r, c.P, sent, "Z")
    link = platform_link(j, plat)
    intro = f"Reminder: bids for {j['name']} are due in {max(1, (j['bid_due'] - sent).days)} days"
    html = html_doc([("Project", j["name"])], title=intro, intro=intro, button=("Open", link),
                    footer=f"Settings {UNSUB}7", brand=plat)
    m = msg(r, frm=f'"{plat.title()}" <notifications@{_pdomain(plat)}>', subject=intro, sent=sent, html=html,
            domain=_pdomain(plat))
    return m, label("plan_room_notice", None), _common_world(c, sent, None)


SCENARIOS = [
    # (name, weight, builder)
    ("bc_invite", 6, lambda c: sc_platform_invite(c, "buildingconnected")),
    ("planhub_invite", 4, lambda c: sc_platform_invite(c, "planhub")),
    ("cc_invite", 4, lambda c: sc_platform_invite(c, "constructconnect")),
    ("smartbid_invite", 3, lambda c: sc_platform_invite(c, "smartbid")),
    ("procore_invite", 4, lambda c: sc_platform_invite(c, "procore")),
    ("pipeline_invite", 3, lambda c: sc_platform_invite(c, "pipeline")),
    ("bidnet_invite", 3, lambda c: sc_bidnet(c)),
    ("agency_notice", 3, lambda c: sc_bidnet(c, direct=True)),
    ("gc_direct_invite", 7, lambda c: sc_gc_direct_invite(c)),
    ("html_only_invite", 2, lambda c: sc_gc_direct_invite(c, html_only=True)),
    ("spanish_invite", 1, lambda c: sc_gc_direct_invite(c, spanish=True)),
    ("forwarded_invite", 5, sc_forwarded_invite),
    ("attachment_invite", 3, lambda c: sc_attachment_invite(c)),
    ("scanned_invite", 2, lambda c: sc_attachment_invite(c, scanned=True)),
    ("other_gc_invite", 4, sc_same_project_other_gc),
    ("resend", 3, sc_resend),
    ("bid_date_change", 4, lambda c: sc_bid_date_change(c)),
    ("bid_cancel", 2, lambda c: sc_bid_date_change(c, cancel=True)),
    ("bid_postpone", 1, lambda c: sc_bid_date_change(c, postpone=True)),
    ("addendum", 7, lambda c: sc_addendum(c)),
    ("revision", 2, lambda c: sc_addendum(c, revision=True)),
    ("rfi", 5, sc_rfi),
    ("correspondence", 6, sc_correspondence),
    ("calendar", 2, sc_calendar),
    ("platform_notice", 4, sc_platform_notice),
    ("orphan_notice", 1, sc_orphan_notice),
    ("digest", 4, sc_digest),
    ("marketing", 4, sc_marketing),
    ("phishing", 3, sc_phish),
    ("personal", 3, sc_personal),
    ("autoreply", 2, sc_autoreply),
    ("vendor_letter", 2, sc_vendor),
]

SIZES = {"train": 1600, "dev": 500, "test": 900}
SEEDS = {"train": 11, "dev": 23, "test": 37}


def generate(split: str, n: int | None = None, seed: int | None = None) -> list[dict]:
    c = Ctx(split, SEEDS[split] if seed is None else seed)
    n = SIZES[split] if n is None else n
    names = [s[0] for s in SCENARIOS]
    weights = [s[1] for s in SCENARIOS]
    builders = {s[0]: s[2] for s in SCENARIOS}
    out = []
    for i in range(n):
        name = names[i] if i < len(names) else c.rng.choices(names, weights)[0]   # every scenario at least once
        m, lab, world = builders[name](c)
        _visible_only(m, lab)
        out.append({"id": f"{split}-{i:05d}", "split": split, "scenario": name, "msg": m, "world": world, "label": lab})
    return out


def visible_text(m: dict, *, scans: bool = False) -> str:
    """Everything a reader of the message can see: headers, both bodies, readable attachment text."""
    parts = [m["from"], m["subject"], m.get("text") or "", _strip(m.get("html") or "")]
    for a in m.get("attachments") or []:
        if scans or not a.get("scanned"):
            parts.append(a.get("text") or "")
    return "\n".join(parts)


def _visible_only(m: dict, lab: dict) -> None:
    """A label never asks for a value the message does not show (a phone the signature left out, say)."""
    f = lab["fields"]
    seen = visible_text(m)
    low = seen.lower()
    if f.get("contact"):
        for k in ("name", "email", "phone"):
            if f["contact"].get(k) and f["contact"][k].lower() not in low:
                f["contact"][k] = None
        if not any(f["contact"].values()):
            f["contact"] = None
    if f.get("gc_company") and f["gc_company"].lower() not in low:
        f["gc_company"] = None
    if f.get("project_number") and f["project_number"] not in seen:
        f["project_number"] = None
    loc = f.get("location")
    if loc and loc.get("street") and loc["street"] not in seen:
        loc["street"] = None


def fingerprint(examples: list[dict]) -> str:
    import json
    h = hashlib.sha256()
    for e in examples:
        h.update(json.dumps(e, sort_keys=True, default=str).encode())
    return h.hexdigest()[:16]
