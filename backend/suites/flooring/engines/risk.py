"""Substrate / moisture risk engine.

Opus 4.7 reasons over the extracted model, grounded in the substrate/moisture
rule data (prompt-cached), and returns a risk register + out-of-bounds flags +
RFIs. Because this is a no-site-visit desk product, the posture is
worst-case-assumed: when slab moisture / substrate data is absent, that absence
is itself a high risk that drives a BLOCKING RFI — never a silent pass. The
Python layer assigns IDs, wires foreign keys, and guarantees that rule.
"""
from __future__ import annotations


import json
import re

import claude
from config import RULES_DIR
from modules.estimator_guide.model import (
    RFI, Flag, FlooringType, Risk, RFIPriority, RFIStatus, Severity, WorksheetModel,
    flag_id, rfi_id, risk_id,
)

_MOISTURE_SENSITIVE = {
    FlooringType.lvt, FlooringType.vct, FlooringType.sheet_vinyl, FlooringType.rubber,
    FlooringType.hardwood, FlooringType.ceramic, FlooringType.porcelain, FlooringType.stone,
    FlooringType.carpet_tile, FlooringType.terrazzo,
}
_RESILIENT = {FlooringType.lvt, FlooringType.vct, FlooringType.sheet_vinyl, FlooringType.rubber}
_TILE = {FlooringType.ceramic, FlooringType.porcelain, FlooringType.stone}

from suites.flooring import RISK_RULES_FILE as RISK_RULES  # rule file lives in the Flooring suite

RISK_SYSTEM = """\
You are OpenTakeoff's Division 9 substrate-and-risk estimator (ASPE/AACE discipline). You assess a \
flooring bid from documents alone — there is NO site visit — so your posture is WORST-CASE-ASSUMED: \
when the documents don't establish a substrate/moisture condition, that ABSENCE is itself a risk \
that drives a blocking RFI, never a silent pass.

Your PRIMARY output is a risk register and the RFIs it drives:
- risks[]: one entry per substrate / moisture / abatement / flatness / transition exposure. Apply \
the TRIGGERS in the rule data — each matching trigger becomes a risk with that category, severity, \
and mitigation. Set drives_blocking_rfi=true when the risk blocks safe pricing (most moisture/ \
substrate/abatement unknowns do).
- rfis[]: the questions to send. EVERY risk with drives_blocking_rfi MUST have a matching RFI here \
with priority "blocking" and source "risk". Add "high"/"nice_to_have" RFIs for lesser gaps.
- flags[]: use SPARINGLY — ONLY for genuinely anomalous or internally contradictory items (e.g. a \
finish tag with no definition, two sheets that disagree). Do NOT put ordinary missing-data risks \
in flags; those are risks + RFIs.
- exclusions[]: standard bid exclusions / by-others items (see the rule data's standard_exclusions).

HARD RULES:
- ASBESTOS / HAZMAT: the bidder does NOT identify, test for, or abate asbestos or any hazardous material. \
NEVER create asbestos / abatement / VAT / hazmat risks or RFIs, and never speculate about building \
age to infer them. When existing flooring is being removed, list hazmat abatement as an EXCLUSION \
(by others) in exclusions[], not as a risk.
- TENANT/OWNER-SUPPLIED vs NON-FLOORING: tenant- or owner-supplied FLOORING (floor finishes, base, \
transitions) IS installed by the bidder — note "material by Tenant/Owner, the bidder installs". But NON-flooring \
items (wood or any WALL CLADDING, wall panels / FRP, casework, millwork, ceiling) are OUT of Division \
9 flooring scope ENTIRELY: put each on its OWN line in exclusions[] as "<tag/name> — wall cladding / \
not Division 9 flooring, by others", and NEVER describe the bidder as installing them, even when they appear \
in a tenant-supplied schedule. Do not merge an out-of-scope wall item into a tenant-supplied-flooring line.
- MOISTURE: slab moisture usually CANNOT be verified before bid. For every moisture risk, besides \
the RFI you MUST provide an ALTERNATIVE the estimator can carry if the RFI isn't answered in time — \
a moisture-mitigation allowance (e.g. fluid-applied barrier), an alternate price, or a written bid \
qualification — in the RFI's "alternative" field.
- "blocking" priority is ONLY for an RFI with NO viable alternative. If you can offer an alternative/ \
allowance (as with moisture), the RFI is priority "high", not blocking — the estimator prices it by \
carrying the alternative.

Reason in ASTM terms (F710 prep, F1869 MVER, F2170 RH, E1155 flatness). Substrate/moisture are the \
costliest surprises (failed adhesion, warranty voids, costly mitigation). Be specific, cite \
standards, and never invent values the documents don't contain.

INPUT COVERAGE: specification_context contains selected excerpts, not a full specification review. \
When it is present, or spec_lines_omitted is nonzero, never turn missing summary text into a claim \
that a requirement is absent from the project. State that it is unverified in the supplied evidence \
and ask for source review. Keep every stated exception with the requirement.
"""

RISK_TOOL = {
    "name": "submit_risk_assessment",
    "description": "Submit the substrate/moisture risk register, out-of-bounds flags, and the RFIs they drive.",
    "input_schema": {
        "type": "object",
        "properties": {
            "risks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "category": {"type": "string", "description": "moisture | substrate | abatement | flatness | transition | environmental"},
                        "severity": {"type": "string", "description": "low | medium | high | critical"},
                        "likelihood": {"type": "string", "description": "unlikely | possible | likely"},
                        "title": {"type": "string"},
                        "detail": {"type": "string"},
                        "affects_finish_tags": {"type": "array", "items": {"type": "string"}},
                        "standard_refs": {"type": "array", "items": {"type": "string"}},
                        "mitigation": {"type": "string"},
                        "drives_blocking_rfi": {"type": "boolean"},
                        "residual_severity": {"type": "string", "description": "low | medium | high | critical"},
                    },
                    "required": ["category", "severity", "title", "mitigation"],
                },
            },
            "flags": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "condition": {"type": "string"},
                        "why_out_of_bounds": {"type": "string"},
                        "refs": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["condition", "why_out_of_bounds"],
                },
            },
            "rfis": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "priority": {"type": "string", "description": "blocking | high | nice_to_have"},
                        "source": {"type": "string", "description": "risk | missing_spec | conflict"},
                        "title": {"type": "string"},
                        "rationale": {"type": "string"},
                        "suggested_recipient": {"type": "string", "description": "owner | architect | gc"},
                        "alternative": {"type": "string", "description": "fallback to carry if the RFI can't be answered in time (allowance / alternate / qualification). Required for moisture."},
                        "related_finish_tags": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["priority", "title"],
                },
            },
            "exclusions": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Standard bid exclusions / by-others (e.g. asbestos & hazmat abatement). Not risks.",
            },
        },
        "required": ["risks", "rfis"],
    },
}


def _rules_text() -> str:
    return RISK_RULES.read_text() if RISK_RULES.exists() else "(no rule file found)"


def _model_summary(model: WorksheetModel) -> str:
    from specifications import extraction
    with extraction.session(model.project_id):
        spec_context=extraction.model_context(model.project_id)
        book_names={s['name'] for s in (extraction.CURRENT.get() or {}).get('sources',[])}
    spec_lines=[];size=0
    for sl in model.spec_lines:
        # Saved book rows may predate a revoked review. Only the freshly
        # validated handoff above can supply book evidence to this request.
        if sl.id.startswith('SL-spec-requirement-') or sl.source_path in book_names:continue
        row={"section":sl.section,"type":sl.requirement_type,"astm":sl.astm_refs,"text":sl.text}
        length=len(json.dumps(row,ensure_ascii=False).encode())
        if size+length>12000:break
        spec_lines.append(row);size+=length
    return json.dumps({
        "project": model.project_name,
        "general": model.general.model_dump(),
        "room_substrates": {(r.number or r.id): r.substrate for r in model.rooms if r.substrate},
        "scope_items": [
            {"tag": s.finish_tag, "flooring_type": s.flooring_type.value, "status": s.status.value, "rooms": len(s.room_ids)}
            for s in model.scope_items
        ],
        "products": [
            {"role": p.role, "tag": p.finish_tag, "name": p.name, "standards": p.standard_refs}
            for p in model.products
        ],
        "spec_lines":spec_lines,
        "spec_lines_omitted":len(model.spec_lines)-len(spec_lines),
        "specification_context":spec_context,
        "specification_notice":"Only supplied excerpts may be assessed. Missing from this summary does not mean absent from the specification; do not make whole-specification absence claims.",
        "rooms_total": len(model.rooms),
    }, indent=1)


def _sev(v: str) -> Severity:
    try:
        return Severity(v)
    except ValueError:
        return Severity.medium


def run_risk(model: WorksheetModel) -> WorksheetModel:
    import llm

    # Route through the llm seam, NOT a direct client call: MODEL_REASON is
    # Fable 5, which 400s on forced tool_choice ("tool_choice forces tool use
    # is not compatible with this model"). llm.complete downgrades to auto +
    # a steering turn for exactly that model family — bypassing the seam here
    # is what kept "Generation failed" recurring after the llm.py fix (#15).
    resp = llm.complete(
        llm.Task.REASON,
        max_tokens=4500,
        system=[
            {"type": "text", "text": RISK_SYSTEM},
            {"type": "text", "text": "# SUBSTRATE / MOISTURE RULE DATA\n" + _rules_text(), "cache_control": {"type": "ephemeral"}},
        ],
        tools=[RISK_TOOL],
        tool_choice={"type": "tool", "name": "submit_risk_assessment"},
        messages=[{"role": "user", "content": (
            [{"type": "text", "text": "# PROJECT MODEL\n" + _model_summary(model)}]
            + [{"type": "text", "text": (
                "Assess substrate/moisture/abatement/flatness/transition risk by applying the rule-data triggers. "
                "Worst-case-assumed where the documents are silent. Populate risks[] (the register) and rfis[] "
                "(every blocking risk needs a blocking RFI). Use flags[] ONLY for true anomalies/contradictions, not ordinary missing data."
            )}]
        )}],
        project_id=model.project_id,
        log_kind="risk",
    )
    raw = {}
    for block in resp.content:
        if getattr(block, "type", None) == "tool_use" and block.name == "submit_risk_assessment":
            raw = dict(block.input)
            break
    _assemble(model, raw)
    _ensure_rule_risks(model)
    backfill_text_rfis(model)
    # Nothing becomes an RFI on its own (2026-10-21): what the assessment wants asked is raised as a Decision that
    # carries its mitigation; a person sends one to the architect as an RFI if they choose.
    from modules.estimator_guide import questions
    questions.engine_from_rfis(model, "risk", {"risk", "conflict", "missing_spec"})
    return model


# A risk whose prose says an RFI is needed but that produced no structured RFI is
# the exact bug seen before ("risk says requires RFI but it's not on the RFI page").
# Catch it deterministically: any risk mentioning an RFI/clarification with an empty
# drives_rfi gets a real RFI created (drafted from its own detail + mitigation).
_RFI_HINT = re.compile(
    r"\b(rfi|request for information|requires? (an? )?clarif|submit (an? )?clarif|"
    r"needs? (an? )?clarif|clarification (is )?(needed|required)|confirm with (the )?(architect|owner|gc))\b",
    re.I,
)


def backfill_text_rfis(model: WorksheetModel) -> int:
    """Ensure every risk that *says* it needs an RFI actually has one on the RFI page.
    Returns the count of RFIs created. Pure/deterministic — no network."""
    existing = {r.title.strip().lower(): r for r in model.rfis}
    created = 0
    for risk in model.risks:
        if risk.drives_rfi:
            continue
        blob = f"{risk.title} {risk.detail} {risk.mitigation}"
        if not _RFI_HINT.search(blob):
            continue
        title = f"Confirm: {risk.title}".strip()
        key = title.lower()
        if key in existing:
            risk.drives_rfi = [existing[key].id]
            continue
        prio = RFIPriority.high if risk.mitigation else RFIPriority.blocking
        rfi = RFI(
            id=rfi_id(title), priority=prio, source="risk",
            title=title, rationale=risk.detail or risk.title,
            relates_to={"scope_items": list(risk.affects_scope)},
            suggested_recipient="architect", alternative=risk.mitigation,
            status=RFIStatus.open,
        )
        model.rfis.append(rfi)
        existing[key] = rfi
        risk.drives_rfi = [rfi.id]
        created += 1
    return created


def _add_rule_risk(model, *, category, severity, title, detail, mitigation, standards, affects, alt, priority=RFIPriority.high):
    scope_ids = [s.id for s in model.scope_items if s.flooring_type in affects] if affects else []
    rfi = RFI(
        id=rfi_id(f"Confirm: {title}"), priority=priority, source="risk",
        title=f"Confirm: {title}", rationale=detail,
        relates_to={"scope_items": scope_ids}, suggested_recipient="architect",
        alternative=alt, status=RFIStatus.open,
    )
    model.rfis.append(rfi)
    model.risks.append(Risk(
        id=risk_id(title), category=category, severity=severity, likelihood="likely",
        title=title, detail=detail, affects_scope=scope_ids, affects_standards=standards,
        mitigation=mitigation, drives_rfi=[rfi.id], residual_severity=Severity.low,
    ))


def _ensure_rule_risks(model: WorksheetModel) -> None:
    """Deterministic rule floor: guarantee the clear substrate/moisture trigger
    risks exist even if the model under-produced (Opus intermittently returns 0).
    Opus adds nuance; this ensures coverage. Dedup by category + keyword."""
    types = {s.flooring_type for s in model.scope_items if s.status.value != "missing"}
    has_ms = bool(types & _MOISTURE_SENSITIVE)
    sub = (model.general.substrate_type or "").lower()
    blob = " ".join((r.title + " " + r.detail).lower() for r in model.risks)
    cats = {r.category for r in model.risks}
    wood = sub in ("plywood", "osb", "wood")

    if has_ms and "moisture" not in cats:
        _add_rule_risk(model, category="moisture", severity=Severity.high,
            title="Slab moisture unverified — no site visit / no RH-MVER data",
            detail="Moisture-sensitive flooring with no substrate moisture data at bid time.",
            mitigation="Require F2170/F1869 testing; carry a moisture-mitigation allowance if over limits.",
            standards=["ASTM F2170", "ASTM F1869"], affects=_MOISTURE_SENSITIVE,
            alt="Carry a fluid-applied moisture-mitigation allowance, or qualify the bid to F2170 ≤85% RH / F1869 ≤8 lb MVER.")

    if not sub and "substrate type" not in blob and "substrate not" not in blob:
        _add_rule_risk(model, category="substrate", severity=Severity.high,
            title="Substrate type not documented",
            detail="No substrate stated in the documents; substrate-dependent prep cannot be confirmed.",
            mitigation="Confirm substrate (concrete / wood / gypcrete); set it to refine prep requirements.",
            standards=["ASTM F710"], affects=None,
            alt="Carry a typical prep allowance and qualify the bid pending substrate confirmation.")

    if wood and (types & _RESILIENT) and "underlayment" not in blob:
        _add_rule_risk(model, category="substrate", severity=Severity.high,
            title="Resilient over wood subfloor requires an APA underlayment-grade panel",
            detail="Resilient over plywood/OSB needs a rated underlayment-grade panel (e.g. CertiPly); standard OSB/CDX is not acceptable.",
            mitigation="Confirm underlayment-grade panel + fastening/seam treatment; carry the underlayment if not provided.",
            standards=["ASTM F710"], affects=_RESILIENT,
            alt="Carry an underlayment-grade panel allowance over the structural subfloor.")

    if wood and (types & _TILE) and "uncoupling" not in blob and "backer" not in blob:
        _add_rule_risk(model, category="substrate", severity=Severity.high,
            title="Tile over wood requires uncoupling/backer + deflection check",
            detail="Tile over wood needs an uncoupling membrane (DITRA) or cement backer, with deflection within L/360 (L/720 for stone).",
            mitigation="Confirm assembly + deflection; carry membrane/backer.",
            standards=["ANSI A108", "TCNA"], affects=_TILE,
            alt="Carry an uncoupling-membrane / cement-backer allowance.")

    if sub in ("gypcrete", "gypsum") and "gypsum" not in blob and "gypcrete" not in blob:
        _add_rule_risk(model, category="substrate", severity=Severity.medium,
            title="Gypcrete substrate requires sealer/primer + strength verification",
            detail="Gypsum underlayment needs an approved primer/sealer, minimum compressive strength, and gypsum-compatible adhesive.",
            mitigation="Confirm and carry primer/sealer.",
            standards=["ASTM F2419"], affects=None,
            alt="Carry a primer/sealer allowance for the gypsum underlayment.")

    if has_ms and sub in ("concrete", "") and model.general.slab_on_grade is None and "on-grade" not in blob and "suspended" not in blob:
        _add_rule_risk(model, category="moisture", severity=Severity.medium,
            title="Slab condition unconfirmed — on-grade vs. suspended/structural",
            detail="Documents don't state whether the slab is on-grade or a suspended/structural slab over occupied space; moisture profile and vapor-retarder assumptions differ materially (e.g. mall tenant fit-outs).",
            mitigation="Confirm slab condition; on a suspended slab over occupied space coordinate the vapor/condensation strategy.",
            standards=["ASTM F2170"], affects=_MOISTURE_SENSITIVE,
            alt="Qualify the bid to the slab condition; carry a mitigation contingency pending confirmation.")


def _assemble(model: WorksheetModel, raw: dict) -> None:
    tag_to_scope = {s.finish_tag: s.id for s in model.scope_items}

    # RFIs first, so risks can reference them
    rfis: list[RFI] = []
    for i, r in enumerate(raw.get("rfis", []) or []):
        try:
            prio = RFIPriority(r.get("priority", "high"))
        except ValueError:
            prio = RFIPriority.high
        scope_ids = [tag_to_scope[t] for t in (r.get("related_finish_tags", []) or []) if t in tag_to_scope]
        rfis.append(RFI(
            id=rfi_id(r.get("title", "")), priority=prio, source=r.get("source", "risk"),
            title=r.get("title", ""), rationale=r.get("rationale", ""),
            relates_to={"scope_items": scope_ids},
            suggested_recipient=r.get("suggested_recipient", ""),
            alternative=r.get("alternative", ""),
            status=RFIStatus.open,
        ))

    risks: list[Risk] = []
    for i, r in enumerate(raw.get("risks", []) or []):
        tags = r.get("affects_finish_tags", []) or []
        scope_ids = [tag_to_scope[t] for t in tags if t in tag_to_scope]
        # link to RFIs that share a finish tag and came from a risk
        driven = [rf.id for rf in rfis if rf.source == "risk" and set(rf.relates_to.get("scope_items", [])) & set(scope_ids)]
        if r.get("drives_blocking_rfi") and not driven:
            # Guarantee an RFI exists for a risk that needs one. If the risk has a
            # mitigation we can carry, it's priority "high" with that as the
            # alternative; only a risk with no fallback is truly "blocking".
            mitigation = r.get("mitigation", "")
            prio = RFIPriority.high if mitigation else RFIPriority.blocking
            rfi = RFI(
                id=rfi_id(f"Confirm: {r.get('title', 'substrate/moisture condition')}"), priority=prio, source="risk",
                title=f"Confirm: {r.get('title', 'substrate/moisture condition')}",
                rationale=r.get("detail", ""), relates_to={"scope_items": scope_ids},
                suggested_recipient="architect", alternative=mitigation, status=RFIStatus.open,
            )
            rfis.append(rfi)
            driven = [rfi.id]
        risks.append(Risk(
            id=risk_id(r.get("title", "")), category=r.get("category", ""), severity=_sev(r.get("severity", "medium")),
            likelihood=r.get("likelihood", "possible"), title=r.get("title", ""), detail=r.get("detail", ""),
            affects_scope=scope_ids, affects_standards=r.get("standard_refs", []) or [],
            mitigation=r.get("mitigation", ""), drives_rfi=driven,
            residual_severity=_sev(r.get("residual_severity", "low")),
        ))

    flags: list[Flag] = []
    for i, f in enumerate(raw.get("flags", []) or []):
        flags.append(Flag(
            id=flag_id(f.get("condition", "")), condition=f.get("condition", ""),
            why_out_of_bounds=f.get("why_out_of_bounds", ""), refs=f.get("refs", []) or [],
        ))

    model.risks = risks
    # the assessment's own questions replace its previous ones; a person's RFIs stay
    model.rfis = [r for r in model.rfis if (r.source or "") not in ("risk", "conflict", "missing_spec")] + rfis
    model.flags = flags
    model.exclusions = raw.get("exclusions", []) or []
