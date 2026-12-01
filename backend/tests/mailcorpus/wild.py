"""A second, independently written corpus ("wild"): other wording, and the quirks real mail carries that the first
generator never does. Written after the reader, never tuned on before its first scoring.

Quirks: Outlook Safe Links rewritten URLs; mobile signatures ("Sent from my iPhone", "Get Outlook for iOS"); mojibake
(UTF-8 read as Windows-1252) and smart quotes; inline images (logos, image001.png); bid details in a horizontal HTML
table (a header row, then a value row); ALL-CAPS mail; very long reply threads with the news on top; an addendum that
is only a PDF with no body (and a bare subject); one-line phone mail; non-breaking spaces.

Same label schema as generator.py, test pools only (disjoint from train/dev), fictional throughout.
"""
from __future__ import annotations

import random
import urllib.parse
from datetime import timedelta

from . import dates, generator as G
from .entities import OWN_ADDRESS, SUB_COMPANY

MOBILE = ["Sent from my iPhone", "Get Outlook for iOS", "Sent from my Galaxy", "Sent from Yahoo Mail on Android",
          "Sent via the Samsung Galaxy S24, an AT&T 5G smartphone"]


def safelink(url: str, rng: random.Random) -> str:
    q = urllib.parse.quote(url, safe="")
    return (f"https://nam{rng.randint(10, 12)}.safelinks.protection.outlook.com/?url={q}&data=05%7C02%7C"
            f"{rng.getrandbits(48):x}%7C0%7C0%7C638{rng.randint(100000, 999999)}&sdata=x%3D&reserved=0")


def mojibake(s: str) -> str:
    return s.replace("’", "â€™").replace("–", "â€“").replace("“", "â€œ").replace("”", "â€\x9d").replace("é", "Ã©")


def smart(s: str) -> str:
    return s.replace("'", "’").replace(" - ", " – ")


def _link(c, url):
    return safelink(url, c.rng) if c.rng.random() < 0.5 else url


def _due_words(c, j, *, style=None):
    return G._tz_style(c, j, style=style)


def _sig(c, p, company):
    r = c.rng
    if r.random() < 0.35:
        return f"\n\n{r.choice(MOBILE)}"
    return "\n\n" + r.choice([f"{p['name'].split()[0]}\n{company}\n{p['phone']}", f"-{p['name'].split()[0]}",
                              f"{p['name']} · {p['title']}\n{company} | {p['phone']} | {p['email']}",
                              f"{p['name']}\n{p['phone']}"])


def table_html(headers, values, intro):
    th = "".join(f"<th style='border:1px solid #ccc'>{h}</th>" for h in headers)
    td = "".join(f"<td style='border:1px solid #ccc'>{v}</td>" for v in values)
    return (f"<html><body><p>{intro}</p><img src='cid:image001.png@01DB' alt='logo'>"
            f"<table><tr>{th}</tr><tr>{td}</tr></table><p>Thank you</p></body></html>")


def w_invite(c: G.Ctx):
    """A direct GC invite in one of several wild shapes."""
    r = c.rng
    sent = c.sent()
    j = G.job(r, c.P, sent, "J1")
    p = j["gc"]["people"][0]
    url = G.share_link(r, j)
    link = _link(c, url)
    shape = r.choice(["table", "caps", "phone", "mojibake", "narrative"])
    due = _due_words(c, j)
    pre = f" Mandatory walk {G._pre_text(c, j)}." if j["prebid"] else ""
    html = text = None
    atts = []
    if shape == "table":
        html = table_html(["Project", "Bid Date", "Address", "Walk-thru", "Docs"],
                          [j["name"], due, G._loc(j), G._pre_text(c, j) if j["prebid"] else "n/a", f"<a href='{link}'>download</a>"],
                          f"{j['gc']['name']} requests your proposal for the project below.")
        html = html.replace("<p>Thank you</p>", f"<p>Thank you</p><p>{p['name']}<br>{j['gc']['name']}<br>{p['phone']}</p>")
        atts.append({"name": "image001.png", "content_type": "image/png", "text": "", "scanned": False})
    elif shape == "caps":
        text = (f"PLEASE PROVIDE PRICING FOR {j['name'].upper()} LOCATED AT {G._loc(j).upper()}. BIDS DUE {due.upper()}."
                f"{pre.upper()} PLANS: {link}\n\n{p['name'].upper()}\n{j['gc']['name'].upper()}\n{p['phone']}")
    elif shape == "phone":
        text = f"Can u price {j['name']}? {G._loc(j)}. Due {due}.{pre} Plans {link}" + _sig(c, p, j["gc"]["name"])
    elif shape == "mojibake":
        text = mojibake(smart(f"We’d like you to bid {j['name']} – it’s at {G._loc(j)}. Proposals due {due}.{pre} "
                              f"Drawings: {link}")) + _sig(c, p, j["gc"]["name"])
    else:
        text = (f"Good afternoon,\n\nOur office is assembling a bid for {j['name']} and your company was recommended. "
                f"The site is {G._loc(j)}. We need numbers in hand by {due}.{pre}\nProject documents are posted at {link}"
                f"\n\nRespectfully," + _sig(c, p, j["gc"]["name"]))
    subj = r.choice([f"{j['name']}", f"Pricing - {j['name']}", f"{j['name'].upper()} - PRICING NEEDED",
                     f"Bid opportunity: {j['name']}", f"Proposal request – {j['name']}"])
    if shape == "caps":
        subj = subj.upper()
    m = G.msg(r, frm=f'"{p["name"]}" <{p["email"]}>', subject=subj, sent=sent, text=text, html=html, attachments=atts,
              domain=j["gc"]["domain"])
    f = G.invite_fields(j, links=[url], contact=p)
    if not j["prebid"] or shape not in ("table", "caps", "phone", "mojibake", "narrative"):
        f["prebid"] = None
    return m, G.label("bid_invite", "new", **f), G._common_world(c, sent, j)


def _thread(c, j, history, top: str, n: int):
    """``top`` above ``n`` older replies, newest first."""
    r = c.rng
    p, q = j["gc"]["people"][0], j["gc"]["people"][1]
    body = top
    t = G.START
    for i in range(n):
        who = r.choice([(p["name"], p["email"]), ("Terry Ballard", "terry@bluegrassfloor.test"), (q["name"], q["email"])])
        older = r.choice([f"Thanks, we will review.", f"Can you confirm the flooring scope includes base?",
                          f"Attached is our updated takeoff.", f"Please see the revised finish legend.",
                          f"Following up on our earlier question about moisture testing.",
                          f"We received your proposal for {j['name']}, thank you."])
        body += (f"\n\nFrom: {who[0]} <{who[1]}>\nSent: Monday, {r.choice(['March', 'April', 'May'])} {r.randint(1, 28)}, "
                 f"2027 {r.randint(1, 11)}:{r.randint(10, 59)} AM\nTo: {OWN_ADDRESS}\nSubject: RE: {j['name']}\n\n{older}")
    return body


def w_date_change_long_thread(c: G.Ctx):
    r = c.rng
    j, sent, history = G._existing(c)
    new_due = (j["bid_due"] + timedelta(days=r.choice([3, 7, 10]))).replace(hour=r.choice([11, 14, 15]), minute=0)
    jj = dict(j, bid_due=new_due)
    due = _due_words(c, jj)
    p = j["gc"]["people"][0]
    top = r.choice([f"All - bid day for {j['name']} is now {due}.",
                    f"UPDATE: {j['name']} has been rescheduled to {due}. Everything else stands.",
                    f"Owner granted an extension. New due date/time: {due}"]) + _sig(c, p, j["gc"]["name"])
    text = _thread(c, j, history, top, r.randint(6, 12))
    m = G.msg(r, frm=f'"{p["name"]}" <{p["email"]}>', subject=f"RE: {j['name']}", sent=sent, text=text,
              domain=j["gc"]["domain"], in_reply_to=history[0]["message_id"] if r.random() < 0.5 else "")
    return m, G.label("bid_update", "J1", cancelled=False, postponed=False, bid_due=new_due.isoformat()), \
        G._common_world(c, sent, j, include_target=True, history=history)


def w_addendum_pdf_only(c: G.Ctx):
    r = c.rng
    j, sent, history = G._existing(c)
    p = j["gc"]["people"][0]
    n = r.randint(1, 5)
    name = r.choice([f"ADD {n}.pdf", f"{j['name']} Addendum {n}.pdf", f"Add_{n:02d}.pdf", f"ADDENDUM NO {n}.pdf"])
    m = G.msg(r, frm=f'"{p["name"]}" <{p["email"]}>', subject=r.choice([f"ADD {n}", f"{j['name']} ADD {n}", "", f"Add #{n}"]),
              sent=sent, text=r.choice(["", "\n", "Sent from my iPhone"]), domain=j["gc"]["domain"],
              attachments=[{"name": name, "content_type": "application/pdf", "scanned": False,
                            "text": f"ADDENDUM NO. {n}\n{j['name']}\nItem 1: Revise Section 09 65 13."}])
    return m, G.label("addendum", "J1", addendum_number=str(n), links=[]), \
        G._common_world(c, sent, j, include_target=True, history=history)


def w_other_gc(c: G.Ctx):
    r = c.rng
    j, sent, history = G._existing(c)
    g2 = G.gc(r, c.P)
    p = g2["people"][0]
    j2 = dict(j, gc=g2)
    url = G.share_link(r, j2 | {"pid": j["pid"][::-1]})
    due = _due_words(c, j2)
    html = table_html(["Job", "Location", "Due", "Plans"], [j["name"], G._loc(j), due, f"<a href='{_link(c, url)}'>link</a>"],
                      f"{g2['name']} invites you to quote the following.")
    html = html.replace("<p>Thank you</p>", f"<p>Thank you</p><p>{p['name']}<br>{g2['name']}<br>{p['phone']}</p>")
    m = G.msg(r, frm=f'"{p["name"]}" <{p["email"]}>', subject=f"{j['name']} – quote request", sent=sent, html=html,
              domain=g2["domain"])
    f = G.invite_fields(j2, links=[url], contact=p, gc_name=g2["name"], with_prebid=False)
    return m, G.label("bid_invite", "J1", **f), G._common_world(c, sent, j, include_target=True, history=history)


def w_resend_safelinks(c: G.Ctx):
    r = c.rng
    plat = r.choice(G.PLATFORMS)
    j, sent, history = G._existing(c, plat)
    link = G.platform_link(j, plat)
    g = j["gc"]["name"]
    intro = r.choice([f"{g} sent you a reminder about {j['name']}", f"Don't forget: {j['name']} is still open for bids",
                      f"{g} is waiting on your response for {j['name']}"])
    html = G.html_doc([("Project", j["name"]), ("Due", _due_words(c, j))], title=intro, intro=intro,
                      button=("Respond", safelink(link, r)), footer="Manage email preferences", brand=plat)
    m = G.msg(r, frm=f'"{plat.title()}" <notifications@{G._pdomain(plat)}>', subject=intro, sent=sent, html=html,
              domain=G._pdomain(plat))
    f = G.invite_fields(j, links=[link], with_prebid=False, contact=None)
    f["location"] = {"street": None, "city": None, "state": None}
    return m, G.label("bid_invite", "J1", **f), G._common_world(c, sent, j, include_target=True, history=history)


def w_rfi_long_thread(c: G.Ctx):
    r = c.rng
    m, lab, world = G.sc_rfi(c)
    j = next(x for x in world["jobs"] if x["key"] == "J1")
    extra = "".join(f"\n\nFrom: Terry Ballard <terry@bluegrassfloor.test>\nSent: Tuesday\nSubject: RE: RFI\n\nAny update?"
                    for _ in range(r.randint(5, 9)))
    m["text"] = (m["text"] or "") + extra
    return m, lab, world


def w_junk(c: G.Ctx):
    r = c.rng
    sent = c.sent()
    kind = r.choice(["survey", "safelink_phish", "table_newsletter", "mojibake_promo"])
    if kind == "safelink_phish":
        look = r.choice(["procore-docs.test", "buildingconnected-files.test", "sharefile-secure.test"])
        text = (f"You have (1) new bid package waiting.\nReview here: {safelink('https://' + look + '/auth', r)}\n"
                "Verify your email account to continue. This link expires in 12 hours.")
        m = G.msg(r, frm=f'"Bid Center" <alerts@{look}>', subject="New Bid Package Waiting", sent=sent, text=text,
                  auth="none", domain=look)
    elif kind == "table_newsletter":
        rows = [G.job(r, c.P, sent, f"X{i}") for i in range(5)]
        html = ("<html><body><h3>Upcoming bids in your area</h3><table><tr><th>Project</th><th>City</th><th>Bid Date</th>"
                "</tr>" + "".join(f"<tr><td>{x['name']}</td><td>{x['address']['city']}</td><td>{x['bid_due']:%m/%d/%Y}</td></tr>"
                                  for x in rows) + "</table><a href='https://leads.example.test/unsub'>Unsubscribe</a></body></html>")
        m = G.msg(r, frm='"Regional Bid Report" <news@bidreport.test>', subject="Upcoming bids in your area", sent=sent,
                  html=html, domain="bidreport.test", headers={"List-Unsubscribe": "<https://leads.example.test/u>"})
    elif kind == "survey":
        m = G.msg(r, frm='"Customer Experience" <survey@flooringsupply.test>', subject="How did we do? 2-minute survey",
                  sent=sent, text="Tell us about your recent order and enter to win a $100 gift card.", domain="flooringsupply.test",
                  headers={"List-Unsubscribe": "<https://x.test/u>"})
    else:
        m = G.msg(r, frm='"Tile Depot Pro" <deals@tiledepot.test>', subject=mojibake("Contractor’s Week – 20% off"),
                  sent=sent, text=mojibake("This week only: contractor’s pricing on porcelain – shop now."),
                  domain="tiledepot.test", headers={"List-Unsubscribe": "<https://x.test/u>", "Precedence": "bulk"})
    return m, G.label("other", None, sub=kind), G._common_world(c, sent, None)


SCENARIOS = [("w_invite", 6, w_invite), ("w_date_change_long_thread", 4, w_date_change_long_thread),
             ("w_addendum_pdf_only", 3, w_addendum_pdf_only), ("w_other_gc", 3, w_other_gc),
             ("w_resend_safelinks", 2, w_resend_safelinks), ("w_rfi_long_thread", 2, w_rfi_long_thread),
             ("w_junk", 4, w_junk)]


def generate(n: int = 400, seed: int = 401) -> list[dict]:
    c = G.Ctx("test", seed)
    names = [s[0] for s in SCENARIOS]
    weights = [s[1] for s in SCENARIOS]
    fns = {s[0]: s[2] for s in SCENARIOS}
    out = []
    for i in range(n):
        name = names[i] if i < len(names) else c.rng.choices(names, weights)[0]
        m, lab, world = fns[name](c)
        G._visible_only(m, lab)
        out.append({"id": f"wild-{seed}-{i:04d}", "split": "wild", "scenario": name, "msg": m, "world": world, "label": lab})
    return out
