"""Spec-gap Decisions — deterministic, no LLM.

When the documents name a floor finish *location* but never say WHAT the finish is
(common in DD sets — e.g. "New Flooring — Restrooms (type unspecified)" or a
"MISSING — all interior finish floors" catch-all), the estimator can't warrant or
price it confidently. Each such finish raises a Decision (carry an allowance, or
exclude it); the scope item is marked `missing` so the takeoff still carries the
quantity but flags the line price-TBD (excluded from the bid total) — the bid stays
structurally complete and pricing flows once the question is decided. Never an RFI on
its own (2026-10-21): a person sends it to the architect as an RFI if they choose.

Keyed on the product/tag TEXT, not the flooring type — so a specified-but-other
finish (industrial epoxy, polished concrete) is NOT flagged, only genuinely
unspecified ones. Idempotent: won't re-raise a question it already raised.
"""
from __future__ import annotations

from modules.estimator_guide.model import ScopeStatus, WorksheetModel

# Text markers that a finish is named but not actually specified.
_UNSPECIFIED = (
    "unspecified", "not specified", "to be determined", " tbd", "(tbd",
    "missing", "(unspec", "type unspec", "unknown finish",
)


def _flooring_type(scope) -> str:
    ft = scope.flooring_type
    return ft.value if hasattr(ft, "value") else str(ft or "")


def is_unspecified(scope, product_names) -> bool:
    blob = ((scope.finish_tag or "") + " " + " ".join(product_names or [])).lower()
    if any(m in blob for m in _UNSPECIFIED):
        return True
    return _flooring_type(scope) == "unknown"


def flag_unspecified_finishes(model: WorksheetModel) -> WorksheetModel:
    products_by_id = {p.id: p for p in model.products}
    rooms_by_id = {r.id: r for r in model.rooms}
    # finish_tag → product names (the LLM often leaves the scope's product_ref
    # unlinked even when a product with the same tag carries "(type unspecified)").
    by_tag: dict[str, list[str]] = {}
    for p in model.products:
        by_tag.setdefault((p.finish_tag or "").strip().lower(), []).append(p.name or "")
    from modules.estimator_guide import questions

    # idempotency: scope ids we've already raised a spec-gap question for
    raised = {
        sid
        for q in model.questions if q.source == "engine:spec_gaps"
        for sid in q.relates_to.get("scope_items", [])
    }

    for s in model.scope_items:
        if s.trade not in ("", "flooring"):
            continue  # Shared models also contain ceiling, paint and other suites.
        names = []
        if s.product_ref and s.product_ref in products_by_id:
            names.append(products_by_id[s.product_ref].name or "")
        names += by_tag.get((s.finish_tag or "").strip().lower(), [])
        if not is_unspecified(s, names):
            continue
        # Flag the gap: the takeoff carries the quantity, labor and sundries still price,
        # and only the FINISH line is price-TBD (out of the total) — never a hold. Pricing
        # completes once the estimator types a rep quote, specifies the finish, or decides
        # the question.
        if any(q.status == "decided" and s.id in q.relates_to.get("scope_items", [])
               for q in model.questions if q.source == "engine:spec_gaps"):
            continue
        s.status = ScopeStatus.missing
        if s.id in raised:
            continue

        names = [(rooms_by_id.get(rid).number or rooms_by_id.get(rid).name or "").strip()
                 for rid in s.room_ids[:6] if rooms_by_id.get(rid)]
        where = ", ".join(x for x in names if x) or "rooms per plan"
        _prod = products_by_id.get(s.product_ref) if s.product_ref else None
        label = s.finish_tag or (_prod.name if _prod else "") or "interior floor"
        questions.engine_raise(
            model, "spec_gaps", f"Finish not specified — {label}",
            (f"The documents call out a floor finish at {label} ({where}) but do not "
             "specify the product or type. Until it is decided the finish line is price-TBD; "
             "quantities, labor and sundries still price."),
            [("Carry an allowance until the architect selects the finish", ""),
             ("Exclude this finish from the bid and say so on the proposal", "")],
            relates_to={"scope_items": [s.id]})
        raised.add(s.id)
    return model
