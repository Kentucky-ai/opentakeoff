"""The new ingestion (mail_ingest) run on corpus examples, straight from their MIME."""
from __future__ import annotations

from . import mime


def jobs_of(example: dict) -> list[dict]:
    from mail_ingest import platforms
    out = []
    for j in example["world"]["jobs"]:
        out.append({"id": j["key"], "name": j["name"], "project_number": j["number"], "gc": j["gc"],
                    "gc_email": j["gc_email"], "address": j["address"],
                    "refs": [r for r in (platforms.project_ref(u) for u in j.get("links") or []) if r],
                    "rfis": [h["ref"].split("-")[-1] for h in example["world"]["history"]
                             if h["kind"] == "outbound_rfi" and h["job"] == j["key"]]})
    return out


def thread_of(example: dict, v) -> tuple[str | None, str]:
    ids = [v.in_reply_to, *v.references]
    for h in example["world"]["history"]:
        if h["message_id"] in ids:
            return h["job"], ("rfi" if h["kind"] == "outbound_rfi" else "")
    return None, ""


def view_of(example: dict):
    from mail_ingest import text
    return text.from_mime(mime.to_mime(example["msg"]))


def relevance(example: dict) -> tuple[bool, str]:
    """The pre-download filter as a sync pass runs it (mailboxes.relevance, job mode), with its context built from
    the example's workspace the way relevance.context builds it from the store and the Inbox."""
    from unittest import mock
    import kentucky_ai
    from mailboxes import relevance as rel
    terms, domains = set(), set()
    for j in example["world"]["jobs"]:
        for value in (j["name"], j["number"]):
            if value and len(value) >= 4 and value.lower() not in rel.GENERIC_PROJECT_WORDS:
                terms.add(value.lower())
        d = rel._domain(j["gc_email"])
        if d:
            domains.add(d)
    ctx = {"terms": sorted(terms, key=len, reverse=True), "domains": domains - rel.FREEMAIL,
           "own": "estimating@bluegrassfloor.test"}
    with mock.patch.object(kentucky_ai, "require", lambda f: None):
        return rel.is_job_mail(mime.meta(example["msg"], example["id"]), ctx, mode="job")


def predict(example: dict, *, filter: bool = True, **kw) -> dict:
    from mail_ingest import decide
    if filter:
        keep, why = relevance(example)
        if not keep:
            return {"kind": "other", "job": None, "ask": False, "fields": {}, "why": f"filtered: {why}", "confidence": 1.0}
    v = view_of(example)
    tj, tk = thread_of(example, v)
    d = decide.decide(v, jobs_of(example), thread_job=tj, thread_kind=tk, **kw)
    f = dict(d.fields)
    if d.kind == "bid_update":
        f["bid_due"] = f.get("new_bid_due")
    if d.kind == "correspondence":
        f["prebid"] = f.get("prebid")
    return {"kind": d.kind, "job": d.job, "ask": d.ask, "fields": f, "why": d.why, "confidence": d.confidence}


def run(examples: list[dict], **kw) -> dict:
    return {e["id"]: predict(e, **kw) for e in examples}


def run_parallel(examples: list[dict], workers: int = 12, **kw) -> dict:
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(workers) as pool:
        preds = list(pool.map(lambda e: predict(e, **kw), examples))
    return {e["id"]: p for e, p in zip(examples, preds)}
