"""Sending the bid to the GC: the proposal, and the estimate or bid sheet they asked for, as one email on a person's click.

owner 2026-10-21: "send off estimates and proposals" through the mail connection. ``compose`` fills the email from
what the project already knows: the GC contact first, then everyone at the GC in the contacts directory (contacts.py), a
subject and note naming the bid, and the documents the Bid tab already builds (proposal PDF, estimate workbook, bid
summary, the company's bid sheet). ``send`` attaches them and hands the message to mail_transport: a draft in the person's
own mailbox by default (Settings → Mail), threaded as a reply to the bid invite when the project came from one.

Every send is recorded on the project (when, to whom, which documents, the bid number and total it carried). A bid that
has already gone out is final (the owner's rule: no revisions after send): sending again needs the person to confirm, and the
warning says when the bid was re-priced since. The bid is marked submitted only when the person says so.

The assistant only drafts (``save_draft``, the draft_proposal_email tool); the send route refuses it.

Send runs the same readiness gate as every client document (bid_gate.py, audit #7): with open blockers (placeholder
prices, unpriced lines, AI suggestions nobody reviewed, measured work included at $0, ...) it refuses, unless a company
admin types why it goes out anyway; that override is logged on the project and on the send record. The email can carry
an online accept link (bid_outputs_api.py) that marks the bid Won when the client accepts.
"""
from __future__ import annotations

import re
import secrets
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException

import store

DOCUMENTS = {"proposal_pdf": "Proposal (PDF)", "estimate_xlsx": "Estimate spreadsheet (XLSX)",
             "bid_summary_pdf": "Bid summary (PDF, internal: costs and markups)", "bidsheet_xlsx": "Bid sheet (XLSX)"}
DEFAULT_DOCUMENTS = ("proposal_pdf",)
SENT_STATUSES = ("submitted", "won", "lost")
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
MAX_RECIPIENTS = 10


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _record(project_id: str) -> dict:
    rec = store.get_project(project_id) if store.is_safe_id(project_id) else None
    if rec is None:
        raise HTTPException(404, "project not found")
    return rec


def invite_message(project_id: str) -> str:
    """The Inbox message this project started from (a bid invite turned into the project), to reply in its thread."""
    import inbox
    try:
        with inbox.connection() as conn:
            rows = conn.execute("SELECT id, action_json FROM messages WHERE action_json IS NOT NULL "
                                "ORDER BY received_at DESC LIMIT 2000").fetchall()
    except Exception:  # noqa: BLE001 - no inbox: a new email
        return ""
    import json
    for r in rows:
        try:
            done = json.loads(r["action_json"] or "{}")
        except ValueError:
            continue
        if done.get("kind") == "start_project" and (done.get("result") or {}).get("project_id") == project_id:
            return r["id"]
    return ""


def _bid(project_id: str) -> dict:
    """The bid as it stands for the GC: its frozen number (when frozen) and total."""
    import bid_freeze
    out = {"bid_number": None, "bid_total": None, "currency": "USD"}
    try:
        frozen = bid_freeze.latest(project_id)
        out["bid_number"] = (frozen or {}).get("number")
        priced = bid_freeze.priced_for(project_id)
        out["bid_total"] = (priced.get("totals") or {}).get("bid_total")
        out["currency"] = priced.get("currency") or "USD"
    except Exception:  # noqa: BLE001 - no estimate yet: the email names no total
        pass
    return out


def already_sent(rec: dict, project_id: str) -> dict | None:
    """What makes a further send a revision: an earlier send of this bid, or a bid marked submitted. ``repriced`` when the
    bid was frozen again after the last send."""
    prior = list(rec.get("proposal_sent") or [])
    if not prior and rec.get("status") not in SENT_STATUSES:
        return None
    last = prior[-1] if prior else {}
    now = _bid(project_id)
    return {"status": rec.get("status") or "", "last": last,
            "repriced": bool(last) and last.get("bid_number") != now["bid_number"],
            "message": ("This bid already went out" + (f" on {last['at'][:10]} to {', '.join(last.get('to') or [])}" if last else
                                                       " (the project is marked " + str(rec.get("status")) + ")")
                        + ". A sent proposal is final: send it again only if the GC asked for a revision."
                        + (" The bid was re-priced since it was sent." if last and last.get("bid_number") != now["bid_number"] else ""))}


def _money(v, currency: str) -> str:
    if v is None:
        return ""
    try:
        from display_format import money
        return money(v, currency)
    except Exception:  # noqa: BLE001
        return f"${float(v):,.2f}"


def compose(project_id: str, user: dict) -> dict:
    """The email as it would go: recipients, subject, note and the documents on offer. Read-only."""
    import contacts
    import mail_transport
    import settings
    rec = _record(project_id)
    conf = settings.get_settings()
    people = []
    try:
        people = contacts.people_for_project(rec)
    except Exception:  # noqa: BLE001 - no directory yet: the project's own GC email
        people = []
    suggestions, seen = [], set()
    if _EMAIL.fullmatch(str(rec.get("gc_email") or "")):
        suggestions.append({"name": rec.get("gc_attn") or "", "email": rec["gc_email"], "role": "GC contact on the project"})
        seen.add(rec["gc_email"].lower())
    for p in people:
        if p.get("email") and p["email"].lower() not in seen and _EMAIL.fullmatch(p["email"]):
            suggestions.append({"name": p.get("name") or "", "email": p["email"], "role": p.get("role") or ""})
            seen.add(p["email"].lower())
    bid = _bid(project_id)
    company = str(conf.get("company_name") or "").strip()
    name = rec.get("name") or project_id
    attn = (rec.get("gc_attn") or (suggestions[0]["name"] if suggestions else "") or "").split(" ")[0]
    signer = "" if (user or {}).get("role") in ("agent", "service") else str((user or {}).get("name") or "")
    lines = [f"Hi {attn}," if attn else "Hello,", "",
             f"Attached is {company + chr(8217) + 's' if company else 'our'} proposal for {name}."
             + (f" Our bid is {_money(bid['bid_total'], bid['currency'])}; any alternates are listed in the proposal."
                if bid["bid_total"] is not None else ""),
             "", "Please let me know if you have any questions.", "", "Thank you,"]
    lines += [x for x in (signer, company, conf.get("company_phone") or "") if x]
    draft = rec.get("proposal_email_draft") or {}
    out = {"to": [suggestions[0]["email"]] if suggestions else [], "cc": [], "suggestions": suggestions,
           "subject": f"Proposal: {name}" + (f" — {company}" if company else ""), "text": "\n".join(lines),
           "documents": [{"key": k, "label": v, "default": k in DEFAULT_DOCUMENTS} for k, v in DOCUMENTS.items()],
           "selected": list(DEFAULT_DOCUMENTS), "reply_to_message": invite_message(project_id),
           "already_sent": already_sent(rec, project_id), **bid,
           "would_draft": mail_transport.would_draft(user) if user else True,
           "available": mail_transport.available(user) if user else False,
           "sent_history": list(rec.get("proposal_sent") or [])[-10:],
           # the client's online accept link can ride the note (bid_outputs_api.py); a decided bid has none
           "accept_link_available": rec.get("status") not in ("won", "lost")}
    if draft:
        # the assistant's (or a person's) saved draft wins over the defaults it was made from
        for key in ("to", "cc", "subject", "text", "selected"):
            if draft.get(key):
                out[key] = draft[key]
        out["draft"] = {k: draft.get(k) for k in ("by", "at")}
    return out


def _addresses(raw, field: str) -> list[str]:
    if raw in (None, ""):
        return []
    if isinstance(raw, str):
        raw = [a for a in re.split(r"[,;\s]+", raw) if a]
    if not isinstance(raw, list) or len(raw) > MAX_RECIPIENTS:
        raise HTTPException(422, f"{field}: up to {MAX_RECIPIENTS} email addresses")
    out = []
    for a in raw:
        a = str(a or "").strip()
        if not _EMAIL.fullmatch(a):
            raise HTTPException(422, f"{field}: {a or '(blank)'} is not an email address")
        if a.lower() not in {x.lower() for x in out}:
            out.append(a)
    return out


def _documents(raw) -> list[str]:
    keys = list(dict.fromkeys(raw if isinstance(raw, list) else DEFAULT_DOCUMENTS))
    bad = [k for k in keys if k not in DOCUMENTS]
    if bad:
        raise HTTPException(422, f"unknown document: {', '.join(map(str, bad))}")
    return keys


def save_draft(project_id: str, body: dict, *, by: str) -> dict:
    """Keep a proposal email draft on the project for the person to review and send from the Bid tab. Never sends."""
    rec = _record(project_id)
    draft = {"to": _addresses(body.get("to"), "to"), "cc": _addresses(body.get("cc"), "cc"),
             "subject": str(body.get("subject") or "").strip()[:300], "text": str(body.get("text") or "")[:20000],
             "selected": _documents(body.get("documents")) if body.get("documents") is not None else [],
             "by": by[:120], "at": _now()}
    store.mutate_project(project_id, lambda r: r.update(proposal_email_draft=draft))
    out = compose(project_id, {"role": "agent"})
    return {"draft": draft, "compose": out, "already_sent": already_sent(rec, project_id),
            "next": "The draft waits on the project's Bid tab (Send to the GC). A person reviews it and sends it; nothing "
                    "was sent."}


def render(project_id: str, key: str, client_override: dict | None = None) -> tuple[str, bytes, str]:
    """(filename, bytes, content type) of one document, built exactly as its download button builds it. The proposal
    is the client document only when the readiness gate is clear (or ``client_override``, an admin's logged override);
    otherwise it is the watermarked Internal draft, and every file is named INTERNAL DRAFT."""
    import bid_freeze
    import bid_gate
    import company_library
    import proposal_export
    import settings as settings_mod
    from modules.estimator_guide import pipeline
    rec = _record(project_id)
    safe = " ".join(re.sub(r"[^\w \-]", " ", (rec.get("name") or project_id)).split())[:60].strip() or project_id
    model = pipeline.load_model(project_id)
    if model is None:
        raise HTTPException(409, "No estimate yet: build the estimate before sending it.")
    ctx = proposal_export.build_context(model, rec, settings_mod.get_settings())
    if client_override:
        ctx = proposal_export.for_send_override(ctx, client_override)
    else:
        ctx = proposal_export.with_gate(ctx, bid_gate.for_project(project_id, record=rec, model=model, ctx=ctx, review=False))
    draft = "INTERNAL DRAFT - " if ctx["mode"] == "internal" else ""
    if key == "proposal_pdf":
        tpl = company_library.resolve_template("proposal", company_library.project_choice(rec)["choice"]["proposal"])
        doc = proposal_export.render_html(ctx, tpl, company_library.letterhead_data_uri())
        return proposal_export.filename(rec, ctx, "pdf"), _pdf(doc, "the proposal"), "application/pdf"
    if key == "bid_summary_pdf":
        import bid_summary
        model, priced, conf = bid_freeze.context_for(project_id)
        doc = bid_summary.render_html(bid_summary.build(model, priced, rec, conf))
        return f"{draft}{safe} Bid summary.pdf", _pdf(doc, "the bid summary"), "application/pdf"
    if key == "estimate_xlsx":
        import takeoff_export
        model, priced, conf = bid_freeze.context_for(project_id)
        data = takeoff_export.build(model, priced, rec, conf, prices="bid")
        return f"{draft}{safe} Estimate.xlsx", takeoff_export.estimate_xlsx(data), \
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if key == "bidsheet_xlsx":
        import bidsheet_export
        choice = company_library.project_choice(rec)["choice"]
        header = {"project_name": rec.get("name") or rec.get("project_name"), "gc": rec.get("gc"),
                  "owner": rec.get("building_owner"), "architect": rec.get("architect"), "plan_date": rec.get("plan_date"),
                  "address": rec.get("address"), "bid_due_date": rec.get("bid_due_date"), "estimator": rec.get("estimator"),
                  "gc_attn": rec.get("gc_attn"), "gc_address": rec.get("gc_address"), "gc_phone": rec.get("gc_phone"),
                  "gc_email": rec.get("gc_email")}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bidsheet.xlsx"
            try:
                bidsheet_export.export(model, str(path), record=header, bidsheet_id=choice["bidsheet"],
                                       estimate_template=company_library.resolve_template("estimate", choice["estimate"]))
            except company_library.LibraryError as exc:
                raise HTTPException(exc.status, exc.message) from None
            return f"{draft}{safe} Bid sheet.xlsx", path.read_bytes(), \
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    raise HTTPException(422, f"unknown document: {key}")


def _pdf(doc: str, what: str) -> bytes:
    from pdf_render import html_to_pdf
    with tempfile.TemporaryDirectory() as folder:
        src, dst = Path(folder) / "doc.html", Path(folder) / "doc.pdf"
        src.write_text(doc, encoding="utf-8")
        if not html_to_pdf(src, dst):
            raise HTTPException(503, f"The PDF renderer is unavailable, so {what} could not be attached. Download it from "
                                     "the Bid tab and attach it in your own mail, or pick the workbook instead.")
        return dst.read_bytes()


def send(project_id: str, body: dict, *, user: dict, sender_name: str, mode: str | None = None,
         base_url: str = "") -> dict:
    """Attach the chosen documents and send (or draft) the email through mail_transport. Person only (the route checks
    the role too); a bid that already went out needs ``confirm_resend``; open readiness blockers need an admin's
    ``override_reason``. ``include_accept_link`` (default on) adds the client's online accept link to the note."""
    import base64
    import bid_gate
    import mail_transport
    if (user or {}).get("role") in ("agent", "service"):
        raise HTTPException(403, "A person sends the proposal; the assistant drafts it.")
    rec = _record(project_id)
    to = _addresses(body.get("to"), "to")
    if not to:
        raise HTTPException(422, "Who gets the proposal? Add the GC's email.")
    cc = [a for a in _addresses(body.get("cc"), "cc") if a.lower() not in {t.lower() for t in to}]
    docs = _documents(body.get("documents"))
    if not docs:
        raise HTTPException(422, "Pick at least one document to attach.")
    prior = already_sent(rec, project_id)
    if prior and not body.get("confirm_resend"):
        raise HTTPException(409, {"code": "already_sent", **prior})
    gate = bid_gate.for_project(project_id, record=rec, review=False)
    override = None
    if gate["blockers"]:
        if not str(body.get("override_reason") or "").strip():
            raise HTTPException(409, {"code": "not_ready",
                                      "message": f"{len(gate['blockers'])} open item(s) keep this bid from going to the GC: "
                                                 + "; ".join(b["label"] for b in gate["blockers"]) + ".",
                                      "blockers": gate["blockers"]})
        override = bid_gate.override_entry(gate, reason=body.get("override_reason"), user=user, purpose="send")
    if not mail_transport.available(user):
        raise HTTPException(501, "This workspace has no email service and you have no mailbox connected: download the "
                                 "documents and send them from your own mail.")
    attachments = []
    for key in docs:
        name, data, ctype = render(project_id, key, client_override=override)
        attachments.append({"filename": name, "content_b64": base64.b64encode(data).decode(), "content_type": ctype})
    text = str(body.get("text") or "")[:20000]
    accept = None
    if body.get("include_accept_link", True) and base_url and rec.get("status") not in ("won", "lost"):
        import bid_outputs_api
        accept = bid_outputs_api.mint_accept_link(project_id)
        accept["url"] = base_url.rstrip("/") + accept["path"]
        text = text.rstrip() + f"\n\nTo accept this proposal online: {accept['url']}\n"
    me = str((user or {}).get("email") or "").strip()
    message = {"to": to, "cc": cc, "reply_to": me, "sender_name": sender_name[:80],
               "subject": str(body.get("subject") or f"Proposal: {rec.get('name') or project_id}").strip()[:300],
               "text": text, "attachments": attachments,
               "idempotency_key": f"proposal-{project_id[:60]}-{secrets.token_hex(6)}",
               "thread": {"kind": "proposal", "project_id": project_id[:200], "ref_id": "proposal"}}
    if body.get("reply_in_thread", True):
        ref = invite_message(project_id)
        if ref:
            message["reply_to_message"] = ref
    try:
        out = mail_transport.send(message, user=user, mode=mode)
    except mail_transport.TransportError as e:
        raise HTTPException(e.status, e.message) from None
    bid = _bid(project_id)
    entry = {"at": _now(), "by": str((user or {}).get("name") or "")[:120], "to": to, "cc": cc, "documents": docs,
             "subject": message["subject"], "via": out["via"], "sent": bool(out.get("sent")),
             "drafted": bool(out.get("drafted")), "bid_number": bid["bid_number"], "bid_total": bid["bid_total"],
             "revision_of": (prior or {}).get("last", {}).get("at") if prior else None,
             **({"override": override} if override else {}), **({"accept_link": True} if accept else {})}
    if override:
        bid_gate.log_override(project_id, override)

    def _log(r):
        r["proposal_sent"] = (list(r.get("proposal_sent") or []) + [entry])[-50:]
        r.pop("proposal_email_draft", None)
    store.mutate_project(project_id, _log)
    return {**entry, **({"mailbox": out["mailbox"]} if out.get("mailbox") else {}),
            "mark_submitted": rec.get("status") not in SENT_STATUSES}
