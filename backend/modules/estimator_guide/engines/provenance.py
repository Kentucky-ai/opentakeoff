"""Provenance resolver — "show me where / is it real?".

For any scope item, product, or risk, assemble where it came from: the source
drawing sheet + page, the spec line(s) behind it, the product as specified, and
every room/page the finish applies to. Crucially, classify each as **cited**
(traceable to a document) or **assumption — verify** (the model inferred it with
no document anchor, e.g. a no-site-visit substrate risk). Pure/deterministic.
"""
from __future__ import annotations

from modules.estimator_guide.model import WorksheetModel

# Measure.source values that mean "we did not read this off a document"
_ASSUMED_MEASURE = {"assumed"}


def _spec_lines(model: WorksheetModel, refs: list[str]) -> list[dict]:
    by_id = {sl.id: sl for sl in model.spec_lines}
    out = []
    for r in refs:
        sl = by_id.get(r)
        if sl:
            out.append({
                "id": sl.id, "section": sl.section, "text": sl.text,
                "page": sl.page, "source_path": sl.source_path,
                "astm_refs": list(sl.astm_refs), "confidence": sl.confidence,
            })
    return out


def _rooms(model: WorksheetModel, room_ids: list[str], finish_tag: str) -> list[dict]:
    by_id = {rm.id: rm for rm in model.rooms}
    seen, out = set(), []
    # rooms explicitly linked to the scope item
    for rid in room_ids:
        rm = by_id.get(rid)
        if rm and rm.id not in seen:
            seen.add(rm.id)
            out.append({"id": rm.id, "number": rm.number, "name": rm.name})
    # plus any room whose finish schedule lists this tag (the "every room it applies to")
    if finish_tag:
        for rm in model.rooms:
            if rm.id not in seen and finish_tag in (rm.finish_tags or []):
                seen.add(rm.id)
                out.append({"id": rm.id, "number": rm.number, "name": rm.name})
    return out


def resolve_scope_provenance(model: WorksheetModel, scope_item_id: str) -> dict | None:
    si = next((s for s in model.scope_items if s.id == scope_item_id), None)
    if si is None:
        return None
    spec = _spec_lines(model, si.spec_line_refs)
    product = None
    if si.product_ref:
        p = next((p for p in model.products if p.id == si.product_ref), None)
        if p:
            product = {
                "id": p.id, "name": p.name, "manufacturer": p.manufacturer,
                "owner_furnished": p.owner_furnished, "source_sheet": p.source_sheet,
                "role": p.role,
            }
    # also pull the finish product by tag (covers items with no explicit product_ref)
    if product is None and si.finish_tag:
        p = next((p for p in model.products if p.finish_tag == si.finish_tag and p.role == "finish"), None)
        if p:
            product = {"id": p.id, "name": p.name, "manufacturer": p.manufacturer,
                       "owner_furnished": p.owner_furnished, "source_sheet": p.source_sheet, "role": p.role}
    rooms = _rooms(model, si.room_ids, si.finish_tag)

    has_sheet = bool(si.source_sheet) or bool(si.source_file) or bool(product and product.get("source_sheet"))
    has_spec = bool(spec)
    measure_src = si.measure.source if si.measure else "extracted"
    cited = (has_sheet or has_spec) and measure_src not in _ASSUMED_MEASURE
    if measure_src == "takeoff":
        cited = True  # quantities drawn on the canvas are first-hand
    reasons = []
    if si.source_sheet:
        loc = f"finish schedule on sheet {si.source_sheet}"
        if si.source_file:
            loc += f" ({si.source_file})"
        reasons.append(loc)
    elif si.source_file:
        # No sheet label but the document is known — parse batch-stamp or canvas trace.
        what = "traced on" if measure_src == "takeoff" else "read from"
        pg = f" p.{si.source_page}" if si.source_page else ""
        reasons.append(f"{what} {si.source_file}{pg}")
    if has_spec:
        secs = ", ".join(s["section"] for s in spec if s["section"]) or "spec set"
        reasons.append(f"spec {secs}")
    if product and product.get("source_sheet"):
        reasons.append(f"product on {product['source_sheet']}")
    if not reasons:
        reasons.append("inferred from project context — no document anchor; verify on the plans")

    return {
        "kind": "scope", "id": si.id, "finish_tag": si.finish_tag,
        "flooring_type": si.flooring_type.value, "surface": si.surface,
        "status": si.status.value, "owner_furnished": bool(product and product.get("owner_furnished")),
        "cited": cited, "badge": "cited" if cited else "assumption — verify",
        "source_sheet": si.source_sheet, "source_page": si.source_page,
        "source_file": si.source_file,
        "measure_source": measure_src,
        "spec_lines": spec, "product": product, "rooms": rooms,
        "applies_to_count": len(rooms), "why": reasons,
    }


def resolve_risk_provenance(model: WorksheetModel, risk_id: str) -> dict | None:
    rk = next((r for r in model.risks if r.id == risk_id), None)
    if rk is None:
        return None
    # a risk is "cited" only when it traces to a standard threshold or a spec line;
    # most substrate/moisture risks are worst-case assumptions (no site visit) → verify.
    affected = []
    for sid in rk.affects_scope:
        si = next((s for s in model.scope_items if s.id == sid), None)
        if si:
            affected.append({"id": si.id, "finish_tag": si.finish_tag, "source_sheet": si.source_sheet})
    has_standard = bool(rk.affects_standards)
    cited_sheet = any(a["source_sheet"] for a in affected)
    cited = cited_sheet  # a standard ref alone is general guidance, not a document citation
    why = []
    if cited_sheet:
        sheets = ", ".join(sorted({a["source_sheet"] for a in affected if a["source_sheet"]}))
        why.append(f"affects scope drawn from sheet {sheets}")
    if has_standard:
        why.append("standards: " + ", ".join(rk.affects_standards))
    if not cited:
        why.append("worst-case assumption (no site visit / document silent) — verify on site or via RFI")
    return {
        "kind": "risk", "id": rk.id, "category": rk.category, "severity": rk.severity.value,
        "title": rk.title, "detail": rk.detail, "mitigation": rk.mitigation,
        "cited": cited, "badge": "cited" if cited else "assumption — verify",
        "drives_rfi": list(rk.drives_rfi), "affects": affected,
        "standards": list(rk.affects_standards), "why": why,
    }
