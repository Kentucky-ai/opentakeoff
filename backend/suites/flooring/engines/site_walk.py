"""Optional in-person site-walk generator — deterministic.

When a site visit IS directed, turn the desk guide's risks / RFIs / substrate
into a field-verification checklist: how an estimator would walk the space to
close the open questions (moisture readings, existing conditions, transitions,
wet areas) rather than a generic walkthrough.
"""
from __future__ import annotations

from modules.estimator_guide.model import FlooringType, SiteWalk, WorksheetModel, person_rfis

_TILE = {FlooringType.ceramic, FlooringType.porcelain, FlooringType.stone}


def generate(model: WorksheetModel) -> WorksheetModel:
    types = {s.flooring_type for s in model.scope_items if s.status.value != "missing"}
    sections: list[dict] = []

    moist = [
        "Take ASTM F2170 in-situ RH readings at representative locations; record % (limit ≤85%).",
        "Take ASTM F1869 CaCl MVER readings; record lb/1000sf/24h (limit ≤8 lb).",
        "Verify substrate condition — cracks, spalling, contamination, flatness (F710 / E1155).",
    ]
    if not (model.general.substrate_type or "").strip():
        moist.insert(0, "Confirm substrate/subfloor type per space — not stated in the documents.")
    sections.append({"title": "Substrate & moisture verification", "items": moist})

    sections.append({"title": "Existing conditions", "items": [
        "Photograph and document existing flooring (remain vs. remove) in each space.",
        "Note efflorescence / moisture signs, slab joints, and any unevenness.",
    ]})

    rfi_items = [r.title for r in person_rfis(model) if r.status.value != "resolved"]
    if rfi_items:
        sections.append({"title": "Open RFIs to resolve on site", "items": rfi_items})

    flag_items = [f"{f.condition}" for f in model.flags]
    if flag_items:
        sections.append({"title": "Flagged items to verify", "items": flag_items})

    sections.append({"title": "Transitions & thresholds", "items": [
        "Measure height differentials at every flooring-to-flooring transition; confirm ADA (≤1/4\" vertical, ≤1/2\" beveled, else ramp).",
    ]})

    if types & _TILE:
        sections.append({"title": "Wet areas", "items": [
            "Confirm slope to drains, waterproofing membrane, and cement backer in wet / restroom areas.",
            "Confirm tile slip resistance for wet areas (ANSI A326.3 DCOF ≥ 0.42 wet).",
        ]})

    sections.append({"title": "Field measurements & logistics", "items": [
        "Verify room areas/perimeters against the drawings; flag discrepancies.",
        "Capture photos keyed to rooms; note access, staging, and protection constraints.",
    ]})

    model.site_walk = SiteWalk(enabled=True, sections=sections)
    return model
