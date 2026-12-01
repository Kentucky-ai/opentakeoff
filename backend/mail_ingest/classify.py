"""What kind of job mail a message is, by deterministic rules: each rule that fires gives a kind, a confidence and
why. The strongest signals come first (an automatic reply, a phishing lure, a platform's own notice, the job's thread);
then the words the subject and the new part use.

Kinds: bid_invite, bid_update, addendum, rfi, correspondence, plan_room_notice, other (see mail_ingest.decide).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from mail_ingest import platforms
from mail_ingest.text import View

KINDS = ("bid_invite", "bid_update", "addendum", "rfi", "correspondence", "plan_room_notice", "other")


@dataclass
class Verdict:
    kind: str
    confidence: float
    why: str
    platform: str = ""
    phishing: bool = False


AUTO = re.compile(r"^(?:automatic reply|auto(?:matic)?[- ]?reply|out of (?:the )?office|undeliverable|undelivered mail|"
                  r"delivery status notification|mail delivery (?:failed|subsystem)|returned mail|delivery has failed|"
                  r"respuesta automática|réponse automatique|abwesenheitsnotiz)", re.I)
# a lure's own words: no real GC or platform asks this to show bid documents
CRED_STRONG = re.compile(r"(verify your (?:email|e-mail)(?: account)?|verify your (?:account|identity)|confirm your (?:password|"
                         r"account)|enter your (?:email )?password|re-?validate your|your mailbox (?:will be|is) (?:suspended|closed)|"
                         r"link expires in \d+ hours?)", re.I)
CRED = re.compile(r"(verify your (?:email|account|identity)|confirm your (?:password|account)|sign in to view|"
                  r"log ?in to (?:view|access|download)|enter your (?:email )?password|re-?validate|link expires in \d+ hours|"
                  r"your mailbox (?:will be|is) (?:suspended|closed)|unusual sign-?in)", re.I)
INVITE = re.compile(
    r"(invitation (?:to|for) bids?|\bITBs?\b|invit(?:e|es|ed|ing) (?:you(?:r (?:firm|company))? )?to (?:bid|submit)|bid invit|"
    r"request for (?:proposals?|bids?|quotes?|pricing)|\bRFP\b|bid request|pricing request|advertisement for bids|"
    r"notice to bidders|invitation for bids|sealed bids|would like (?:your|you to submit)|requesting (?:bids|proposals|"
    r"pricing)|need a .{0,30}number by|we(?:'re| are) (?:pricing|bidding)|is (?:also )?bidding|invites? sealed bids|"
    r"invitación a licitar|le invitamos a presentar|bid opportunity|solicitation|you're invited to bid|will accept sealed bids|"
    r"(?:would|we'd|we would|i'd) like (?:you|your firm|your company) to (?:bid|quote|price)|please confirm (?:if|whether) you will be bidding|project invitation|invitation for bids|"
    r"proposal request|quote request|pricing (?:request|needed)|request(?:s|ing)? (?:your )?(?:proposal|pricing|quote|number)|"
    r"provide (?:pricing|a (?:proposal|quote|price))|invites? you to (?:quote|price|propose)|can (?:you|u) price|"
    r"assembling a bid|putting (?:together|a) bid|need (?:your )?numbers?|bid opportunity)", re.I)
ADDENDUM = re.compile(r"(\baddend(?:um|a)\b|\bbulletin\b|\bASI\b|supplemental instructions?|revised (?:drawings|documents|"
                      r"plans|specs)|\brevision \d|new files? (?:have been |has been )?(?:added|uploaded|posted)|"
                      r"documents? (?:have been )?updated|updated documents|reissued)", re.I)
UPDATE = re.compile(r"(bid (?:date|due date|deadline|opening) (?:has been |is )?(?:changed|change|updated|extended|moved|"
                    r"postponed|revised)|bid extension|new bid (?:date|due)|extended to|bid date change|"
                    r"due date (?:has been )?updated|pushed\b.{0,160}?\bto\b|rescheduled|postponed to|delayed until|bid (?:has been )?(?:cancel+ed|postponed)|"
                    r"(?:cancel+ed|postponed|postponement|cancel+ation)\b|(?:decided |going )?to (?:cancel|postpone) the|"
                    r"updated bid date|has been extended|extension|bid day .{0,120}? is now|new due date|due date is now|now due)", re.I)
RFI = re.compile(r"(\bRFIs?\b|request for information|RFI log|response to RFI)", re.I)
CORR = re.compile(r"(bid form|scope clarification|clarif|bid results?|intent to award|letter of intent|awarded|"
                  r"meeting minutes|sign-?in sheet|are you bidding|confirm (?:by|whether|if)|question on your proposal|"
                  r"does your proposal|thank you for (?:your bid|bidding)|got it|looking forward to your number|"
                  r"pre-?bid meeting|site walk|insurance certificate|schedule update|bid tabulation)", re.I)
MARKETING = re.compile(r"(webinar|% off|\bsale\b|promo|summit|expo|open house|register (?:now|today)|newsletter|"
                       r"collections?|free trial|subscribe|leadership|win more bids|bid smarter|templates? that win|"
                       r"your competitors|request a quote today|download our|price increase|holiday (?:shipping|hours)|"
                       r"credit application|valued customer)", re.I)
PERSONAL = re.compile(r"(dinner|soccer|practice|kids|fantasy|your order|has shipped|benefits enrollment|open enrollment|"
                      r"payroll|birthday|vacation photos)", re.I)


def _bulk(v: View) -> bool:
    h = v.headers
    return bool(h.get("list-unsubscribe") or h.get("list-id") or h.get("precedence", "").lower() in ("bulk", "list", "junk"))


def _host(url: str) -> str:
    return re.sub(r"^https?://", "", url, flags=re.I).split("/", 1)[0].split(":")[0].lower()


def _same_site(host: str, domain: str) -> bool:
    return bool(domain) and (host == domain or host.endswith("." + domain) or domain.endswith("." + host))


def cut_off_link(v: View) -> str:
    """The link a message breaks off in the middle ("https://www.dropbox.c"), '' when there is none: a URL that ends the
    text, whose last label is not a whole top-level domain (or is the start of a genuine host's: dropbox.co for dropbox.com).
    Such a link is a damaged message (a hard-wrapped line, a clipped preview), not a look-alike domain."""
    body = v.body.rstrip()
    for u, _t in v.links:
        if not body.endswith(u.rstrip(".,;:)>")):
            continue
        host = _host(u)
        tail = ".".join(host.split(".")[-2:])
        genuine = set(platforms.GENUINE) | {d for senders, _h in platforms.PLATFORMS.values() for d in senders}
        if len(host.rsplit(".", 1)[-1]) < 2 or any(g != tail and g.startswith(tail) and "." in tail for g in genuine):
            return u
    return ""


def phishing(v: View) -> str:
    """Why this looks like a lure ('' when it does not): a lookalike platform domain (the sender's, or the original
    sender's of a forward), credential words with a link to another site, failed authentication on a document share,
    an HTML attachment form."""
    origin = v.origin_sender.rsplit("@", 1)[-1].strip("> ").lower() if "@" in v.origin_sender else ""
    for dom in {v.sender_domain, origin} - {""}:
        look = platforms.lookalike(dom)
        if look:
            return f"sender domain imitates {look}"
    text = v.subject + "\n" + v.body
    genuine = bool(platforms.platform_of_domain(v.sender_domain)) and v.authenticated is not False
    if not genuine and CRED_STRONG.search(text):
        return "asks for a password or account check"
    if CRED.search(text):
        hosts = {_host(u) for u, _t in v.links}
        if any(not _same_site(h, origin or v.sender_domain) for h in hosts) or v.authenticated is False:
            return "asks to sign in through a link"
    if not genuine:
        # a platform's own authenticated notice links to its own hosts; a cut-off link in it is not a lure
        cut = cut_off_link(v)
        for u, _t in v.links:
            if u == cut:
                continue
            look = platforms.lookalike(_host(u))
            if look:
                return f"link imitates {look}"
    if any(a.name.lower().endswith((".htm", ".html", ".shtml")) for a in v.attachments) and (
            v.authenticated is False or CRED.search(text) or "password" in " ".join(a.text for a in v.attachments).lower()):
        return "an HTML attachment form"
    return ""


def classify(v: View, *, thread_kind: str = "", in_thread: bool = False) -> Verdict:
    verdict = _classify(v, thread_kind=thread_kind, in_thread=in_thread)
    if not verdict.phishing and verdict.kind != "other" and cut_off_link(v):
        # the message breaks off in the middle of a link: what it says may be incomplete, so a person confirms it
        verdict.confidence = min(verdict.confidence, 0.7)
        verdict.why += "; a link in it is cut off"
    return verdict


def _classify(v: View, *, thread_kind: str = "", in_thread: bool = False) -> Verdict:
    subj = v.subject_clean
    new = v.new_part[:3000]
    head = f"{subj}\n{new}"
    if in_thread and v.is_reply:
        # a reply in a job's thread keeps the invite's subject ("RE: ITB - ..."): what is new decides
        subj_for_invite = ""
    else:
        subj_for_invite = subj
    if v.is_forward and v.embedded and len(re.sub(r"\W", "", new)) < 200:
        # a colleague's forward ("FYI", "can we bid this?"): the original decides
        orig = v.embedded[-1]
        new = f"{new}\n{orig.body}"[:3000]
        head = f"{subj}\n{new}"
        if re.match(r"^\s*(?:(?:fw|fwd)\s*:\s*)*re\s*:", v.subject, re.I) or re.match(r"^\s*re\s*:", orig.subject or "", re.I):
            subj_for_invite = ""            # a forwarded reply keeps the invite's subject too
    if (AUTO.search(v.subject) or AUTO.search(subj) or any(AUTO.search(e.subject or "") for e in v.embedded)
            or v.headers.get("auto-submitted", "no").lower() not in ("no", "")):
        return Verdict("other", 0.98, "automatic reply or bounce")
    why = phishing(v)
    if why:
        return Verdict("other", 0.97, f"phishing: {why}", phishing=True)
    plat = platforms.platform_of_domain(v.sender_domain)
    if not plat and v.is_forward and v.embedded:
        plat = platforms.platform_of_domain(v.origin_sender.rsplit("@", 1)[-1].strip("> ").lower())
        if plat:
            opening = re.sub(r"\s+", " ", v.embedded[-1].body[:600])
            kind, hit = platforms.notice_kind(v.embedded[-1].subject or subj, opening)
            if kind:
                return Verdict(kind, 0.93, f"forwarded {plat} notice: {hit}", platform=plat)
    if plat:
        opening = re.sub(r"\s+", " ", v.body[:600])
        kind, hit = platforms.notice_kind(subj, opening)
        if kind:
            return Verdict(kind, 0.95, f"{plat} notice: {hit}", platform=plat)
        # a notice in words the platform table does not know: what it says decides, as for any mail
        for rx, k in ((UPDATE, "bid_update"), (ADDENDUM, "addendum"), (RFI, "rfi")):
            m = rx.search(f"{subj}\n{v.body[:1500]}")
            if m:
                return Verdict(k, 0.82, f"{plat} notice about: {m.group(0)}", platform=plat)
        return Verdict("plan_room_notice", 0.6, f"{plat} notice", platform=plat)
    if thread_kind == "rfi":
        return Verdict("rfi", 0.97, "reply to an RFI we sent")
    # an RFI subject decides before the rest (an RFI reply quotes everything)
    if RFI.search(subj):
        return Verdict("rfi", 0.93, "RFI in the subject")
    if not platforms.platform_of_domain(v.sender_domain) and (
            (_bulk(v) and MARKETING.search(head)) or
            (v.is_forward and MARKETING.search(subj) and not INVITE.search(subj))):
        return Verdict("other", 0.85 if v.is_forward else 0.9, "bulk / marketing")
    if UPDATE.search(subj) or (UPDATE.search(new[:800]) and not INVITE.search(subj_for_invite)):
        return Verdict("bid_update", 0.9, "bid date change / cancellation")
    body_empty = len(re.sub(r"\W", "", re.sub(r"(?i)sent from my \w+|get outlook for \w+", "", new))) < 20
    if ADDENDUM.search(subj) or re.match(r"(?i)^add(?:endum)?\s*[#_-]?\s*\d", subj) or any(
            ADDENDUM.search(a.name) or re.match(r"(?i)^add(?:endum)?[\s_#-]*\d", a.name) for a in v.attachments) or (
            body_empty and any(a.text and re.search(r"(?i)\baddend(?:um|a)\b", a.text[:300]) for a in v.attachments)):
        return Verdict("addendum", 0.92, "addendum / revision")
    ics = [a for a in v.attachments if a.content_type == "text/calendar" or a.name.lower().endswith(".ics")]
    if ics:
        return Verdict("correspondence", 0.9, "calendar invitation")
    if CORR.search(subj) and not INVITE.search(subj_for_invite):
        return Verdict("correspondence", 0.85, "GC correspondence")
    if INVITE.search(f"{subj_for_invite}\n{new}") or any(re.search(r"(?i)\b(itb|invitation|bid invit)", a.name) for a in v.attachments):
        if _bulk(v) and MARKETING.search(head):
            return Verdict("other", 0.8, "marketing that borrows bid words")
        if ADDENDUM.search(new[:600]):
            return Verdict("addendum", 0.75, "addendum in the body")
        return Verdict("bid_invite", 0.9, "invitation to bid")
    if any(a.text and INVITE.search(a.text) for a in v.attachments):
        return Verdict("bid_invite", 0.85, "invitation in the attachment")
    if ADDENDUM.search(new[:800]):
        return Verdict("addendum", 0.8, "addendum in the body")
    if RFI.search(new[:800]):
        return Verdict("rfi", 0.75, "RFI in the body")
    if in_thread and v.is_reply:
        return Verdict("correspondence", 0.85, "reply in a job's thread")
    if CORR.search(new[:1200]) and v.is_reply:
        return Verdict("correspondence", 0.7, "reply about a job")
    if _bulk(v) or MARKETING.search(head):
        return Verdict("other", 0.9, "bulk / marketing")
    if PERSONAL.search(head):
        return Verdict("other", 0.9, "personal")
    if any(a.scanned for a in v.attachments) or re.search(r"(?i)\b(scan|scanned)\b", subj):
        return Verdict("bid_invite", 0.4, "a scanned document (unread)")
    if CORR.search(new[:1200]):
        return Verdict("correspondence", 0.6, "mentions a job matter")
    return Verdict("other", 0.6, "no job signal")
