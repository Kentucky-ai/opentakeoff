"""One change-document list across phases (revisions plan 3.5): the GC's change-order requests from the Inbox (a PCO —
pricing requested; a CCD — proceed before agreement) are listed with the addendum records, as post-award documents
with a money state, beside the ASIs and bulletins the Addenda panel already holds.

A request lives where the Inbox put it: a change order (``change_orders``, ``request.kind`` pco | ccd). Nothing is
copied into the addenda records; this reads the orders and says, per request, its number, kind, title, the order that
answers it and where its money stands (A201 §7.3 for a CCD: directed, unpriced until agreed). Free.
"""
from __future__ import annotations

DOC_KINDS = ("pco", "ccd")


def _money_state(kind: str, status: str) -> str:
    if status in ("approved", "executed", "signed"):
        return "agreed"
    return "directed_unpriced" if kind == "ccd" else "pricing_requested"


def change_requests(project_id: str) -> list[dict]:
    """The Inbox change-order requests (PCO, CCD) as change documents, newest first. [] when the project has none or
    its change orders cannot be read here."""
    try:
        import change_orders
        orders = change_orders.list_orders(project_id)
    except Exception:   # noqa: BLE001 - the addenda list never fails over the change-order ledger
        return []
    out = []
    for o in orders:
        req = o.get("request") if isinstance(o.get("request"), dict) else None
        if not req or req.get("kind") not in DOC_KINDS:
            continue
        status = str(o.get("status") or "draft")
        totals = o.get("totals") if isinstance(o.get("totals"), dict) else {}
        out.append({"id": o.get("id"), "kind": req["kind"], "number": req.get("number") or "", "title": o.get("title") or "",
                    "phase": "post_award", "status": status, "money_state": _money_state(req["kind"], status),
                    "requested_by": req.get("requested_by") or "", "respond_by": req.get("respond_by") or "",
                    "stated_amount": req.get("stated_amount") or "", "documents": list(req.get("documents") or [])[:20],
                    "total": totals.get("total"), "currency": o.get("currency") or "USD",
                    "created_at": o.get("created_at") or ""})
    out.sort(key=lambda d: str(d["created_at"]), reverse=True)
    return out
