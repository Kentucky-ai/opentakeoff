"""Client-document readiness: the ONE rule set every client-facing output and the Send step run (UI rewrite
2026-10-30, audit #5, #6, #7, #38, #75).

Before this, the proposal export asked a native ``window.confirm`` with at most six stale lines, the bid summary,
bid sheet, estimate workbook and accounting exports asked nothing, Send to the GC asked nothing (UI or server), and the
proposal printed its own QA notes ("this document is NOT a real bid") where the GC reads them. Now:

* ``evaluate`` (pure) and ``for_project`` (loads the project) return one graded list of open items — each with a
  severity, a plain sentence, and where it is fixed (``fix``: a project tab, an anchor, or a page).
* ``block`` items mean no client document: an export becomes a watermarked, explicitly named Internal draft
  (proposal_export.with_gate), and Send refuses unless an admin types a reason, which is logged (outbound_docs.send).
* ``warn`` items are shown before every export and send; the estimator decides.
* ``header_gaps`` lists the proposal header fields that would print "—", with what the plans state for each (a
  read-only preview; filling them is a separate, explicit click).

Blocks: placeholder prices, unpriced lines, measured work included at $0, unresolved responsibility, AI suggestions
nobody kept or dismissed, a takeoff not sent to the estimate, nothing in scope, a broken bid seal, an unreadable cost
library. The frontend reads this through GET /api/projects/{id}/client-readiness (bid_outputs_api.py) and interprets
it with lib/clientReadiness.js; nothing else re-derives these rules.
"""
from __future__ import annotations

import logging
import time

log = logging.getLogger(__name__)

# Every client-facing output, by key: what the readiness panel is opened for. Files for the estimator's team (the
# estimate spreadsheet, bid sheet, bid summary, budget, takeoff data, the marked set, CAD, purchase orders) are not
# client bids and are not gated here (W11 exports; frontend lib/clientReadiness.js CLIENT_DOCUMENTS).
CLIENT_DOCUMENTS = {
    "proposal": "Proposal",
    "send": "Send to the GC",
}

# readiness.compute checks the proposal context reports more precisely (and at client-document severity); the
# pricing stub is a warning on the estimate but a block on a client document.
_SUPERSEDED = {"pricing_stub", "unpriced", "bid_seal", "price_tbd", "quantities", "quantity_formulas"}
_READINESS_FIX = {"scope": "scope", "takeoff_committed": "canvas", "margin": "estimate", "partial": "rfis",
                  "specification_review": "docs", "gc_contact": "bid", "rfis_open": "rfis",
                  "double_counts": "overlaps", "qa_review": "qa", "labor_unpriced": "estimate"}
HEADER_FIELDS = (   # what the proposal header prints, and the label the Bid tab gives it
    ("gc", "General contractor", False),
    ("gc_email", "GC email", False),
    ("address", "Jobsite address", True),
    ("architect", "Architect", True),
    ("building_owner", "Building owner", True),
    ("plan_date", "Date of the plans", True),
)
OVERRIDE_MIN_CHARS = 12


def _fix(key: str) -> dict:
    import proposal_export
    return dict(proposal_export.FIX[key])


def pending_suggestions(ann: dict | None) -> dict:
    """AI results nobody has kept or dismissed: shapes and build-up rows with origin.reviewed === False exactly (the
    same test as lib/suggestions.js isSuggestion and the canvas renderer)."""
    ann = ann or {}
    shapes = [s for s in (ann.get("shapes") or []) if isinstance(s, dict) and (s.get("origin") or {}).get("reviewed") is False]
    rows = 0
    for c in ann.get("conditions") or []:
        for r in (c.get("buildup") or []) if isinstance(c, dict) else []:
            if isinstance(r, dict) and (r.get("origin") or {}).get("reviewed") is False:
                rows += 1
    sheets = sorted({str(s.get("sheet_id") or "") for s in shapes} - {""})
    return {"shapes": len(shapes), "rows": rows, "sheets": sheets}


def header_gaps(record: dict | None, plans: dict | None = None) -> list[dict]:
    """Proposal header fields that are empty on the project, each with what the plans state for it (``from_plans``:
    value, sheet, line, and ``strong`` = a labeled read Fill from plans would write). Read-only."""
    record = record or {}
    found = (plans or {}).get("found") or {}
    out = []
    for field, label, fillable in HEADER_FIELDS:
        if str(record.get(field) or "").strip():
            continue
        row = {"field": field, "label": label, "fillable": fillable}
        hit = found.get(field) if fillable else None
        if hit and hit.get("value"):
            row["from_plans"] = {k: hit.get(k) for k in ("value", "sheet", "line", "strong")}
            if field == "plan_date":
                # as the proposal prints it, in the app's one date format ("May 16, 2025", not "05/16/2025")
                from proposal_export import date_text
                row["from_plans"]["value"] = date_text(hit["value"])
            # the proposal prints it from the plans (proposal_export.build_context) only from a sure read — so it is
            # not blank, but the estimator still sees where it came from; an unsure read is offered, never printed
            row["prints_from_plans"] = bool(hit.get("strong"))
        out.append(row)
    return out


def _pl(n, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def voided_notes(record: dict | None, ann: dict | None) -> list[dict]:
    """Takeoff held on voided sheets: excluded from the quantities and the bid on purpose (a note, never a problem)."""
    import voided
    vm = voided.voided_map(record)
    held = voided.held((ann or {}).get("shapes") or [], vm) if vm else {}
    n = sum(held.values())
    if not n:
        return []
    return [{"key": "voided_excluded", "severity": "note", "label": "Items on voided sheets, not counted",
             "detail": f"{_pl(n, 'takeoff item')} on {_pl(len(held), 'voided sheet')} is excluded from the quantities and the bid. "
                       "It stays on the sheet; un-void the sheet to count it again.", "sheets": sorted(held), "count": n}]


def addenda_items(record: dict | None, ann: dict | None) -> list[tuple[str, str, str]]:
    """What an addendum left open. A bid can acknowledge an addendum whose pages were never paired, or still price a
    sheet the revision replaced (acknowledgement itself is addenda_ack.gate_items):
      * ``addenda_unpaired``: recorded pages nobody paired (or marked new / unlinked) yet;
      * ``takeoff_on_superseded``: takeoff that still counts on a sheet a later one replaced (the carry moves what the
        changes do not touch; what stays is the estimator's call, and the sheet banner says so)."""
    import addenda
    out: list[tuple[str, str, str]] = []
    recs = addenda.records(record or {})
    if not recs:
        return out
    open_pages: dict[str, int] = {}
    for a in recs:
        n = sum(1 for r in a.get("pages") or [] if (r.get("status") or "unread") in ("unread", "suggested", "ambiguous"))
        if n:
            open_pages[a.get("label") or a.get("id")] = n
    if open_pages:
        out.append(("addenda_unpaired", "Addendum pages not paired",
                    "; ".join(f"{label}: {_pl(n, 'page')}" for label, n in open_pages.items())
                    + " not yet paired with the sheet they revise (or marked new). Until they are, the proposal lists the addendum as "
                      "acknowledged while the takeoff may still follow the earlier sheet."))
    import voided
    vm = voided.voided_map(record)
    lin = addenda.lineage(record or {})
    labels = {a.get("id"): a.get("label") or a.get("id") for a in recs}
    gone = {str(k).removesuffix("#1"): v for k, v in lin.items() if v.get("superseded_by") and str(k).removesuffix("#1") not in vm}
    held: dict[str, int] = {}
    for sh in (ann or {}).get("shapes") or []:
        if not isinstance(sh, dict) or (sh.get("origin") or {}).get("reviewed") is False or not sh.get("verts_norm"):
            continue
        k = str(sh.get("sheet_id") or "").removesuffix("#1")
        if k in gone:
            held[k] = held.get(k, 0) + 1
    if held:
        def where(k: str) -> str:
            name, _, pg = k.partition("#")
            return gone[k].get("sheet_no") or f"{name} p.{pg or 1}"
        names = ", ".join(f"{where(k)} ({_pl(n, 'takeoff')}, replaced in {labels.get(gone[k].get('superseded_in')) or 'an addendum'})"
                          for k, n in sorted(held.items()))
        out.append(("takeoff_on_superseded", "Takeoff on replaced sheets",
                    f"Still counting on sheets an addendum replaced: {names}. Carry it onto the new sheet, or delete it if the work is gone."))
    return out


def evaluate(*, readiness: dict | None, ctx: dict | None, ann: dict | None = None, review: dict | None = None,
             record: dict | None = None, plans: dict | None = None) -> dict:
    """The graded open items for a client document. Pure: every input is passed in.

    readiness: readiness.compute(...); ctx: proposal_export.build_context(...) (None when there is no estimate yet);
    ann: the canvas annotations; review: {"stale": bool, "open_findings": int} of the latest AI estimate review."""
    items: list[dict] = []

    def add(key, severity, label, detail, fix, **extra):
        items.append({"key": key, "severity": severity, "label": label, "detail": detail, "fix": _fix(fix), **extra})

    if ctx is None:
        add("estimate", "block", "Estimate", "There is no estimate yet: measure the work and build the estimate first.",
            "estimate")
    for c in (readiness or {}).get("checks") or []:
        if c["key"] in _SUPERSEDED or c["status"] == "ok":
            continue
        add(c["key"], "block" if c["status"] == "block" else "warn", c["label"], c["detail"],
            _READINESS_FIX.get(c["key"], "estimate"), **{k: c[k] for k in ("action", "count", "lines", "hours", "choose") if k in c})
    for i in (ctx or {}).get("issues") or []:
        items.append({**i, "fix": dict(i.get("fix") or _fix("estimate"))})
    sug = pending_suggestions(ann)
    if sug["shapes"] or sug["rows"]:
        parts = [_pl(sug["shapes"], "shape") if sug["shapes"] else "", _pl(sug["rows"], "material row") if sug["rows"] else ""]
        where = f" on {_pl(len(sug['sheets']), 'sheet')}" if sug["sheets"] else ""
        add("pending_suggestions", "block", "Suggestions not reviewed",
            " and ".join(p for p in parts if p) + where + " suggested by OpenTakeoff are neither kept nor dismissed, so "
            "they are not in the price. Keep or dismiss them before a client document.", "canvas",
            count=sug["shapes"] + sug["rows"], sheets=sug["sheets"])
    for key, label, detail in addenda_items(record, ann):
        add(key, "warn", label, detail, "canvas")
    import addenda_ack   # research plan 0.2: an unacknowledged addendum blocks; a hole in the numbering warns
    for key, severity, label, detail in addenda_ack.gate_items(record):
        add(key, severity, label, detail, "bid")
    notes = voided_notes(record, ann)
    if review:
        if review.get("stale"):
            add("ai_review_stale", "warn", "AI review is out of date",
                "The estimate or its evidence changed after the last AI review.", "review")
        elif review.get("open_findings"):
            add("ai_review_open", "warn", "Review findings open",
                f"{_pl(review['open_findings'], 'finding')} from the AI review {'is' if review['open_findings'] == 1 else 'are'} still open.", "review")
    gaps = header_gaps(record, plans)
    blank = [g for g in gaps if not g.get("prints_from_plans")]
    if blank:
        add("header_fields", "warn", "Proposal header",
            f"{_pl(len(blank), 'header field')} would print blank: " + ", ".join(g["label"] for g in blank) + ".", "bid",
            fields=[g["field"] for g in blank])
    order = {"block": 0, "warn": 1}
    items.sort(key=lambda i: order.get(i["severity"], 2))
    blockers = [i for i in items if i["severity"] == "block"]
    warnings = [i for i in items if i["severity"] == "warn"]
    return {"level": "block" if blockers else "warn" if warnings else "ready",
            "client_ready": not blockers, "blockers": blockers, "warnings": warnings, "header_gaps": gaps,
            "suggestions": sug, "notes": notes, "documents": CLIENT_DOCUMENTS,
            # estimate lines left out of the bid as work by others (proposal_export: listed under Exclusions), with the
            # keys the readiness check's Put back sends
            "left_out": dict((ctx or {}).get("left_out") or {"keys": [], "items": []}), "override_min_chars": OVERRIDE_MIN_CHARS,
            "checked_at": time.time()}


def _review_status(project_id: str) -> dict | None:
    try:
        import estimating_workspace
        snap = estimating_workspace.snapshot(project_id)
        latest = (estimating_workspace.reviews(project_id, snap["revision"]) or [None])[0]
    except Exception:  # noqa: BLE001 - the review status is optional; the rest of the gate still applies
        return None
    if not latest:
        return None
    return {"stale": bool(latest.get("stale")),
            "open_findings": sum(1 for f in latest.get("findings") or [] if f.get("status") == "open")}


def context(project_id: str, *, record: dict | None = None, model=None):
    """(model, record, ctx) — the proposal context exactly as an export builds it; ctx None without an estimate."""
    import proposal_export
    import settings as settings_mod
    import store
    from modules.estimator_guide import pipeline
    record = record or store.get_project(project_id)
    model = model or pipeline.load_model(project_id)
    if record is None or model is None:
        return model, record, None
    return model, record, proposal_export.build_context(model, record, settings_mod.get_settings())


def for_project(project_id: str, *, record: dict | None = None, model=None, ctx=None, review: bool = True) -> dict:
    """The gate for one project as it stands. Reads only — never writes the project (audit #75)."""
    import main
    import store
    import title_block
    record = record or store.get_project(project_id)
    if record is None:
        from fastapi import HTTPException
        raise HTTPException(404, "project not found")
    if ctx is None:
        model, record, ctx = context(project_id, record=record, model=model)
    try:
        ready = main.project_readiness(project_id)
    except Exception:  # noqa: BLE001 - a readiness failure must not hide the proposal's own items
        log.warning("readiness failed for %s", project_id, exc_info=True)
        ready = None
    try:
        ann = main._read_annotations(project_id) or {}
    except Exception:  # noqa: BLE001
        ann = {}
    try:
        plans = title_block.from_plans(store.PROJECTS_DIR / project_id)
    except Exception:  # noqa: BLE001 - no index yet: the gaps list without a plans preview
        plans = None
    return evaluate(readiness=ready, ctx=ctx, ann=ann, review=_review_status(project_id) if review and ctx else None,
                    record=record, plans=plans)


def override_entry(gate: dict, *, reason: str, user: dict, purpose: str) -> dict:
    """Validate an admin's override of open blockers and return the log entry. Raises HTTPException when it is not
    allowed: only a company admin (precon_manager) overrides, and only with a typed reason."""
    from fastapi import HTTPException
    reason = " ".join(str(reason or "").split())
    if (user or {}).get("role") != "precon_manager":
        raise HTTPException(403, {"code": "override_not_allowed",
                                  "message": "Only a company admin can send with open items. Fix them, or ask an admin."})
    if len(reason) < OVERRIDE_MIN_CHARS:
        raise HTTPException(422, {"code": "override_reason",
                                  "message": f"Type why it goes out anyway (at least {OVERRIDE_MIN_CHARS} characters)."})
    return {"at": time.time(), "by": str((user or {}).get("name") or "")[:120], "reason": reason[:500],
            "purpose": purpose, "blockers": [b["key"] for b in gate.get("blockers") or []]}


def log_override(project_id: str, entry: dict) -> None:
    """Keep every override on the project record (newest last) and in the server log."""
    import store
    log.warning("readiness override on %s by %s: %s (%s)", project_id, entry.get("by"), entry.get("reason"),
                ", ".join(entry.get("blockers") or []))
    store.mutate_project(project_id, lambda r: r.update(
        readiness_overrides=(list(r.get("readiness_overrides") or []) + [entry])[-50:]))
