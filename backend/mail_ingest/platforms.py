"""The bid platforms: who sends their notices, where their project links point, and what each notice means.

A notice is recognised by its sender's domain (the platform's own mail domains, never a lookalike), and its kind by
the subject and opening line the platform uses for each notice: an invitation, new files or an addendum, a changed
bid date, a reminder or receipt, a message from the GC, or a marketing digest of other people's projects.
"""
from __future__ import annotations

import re

# platform -> (its sending domains, its project-link hosts)
PLATFORMS = {
    "buildingconnected": ({"buildingconnected.com", "autodesk.com", "bc-notifications.com"},
                          {"app.buildingconnected.com", "buildingconnected.com"}),
    "planhub": ({"planhub.com"}, {"app.planhub.com", "planhub.com"}),
    "constructconnect": ({"isqft.com", "constructconnect.com"}, {"app.isqft.com", "app.constructconnect.com",
                                                                 "isqft.com", "constructconnect.com"}),
    "smartbid": ({"smartbidnet.com", "smartbid.co"}, {"www.smartbidnet.com", "smartbidnet.com"}),
    "procore": ({"procore.com", "procoretech.com"}, {"app.procore.com", "us02.procore.com", "login.procore.com"}),
    "pipeline": ({"pipelinesuite.com"}, set()),            # each GC has its own <gc>.pipelinesuite.com planroom
    "bidnet": ({"bidnetdirect.com", "bidnet.com"}, {"www.bidnetdirect.com", "bidnetdirect.com"}),
    "bidclerk": ({"bidclerk.com"}, {"www.bidclerk.com"}),
    "dodge": ({"construction.com", "dodgedata.com"}, {"www.construction.com"}),
    "bluebeam": ({"bluebeam.com"}, {"studio.bluebeam.com"}),
}
SHARE_HOSTS = ("dropbox.com", "box.com", "sharefile.com", "drive.google.com", "docs.google.com", "we.tl", "wetransfer.com",
               "onedrive.live.com", "sharepoint.com", "1drv.ms", "egnyte.com", "files.fm", "planroom", "plangrid.com",
               "acc.autodesk.com", "docs.b360.autodesk.com", "bluebeam.com", "ftp.")
NOT_PLAN = re.compile(r"(unsubscribe|optout|opt-out|preferences|notification[-_]?settings|/settings|tracking|/open\.gif|"
                      r"pixel|privacy|terms|(?<![\w.-])(?:facebook\.com|linkedin\.com|twitter\.com|x\.com/)|instagram\.com|youtube\.com|"
                      r"/discover|/upgrade|/pricing|/promo|/webinar|mailto:|support\.|help\.|/help|maps\.google|goo\.gl/maps|"
                      r"/login(?:[/?]|$)|/signin)", re.I)


def platform_of_domain(domain: str) -> str:
    d = (domain or "").lower()
    for name, (senders, _hosts) in PLATFORMS.items():
        if any(d == s or d.endswith("." + s) for s in senders):
            return name
    return ""


# the real domains of the file-share and signature services a lookalike would borrow a name from
GENUINE = ("dropbox.com", "dropboxusercontent.com", "sharefile.com", "docusign.com", "docusign.net", "microsoft.com",
           "office365.com", "office.com", "live.com", "sharepoint.com", "onedrive.com", "1drv.ms", "box.com")


def lookalike(domain: str) -> str:
    """A domain that borrows a platform's (or e-signature service's) name without being it: the platform it imitates."""
    d = (domain or "").lower()
    if platform_of_domain(d) or any(d == g or d.endswith("." + g) for g in GENUINE):
        return ""
    base = re.sub(r"[^a-z]", "", d.rsplit(".", 1)[0])
    for name in list(PLATFORMS) + ["docusign", "isqft", "sharefile", "dropbox", "onedrive", "microsoft", "office365"]:
        if name in base:
            return name
    return ""


def link_platform(url: str) -> str:
    host = re.sub(r"^https?://", "", url or "", flags=re.I).split("/", 1)[0].lower().split(":")[0]
    for name, (senders, hosts) in PLATFORMS.items():
        if host in hosts or any(host == s or host.endswith("." + s) for s in senders):
            return name
    return ""


def is_plan_link(url: str) -> bool:
    """A link to project documents (a platform project, a file share, an agency's bid page) rather than marketing,
    settings, tracking or a log-in page."""
    if not re.match(r"^https?://", url or "", re.I) or NOT_PLAN.search(url):
        return False
    host = re.sub(r"^https?://", "", url, flags=re.I).split("/", 1)[0].lower()
    if link_platform(url):
        return bool(re.search(r"(goto|project|bid|invite|itb|solicitation|opportunit|ehome|package|summary|files|"
                              r"document|plans|access)", url, re.I))
    if any(h in host for h in SHARE_HOSTS):
        return True
    return bool(re.search(r"(planroom|plans|bids?|purchasing|procurement|solicitation|documents|itb|rfp|addend|"
                          r"specs|drawings)", url, re.I))


def project_ref(url: str) -> str:
    """A stable id of the platform project a link points at (the same project in every notice), or ''."""
    u = (url or "").strip().rstrip("/.,);>")
    plat = link_platform(u)
    if not plat and ".pipelinesuite.com/" in u.lower():
        plat = "pipeline"
    if not plat:
        return ""
    m = re.search(r"(?:goto|project|projectId=|InviteID=|bid_packages|ITB|open-bids)[/=]?([A-Za-z0-9-]{4,})", u, re.I)
    if m:
        return f"{plat}:{m.group(1).lower()}"
    return f"{plat}:{u.split('//', 1)[-1].lower()}"


# what a platform notice says, from its subject and opening (first match wins; order matters)
NOTICE_KINDS = [
    ("other", re.compile(r"(new projects? (?:match|near|in your)|projects? (?:bidding|matching) near|weekly bid|"
                         r"bid opportunities|don't miss|leads? you (?:may have )?missed|upgrade to|top projects|"
                         r"projects match your|new public bids|discover new)", re.I)),
    ("bid_update", re.compile(r"(bid (?:date|due date|deadline) (?:has )?(?:changed|been (?:changed|updated|extended)|updated|"
                              r"extended)|new bid (?:date|due)|bid date change|due date updated|has been (?:cancel+ed|"
                              r"postponed)|bid (?:cancel+ed|postponed)|extended to|cancel+ation|postponement|(?:decided |going )?to (?:cancel|"
                              r"postpone) the|pushed\b.{0,160}?\bto\b|rescheduled|now due|moved (?:the bid )?to)", re.I)),
    ("addendum", re.compile(r"(addend|new files? (?:have been |has been )?(?:added|uploaded|posted)|files? (?:updated|added)|"
                            r"documents? updated|updated documents|uploaded (?:addendum|bulletin|asi|revision)|bulletin|"
                            r"\bASI\b|revised drawings|revision \d)", re.I)),
    ("bid_invite", re.compile(r"(invit(?:ed|ation|es) (?:you )?to bid|invited your company|bid invit|\bITB\b|"
                              r"invitation to bid|bid request|request for (?:proposal|bid)|you're invited|"
                              r"would like you to submit a bid|new solicitation|solicitation notice|bid opportunity|"
                              r"is requesting bids|invites you|you haven't responded|still waiting|still interested|second notice|\bresent\b|waiting on your response|still open for bids|don't forget)", re.I)),
    ("plan_room_notice", re.compile(r"(reminder|due (?:in \d+ days?|tomorrow|today)|bid due tomorrow|intent to bid|"
                                    r"approved your|nda|submitted successfully|was submitted|viewed your|"
                                    r"has been received)", re.I)),
    ("correspondence", re.compile(r"(new message|sent you a message|message from|commented|question)", re.I)),
]


def notice_kind(subject: str, opening: str) -> tuple[str, str]:
    """(kind, why) for a platform's own notice; ('', '') when nothing matches."""
    both = f"{subject}\n{opening}"
    for kind, rx in NOTICE_KINDS:
        m = rx.search(subject or "") or (rx.search(both) if kind in ("other", "bid_update") else None)
        if m:
            return kind, m.group(0)
    for kind, rx in NOTICE_KINDS:
        m = rx.search(opening or "")
        if m:
            return kind, m.group(0)
    return "", ""
