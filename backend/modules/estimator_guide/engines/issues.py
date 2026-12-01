"""Issue Desk — derive a unified, per-sheet "issue" read-model from the worksheet.

The estimator guide surfaces problems across four lists on the model — `rfis`,
`flags`, `compliance`, `risks`. The Issue Desk presents them as ONE shape, grouped
by the plan sheet they came from, with a live status the estimator can resolve /
dismiss / correct inline. This module is pure derivation over `model.json` — it
adds no new storage. Estimator-applied status/notes/text edits live in the
`model.issue_desk` overlay (keyed by issue id) and are merged here on read.

Quantities/dollars never appear here — issues are text + provenance only.
"""
from __future__ import annotations

from typing import Any

from modules.estimator_guide.model import (
    ComplianceResult,
    RFIStatus,
    Severity,
    WorksheetModel,
)

# kind constants
KIND_RFI = "rfi"
KIND_SPEC_GAP = "spec_gap"
KIND_CODE = "code"
KIND_RISK = "risk"
KIND_FLAG = "flag"

UNASSIGNED = "Unassigned"


def _scope_sheet_map(model: WorksheetModel) -> dict[str, tuple[str, int | None]]:
    """scope_item id -> (source_sheet, source_page). The basis for grouping every
    issue under the sheet it traces to."""
    return {
        s.id: (s.source_sheet or "", s.source_page)
        for s in model.scope_items
    }


def _sheet_from_scope_ids(
    ids: list[str], smap: dict[str, tuple[str, int | None]]
) -> tuple[str, int | None]:
    """First scope ref that carries a real sheet wins; else Unassigned."""
    for sid in ids or []:
        sheet, page = smap.get(sid, ("", None))
        if sheet:
            return sheet, page
    return UNASSIGNED, None


# RFI lifecycle -> Issue Desk status (overlay can still override, e.g. dismissed)
_RFI_STATUS = {
    RFIStatus.open: "open",
    RFIStatus.partial: "in_review",
    RFIStatus.resolved: "resolved",
}
# Risk severity -> issue priority
_RISK_PRIORITY = {
    Severity.critical: "blocking",
    Severity.high: "high",
    Severity.medium: "high",
    Severity.low: "nice_to_have",
}


def _apply_overlay(issue: dict[str, Any], overlay: dict[str, Any] | None) -> dict[str, Any]:
    """Merge the estimator's stored status/notes/text edits onto a derived issue."""
    if not overlay:
        issue["notes"] = []
        return issue
    if overlay.get("status"):
        issue["status"] = overlay["status"]          # dismiss / in_review / etc.
    if overlay.get("text_override"):
        issue["text"] = overlay["text_override"]
        issue["original_text"] = issue.get("text_original", issue["text"])
    issue["notes"] = list(overlay.get("notes", []) or [])
    return issue


def derive_issues(model: WorksheetModel) -> list[dict[str, Any]]:
    """Build the flat list of issues from rfis + flags + compliance + risks."""
    smap = _scope_sheet_map(model)
    overlay = model.issue_desk or {}
    out: list[dict[str, Any]] = []

    # ── RFIs (and spec-gaps, which are RFIs with source=missing_spec) ──────────
    for r in model.rfis:
        sheet, page = _sheet_from_scope_ids((r.relates_to or {}).get("scope_items", []), smap)
        kind = KIND_SPEC_GAP if r.source == "missing_spec" else KIND_RFI
        text = r.title or r.rationale
        issue = {
            "id": r.id,
            "kind": kind,
            "sheet": sheet,
            "page": page,
            "text": text,
            "text_original": text,
            "indicators": [r.source] if r.source else [],
            "priority": getattr(r.priority, "value", str(r.priority)),
            "status": _RFI_STATUS.get(r.status, "open"),
            "relates_to": r.relates_to or {},
        }
        out.append(_apply_overlay(issue, overlay.get(r.id)))

    # ── Compliance findings (ASTM / IBC / warrantability / substitution) ──────
    for c in model.compliance:
        sheet, page = _sheet_from_scope_ids([c.scope_item], smap)
        base_status = "resolved" if c.result == ComplianceResult.pass_ else "open"
        text = c.detail or c.check
        issue = {
            "id": c.id,
            "kind": KIND_CODE,
            "sheet": sheet,
            "page": page,
            "text": text,
            "text_original": text,
            "indicators": list(c.standard_refs or []),
            "priority": "blocking" if c.blocks_warranty else "high",
            "status": base_status,
            "relates_to": {"scope_items": [c.scope_item] if c.scope_item else []},
        }
        out.append(_apply_overlay(issue, overlay.get(c.id)))

    # ── Risks ─────────────────────────────────────────────────────────────────
    for rk in model.risks:
        sheet, page = _sheet_from_scope_ids(rk.affects_scope, smap)
        text = rk.title or rk.detail
        issue = {
            "id": rk.id,
            "kind": KIND_RISK,
            "sheet": sheet,
            "page": page,
            "text": text,
            "text_original": text,
            "indicators": list(rk.affects_standards or []),
            "priority": _RISK_PRIORITY.get(rk.severity, "high"),
            "status": "open",
            "relates_to": {"scope_items": list(rk.affects_scope or [])},
        }
        out.append(_apply_overlay(issue, overlay.get(rk.id)))

    # ── Flags (always-surfaced out-of-bounds conditions) ──────────────────────
    for fl in model.flags:
        # flags carry free-text refs; try to resolve any that match a scope id
        sheet, page = _sheet_from_scope_ids(fl.refs, smap)
        text = " — ".join(p for p in (fl.condition, fl.why_out_of_bounds) if p) or fl.condition
        issue = {
            "id": fl.id,
            "kind": KIND_FLAG,
            "sheet": sheet,
            "page": page,
            "text": text,
            "text_original": text,
            "indicators": list(fl.refs or []),
            "priority": "high",
            "status": "open" if fl.status == "needs_review" else fl.status,
            "relates_to": {},
        }
        out.append(_apply_overlay(issue, overlay.get(fl.id)))

    return out


# statuses that drop an issue into the collapsed "cleared" footer
CLEARED = {"resolved", "dismissed"}


def group_by_sheet(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group issues by sheet (Unassigned last), each sheet sorted open-first then
    by page. Returns [{sheet, open_count, cleared_count, issues:[...]}]."""
    by_sheet: dict[str, list[dict[str, Any]]] = {}
    for iss in issues:
        by_sheet.setdefault(iss["sheet"] or UNASSIGNED, []).append(iss)

    def _sheet_key(name: str) -> tuple[int, str]:
        return (1, name) if name == UNASSIGNED else (0, name)

    groups = []
    for sheet in sorted(by_sheet, key=_sheet_key):
        items = sorted(
            by_sheet[sheet],
            key=lambda i: (i["status"] in CLEARED, i.get("page") or 0),
        )
        groups.append({
            "sheet": sheet,
            "open_count": sum(1 for i in items if i["status"] not in CLEARED),
            "cleared_count": sum(1 for i in items if i["status"] in CLEARED),
            "issues": items,
        })
    return groups
