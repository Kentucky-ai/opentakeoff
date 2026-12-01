"""The model read of one job message, for the messages the deterministic reader is not sure of.

It runs on the company's Kentucky AI models through the gateway's Chat Completions route
(``/api/ka/v1/chat/completions``, kentucky_ai.call with the company's models; billed as model use): one call, JSON out,
the message trimmed to what decides (subject, sender, the new part and the forwarded original, attachment names and
short attachment text) and the few jobs it might belong to. ``complete`` is replaceable (the evaluation points it at a
stand-in endpoint). The answer is checked like any model output: a job id must be one of the candidates, every value
must appear in the message, dates go through mail_ingest.when.
"""
from __future__ import annotations

import json
import re

from mail_ingest import when
from mail_ingest.text import View

MEASURED = "deepseek"              # the model family the evaluation measured (docs/mail-ingestion/REPORT.md)


def model() -> str:
    """The company's model for this read: the measured family when its My models has it, else the app's light model."""
    import os
    if os.getenv("OTP_MAIL_INGEST_MODEL"):
        return os.environ["OTP_MAIL_INGEST_MODEL"]
    try:
        import kentucky_link
        ids = [str(r.get("id")) for r in kentucky_link.rows() if r.get("kind") != "extension" and r.get("id")]
        hit = next((i for i in ids if MEASURED in i.lower() and "reason" not in i.lower()), "")
        if hit:
            return hit
    except Exception:  # noqa: BLE001 - no model list: the light model
        pass
    import claude
    return claude.MODEL_LIGHT
MAX_TOKENS = 700

SYSTEM = """You file email for a construction subcontractor's estimating team. Read one message and answer JSON only:
{"kind": "bid_invite|bid_update|addendum|rfi|correspondence|plan_room_notice|other",
 "job": "<one candidate id>" | "new" | null,
 "confidence": 0.0-1.0,
 "project_name": "", "gc_company": "", "project_number": "",
 "bid_due": {"date": "YYYY-MM-DD", "time": "HH:MM 24h", "zone": "the time zone as written (EST, Central, local...) or empty"},
 "location": {"street": "", "city": "", "state": "2-letter"},
 "prebid": {"date": "", "time": "", "zone": ""},
 "contact": {"name": "", "email": "", "phone": ""},
 "links": ["plan / document / bid-platform project links only"],
 "addendum_number": "", "rfi_number": "", "cancelled": false, "postponed": false,
 "new_bid_due": {"date": "", "time": "", "zone": ""}}
kind: bid_invite = an invitation to bid a project (also a re-sent invite or another GC inviting us to a job we have);
bid_update = the bid date changed, or the bid was cancelled or postponed; addendum = addendum, bulletin, ASI or revised
documents; rfi = an RFI or an answer to one; correspondence = other mail from a GC about one job (bid form, clarification,
results, award, meeting notes, calendar invite, a reply in the job's thread); plan_room_notice = a bid platform's
automatic notice about one job (reminder, intent-to-bid receipt, NDA approved, bid submitted, proposal viewed);
other = anything else (newsletters and digests of many projects, marketing, phishing or credential lures, personal
mail, auto-replies, bounces, supplier letters).
job: the candidate id the message is about; "new" only for a bid_invite to a project none of the candidates is (same
name in another city is a different job; Fire Station 7 is not Fire Station 17); null when kind is other or no
candidate fits. Copy every value exactly as the message writes it; leave a value empty when the message does not
state it. Never guess."""


def _trim(v: View) -> str:
    parts = [f"From: {v.sender_name} <{v.sender}>", f"Subject: {v.subject}", f"Date: {v.date}"]
    if v.authenticated is False:
        parts.append("Authentication: FAILED")
    if v.headers.get("list-unsubscribe"):
        parts.append("Bulk mail: yes")
    body = v.new_part
    if v.embedded:
        body += "\n\n[forwarded / quoted original]\nFrom: " + v.embedded[-1].sender + "\nSubject: " + \
                v.embedded[-1].subject + "\n" + v.embedded[-1].body
    body = re.sub(r"\n{3,}", "\n\n", body)
    parts.append("Message:\n" + body[:3500])
    links = [u for u, _t in v.links][:8]
    if links:
        parts.append("Links: " + " ".join(links))
    for a in v.attachments[:5]:
        parts.append(f"Attachment: {a.name}" + (" (scanned, unreadable)" if a.scanned else "")
                     + (f"\n{a.text[:1200]}" if a.text else ""))
    return "\n".join(parts)


def prompt(v: View, candidates: list[dict]) -> str:
    cands = "\n".join(f"- id {c['id']}: {c.get('name', '')} | {c.get('address', '')} | GC {c.get('gc', '')}"
                      for c in candidates[:6]) or "(none)"
    return f"Candidate jobs:\n{cands}\n\n{_trim(v)}"


def complete(system: str, user: str) -> str:
    """The gateway call (in the app): Kentucky AI Chat Completions on the company's models."""
    import kentucky_ai
    r = kentucky_ai.call("hosted_models", "POST", "/v1/chat/completions", timeout=60, json_body={
        "model": model(), "max_tokens": MAX_TOKENS, "temperature": 0, "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
    if r.status_code != 200:
        raise kentucky_ai.PaidServiceError(f"Kentucky AI answered {r.status_code}")
    return ((r.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""


def _when(obj, v: View, state: str, city: str, zone_hint: str | None):
    if not isinstance(obj, dict) or not obj.get("date"):
        return None
    zone = str(obj.get("zone") or "")
    text = f"{obj.get('date')} {obj.get('time') or ''} {'' if 'local' in zone.lower() else zone}".strip()
    return when.parse(text, zone_hint=zone_hint, state=state, city=city)


def read(v: View, candidates: list[dict], *, complete_fn=None) -> dict | None:
    """The model's reading, checked; None when the call fails or answers nothing usable."""
    fn = complete_fn or complete
    try:
        raw = fn(SYSTEM, prompt(v, candidates))
        m = re.search(r"\{.*\}", raw or "", re.S)
        data = json.loads(m.group(0)) if m else None
    except Exception:  # noqa: BLE001 - no reading: the deterministic answer (and its question) stands
        return None
    if not isinstance(data, dict):
        return None
    seen = v.all_text().lower() + "\n" + v.sender_name.lower() + "\n" + v.sender
    kinds = ("bid_invite", "bid_update", "addendum", "rfi", "correspondence", "plan_room_notice", "other")
    kind = data.get("kind") if data.get("kind") in kinds else "other"
    ids = {str(c["id"]) for c in candidates}
    job = data.get("job")
    job = str(job) if job is not None else None
    if job not in ids and job != "new":
        job = None

    def grounded(s):
        s = str(s or "").strip()
        return s if s and s.lower() in seen else None
    loc = data.get("location") if isinstance(data.get("location"), dict) else {}
    state = str(loc.get("state") or "").upper()[:2]
    city = grounded(loc.get("city")) or ""
    zone_hint = when.local_zone(state, city)
    contact = data.get("contact") if isinstance(data.get("contact"), dict) else {}
    try:
        conf = max(0.0, min(1.0, float(data.get("confidence") or 0.0)))
    except (TypeError, ValueError):
        conf = 0.0
    due = _when(data.get("bid_due"), v, state, city, zone_hint)
    pre = _when(data.get("prebid"), v, state, city, zone_hint)
    new_due = _when(data.get("new_bid_due"), v, state, city, zone_hint)
    return {"kind": kind, "job": job, "confidence": conf,
            "fields": {"project_name": grounded(data.get("project_name")), "gc_company": grounded(data.get("gc_company")),
                       "project_number": grounded(data.get("project_number")),
                       "bid_due": due.iso() if due else None, "bid_tz": due.zone if due and due.at else None,
                       "location": {"street": grounded(loc.get("street")), "city": city or None, "state": state or None},
                       "prebid": pre.iso() if pre else None,
                       "contact": {"name": grounded(contact.get("name")), "email": grounded(contact.get("email")),
                                   "phone": grounded(contact.get("phone"))},
                       "links": [u for u in data.get("links") or [] if isinstance(u, str) and u.lower() in seen][:5],
                       "addendum_number": str(data.get("addendum_number") or "") or None,
                       "rfi_number": str(data.get("rfi_number") or "") or None,
                       "cancelled": bool(data.get("cancelled")), "postponed": bool(data.get("postponed")),
                       "new_bid_due": new_due.iso() if new_due else None}}
