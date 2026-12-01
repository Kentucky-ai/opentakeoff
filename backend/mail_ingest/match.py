"""Which existing job a message is about.

Signals, strongest first:
  thread      the message replies to (In-Reply-To / References) mail already filed to a job, or to an RFI we sent;
  platform    a bid-platform link to the same platform project as a link the job was started from;
  number      the job's project / solicitation number appears in the message;
  name        the job's name (every number in it included: Fire Station 7 is not Fire Station 17), in the subject,
              body or the extracted project name; a token-overlap score when it is not written out whole;
  place       the same street confirms; a different city (both known) all but rules the job out;
  sender      the job's GC writes from the same domain (a nudge, never decisive).

``match`` answers the best job, its score, the runner-up's and why. The caller files only when the score is high and
the runner-up far behind; otherwise the person picks (the best guesses shown).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from mail_ingest import platforms, when
from mail_ingest.text import View

STOP = {"the", "a", "an", "of", "and", "for", "at", "to", "on", "in", "project", "bid", "itb", "re", "fw", "fwd", "no",
        "phase", "building", "new", "&", "-", "rfp", "invitation"}


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def tokens(s: str) -> set[str]:
    return {t for t in norm(s).split() if t not in STOP}


def numbers(s: str) -> set[str]:
    return set(re.findall(r"\d+", s or ""))


def _one_edit(a: str, b: str) -> bool:
    """At most one slip apart: a letter changed, dropped, added or two neighbours swapped (Annex / Annxe, Center / Centre)."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    i = next((k for k in range(len(short)) if short[k] != long_[k]), len(short))
    return short[i:] == long_[i + 1:]


def _same_word(a: str, b: str) -> bool:
    """The same word allowing a typo or a variant spelling (Ironwood / Irronwood, Annex / Annnex, Center / Centre). Short
    words (under four letters) must match exactly (Wing A / Wing B), and so must a word with a digit; a four-letter word
    only if a letter was dropped or added (never one changed: Hall / Hill, Wing / Wind)."""
    if a == b:
        return True
    if min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 2 or any(c.isdigit() for c in a + b):
        return False
    if min(len(a), len(b)) >= 5 and _one_edit(a, b):
        return True
    import difflib
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


def _name_overlap(a: set[str], b: set[str]) -> float:
    """Jaccard overlap of two name-word sets, each word paired with at most one word of the other (typos tolerated)."""
    left = set(b)
    shared = 0
    for t in sorted(a):
        hit = next((u for u in sorted(left) if _same_word(t, u)), None)
        if hit is not None:
            left.discard(hit)
            shared += 1
    union = len(a) + len(b) - shared
    return shared / union if union else 0.0


@dataclass
class Match:
    job_id: str | None
    score: float
    runner_up: float
    why: str
    candidates: list[tuple[str, float, str]] = field(default_factory=list)

    @property
    def margin(self) -> float:
        return self.score - self.runner_up


def _name_score(job_name: str, text: str, extracted: str | None) -> tuple[float, str]:
    jn = norm(job_name)
    if len(jn) < 4:
        return 0.0, ""
    if extracted and numbers(extracted) != numbers(job_name):
        return 0.0, ""                  # Fire Station 7 / Fire Station 17, Phase 2 / no phase: another job
    best, why = 0.0, ""
    if re.search(r"(?<![a-z0-9])" + re.escape(jn) + r"(?![a-z0-9])", norm(text)):
        best, why = 0.9, "names the job"
    if extracted:
        en = norm(extracted)
        if en == jn:
            return 0.95, "same project name"
        a, b = tokens(job_name), tokens(extracted)
        if a and b:
            j = _name_overlap(a, b)
            if j * 0.9 > best:
                best, why = j * 0.9, "similar project name"
    return best, why


def match(v: View, fields: dict, jobs: list[dict], *, thread_job: str | None = None) -> Match:
    """``jobs``: [{id, name, project_number, gc, gc_email, address, refs}] (refs = platform project ids it came from)."""
    if thread_job and any(j["id"] == thread_job for j in jobs):
        return Match(thread_job, 1.0, 0.0, "reply in the job's thread", [(thread_job, 1.0, "thread")])
    text = "\n".join([v.subject, v.body] + [e.subject for e in v.embedded] + [a.name for a in v.attachments] +
                     [a.text for a in v.attachments if a.text])
    refs = {platforms.project_ref(u) for u, _t in v.links} - {""}
    loc = fields.get("location") or {}
    city = norm(loc.get("city") or "")
    street = norm(loc.get("street") or "")
    sender_dom = v.origin_sender.rsplit("@", 1)[-1].strip(">").lower() if "@" in v.origin_sender else ""
    scored = []
    low_text = text.lower()
    zone_stated = ((fields.get("bid_tz") if fields.get("bid_tz_stated") else None) or
                   (fields.get("new_bid_tz") if fields.get("new_bid_tz") and not fields.get("new_bid_tz_inferred") else None))
    for j in jobs:
        s, why, decisive = 0.0, "", False
        if refs & set(j.get("refs") or []):
            s, why, decisive = 0.99, "same platform project", True
        rfi = fields.get("rfi_number")
        if rfi and s < 0.9 and rfi in {str(x).lstrip("0") for x in j.get("rfis") or []}:
            s, why = 0.9, f"our RFI {rfi}"      # an RFI we sent on this job (not decisive: numbers repeat across jobs)
        num = norm(j.get("project_number") or "")
        if s < 0.95 and len(num.replace(" ", "")) >= 4 and re.search(r"(?<![a-z0-9])" + re.escape(num) + r"(?![a-z0-9])",
                                                                       norm(text)):
            s, why, decisive = 0.95, "project number", True
        ns, nwhy = _name_score(j.get("name") or "", text, fields.get("project_name"))
        if ns > s:
            s, why = ns, nwhy
        jaddr = norm(j.get("address") or "")
        if s <= 0.2 and not decisive and _same_address(street, jaddr):
            # the name does not read as the job's (misspelt twice, abbreviated) but the mail gives the job's own street:
            # a candidate the person can confirm, never one that files on its own
            s, why = 0.5, "same street"
        if s > 0 and (city or street) and jaddr:
            jcity = norm((j.get("city") or "") or _city_of(j.get("address") or ""))
            if street and _close(street, jaddr, contained=True):
                # the job's own street, with its number: the name may be misspelt or abbreviated, the place is not
                s = min(1.0, max(s + 0.08, 0.6 if _same_address(street, jaddr) else 0.0))
                why += "; same street"
            elif city and jcity and not _close(city, jcity) and why not in ("same platform project", "project number"):
                s *= 0.3
                why += "; another city"
        if s > 0 and not decisive and zone_stated and not city:
            # the mail names a clock ("10:00 AM HST"): a same-named job in a place on another clock is less likely
            jstate = (re.search(r",\s*([A-Z]{2})\b", j.get("address") or "") or [None, ""])[1]
            jz = when.local_zone(jstate, _city_of(j.get("address") or "")) if jstate else None
            if jz and not _same_clock(jz, zone_stated):
                s *= 0.7
                why += "; another time zone"
        dom = (j.get("gc_email") or "").rsplit("@", 1)[-1].lower()
        gc_named = bool(j.get("gc")) and len(j["gc"]) > 4 and j["gc"].lower() in low_text
        if s > 0 and not decisive:
            if (dom and dom == sender_dom) or gc_named:
                s = min(1.0, s + 0.1)
                why += "; its GC"
            elif dom and sender_dom and not platforms.platform_of_domain(sender_dom) and dom != sender_dom:
                s -= 0.1                  # another GC: still the job when everything else says so
        if s > 0.2:
            scored.append((j["id"], round(s, 3), why, decisive))
    scored.sort(key=lambda x: (-x[3], -x[1]))
    if not scored:
        return Match(None, 0.0, 0.0, "no job like it", [])
    best = scored[0]
    rest = scored[1:]
    if best[3] and not any(r[3] for r in rest):
        second = 0.0                      # the only job a thread, platform project or number points at
    else:
        second = max((r[1] for r in rest), default=0.0)
    return Match(best[0], best[1], second, best[2], [c[:3] for c in scored[:5]])


def _same_address(street: str, job_address: str) -> bool:
    """The mail's street is the job's own: its house number is in the job's address word for word (8307 Garnet Ln is not
    7317 Garnet Ln) and the street reads the same."""
    number = re.match(r"\d+", street or "")
    return bool(number) and len(street) >= 8 and number.group() in numbers(job_address) and _close(street, job_address, contained=True)


def _city_of(address: str) -> str:
    parts = [p.strip() for p in address.split(",")]
    if len(parts) >= 3:
        return parts[-2]
    if len(parts) == 2:
        return re.sub(r"\s+[A-Z]{2}(?:\s+\d{5})?$", "", parts[1])
    return ""


def _close(a: str, b: str, *, contained: bool = False) -> bool:
    """The same place written twice, allowing a typo ("Tmapa" / "Tampa", "9202 Lantern Ln" in a longer address)."""
    import difflib
    if not a or not b:
        return False
    if a == b or (contained and a in b):
        return True
    if contained:
        n = len(a)
        return any(difflib.SequenceMatcher(None, a, b[i:i + n]).ratio() >= 0.85 for i in range(0, max(1, len(b) - n + 1)))
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def _same_clock(a: str, b: str) -> bool:
    from datetime import datetime
    za, zb = when.tz(a), when.tz(b)
    if za is None or zb is None:
        return True
    return all(datetime(2027, m, 15, 12).replace(tzinfo=za).utcoffset() == datetime(2027, m, 15, 12).replace(tzinfo=zb).utcoffset()
               for m in (1, 7))
