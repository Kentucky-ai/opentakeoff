"""ASTM / IBC + warrantability compliance checker — deterministic.

Pure Python over the extracted model (no LLM): warrantability is too consequential
to hand to a model, and these checks are rule-based. Produces compliance findings
that complement the risk register (risks = exposure; compliance = pass/fail/needs-info
against a standard or warranty requirement).
"""
from __future__ import annotations

import tenant_text as _tt

from modules.estimator_guide.model import (
    ComplianceFinding, ComplianceResult, FlooringType, WorksheetModel, compliance_id,
)

# Floor finishes whose adhesion/warranty depend on substrate moisture.
MOISTURE_SENSITIVE = {
    FlooringType.lvt, FlooringType.vct, FlooringType.sheet_vinyl, FlooringType.rubber,
    FlooringType.hardwood, FlooringType.epoxy, FlooringType.ceramic, FlooringType.porcelain,
    FlooringType.stone, FlooringType.terrazzo,
}
FLOOR_FINISHES = MOISTURE_SENSITIVE | {FlooringType.carpet_tile, FlooringType.polished_concrete}
TILE = {FlooringType.ceramic, FlooringType.porcelain, FlooringType.stone}
# Fluid-applied flooring (epoxy/painted coatings) — the bidder rarely bids these, so don't
# fuss ASTM coverage on them (epoxy GROUT/MORTAR, membranes, primers are separate products).
FLUID_APPLIED = {FlooringType.epoxy}
WET_ROOM_HINTS = ("toilet", "restroom", "rest room", "bath", "shower", "wet", "janitor", "mop", "locker", "kitchen")

# Typical install standard by flooring type — used to phrase the "confirm compliance" finding.
ASTM_HINT = {
    FlooringType.lvt: "ASTM F1700",
    FlooringType.vct: "ASTM F1066",
    FlooringType.sheet_vinyl: "ASTM F1913",
    FlooringType.rubber: "ASTM F1859",
    FlooringType.carpet_tile: "CRI-104",
}


def run_compliance(model: WorksheetModel) -> WorksheetModel:
    findings: list[ComplianceFinding] = []

    def add(scope_item: str, check: str, result: ComplianceResult, detail: str, refs=None, blocks=False):
        findings.append(ComplianceFinding(
            id=compliance_id(scope_item, check), scope_item=scope_item, check=check,
            result=result, detail=detail, standard_refs=refs or [], blocks_warranty=blocks,
        ))

    products_by_id = {p.id: p for p in model.products}
    room_label = {r.id: f"{r.name} {r.number}".strip().lower() for r in model.rooms}

    has_mitigation = any(p.role in ("moisture_barrier", "membrane") for p in model.products)
    moisture_tested = bool(model.general.moisture_testing_specified)

    # 1) Warrantability — moisture-sensitive flooring without mitigation or testing.
    ms = [s for s in model.scope_items if s.flooring_type in MOISTURE_SENSITIVE and s.status.value != "missing"]
    if ms and not has_mitigation and not moisture_tested:
        add("", "warrantability", ComplianceResult.needs_info,
            "Moisture-sensitive flooring is present with no specified moisture barrier/membrane and no "
            "moisture-testing requirement. Manufacturer warranties require substrate RH/MVER within limits — "
            "confirm testing or carry mitigation to keep the installation warrantable.",
            ["ASTM F2170", "ASTM F1869"], blocks=True)

    # 2) Substitutions — approval-gated.
    for p in model.products:
        if p.substitution_for:
            sid = next((s.id for s in model.scope_items if s.product_ref == p.id), "")
            add(sid, "substitution", ComplianceResult.needs_info,
                f"{p.name or p.finish_tag} proposed in lieu of {p.substitution_for} — substitutions are "
                "approval-gated; confirm written architect approval before relying on it.")

    # 3) ASTM/CRI coverage — finish with no captured standard reference.
    #    Skip fluid-applied flooring (epoxy/painted) — rarely bid.
    for s in model.scope_items:
        if s.flooring_type in FLOOR_FINISHES and s.flooring_type not in FLUID_APPLIED and s.status.value == "present":
            prod = products_by_id.get(s.product_ref or "")
            refs = (prod.standard_refs if prod else []) or []
            if not refs:
                hint = ASTM_HINT.get(s.flooring_type)
                add(s.id, "astm_match", ComplianceResult.needs_info,
                    f"No installation standard captured for {s.finish_tag} ({s.flooring_type.value.replace('_', ' ')}); "
                    f"confirm the product/installation meets the applicable standard"
                    + (f" ({hint})." if hint else "."),
                    [hint] if hint else [])

    # 3b) Owner-furnished materials — the bidder still installs + captures; verify supporting materials.
    for p in model.products:
        if p.owner_furnished:
            sid = next((s.id for s in model.scope_items if s.product_ref == p.id), "")
            add(sid, "owner_furnished", ComplianceResult.needs_info,
                f"{p.name or p.finish_tag} is owner-furnished — {_tt.OUR} installs and captures the quantity. "
                "Verify whether the owner also provides supporting materials (adhesive, setting materials, "
                "consumables); if not, price the supporting materials with the owner-provided item.")

    # 4) Slip resistance — tile in wet areas (IBC / ANSI A326.3 DCOF).
    for s in model.scope_items:
        if s.flooring_type in TILE:
            wet = any(any(h in room_label.get(rid, "") for h in WET_ROOM_HINTS) for rid in s.room_ids)
            if wet:
                add(s.id, "ibc", ComplianceResult.needs_info,
                    f"{s.finish_tag} tile occurs in a wet area — confirm slip resistance DCOF ≥ 0.42 wet "
                    "per ANSI A326.3 for a code-compliant, serviceable floor.",
                    ["ANSI A326.3", "IBC"])

    # 5) Transitions — ADA height differential.
    for a in model.assemblies:
        if a.height_differential or a.type == "split-transition":
            add("", "ibc", ComplianceResult.needs_info,
                f"Transition assembly {a.id} has a height differential ({a.height_differential or 'TBD'}) — "
                "confirm ADA: ≤1/4 in. vertical, ≤1/2 in. if beveled 1:2, otherwise 1:12 ramp.",
                ["IBC", "ADA"])

    model.compliance = findings
    return model
