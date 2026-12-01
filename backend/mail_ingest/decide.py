"""The ingestion decision for one message: its kind, the job it files to (an existing job, "new" to start one, or
None to ignore it), the fields it states, and whether to file it on its own or ask a person first.

``decide`` never files silently below the confidence threshold (THRESHOLD, calibrated on the evaluation's dev split):
an uncertain message is held with its best guesses (kind, job, candidates) for a one-click answer. Phishing never
starts a job; mail from a sender that failed authentication is asked about, never filed alone.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from mail_ingest import classify, fields as fields_mod, match as match_mod
from mail_ingest.text import View

THRESHOLD = 0.8            # calibrated on the corpus's dev split (docs/mail-ingestion/REPORT.md)
MATCH_FILE = 0.85          # a job this sure is the job ...
MATCH_MARGIN = 0.15        # ... when the next best is this far behind
MATCH_NEW = 0.45           # below this nothing here is like it: a new job (for an invite)
JOB_KINDS = ("bid_update", "addendum", "rfi", "correspondence", "plan_room_notice")


@dataclass
class Decision:
    kind: str
    job: str | None                 # an existing job id, "new", or None
    ask: bool
    confidence: float
    why: str
    fields: dict = field(default_factory=dict)
    candidates: list = field(default_factory=list)   # [(job id, score, why)]
    platform: str = ""
    phishing: bool = False
    source: str = "rules"

    def public(self) -> dict:
        return asdict(self)


def decide(v: View, jobs: list[dict], *, thread_job: str | None = None, thread_kind: str = "",
           threshold: float = THRESHOLD, mode: str = "rules+ml", llm=None, llm_when: str = "ask") -> Decision:
    """``mode``: "rules", "ml" (the local classifier decides the kind) or "rules+ml" (the classifier rescues what the
    rules are unsure of and holds back what they disagree on). ``llm``: a completion function (llm_read.complete
    in the app) used ``llm_when`` = "ask" (only for a message that would be asked about) or "always"."""
    d = _decide(v, jobs, thread_job=thread_job, thread_kind=thread_kind, threshold=threshold, mode=mode)
    if llm is None or llm_when == "never" or (llm_when == "ask" and not d.ask) or d.phishing:
        return d
    unknown = d.kind == "other" and d.ask
    from mail_ingest import llm_read
    cands = [j for j in jobs if j["id"] in {c[0] for c in d.candidates}] or jobs[:6]
    if llm_when == "always":
        cands = jobs[:10]
    r = llm_read.read(v, cands, complete_fn=llm)
    if r is None:
        return d
    if llm_when == "always":
        out = Decision(kind=r["kind"], job=r["job"] if r["kind"] != "other" else None, ask=r["confidence"] < 0.7,
                       confidence=r["confidence"], why="model read", fields=r["fields"], candidates=d.candidates,
                       source="llm")
        if out.kind == "bid_invite" and out.job is None:
            out.job = "new"
        return out
    # the model as a second reader of an uncertain message: it files only when it agrees with the best guess
    if unknown:
        # the rules did not recognise it: the model's reading is the best guess, still checked by the deterministic
        # extractors and matcher, and still asked unless the model is sure and its job checks out
        if r["kind"] == "other":
            if r["confidence"] >= 0.8:
                d.ask, d.why = False, d.why + "; the model read: not job mail"
            return d
        d.kind, d.source = r["kind"], "llm+rules"
        d.why += f"; the model read: {r['kind']}"
        for k, val in r["fields"].items():
            if d.fields.get(k) in (None, "", [], {}) and val not in (None, "", [], {}):
                d.fields[k] = val
        cand = {c[0]: c for c in d.candidates}
        if r["kind"] == "bid_invite":
            best = d.candidates[0] if d.candidates else None
            near = best is not None and best[1] >= MATCH_NEW
            d.job = r["job"] if r["job"] in cand else ("new" if not near else best[0])
            sure = r["job"] in cand and cand[r["job"]][1] >= MATCH_FILE or (r["job"] == "new" and not near)
        else:
            d.job = r["job"] if r["job"] in cand else (d.candidates[0][0] if d.candidates else None)
            sure = r["job"] in cand and cand[r["job"]][1] >= MATCH_FILE
        if sure and r["confidence"] >= 0.85 and (d.job != "new" or d.fields.get("project_name")) and v.authenticated is not False:
            d.ask, d.confidence = False, min(0.85, r["confidence"])
        return d
    agree_kind = r["kind"] == d.kind
    agree_job = (r["job"] == d.job) or (d.kind == "bid_invite" and r["job"] == "new" and d.job == "new")
    if agree_kind and agree_job and r["confidence"] >= 0.8 and d.job is not None and not (
            d.kind == "bid_invite" and not d.fields.get("project_name") and not r["fields"].get("project_name")):
        d.ask = False
        d.confidence = max(d.confidence, min(0.9, r["confidence"]))
        d.why += "; the model read agrees"
        d.source = "rules+llm"
        for k, val in r["fields"].items():
            if d.fields.get(k) in (None, "", [], {}) and val not in (None, "", [], {}):
                d.fields[k] = val
    else:
        d.why += f"; model read: {r['kind']} / {r['job']}"
    return d


def _decide(v: View, jobs: list[dict], *, thread_job, thread_kind, threshold, mode) -> Decision:
    verdict = classify.classify(v, thread_kind=thread_kind, in_thread=bool(thread_job))
    if mode in ("ml", "rules+ml"):
        from mail_ingest import model
        p = model.proba(v)
        if p:
            top = max(p, key=p.get)
            if mode == "ml":
                if not verdict.phishing or True:
                    verdict = classify.Verdict(top, p[top], f"model {p[top]:.2f}", platform=verdict.platform)
            elif top != verdict.kind and p[top] >= 0.9 and not verdict.phishing:
                if verdict.confidence < 0.85:
                    verdict = classify.Verdict(top, min(p[top], 0.85), f"model {p[top]:.2f} over rule ({verdict.why})",
                                               platform=verdict.platform)
                else:
                    verdict.confidence = min(verdict.confidence, 0.7)       # they disagree: a person decides
                    verdict.why += f"; the model says {top}"
    f = fields_mod.extract(v, verdict.platform)
    m = match_mod.match(v, f, jobs, thread_job=thread_job)
    job = next((j for j in jobs if j["id"] == m.job_id), None)
    if job and not (m.score >= MATCH_FILE and m.margin >= MATCH_MARGIN):
        job = None                       # an unclear best guess lends no clock (or place) to the dates
    if job and not (f.get("location") or {}).get("state"):
        # an update or notice about a job we have: its dates are on the job's own clock
        from mail_ingest import when
        place = fields_mod._addr((job.get("address") or "") + " ")
        if when.local_zone(place.get("state") or "", place.get("city") or ""):
            f = fields_mod.extract(v, verdict.platform, place=place)
    clear = m.job_id is not None and m.score >= MATCH_FILE and m.margin >= MATCH_MARGIN
    kind, conf, why = verdict.kind, verdict.confidence, verdict.why
    if m.job_id and m.why.startswith("reply in"):
        why += "; " + m.why
    d = Decision(kind=kind, job=None, ask=False, confidence=conf, why=why, fields=f, candidates=m.candidates,
                 platform=verdict.platform, phishing=verdict.phishing)

    if kind == "other":
        if verdict.phishing:
            return d
        if clear and conf < 0.9 and not _bulk(v):
            # unclassified mail about a job we have: GC correspondence, but a person confirms
            d.kind, d.job, d.ask, d.confidence = "correspondence", m.job_id, True, 0.6
            d.why += f"; about {m.job_id} ({m.why})"
        elif conf < threshold and not _bulk(v):
            # it passed the job-mail filter and no rule recognises it: never dropped silently (the model reads it, or
            # a person does)
            d.ask = True
            d.why += "; not recognised"
        return d

    if kind == "bid_invite":
        # an invite is another GC's (or a re-sent) invite to a job we have only when more than the name says so:
        # the same platform project or number, the same street, or the same GC
        sure = clear and any(w in m.why for w in ("thread", "platform project", "project number", "same street", "its GC"))
        if clear and not sure:
            clear = False
        if clear:
            d.job = m.job_id                       # another GC inviting us to a job we have, or a re-send
            d.confidence = min(conf, m.score)
            d.why += f"; a job we have ({m.why})"
        elif m.job_id and m.score >= MATCH_NEW:
            d.job, d.ask = "new", True               # like a job we have, not clearly it: the person says
            d.confidence = min(conf, 1 - m.score)
            d.why += f"; looks like {m.job_id} ({m.why})"
        else:
            d.job = "new"
            if not f.get("project_name"):
                d.ask, d.confidence = True, min(conf, 0.5)
                d.why += "; no project name to start a job with"
            elif not f.get("bid_due") and not (f.get("location") or {}).get("city"):
                # a job is started on its own only when the mail says when or where, not on wording alone
                d.ask, d.confidence = True, min(conf, 0.6)
                d.why += "; no bid date or place to start a job with"
        if v.authenticated is False:
            d.ask, d.why = True, d.why + "; sender not authenticated"
        if conf < threshold:
            d.ask = True
        return d

    # a message about an existing job
    if clear:
        d.job = m.job_id
        d.confidence = min(conf, m.score if not m.why.startswith("reply in") else 1.0)
    else:
        d.job = m.job_id if m.job_id and m.score >= 0.5 else None
        d.ask = True
        d.confidence = min(conf, m.score)
        d.why += "; which job is unclear" if m.job_id else "; no job here matches"
    if d.confidence < threshold:
        d.ask = True
    return d


def _bulk(v: View) -> bool:
    h = v.headers
    return bool(h.get("list-unsubscribe") or h.get("precedence", "").lower() in ("bulk", "list"))
