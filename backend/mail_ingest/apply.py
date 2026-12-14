"""Applying an ingestion decision to the workspace, and undoing it.

  bid_invite, "new"     start the job: name, GC, bid date with its time and zone, address, contact, project number,
                        pre-bid meeting and the plan / platform links (kept on the job; never downloaded on their own)
  bid_invite, a job     fill the job: another GC joins its bidders list (bid.gcs), fields it lacks are filled
  bid_update            the new bid date (or the cancellation / postponement as its bid result)
  addendum              its PDFs are STAGED on the job as a draft addendum record (addendum_ai.stage) and the message
                        filed to it; nothing is acknowledged and the Plan set does not change until a person records it
                        (revisions plan 4.3)
  rfi, correspondence,  the message is filed to the job (a calendar invite also fills the pre-bid meeting)
  plan_room_notice

Each step records what it changed (``before``), so ``undo`` puts every field back, unfiles the message and removes a
job it started. Idempotent: a job already started from this message is reused, never started twice.
"""
from __future__ import annotations

import time

import inbox

FIELD_KEYS = ("bid_due_date", "bid_due_time", "bid_due_at", "bid_tz", "bid_tz_inferred", "address", "gc", "gc_attn", "gc_email", "gc_phone",
              "project_number", "prebid_meeting", "prebid_at", "plan_links", "mail_refs", "bid", "addenda",
              "addenda_log", "addendum_drafts", "bid_result", "from_inbox")


def _refs(dec: dict) -> list[str]:
    from mail_ingest import platforms
    return sorted({r for r in (platforms.project_ref(u) for u in (dec.get("fields") or {}).get("links") or []) if r})


def _project_started_from(message_id: str) -> str:
    import store
    for rec in store.list_projects():
        if isinstance(rec, dict) and (rec.get("from_inbox") or {}).get("message_id") == message_id:
            return rec["id"]
    return ""


def _snapshot(rec: dict, keys) -> dict:
    import copy
    return {k: copy.deepcopy(rec.get(k)) for k in keys}


def _file_message(message_id: str, project_id: str) -> dict:
    with inbox.connection() as conn:
        r = conn.execute("SELECT project_id, thread_kind FROM messages WHERE id=?", (message_id,)).fetchone()
        before = {"project_id": r["project_id"] if r else None, "thread_kind": r["thread_kind"] if r else None}
        conn.execute("UPDATE messages SET project_id=?, thread_kind=COALESCE(thread_kind, 'job') WHERE id=?",
                     (project_id, message_id))
    return before


def _invite_fields(dec: dict) -> dict:
    f = dec.get("fields") or {}
    loc = f.get("location") or {}
    contact = f.get("contact") or {}
    due = str(f.get("bid_due") or "")
    out = {"address": ", ".join(x for x in (loc.get("street"), loc.get("city"), loc.get("state")) if x),
           "gc_attn": contact.get("name") or "", "gc_email": contact.get("email") or "",
           "gc_phone": contact.get("phone") or "", "project_number": f.get("project_number") or "",
           "bid_due_date": due[:10] if len(due) >= 10 else "", "bid_due_time": due[11:16] if len(due) >= 16 else "",
           "bid_due_at": due if len(due) > 19 else "", "bid_tz": f.get("bid_tz") or "",
           "bid_tz_inferred": bool(f.get("bid_tz_inferred")),
           "prebid_meeting": f.get("prebid") or "", "prebid_at": f.get("prebid") or "",
           "plan_links": list(f.get("links") or [])}
    return {k: v for k, v in out.items() if v}


def apply(msg: dict, dec: dict, target: str, *, by: str) -> dict:
    import store
    kind = dec.get("kind")
    mid = msg["id"]
    f = dec.get("fields") or {}
    if kind == "bid_invite" and target == "new":
        existing = _project_started_from(mid)
        if existing:
            return {"project_id": existing, "created": True, "reused": True, "before": {}, "message": {}}
        import inbox_actions
        fields = _invite_fields(dec)
        who = f.get("gc_company") or ((f.get("contact") or {}).get("name")) or ""
        offered = {"fields": {"name": f.get("project_name") or (f"New job from {who}" if who else "New job from email"),
                              "gc_company": f.get("gc_company") or "", "gc_contact": fields.get("gc_attn", ""),
                              "gc_email": fields.get("gc_email", ""), "gc_phone": fields.get("gc_phone", ""),
                              "bid_due_date": fields.get("bid_due_date", ""), "bid_due_time": fields.get("bid_due_time", ""),
                              "address": fields.get("address", ""), "project_number": fields.get("project_number", ""),
                              "prebid_meeting": fields.get("prebid_meeting", ""), "site_walk": "", "bid_packages": []},
                   "links": []}
        files = [p for p in (_pdf(msg, x["name"]) for x in msg.get("files") or []) if p]
        result = inbox_actions._start_project(msg, offered, inbox_actions._owner(msg), gathered=(files, []), auto=True)
        pid = result["project_id"]
        extra = {k: v for k, v in fields.items() if k in ("bid_due_at", "bid_tz", "bid_tz_inferred", "prebid_at", "plan_links")}
        refs = _refs(dec)
        if refs:
            extra["mail_refs"] = refs
        if extra:
            store.update_project(pid, **extra)
        inbox.set_action(mid, {"kind": "start_project", "title": f"Start project {offered['fields']['name']}",
                               "at": time.time(), "by": by, "auto": True, "result": result})
        return {"project_id": pid, "created": True, "before": {}, "message": _file_message(mid, pid)}

    rec = store.get_project(target)
    if rec is None:
        raise ValueError("no such job")
    before = _snapshot(rec, FIELD_KEYS)
    changes: dict = {}
    if kind == "bid_invite":
        gc = f.get("gc_company") or ""
        gcs = [dict(g) for g in ((rec.get("bid") or {}).get("gcs") or [])]
        names = {str(g.get("gc") or "").lower() for g in gcs} | {str(rec.get("gc") or "").lower()}
        if gc and gc.lower() not in names:
            due = str(f.get("bid_due") or "")
            gcs.append({"gc": gc, "bid_due_date": due[:10], "bid_due_at": due, "contact": (f.get("contact") or {}),
                        "from_message": mid})
            changes["bid"] = {**(rec.get("bid") or {}), "gcs": gcs}
        for k, v in _invite_fields(dec).items():
            if not rec.get(k) and k != "plan_links":
                changes[k] = v
        links = sorted(set(rec.get("plan_links") or []) | set(f.get("links") or []))
        if links != sorted(rec.get("plan_links") or []):
            changes["plan_links"] = links
        refs = sorted(set(rec.get("mail_refs") or []) | set(_refs(dec)))
        if refs != sorted(rec.get("mail_refs") or []):
            changes["mail_refs"] = refs
    elif kind == "bid_update":
        if f.get("cancelled") or f.get("postponed"):
            changes["bid_result"] = {"result": "cancelled" if f.get("cancelled") else "postponed", "note": dec.get("why", ""),
                                     "at": time.time(), "from": msg.get("from", ""), "message_id": mid, "by": by}
        else:
            due = str(f.get("new_bid_due") or f.get("bid_due") or "")
            if len(due) >= 10:
                changes.update({"bid_due_date": due[:10], "bid_due_time": due[11:16] if len(due) >= 16 else "",
                                "bid_due_at": due if len(due) > 19 else ""})
                if f.get("new_bid_tz") or f.get("bid_tz"):
                    changes["bid_tz"] = f.get("new_bid_tz") or f["bid_tz"]
                    changes["bid_tz_inferred"] = bool(f.get("new_bid_tz_inferred"))
    elif kind == "addendum":
        # staged, never acknowledged (revisions plan 4.3): its PDFs wait beside the job as a draft record a person opens
        # in Addenda; the Plan set does not change and the proposal lists nothing until the person records and
        # acknowledges it. A message already staged is not staged twice.
        n = f.get("addendum_number") or ""
        label = f"Addendum {n}".strip() if n else f"Addendum ({time.strftime('%Y-%m-%d')})"
        drafts = list(rec.get("addendum_drafts") or [])
        if not any(isinstance(d, dict) and d.get("message_id") == mid for d in drafts):
            import addendum_ai
            files = [p for p in (_pdf(msg, x["name"]) for x in msg.get("files") or []) if p and p[0].lower().endswith(".pdf")]
            draft = addendum_ai.stage(target, number=n, files=files, message=msg)
            staged = draft["id"]
            changes["addendum_drafts"] = drafts + [draft]
            changes["addenda_log"] = (list(rec.get("addenda_log") or []) + [{
                "label": label, "at": time.time(), "from": msg.get("from", ""), "subject": msg.get("subject", ""),
                "files": [x["name"] for x in msg.get("files") or []], "message_id": mid, "by": by, "staged": staged,
                "acknowledged": False}])[-50:]
    elif kind == "correspondence" and f.get("prebid") and not rec.get("prebid_meeting"):
        changes.update({"prebid_meeting": f["prebid"], "prebid_at": f["prebid"]})
    if changes:
        store.update_project(target, **changes)
    return {"project_id": target, "created": False, "before": {k: before[k] for k in changes},
            "changed": sorted(changes), "message": _file_message(mid, target),
            **({"staged_draft": changes["addendum_drafts"][-1]["id"]} if "addendum_drafts" in changes else {})}


def _pdf(msg: dict, name: str):
    p = inbox.file_path(msg["id"], name)
    if p is None or not name.lower().endswith((".pdf", ".zip", ".png", ".jpg", ".jpeg", ".tif", ".tiff")):
        return None
    return (name, p.read_bytes())


def job_work(project_id: str) -> str:
    """Why a job a message started is no longer just what the message made of it: "" while it holds nothing a person did
    (the documents and fields ingestion filled), else the first sign of real work. Undo removes a job it started; it
    never removes one a person has since worked in (takeoff, an estimate, a saved version, a changed status)."""
    import store
    rec = store.get_project(project_id)
    if rec is None:
        return ""
    folder = store.PROJECTS_DIR / project_id
    if (folder / "takeoff_canvas" / "annotations.json").is_file():
        return "it has takeoff on it"
    if (folder / "model.json").is_file():
        return "it has an estimate"
    if rec.get("latest_version") or rec.get("takeoff_files"):
        return "it has a saved version"
    if (rec.get("status") or "intake") != "intake" or rec.get("archived"):
        return "its status has changed"
    return ""


def undo(msg: dict, applied: dict) -> None:
    import store
    pid = applied.get("project_id")
    if not pid:
        return
    if applied.get("created"):
        rec = store.get_project(pid)
        if rec is not None and (rec.get("from_inbox") or {}).get("message_id") == msg["id"]:
            store.delete_project(pid)
        _clear_action(msg["id"])
    else:
        before = applied.get("before") or {}
        if before:
            store.update_project(pid, **before)
        if applied.get("staged_draft"):          # the staged files go with the draft
            import addendum_ai
            addendum_ai.drop_staged(pid, [applied["staged_draft"]])
    m = applied.get("message") or {}
    with inbox.connection() as conn:
        conn.execute("UPDATE messages SET project_id=?, thread_kind=? WHERE id=?",
                     (m.get("project_id"), m.get("thread_kind"), msg["id"]))


def _clear_action(message_id: str) -> None:
    with inbox.connection() as conn:
        conn.execute("UPDATE messages SET action_json=NULL WHERE id=?", (message_id,))
