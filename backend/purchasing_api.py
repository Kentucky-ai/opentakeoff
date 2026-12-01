"""Routes for sending the bid to the GC (outbound_docs.py) and for purchase orders to vendors (purchase_orders.py).

Project routes, so the project gate (main._project_access) already requires edit access for every write here. The two
send routes refuse the assistant: it drafts (POST .../proposal/email-draft, POST .../purchase-orders), a person sends.
"""
from __future__ import annotations

import secrets
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

import outbound_docs
import purchase_orders
import store
from deps import acting_name, current_user, require_auth

router = APIRouter(dependencies=[Depends(require_auth)])


def _person(request: Request, what: str) -> dict:
    user = current_user(request)
    if user.get("role") in ("agent", "service"):
        raise HTTPException(403, f"A person sends {what}; the assistant can only draft it.")
    return user


def _actor(request: Request) -> str:
    user = current_user(request)
    if (user.get("person_role") or user.get("role")) == "owner":
        raise HTTPException(403, "the owner view is read-only")
    return acting_name(user) or user.get("name") or "server"


def _sender(user: dict) -> str:
    return "" if user.get("role") in ("agent", "service") else str(user.get("name") or "")


# ── the bid to the GC ─────────────────────────────────────────────────────────

@router.get("/api/projects/{project_id}/proposal/email")
def proposal_email(project_id: str, request: Request) -> dict:
    """The proposal email as it would go (recipients from the project and the contacts directory, subject, note, the
    documents on offer, whether it leaves as a draft in the person's mailbox) and what was sent before."""
    return outbound_docs.compose(project_id, current_user(request))


class ProposalDraft(BaseModel):
    model_config = {"extra": "forbid"}
    to: list[str] | None = Field(None, max_length=10)
    cc: list[str] | None = Field(None, max_length=10)
    subject: str = Field("", max_length=300)
    text: str = Field("", max_length=20000)
    documents: list[str] | None = Field(None, max_length=4)


@router.post("/api/projects/{project_id}/proposal/email-draft")
def proposal_email_draft(project_id: str, body: ProposalDraft, request: Request) -> dict:
    """Keep a proposal email draft on the project (the assistant's draft_proposal_email, or a person's). Never sends."""
    return outbound_docs.save_draft(project_id, body.model_dump(), by=_actor(request))


class ProposalSend(ProposalDraft):
    to: list[str] = Field(min_length=1, max_length=10)
    confirm_resend: bool = False
    reply_in_thread: bool = True
    mode: Literal["draft", "send"] | None = None
    # an admin's typed reason to send with open readiness blockers (bid_gate.py); logged on the project
    override_reason: str | None = Field(None, max_length=500)
    include_accept_link: bool = True


@router.post("/api/projects/{project_id}/proposal/send")
def proposal_send(project_id: str, body: ProposalSend, request: Request) -> dict:
    """Send (or draft in the person's mailbox) the proposal email with its documents, on a person's click."""
    user = _person(request, "the proposal")
    _actor(request)
    return outbound_docs.send(project_id, body.model_dump(), user=user, sender_name=_sender(user), mode=body.mode,
                              base_url=str(request.base_url))


# ── purchase orders ───────────────────────────────────────────────────────────

@router.get("/api/projects/{project_id}/purchase-orders")
def list_purchase_orders(project_id: str) -> dict:
    rec = store.get_project(project_id)
    if rec is None:
        raise HTTPException(404, "project not found")
    return {"orders": purchase_orders.list_orders(project_id), "awarded": purchase_orders.awarded(rec),
            "statuses": list(purchase_orders.STATUSES),
            "transitions": {k: sorted(v) for k, v in purchase_orders.TRANSITIONS.items()}}


class PurchaseOrderCreate(BaseModel):
    model_config = {"extra": "forbid"}
    vendor: str = Field("", max_length=200)


@router.post("/api/projects/{project_id}/purchase-orders")
def create_purchase_orders(project_id: str, request: Request, body: PurchaseOrderCreate | None = None) -> dict:
    """Draft purchase orders from the awarded bid: one per vendor without an open PO (``vendor``: only that one).
    Nothing is sent."""
    return purchase_orders.create_from_bid(project_id, actor=_actor(request), vendor=(body.vendor if body else "").strip())


@router.get("/api/projects/{project_id}/purchase-orders/{po_id}")
def read_purchase_order(project_id: str, po_id: str) -> dict:
    return purchase_orders.read(project_id, po_id)


@router.patch("/api/projects/{project_id}/purchase-orders/{po_id}")
def edit_purchase_order(project_id: str, po_id: str, request: Request, body: dict) -> dict:
    return purchase_orders.update(project_id, po_id, body, actor=_actor(request))


class PurchaseOrderStatus(BaseModel):
    model_config = {"extra": "forbid"}
    status: str = Field(max_length=30)
    note: str = Field("", max_length=500)
    expected_date: str = Field("", max_length=10)
    revision: int | None = None


@router.post("/api/projects/{project_id}/purchase-orders/{po_id}/status")
def purchase_order_status(project_id: str, po_id: str, body: PurchaseOrderStatus, request: Request) -> dict:
    """Move a PO along: sent (emailed outside OpenTakeoff), acknowledged, partially received, received, or cancelled."""
    return purchase_orders.transition(project_id, po_id, body.status, actor=_actor(request), note=body.note,
                                      expected_date=body.expected_date, revision=body.revision)


@router.get("/api/projects/{project_id}/purchase-orders/{po_id}/document")
def purchase_order_document(project_id: str, po_id: str, format: Literal["pdf", "html"] = "pdf"):
    value = purchase_orders.read(project_id, po_id)
    if format == "html":
        return Response(purchase_orders.document_html(project_id, value), media_type="text/html")
    return Response(purchase_orders.document_pdf(project_id, value), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{value["number"]}.pdf"'})


class PurchaseOrderSend(BaseModel):
    model_config = {"extra": "forbid"}
    to: str = Field("", max_length=254)          # blank: the PO's vendor email
    subject: str = Field("", max_length=300)
    text: str = Field("", max_length=20000)
    cc_me: bool = True
    confirm_resend: bool = False
    mode: Literal["draft", "send"] | None = None


@router.post("/api/projects/{project_id}/purchase-orders/{po_id}/send")
def purchase_order_send(project_id: str, po_id: str, body: PurchaseOrderSend, request: Request) -> dict:
    """Email the PO (its PDF attached) to the vendor through mail_transport, on a person's click: a draft in their own
    mailbox by default. The vendor's reply threads back to this PO in the Inbox."""
    import base64
    import mail_transport
    import re
    user = _person(request, "a purchase order")
    actor = _actor(request)
    value = purchase_orders.read(project_id, po_id)
    if value["status"] in ("received", "cancelled"):
        raise HTTPException(409, f"{value['number']} is {value['status']}; it is not sent again.")
    if value["status"] != "draft" and not body.confirm_resend:
        raise HTTPException(409, {"code": "already_sent", "message": f"{value['number']} was already sent "
                                  f"({(value.get('sent') or [{}])[-1].get('at', '')[:10]}). Send it again only to resend the same order."})
    if not value["lines"]:
        raise HTTPException(409, "An empty purchase order cannot be sent.")
    to = (body.to or value.get("vendor_email") or "").strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", to):
        raise HTTPException(422, f"{value['vendor']} has no email yet: add it on the purchase order, then send.")
    if not mail_transport.available(user):
        raise HTTPException(501, "This workspace has no email service and you have no mailbox connected: download the "
                                 "PDF and send it from your own mail.")
    rec = store.get_project(project_id) or {}
    pdf = purchase_orders.document_pdf(project_id, value)
    me = str(user.get("email") or "").strip()
    sender = _sender(user)
    text = body.text or (f"Hello,\n\nPlease find purchase order {value['number']} for {rec.get('name') or project_id} "
                         f"attached.{(' Required by ' + value['required_date'] + '.') if value.get('required_date') else ''}\n\n"
                         f"Please confirm the order, the ship date and any backorders by reply, quoting {value['number']}."
                         f"\n\nThank you,\n{sender}")
    message = {"to": [to], "cc": [me] if body.cc_me and me and me.lower() != to.lower() else [], "reply_to": me,
               "sender_name": sender[:80],
               "subject": (body.subject or f"Purchase order {value['number']} — {rec.get('name') or project_id}")[:300],
               "text": text, "attachments": [{"filename": f"{value['number']}.pdf",
                                              "content_b64": base64.b64encode(pdf).decode(), "content_type": "application/pdf"}],
               "idempotency_key": f"po-{po_id}-{secrets.token_hex(6)}",
               "thread": {"kind": "po", "project_id": project_id[:200], "ref_id": po_id}}
    try:
        out = mail_transport.send(message, user=user, mode=body.mode)
    except mail_transport.TransportError as e:
        raise HTTPException(e.status, e.message) from None
    saved = purchase_orders.record_sent(project_id, po_id, actor=actor, to=[to], via=out["via"], drafted=bool(out.get("drafted")))
    return {"purchase_order": saved, "sent": bool(out.get("sent")), "drafted": bool(out.get("drafted")),
            **({"mailbox": out["mailbox"]} if out.get("mailbox") else {})}
