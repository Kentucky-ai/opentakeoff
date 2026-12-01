"""Verification engine — the EVALUATOR pass.

Most of the pipeline trusts the extractor: Claude proposes a scope, Python prices
it. This engine is the one place that asks "is this takeoff even plausible?" before
it can become a confident bid. Its job is to catch the **588-SF trap** — measuring
one building's finish schedule on a multi-building/multi-unit job and bidding it as
the whole project.

It is deterministic and pure (no LLM call): it derives a building-aware SF basis and
a plausibility verdict, and when the basis looks incomplete it (a) sets
``general.scope_may_be_partial`` as a *deterministic backstop* — critically, this
fires even when the model FAILED to enumerate buildings, the exact 588-SF failure —
and (b) raises a single, idempotent Decision so the gap surfaces to the estimator
and to the Bid-Readiness check instead of silently producing a number. Never an RFI on
its own (2026-10-21): a person sends a Decision to the GC as an RFI if they choose.

``sf_basis`` is the shared basis used by both this engine and the comparables
endpoint, so the plausibility logic lives in exactly one place.
"""
from __future__ import annotations

from modules.estimator_guide import questions, trade
from modules.estimator_guide.model import WorksheetModel, rfi_suggested

# Title is fixed so the question id is content-stable across reparses — an answer
# binds to this id and keeps sticking.
_RFI_TITLE = "Confirm full project scope — measured area may be partial"

# Remarks meaning ANOTHER party INSTALLS the finish — so it's legitimately outside
# the bidder's takeoff. Critically, owner-furnished / OFCI is NOT here: the owner BUYS the
# material but the bidder still INSTALLS it, so an unscoped OFCI tag is a real missed-scope
# gap and must still be flagged (we capture owner-furnished as install scope).
_NOT_OUR_INSTALL = ("by others", "by other", "installed by others",
                    "by g.c", "by gc", "nic", "n.i.c", "not in contract", "not in scope")


def _norm_tag(t: str) -> str:
    return (t or "").upper().replace(" ", "")


def sf_basis(model: WorksheetModel, market: str = "") -> dict:
    """Building-aware SF basis + an incompleteness verdict.

    Returns building/unit counts, per-building SF, and ``incomplete``/``reasons``.
    The verdict does NOT rely on the model correctly enumerating buildings (the exact
    thing that fails at 588 SF): a plausibility floor catches an implausibly small
    total for a multi-unit/multifamily project even when ``building_count`` is unknown.
    """
    flooring_scope = [s for s in model.scope_items if s.trade in ("", "flooring")]
    scope_sf = round(sum(s.measure.area_sf for s in flooring_scope
                         if s.measure and s.measure.area_sf), 0) or None
    buildings = model.buildings
    g = model.general
    building_count = g.building_count or (len(buildings) or None)
    units = g.unit_count or (sum(b.unit_count for b in buildings if b.unit_count) or None)

    per_b: dict[str, float] = {}
    for s in flooring_scope:
        if s.building_id and s.measure and s.measure.area_sf:
            per_b[s.building_id] = round(per_b.get(s.building_id, 0.0) + s.measure.area_sf, 0)
    bname = {b.id: (b.name or (f"Building {b.number}" if b.number else b.id)) for b in buildings}
    per_building_sf = [{"building": bname.get(bid, bid), "sf": v} for bid, v in sorted(per_b.items())]
    covered = len(per_b)

    reasons: list[str] = []
    if g.scope_may_be_partial:
        reasons.append("the finish schedule appears to cover only some of the buildings")
    if building_count and building_count > 1 and covered <= 1:
        reasons.append(f"{building_count} buildings on the project, but flooring scope isn't split "
                       "across them — the SF likely reflects a single building")
    elif building_count and 1 <= covered < building_count:
        reasons.append(f"only {covered} of {building_count} buildings have flooring scope")
    # Plausibility floor — fires even when the model FAILS to enumerate buildings
    # (building_count None), which is the exact 588-SF failure mode. A multi-unit
    # project can't believably total this little; a multifamily market with a tiny
    # SF almost certainly reflects one building, not the whole job.
    mf = any(w in (market or "").lower()
             for w in ("multifamily", "multi-family", "apartment", "residential", "senior living"))
    if units and units > 1 and scope_sf and scope_sf / units < 150:
        reasons.append(f"~{scope_sf:,.0f} SF across {units} units (~{scope_sf / units:.0f} SF/unit) is "
                       "implausibly low — the scope likely covers only part of the project")
    elif mf and scope_sf and scope_sf < 2000 and covered <= 1 and not (building_count and building_count > 1):
        reasons.append(f"multifamily/residential project with only ~{scope_sf:,.0f} SF of flooring scope — "
                       "likely a single building or unit, not the whole project")
    return {
        "sf": scope_sf, "building_count": building_count, "unit_count": units,
        "per_building_sf": per_building_sf, "incomplete": bool(reasons), "reasons": reasons,
    }


def run_verification(model: WorksheetModel, market: str = "") -> dict:
    """Run the plausibility check over the assembled+measured model. When the basis
    is incomplete, set the partial-scope backstop flag and raise one idempotent Decision.

    Pure aside from mutating ``model.general.scope_may_be_partial`` and raising one
    question. Returns the basis dict (handy for callers/evals)."""
    basis = sf_basis(model, market)
    if not basis["incomplete"]:
        return basis

    # Deterministic backstop: even if the extractor didn't flag it, the numbers say
    # the measured area may not be the whole project. The Bid-Readiness check reads
    # this flag and blocks "whole-project scope" until a human confirms.
    model.general.scope_may_be_partial = True

    reasons = "; ".join(basis["reasons"])
    sf = basis["sf"]
    bc, uc = basis["building_count"], basis["unit_count"]
    where = []
    if bc:
        where.append(f"{bc} building(s)")
    if uc:
        where.append(f"{uc} unit(s)")
    context = (f" The model reads ~{sf:,.0f} SF" + (f" across {', '.join(where)}" if where else "")
               + ".") if sf else ""
    questions.engine_raise(
        model, "verification", _RFI_TITLE,
        ("The measured flooring area looks incomplete for the project as described: " + reasons + "." + context
         + " Bidding a partial area as the whole job is the classic underbid."),
        [("Bid only the measured area and state the exclusion on the proposal", ""),
         ("Get the remaining buildings' or units' finishes before bidding", "")])
    return basis


def reconcile_finish_schedule(model: WorksheetModel) -> list[str]:
    """Cross-check the verbatim finish schedule against the derived takeoff: every
    scheduled tag should end up referenced somewhere (a scope item, a product, or a
    room's finish_tags). A scheduled tag that appears NOWHERE is a coverage gap —
    "the schedule lists it but we never scoped it" — the classic missed-scope underbid.

    Surfaces gaps as ONE consolidated Decision (never a hold, never an RFI on its own).
    Rows whose Remarks say another party INSTALLS them (by others / by GC /
    NIC) are skipped — but owner-furnished / OFCI is NOT skipped, because the bidder still
    installs owner-furnished material and must scope that labor. Returns the list of
    missing tags. Idempotent: the question is keyed on the missing-tag set, so an
    answer binds while the set is stable and re-raises if a new tag goes missing."""
    schedule = list(getattr(model, "finish_schedule", []) or [])
    if not schedule:
        return []

    used = {_norm_tag(s.finish_tag) for s in model.scope_items if s.finish_tag}
    used |= {_norm_tag(p.finish_tag) for p in model.products if p.finish_tag}
    for r in model.rooms:
        used |= {_norm_tag(t) for t in (r.finish_tags or [])}
    used.discard("")

    missing: list[tuple[str, str]] = []   # (tag, source_sheet)
    for row in schedule:
        tag = _norm_tag(row.tag)
        if not tag or tag in used:
            continue
        if trade.row_scope(row) == trade.SCOPE_OTHER_TRADE:
            # Another trade entirely (paint / ceiling grid / casework — or the
            # estimator's own "not ours" verdict). A paint tag with no flooring scope
            # is not a coverage gap; asking the architect to confirm scope the bidder
            # deliberately excludes is noise. Deducted, never RFI'd.
            continue
        if any(w in (row.remarks or "").lower() for w in _NOT_OUR_INSTALL):
            continue  # another party installs it — owner-furnished is NOT skipped here
        missing.append((tag, row.source_sheet or ""))

    # Reconciliation owns exactly ONE question, titled by its missing-tag set: a re-run (parse, incremental ingest,
    # re-assess) withdraws a question whose set no longer holds, and a still-valid one keeps its id, so an answer
    # still binds. Engine RFIs raised before 2026-10-21 that nobody sent or answered go too.
    tags = [t for t, _ in missing]
    title = f"Scheduled finish(es) not in takeoff — {', '.join(sorted(tags))}" if missing else ""
    keep = {questions.question_id(title)} if missing else set()
    questions.engine_drop(model, "reconciliation", keep)
    model.rfis = [r for r in model.rfis if r.source != "reconciliation" or not rfi_suggested(r)]
    if not missing:
        return []
    listed = "; ".join(f"{t}" + (f" (per {sheet})" if sheet else "") for t, sheet in missing)
    questions.engine_raise(
        model, "reconciliation", title,
        ("These finishes are listed on the finish schedule but were not placed in any room or scope item: "
         f"{listed}. A scheduled tag with no scope is the classic missed-scope underbid."),
        [("Take off the missing tag(s)", ""),
         ("Exclude them as by others / not in this contract and say so on the proposal", "")])
    return tags


def derive_trade_exclusions(model: WorksheetModel) -> list[str]:
    """Every other-trade row on the schedule becomes ONE stated bid-exclusion line,
    grouped by trade: "PNT-1, PNT-2, PNT-3 — paint, by others". Deterministic Python,
    never the LLM — the risk engine (shelved) never saw the finish schedule, so these
    lines were never reliably generated; the proposal should still SAY what the
    schedule carries that the bidder is not bidding.

    Appends only lines not already present (case-insensitive), and runs BEFORE
    decisions project — the exclusions editor saves the whole list, so an estimator's
    edited list replaces this on every reparse and a line the estimator deleted stays deleted.
    Returns the lines appended."""
    by_trade: dict[str, list[str]] = {}
    for row in getattr(model, "finish_schedule", []) or []:
        if not (row.tag or "").strip():
            continue
        if trade.row_scope(row) != trade.SCOPE_OTHER_TRADE:
            continue
        label = trade.row_trade(row) or "not Division 9 flooring"
        tags = by_trade.setdefault(label, [])
        if row.tag not in tags:
            tags.append(row.tag)

    existing = {e.strip().lower() for e in (model.exclusions or [])}
    added: list[str] = []
    for label in sorted(by_trade):
        tags = sorted(by_trade[label])
        listed = ", ".join(tags[:8]) + (f" +{len(tags) - 8} more" if len(tags) > 8 else "")
        line = f"{listed} — {label}, by others"
        if line.strip().lower() not in existing:
            model.exclusions.append(line)
            added.append(line)
    return added
