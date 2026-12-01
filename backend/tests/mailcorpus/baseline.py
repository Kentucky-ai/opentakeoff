"""The ingestion as it stood on claude/phase1-strip (the baseline): the relevance filter, the assistant's triage
(inbox.TRIAGE_PROMPT on the model) and inbox_actions.propose's project match, mapped onto the corpus's labels.

Mapping: the triage categories fold into the filing kinds (rfi_answer -> rfi; a cancelled / postponed bid_result ->
bid_update; award, customer_po, change_order_request, schedule, question, quotes and other bid results ->
correspondence). The filing decision is what the Inbox offers: an action with its project chosen is a filing; an
action whose project the person must pick, or a start_project that warns the job already exists, is a question; a job
message that offers no action and is tied to no project is unfiled (dropped).
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from . import harness, llm_eval

FOLD = {"bid_invite": "bid_invite", "addendum": "addendum", "rfi_answer": "rfi", "award": "correspondence",
        "customer_po": "correspondence", "change_order_request": "correspondence", "schedule": "correspondence",
        "question": "correspondence", "vendor_quote": "correspondence", "sub_quote": "correspondence",
        "po_acknowledgement": "correspondence", "bid_result": "correspondence", "other": "other"}


def _location(addr: str) -> dict:
    parts = [p.strip() for p in (addr or "").split(",") if p.strip()]
    out = {"street": None, "city": None, "state": None}
    if not parts:
        return out
    if re.match(r"^\d", parts[0]):
        out["street"] = parts.pop(0)
    if parts:
        m = re.search(r"\b([A-Z]{2})\b", parts[-1])
        if m:
            out["state"] = m.group(1)
            rest = parts[-1][:m.start()].strip()
            if rest:
                out["city"] = rest
            elif len(parts) >= 2:
                out["city"] = parts[-2]
        elif len(parts) >= 1:
            out["city"] = parts[-1]
    return out


def _naive(date: str, t: str):
    if not date:
        return None
    return f"{date}T{t or '00:00'}:00" if t else None


def _prebid(text: str):
    from mail_ingest import when
    got = when.parse(text)
    return got.iso() if got else None


def run_one(example: dict, ask_fn) -> dict:
    import inbox
    import inbox_actions
    with harness.workspace(example):
        keep, why = harness.relevance_keep(example)
        if not keep:
            return {"kind": "other", "job": None, "ask": False, "fields": {}, "why": f"filtered: {why}"}
        mid = harness.deliver(example)
        with mock.patch.object(inbox, "_ask", lambda content, **kw: ask_fn(content)), \
                mock.patch("contacts.learn_from_message", lambda *a, **k: None):
            tri = inbox.triage(mid)
        msg = inbox.get_message(mid)
        thread = msg.get("thread") or {}
        if not tri:
            job = harness.key_of(thread.get("project_id") or "")
            return {"kind": "other", "job": job, "ask": False, "fields": {}, "why": "no triage"}
        cat = tri["category"]
        ext = tri["extract"]
        kind = FOLD.get(cat, "other")
        if cat == "bid_result" and ext.get("result") in ("cancelled", "postponed"):
            kind = "bid_update"
        offered = inbox_actions.propose(msg) or {}
        ask, job = False, None
        if thread.get("project_id"):
            job = harness.key_of(thread["project_id"])
        elif offered.get("kind") == "start_project":
            if offered.get("existing"):
                ask, job = True, harness.key_of(offered["existing"])
            else:
                job = "new"
        elif offered:
            if offered.get("project_id"):
                job = harness.key_of(offered["project_id"])
            else:
                ask = True
                cands = offered.get("candidates") or []
                job = harness.key_of(cands[0]["id"]) if cands else None
        fields = {"project_name": ext.get("project_name"), "gc_company": ext.get("gc_company"),
                  "bid_due": _naive(ext.get("bid_due_date"), ext.get("bid_due_time")), "bid_tz": None,
                  "location": _location(ext.get("address")), "links": ext.get("links") or [],
                  "prebid": _prebid(ext.get("prebid_meeting") or ""),
                  "contact": {"name": ext.get("gc_contact"), "email": ext.get("gc_email"), "phone": ext.get("gc_phone")},
                  "project_number": ext.get("project_number"), "addendum_number": ext.get("addendum_number"),
                  "cancelled": ext.get("result") == "cancelled", "postponed": ext.get("result") == "postponed"}
        return {"kind": kind, "job": job, "ask": ask, "fields": fields, "why": cat}


def _llm(content: str) -> dict | None:
    import inbox
    text, _usage = llm_eval.chat(inbox.TRIAGE_PROMPT, content, purpose="baseline_triage", max_tokens=1600)
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except ValueError:
        return None


def run(examples: list[dict], workers: int = 12) -> dict:
    # pass 1: what each message would send the model (the mocks are process-wide, so this runs one at a time)
    prompts = {}
    for e in examples:
        def need(content, _id=e["id"]):
            prompts[_id] = content
            return None
        run_one(e, need)
    # pass 2: the model calls, in parallel (cached)
    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(lambda c: _safe(_llm, c), prompts.values()))
    # pass 3: the pipeline with the answers
    return {e["id"]: run_one(e, lambda content: _safe(_llm, content)) for e in examples}


def _safe(fn, *a):
    try:
        return fn(*a)
    except llm_eval.OverBudget:
        raise
    except Exception:  # noqa: BLE001
        return None
