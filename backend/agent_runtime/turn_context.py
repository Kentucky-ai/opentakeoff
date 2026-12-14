"""The takeoff state every chat turn starts from: live conditions, sheets and floor-model jobs, compact.

Audit 2026-10-17 (docs/plans/2026-10-17-agent-chat-information-audit.md, M1/H8/H9): the project block named parsed
finish tags, risks and compliance previews, but not the canvas conditions (their IDs), the sheets and whether their
scale is confirmed, what is already accepted or pending, or which sheets the floor model has run on. The agent spent
4-6 of its 24 tool calls per turn rediscovering them, and get_annotations' summary sampled conditions away on ordinary
projects. This block is built from the saved canvas annotations and the cached plan index (no model call, no paid
read), bounded, and refreshed whenever the project block is.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import store

MAX_CONDITIONS = 40
MAX_SHEETS = 60
_AREA = {"floor_area", "surface_area", "area", "wall_area", "ceiling_area"}
_LINEAR = {"linear", "base", "transition", "wall_linear", "perimeter"}
_INDEX_CACHE: dict = {}
_INDEX_TTL_S = 300.0


def shape_breakdown(shapes: list, conditions: list) -> dict:
    """Counts describe the filtered saved shapes, never inferred rooms or new scope."""
    from collections import Counter
    trades = {c.get("id"): c.get("trade") or "unspecified" for c in conditions}
    return {"by_role": dict(Counter(s.get("measure_role") or "unspecified" for s in shapes)),
            "by_trade": dict(Counter(trades.get(s.get("condition_id"), "unspecified") for s in shapes))}


def package_view(project_id: str, conditions: list) -> tuple[dict, str]:
    """({work package id: label}, a note) for the conditions' packages. The canvas's condition panel lists only the
    active package's conditions; the agent sees them all (audit 2026-10-27, A7: with General active the person saw "no
    conditions" while CPT-1 sat under Flooring). The note names where the rest are booked, so the agent says which
    package holds them instead of "no conditions" or "untagged". ({}, "") without packages or when all are active."""
    try:
        import project_scope
        context = project_scope.projection(store.get_project(project_id) or {})
    except Exception:  # noqa: BLE001 - no labels: the ids still show
        return {}, ""
    if context.get("legacy_defaults"):
        return {}, ""
    labels = {p["id"]: p.get("label") or p["id"] for p in context.get("work_packages") or []}
    active = context.get("active_work_package_id") or ""
    elsewhere: dict = {}
    for c in conditions:
        pkg = c.get("work_package_id") if isinstance(c, dict) else None
        if pkg and pkg != active:
            elsewhere[labels.get(pkg, pkg)] = elsewhere.get(labels.get(pkg, pkg), 0) + 1
    if not elsewhere:
        return labels, ""
    return labels, (f"The canvas's condition panel shows only the active package ({labels.get(active, active or 'none')}): "
                    + ", ".join(f"{n} condition(s) under {k}" for k, n in elsewhere.items())
                    + " are booked to other packages and hidden there, not missing. When the person sees no conditions, "
                    "say which package holds them (switch the canvas to it); never call them absent or untagged.")


def _num(value) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def _qty(shapes: list[dict]) -> str:
    """'1,234 SF (5)' / '310 LF (4)' / '12 EA' for a set of shapes; mixed roles list each."""
    if not shapes:
        return "-"
    sf = lf = 0.0
    n_area = n_lin = n_cnt = n_other = 0
    for s in shapes:
        role = str(s.get("measure_role") or "")
        c = s.get("computed") if isinstance(s.get("computed"), dict) else {}
        if role in _AREA or (not role and c.get("area_sf")):
            sf += _num(c.get("area_sf"))
            n_area += 1
        elif role in _LINEAR or c.get("length_ft"):
            lf += _num(c.get("length_ft") or c.get("perimeter_lf"))
            n_lin += 1
        elif role == "count":
            n_cnt += 1
        else:
            n_other += 1
    parts = []
    if n_area:
        parts.append(f"{sf:,.0f} SF ({n_area})")
    if n_lin:
        parts.append(f"{lf:,.0f} LF ({n_lin})")
    if n_cnt:
        parts.append(f"{n_cnt} EA")
    if n_other:
        parts.append(f"{n_other} other")
    return " + ".join(parts)


def _calibration(sheet: dict) -> str:
    from agent_runtime.calibration import context
    if not sheet.get("units_per_px") and not sheet.get("calibration_regions") and not sheet.get("calibration_axes"):
        return "none"
    c = context(sheet)
    support = c.get("support")
    if support == "contained_regions":
        return "regions"
    if support == "orthogonal_axes":
        return "axes"
    if support == "unsupported_regions_or_axes":
        return "unsupported"
    return {"confirmed": "confirmed", "unconfirmed": "UNCONFIRMED", "legacy_unrecorded": "set"}.get(c.get("confirmation"), "set")


def _index_sheets(project_id: str) -> dict:
    """sheet_id -> {sheet_no, title, scale} from the cached plan index (never builds or reads pages anew)."""
    import plan_index
    project_dir = store.PROJECTS_DIR / project_id
    try:
        # the record's file too: its resolved sheet identities label the rows (plan_index._resolved_identities), so a
        # rebuilt record relabels them at once
        stamp = tuple(p.stat().st_mtime_ns if p.exists() else 0
                      for p in (plan_index._state_path(project_dir), plan_index._graph_path(project_dir),
                                project_dir / "index" / "record.json.gz"))
    except (OSError, ValueError):
        return {}
    hit = _INDEX_CACHE.get(project_id)
    if hit and hit[0] == stamp and time.monotonic() - hit[1] < _INDEX_TTL_S:
        return hit[2]
    try:
        summary = plan_index.summary(project_id)
    except Exception:  # noqa: BLE001 - context is advisory; a failed read leaves the roster without titles
        return {}
    rows = {}
    for s in summary.get("sheets") or []:
        scale = s.get("scale")
        label = scale.get("label") if isinstance(scale, dict) else scale if isinstance(scale, str) else ""
        multi = isinstance(scale, dict) and scale.get("multi")
        rows[s["sheet_id"]] = {"no": str(s.get("sheet_no") or ""), "title": str(s.get("title") or ""),
                               "scale": (str(label or "") + (" (+others)" if multi else ""))[:40],
                               "text": bool(s.get("has_text")), "state": summary.get("state")}
    _INDEX_CACHE[project_id] = (stamp, time.monotonic(), rows)
    if len(_INDEX_CACHE) > 64:
        _INDEX_CACHE.pop(next(iter(_INDEX_CACHE)))
    return rows


def _floor_jobs(ann: dict) -> dict:
    """sheet_id -> the newest floor-model job's state as recorded on this workspace (no remote call)."""
    import floor_model
    jobs = {}
    for job_id, rec in (ann.get(floor_model.JOBS_KEY) or {}).items():
        if not isinstance(rec, dict) or not rec.get("sheet_id"):
            continue
        old = jobs.get(rec["sheet_id"])
        if old and old[1].get("created", 0) >= rec.get("created", 0):
            continue
        jobs[rec["sheet_id"]] = (job_id, rec)
    out = {}
    for sheet_id, (job_id, rec) in jobs.items():
        pub = rec.get("published") or {}
        if pub:
            n = pub.get("candidate_count")
            out[sheet_id] = f"done {n} rooms (job {job_id})" if n is not None else f"done (job {job_id})"
        else:
            mins = max(0, int((time.time() - float(rec.get("created") or time.time())) / 60))
            out[sheet_id] = f"started {mins} min ago (job {job_id}): floor_model_status"
    return out


def _cell(value, width: int) -> str:
    return str(value or "").replace("|", "/").replace("\n", " ")[:width]


MAX_QTY_SHEETS = 12


def _sheet_rows(conditions: list, shapes: list, sheet_id: str, reviewed) -> list[str]:
    on = [x for x in shapes if x.get("sheet_id") == sheet_id]
    rows = []
    for c in conditions:
        mine = [x for x in on if x.get("condition_id") == c.get("id")]
        if mine:
            tag = c.get("finish_tag") or c.get("tag") or c.get("name") or c.get("id")
            rows.append(f"{_cell(tag, 40)} {_qty([x for x in mine if reviewed(x)])} / {_qty([x for x in mine if not reviewed(x)])}")
    loose = [x for x in on if not x.get("condition_id")]
    if loose:
        rows.append(f"no condition {_qty(loose)}")
    return rows or ["nothing measured"]


def sheet_quantities(project_id: str, sheet_id: str) -> str:
    """One sheet's canvas quantities per condition, accepted / pending, from the saved annotations (no model call)."""
    from main import _read_annotations
    try:
        ann = _read_annotations(project_id) or {}
    except Exception:  # noqa: BLE001
        return "(the canvas could not be read; use get_annotations)"
    shapes = [s for s in ann.get("shapes") or [] if isinstance(s, dict)]
    conditions = [c for c in ann.get("conditions") or [] if isinstance(c, dict)]
    rows = _sheet_rows(conditions, shapes, sheet_id, lambda s: (s.get("origin") or {}).get("reviewed") is not False)
    return "\n".join("- " + row for row in rows)


def takeoff_state(project_id: str, model=None) -> str:
    from main import _read_annotations
    try:
        ann = _read_annotations(project_id) or {}
    except Exception:  # noqa: BLE001 - no canvas yet / unreadable: the agent reads get_annotations itself
        return "\n# TAKEOFF STATE\nThe takeoff canvas could not be read for this summary; use get_annotations."
    conditions = [c for c in ann.get("conditions") or [] if isinstance(c, dict)]
    sheets = [s for s in ann.get("sheets") or [] if isinstance(s, dict) and s.get("sheet_id")]
    shapes = [s for s in ann.get("shapes") or [] if isinstance(s, dict)]

    def reviewed(s):
        return (s.get("origin") or {}).get("reviewed") is not False

    lines = ["", "# TAKEOFF STATE (live canvas at the start of this turn: current IDs; pending = awaiting the person's Accept)",
             "Shape counts are not room counts. Cross-sheet scope is unverified: different sheets may show the same floor. "
             "Do not describe pending shapes on another sheet as additional scope without reconciling the drawings."]
    if conditions:
        labels, hidden = package_view(project_id, conditions)
        lines.append("Conditions (id|tag|trade/type|measure|package|accepted|pending):")
        if hidden:
            lines.append(hidden)
        for c in conditions[:MAX_CONDITIONS]:
            mine = [s for s in shapes if s.get("condition_id") == c.get("id")]
            kind = c.get("trade") or (f"flooring:{c['flooring_type']}" if c.get("flooring_type") else "flooring")
            pkg = c.get("work_package_id") or ""
            lines.append("|".join((_cell(c.get("id"), 64), _cell(c.get("finish_tag") or c.get("tag"), 40), _cell(kind, 40),
                                   _cell(c.get("measure_kind") or "area", 12),
                                   _cell((f"{pkg} ({labels[pkg]})" if labels.get(pkg) and labels[pkg] != pkg else pkg) or "-", 60),
                                   _qty([s for s in mine if reviewed(s)]), _qty([s for s in mine if not reviewed(s)]))))
            height = (c.get("params") or {}).get("height_ft")
            if height is not None:
                meta = (c.get("parameter_metadata") or {}).get("height_ft") or {}
                refs = "; ".join(str(r.get("ref") or "") for r in meta.get("source_refs") or [])
                lines.append(f"  height_ft={height}; input state={_cell(meta.get('state') or 'unrecorded', 20)}; "
                             f"basis={_cell(refs or 'not recorded', 200)}")
        if len(conditions) > MAX_CONDITIONS:
            lines.append(f"...{len(conditions) - MAX_CONDITIONS} more conditions: get_annotations summary:true with condition filters.")
    else:
        lines.append("Conditions: none on the canvas yet (add_condition creates one per finish tag).")
    index = _index_sheets(project_id)
    jobs = _floor_jobs(ann)
    if sheets:
        lines.append("Canvas sheets (sheet_id|no|title|printed scale|canvas scale|accepted|pending|floor model):")
        for s in sheets[:MAX_SHEETS]:
            sid = s["sheet_id"]
            info = index.get(sid) or {}
            on = [x for x in shapes if x.get("sheet_id") == sid]
            lines.append("|".join((_cell(sid, 120), _cell(info.get("no") or s.get("label"), 20), _cell(info.get("title"), 50),
                                   _cell(info.get("scale") or "-", 40), _calibration(s),
                                   str(sum(reviewed(x) for x in on)), str(sum(not reviewed(x) for x in on)),
                                   _cell(jobs.get(sid) or "-", 80))))
            if on:
                lines.append("  shape counts: " + json.dumps(shape_breakdown(on, conditions), sort_keys=True))
        if len(sheets) > MAX_SHEETS:
            lines.append(f"...{len(sheets) - MAX_SHEETS} more canvas sheets: get_annotations summary:true.")
        lines.append("Canvas scale: confirmed = usable for measured proposals; UNCONFIRMED/none = set_scale with "
                     "confirm:true ONLY to the scale printed on that sheet (the printed scale column), else ask the person "
                     "to confirm it; never confirm a guess; counts need no scale. A printed scale is not a canvas "
                     "calibration until set. Whenever you report a scale, say where it came from and who confirmed it "
                     "(e.g. 1/4\" = 1'-0\", printed on A101, confirmed by the Assistant).")
    else:
        lines.append("Canvas sheets: none opened on the canvas yet; a sheet must be opened there before candidates or proposals.")
    off_canvas = [sid for sid in index if sid not in {s["sheet_id"] for s in sheets}]
    if off_canvas:
        sample = ", ".join(f"{sid} ({index[sid]['no']})" if index[sid].get("no") else sid for sid in off_canvas[:12])
        lines.append(f"Indexed sheets not on the canvas ({len(off_canvas)}): {sample}"
                     + (" …name_sheets for the rest" if len(off_canvas) > 12 else ""))
    on_canvas = [s for s in sheets[:MAX_SHEETS] if any(x.get("sheet_id") == s["sheet_id"] for x in shapes)]
    if on_canvas:
        # per sheet and condition, so "what's the area of these floors" is answered here with no tool call (2026-10-25)
        lines.append("Quantities per canvas sheet (sheet_id: condition tag accepted / pending):")
        for s in on_canvas[:MAX_QTY_SHEETS]:
            lines.append(f"{_cell(s['sheet_id'], 120)}: " + "; ".join(_sheet_rows(conditions, shapes, s["sheet_id"], reviewed)))
    pending = sum(not reviewed(s) for s in shapes)
    counts = [f"pending proposals {pending}"]
    if model is not None:
        open_rfis = sum(1 for r in getattr(model, "rfis", []) or [] if str(getattr(getattr(r, "status", ""), "value", getattr(r, "status", ""))).lower() not in ("resolved", "closed"))
        counts.append(f"RFIs {len(getattr(model, 'rfis', []) or [])} ({open_rfis} open)")
        counts.append(f"risks {len(getattr(model, 'risks', []) or [])}")
    lines.append("Counts: " + ", ".join(counts) + ".")
    return "\n".join(lines)
