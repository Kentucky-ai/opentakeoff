"""The price impact of one addendum: a window on the estimate, its lines attributed by the sheets it delivered.

Design: /docs/research/REVISIONS_ADDENDA_RESEARCH.md §6 items 3.1-3.5 (the "Addendum ledger", D08 §6). Free: it reads
the project's own estimate, takeoff and addendum records; nothing here calls the Plan Indexer or Kentucky AI.

* Window. ``from`` is the estimate banked when the addendum was recorded (``estimate_baseline``, a ``rev_`` estimate
  snapshot), or, when the addendum recorded before it was marked priced, that addendum's priced snapshot — consecutive
  addenda CHAIN without overlap, so their deltas add up to the change since the first baseline. ``to`` is the
  addendum's own "After Addendum N" snapshot once the estimator marks it priced (the window is closed), else the live
  estimate ("open: still changing").
* Attribution. A changed line is ``this_addendum`` when the takeoff feeding it changed on a sheet the addendum delivered
  (or on the sheet one of its pages replaced); otherwise it is an "other change since recording" (unattributed bucket).
  Lines on bid alternates are listed apart and never enter the base totals.
* Money. ``delta_sell`` is the bid total's change over the window. ``delta_direct`` is the sum of the rows' cost deltas
  (rows add up to it), ``delta_markup`` the rest. The unattributed bucket carries its share of the sell change.
* Empty baseline. When nothing was priced when the addendum was recorded (no estimate, or a $0 estimate with no
  quantity) the view says so and shows totals, not a change (B22).
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import HTTPException

import addenda
import addenda_ack
import bid_freeze
import estimate_diff
import store
from modules.estimator_guide import pipeline

log = logging.getLogger(__name__)

EMPTY_BASELINE = {"empty": True, "name": "No estimate when recorded"}
MONEY_STATES = ("", "no_cost_impact", "pricing_requested", "directed_unpriced", "agreed")
CATEGORY_KEYS = ("labor", "material", "equipment", "sub", "other")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def seed_estimate_bytes(project_id: str) -> bytes | None:
    """The model bytes to bank as an addendum's baseline. A takeoff drawn by hand with no estimate yet is seeded from the
    canvas first (bid_freeze.load_or_seed, as every priced view does), so "before" is never empty by accident."""
    raw = pipeline.model_bytes(project_id)
    if raw is not None:
        return raw
    try:
        model = bid_freeze.load_or_seed(project_id)
    except Exception:   # noqa: BLE001 - a failed seed leaves the record with the empty baseline, never refuses it
        log.exception("seeding the estimate before an addendum failed for %s", project_id)
        return None
    return pipeline.model_bytes(project_id) if model is not None else None


# ── records in issue order ──────────────────────────────────────────────────────────────────────────────────────────

def _num(value) -> tuple:
    s = str(value or "")
    m = re.match(r"\s*(\d+)", s)
    return (int(m.group(1)) if m else 10 ** 6, s)


def ordered(project: dict) -> list[dict]:
    """Records by issue date, then number, then when they were recorded (a re-recorded Addendum 1 still comes first)."""
    recs = addenda.records(project)
    return sorted(recs, key=lambda a: (str(a.get("date") or a.get("created_at") or "")[:10], _num(a.get("number")),
                                       str(a.get("created_at") or "")))


def find(project: dict, addendum_id: str) -> dict:
    rec = next((a for a in addenda.records(project) if a.get("id") == addendum_id), None)
    if rec is None:
        raise HTTPException(404, "addendum not found")
    return rec


def _previous_priced(project: dict, rec: dict) -> dict | None:
    """The nearest earlier record (issue order) that was marked priced: this window starts where it closed."""
    seq = ordered(project)
    idx = next(i for i, a in enumerate(seq) if a.get("id") == rec.get("id"))
    for prev in reversed(seq[:idx]):
        if isinstance(prev.get("priced"), dict) and prev["priced"].get("snapshot_id"):
            return prev
    return None


def _previous_open(project: dict, rec: dict) -> dict | None:
    seq = ordered(project)
    idx = next(i for i, a in enumerate(seq) if a.get("id") == rec.get("id"))
    prev = seq[idx - 1] if idx else None
    if prev and (prev.get("estimate_baseline") or {}).get("id") and not (prev.get("priced") or {}).get("snapshot_id"):
        return prev
    return None


def window_for(project_id: str, rec: dict, project: dict | None = None) -> dict:
    """{from, to, closed, from_at, from_takeoff, to_takeoff, chained_from, empty}. ``from_at`` is when the window
    started: a bid frozen after it already includes this addendum (B01)."""
    project = project or store.get_project(project_id) or {}
    base = rec.get("estimate_baseline") or {}
    prev = _previous_priced(project, rec)
    priced = rec.get("priced") if isinstance(rec.get("priced"), dict) else {}
    out = {"from": None, "to": priced.get("snapshot_id") or "live", "closed": bool(priced.get("snapshot_id")),
           "from_at": None, "from_takeoff": (rec.get("baseline") or {}).get("id"),
           "to_takeoff": priced.get("takeoff_id"), "chained_from": None, "empty": False}
    if prev is not None and base.get("id") and _freeze_between(project_id, prev["priced"].get("at"), base.get("created_at") or rec.get("created_at")):
        prev = None   # a bid was frozen after the previous addendum was priced: it holds that gap; start at this one's own
        out["after_bid"] = True
    if prev is not None:
        out.update({"from": prev["priced"]["snapshot_id"], "from_at": prev["priced"].get("at"),
                    "from_takeoff": prev["priced"].get("takeoff_id") or out["from_takeoff"],
                    "chained_from": {"id": prev["id"], "label": prev.get("label")}})
    elif base.get("id"):
        out.update({"from": base["id"], "from_at": base.get("created_at") or rec.get("created_at")})
    else:
        out.update({"empty": True, "from_at": rec.get("created_at")})
    return out


def _freeze_between(project_id: str, start, end) -> bool:
    """Was a bid frozen (sent, repriced, awarded) between two instants?"""
    if not start or not end:
        return False
    folder = store.PROJECTS_DIR / project_id / "bids"
    for path in folder.glob("*.json") if folder.is_dir() else []:
        if not path.stem.isdigit():
            continue
        try:
            at = str(json.loads(path.read_text()).get("created_at") or "")
        except (OSError, ValueError):
            continue
        if str(start) < at <= str(end):
            return True
    return False


# ── takeoff → sheets, per scope item ────────────────────────────────────────────────────────────────────────────────

def _canon(sheet_id) -> str:
    return str(sheet_id or "").removesuffix("#1")


def _norm_tag(tag) -> str:
    return re.sub(r"[^a-z0-9]", "", str(tag or "").lower())


def _read_revision(project_id: str, rev_id: str | None) -> dict | None:
    if not rev_id or not re.fullmatch(r"rev_[a-f0-9]+_[a-f0-9]+", str(rev_id)):
        return None
    import main
    try:
        return main.get_canvas_revision(project_id, rev_id)
    except HTTPException:
        return None


def _shape_sig(shape: dict) -> str:
    comp = shape.get("computed") or {}
    return json.dumps([shape.get("id"), shape.get("condition_id"), shape.get("measure_role"), shape.get("height_ft"),
                       {k: round(float(v), 4) for k, v in comp.items() if isinstance(v, (int, float))}],
                      sort_keys=True, default=str)


def _counted(shape) -> bool:
    return isinstance(shape, dict) and (shape.get("origin") or {}).get("reviewed") is not False


def _scope_of(conditions: list[dict], models: list) -> dict[str, str]:
    """condition id → scope item id, by the same order the commit reconciles: the explicit link, then the tag."""
    by_tag: dict[str, str] = {}
    for m in models:
        for si in getattr(m, "scope_items", None) or []:
            by_tag.setdefault(_norm_tag(si.finish_tag), si.id)
    out = {}
    for c in conditions:
        if not isinstance(c, dict) or not c.get("id"):
            continue
        out[c["id"]] = c.get("scope_item_id") or by_tag.get(_norm_tag(c.get("finish_tag"))) or f"tag:{_norm_tag(c.get('finish_tag'))}"
    return out


def changed_sheets(before: dict, after: dict, models: list) -> dict[str, set[str]]:
    """scope item id → sheets whose counted takeoff for it differs between two takeoff payloads."""
    conds = {c.get("id"): c for c in (before.get("conditions") or []) + (after.get("conditions") or []) if isinstance(c, dict)}
    scope = _scope_of(list(conds.values()), models)

    def index(doc):
        out: dict[tuple, list[str]] = {}
        for sh in doc.get("shapes") or []:
            if not _counted(sh):
                continue
            key = (scope.get(sh.get("condition_id"), ""), _canon(sh.get("sheet_id")))
            out.setdefault(key, []).append(_shape_sig(sh))
        return {k: sorted(v) for k, v in out.items()}

    b, a = index(before), index(after)
    res: dict[str, set[str]] = {}
    for key in set(b) | set(a):
        if b.get(key) != a.get(key):
            res.setdefault(key[0], set()).add(key[1])
    return res


def addendum_sheets(rec: dict) -> tuple[set[str], set[str]]:
    """(the pages it delivered, the earlier pages they replaced)."""
    delivered = {_canon(r.get("sheet_id")) for r in rec.get("pages") or [] if r.get("sheet_id")}
    replaced = {_canon(r.get("revises")) for r in rec.get("pages") or [] if r.get("status") == addenda.LINKED and r.get("revises")}
    return delivered, replaced


def _sheet_label(sheet_id: str) -> str:
    name, _, page = str(sheet_id).partition("#")
    return f"{re.sub(r'(?i)\.pdf$', '', name)} p.{page or 1}"


def sheet_rows(project_id: str, project: dict, sheet_ids) -> dict[str, dict]:
    """sheet id → {sheet_id, sheet_number, rev, label}: the number the project reads for it (free reader / names people
    gave), the revision along its addendum chain, and the file page as a fallback label."""
    lin = addenda.lineage(project)
    rows = [{"sheet_id": s, "sheet_no": (lin.get(s) or lin.get(s + "#1") or {}).get("sheet_no")} for s in sheet_ids]
    try:
        import plan_index
        plan_index.name_rows(project_id, rows, keep_numbers=True)
    except Exception:   # noqa: BLE001 - labels only
        pass
    chain = {}
    for r in rows:          # the pages each one replaced, back to the bid set (a re-issue keeps its sheet's number)
        k, seen = r["sheet_id"], []
        while k and k not in seen:
            seen.append(k)
            k = (lin.get(k) or lin.get(k + "#1") or {}).get("revises")
        chain[r["sheet_id"]] = seen
    free = _free_numbers(project_id, project, [s for v in chain.values() for s in v])
    out = {}
    for r in rows:
        r["sheet_no"] = r.get("sheet_no") or next((free.get(_canon(k)) for k in chain[r["sheet_id"]] if free.get(_canon(k))), None)
        node = lin.get(r["sheet_id"]) or lin.get(r["sheet_id"] + "#1") or {}
        out[r["sheet_id"]] = {"sheet_id": r["sheet_id"], "sheet_number": r.get("sheet_no") or None,
                              "rev": node.get("rev") or 1, "addendum_id": node.get("addendum_id"),
                              "label": r.get("sheet_no") or _sheet_label(r["sheet_id"])}
    return out


def _free_numbers(project_id: str, project: dict, sheet_ids) -> dict[str, str]:
    """Sheet numbers the open-source reader already read for the sheet list (os_reading's cache; never reads here)."""
    want = {_canon(s) for s in sheet_ids}
    if not want:
        return {}
    out: dict[str, str] = {}
    try:
        import os_reading
        names = {w.split("#")[0] for w in want}
        for e in os_reading.files(project_id):
            if e.get("name") not in names:
                continue
            # the full read, else the light read the record and the upload made (sheet_identity): never reads here
            for p in os_reading.peek_file_pages(project_id, e["name"], e["sha256"]) or os_reading.file_overview(project_id, e, read=False) or []:
                key = _canon(p.get("key"))
                if key in want and p.get("sheet_number"):
                    out[key] = str(p["sheet_number"])
    except Exception:   # noqa: BLE001 - labels only
        return out
    return out


# ── the money view ──────────────────────────────────────────────────────────────────────────────────────────────────

def _category(row: dict) -> str:
    c = str(row.get("category") or "").lower()
    if c in ("labor", "material", "equipment"):
        return c
    if c in ("sub", "subcontract", "subcontractor"):
        return "sub"
    return "other"


def _r2(v) -> float:
    out = round(float(v or 0), 2)
    return 0.0 if out == 0 else out


def _baseline_empty(model, priced) -> bool:
    """A $0 estimate with no measured quantity: nothing was priced when the addendum arrived."""
    total = float(((priced or {}).get("totals") or {}).get("bid_total") or 0)
    if abs(total) >= 0.005:
        return False
    for si in getattr(model, "scope_items", None) or []:
        m = si.measure
        if any(float(getattr(m, f, 0) or 0) for f in ("area_sf", "perimeter_lf", "wall_sf", "count", "volume_cy")):
            return False
    return True


def _warnings(project_id: str, project: dict, rec: dict, win: dict, ann: dict) -> list[dict]:
    import bid_gate
    out: list[dict] = []
    delivered, replaced = addendum_sheets(rec)
    sug = bid_gate.pending_suggestions(ann)
    if sug["shapes"] or sug["rows"]:
        out.append({"code": "pending_suggestions", "count": sug["shapes"] + sug["rows"]})
    vm = {}
    try:
        import voided
        vm = voided.voided_map(project)
    except Exception:   # noqa: BLE001
        vm = {}
    on_replaced = sum(1 for sh in ann.get("shapes") or [] if _counted(sh) and sh.get("verts_norm")
                      and _canon(sh.get("sheet_id")) in replaced and _canon(sh.get("sheet_id")) not in vm)
    if on_replaced:
        out.append({"code": "takeoff_on_replaced", "count": on_replaced})
    if not win["closed"]:
        try:
            from canvas_fingerprint import condition_fingerprint
            shapes = [s for s in ann.get("shapes") or [] if isinstance(s, dict)]
            unsent = sorted({c.get("finish_tag") or "" for c in ann.get("conditions") or [] if isinstance(c, dict)
                             and c.get("committed_fp") and condition_fingerprint(c, shapes) != c.get("committed_fp")} - {""})
        except Exception:   # noqa: BLE001
            unsent = []
        if unsent:
            out.append({"code": "unsent_canvas", "count": len(unsent), "tags": unsent[:8],
                        "locked": pipeline.bid_is_locked(project)})
    prev = _previous_open(project, rec)
    if prev is not None and not win["chained_from"]:
        out.append({"code": "overlaps_previous", "label": prev.get("label")})
    return out


def money(project_id: str, addendum_id: str) -> dict:
    """GET /addenda/{aid}/money."""
    if not store.is_safe_id(project_id):
        raise HTTPException(404, "project not found")
    project = store.get_project(project_id)
    if project is None:
        raise HTTPException(404, "project not found")
    rec = find(project, addendum_id)
    win = window_for(project_id, rec, project)
    import main
    ann = main._read_annotations(project_id) if main._annotations_exist(project_id) else {}
    head = {"id": rec["id"], "label": rec.get("label"), "number": rec.get("number"), "kind": rec.get("kind"),
            "phase": addenda_ack.phase(rec), "money_state": rec.get("money_state") or "",
            "priced": rec.get("priced") or None, "ack": addenda_ack.state(project, rec)["ack"],
            "reprice_bid_number": rec.get("reprice_bid_number")}
    frozen = bid_freeze.latest(project_id)
    bid = {"number": frozen["number"], "created_at": frozen["created_at"], "total": frozen["priced"]["totals"]["bid_total"],
           "addendum_id": frozen.get("addendum_id")} if frozen else None
    import change_orders
    awarded = change_orders.awarded(project)
    includes = bool(frozen and win["from_at"] and str(frozen["created_at"]) > str(win["from_at"]))
    orders = []
    if awarded and frozen:
        try:
            orders = [{"id": co["id"], "status": co["status"], "total": co["totals"]["total"], "currency": co.get("currency")}
                      for co in change_orders.list_orders(project_id)
                      if (co.get("document") or {}).get("addendum_id") == rec["id"] and co["status"] != "void"]
        except HTTPException:
            orders = []
    base = {"addendum": head, "window": {k: win[k] for k in ("from", "to", "closed", "chained_from")},
            "change_orders": orders,
            "bid": bid, "awarded": awarded, "bid_includes_addendum": includes,
            "rounding": {"qty_decimals": estimate_diff.QTY_DECIMALS, "money": "cents"},
            "warnings": _warnings(project_id, project, rec, win, ann)}
    try:
        after_model, after_priced = estimate_diff.reference(project_id, win["to"])
    except HTTPException as e:
        if win["to"] == "live" and e.status_code == 404:
            return {**base, "empty": True, "reason": "no_estimate", **_empty_totals(None), "lines": [], "alternates": []}
        raise
    before = None
    if not win["empty"]:
        try:
            before = estimate_diff.reference(project_id, win["from"])
        except HTTPException as e:
            if e.status_code != 404:
                raise
            base["warnings"].append({"code": "baseline_missing"})
    if before is None or (not win["chained_from"] and _baseline_empty(*before)):
        return {**base, "empty": True, "reason": "empty_baseline", **_empty_totals(after_priced), "lines": [], "alternates": []}
    diff = estimate_diff.compare(before[0], after_model, before[1], after_priced)
    # which sheets each scope item's takeoff changed on, between the window's two takeoff states
    before_doc = (_read_revision(project_id, win["from_takeoff"]) or {}).get("payload") or {}
    after_doc = ((_read_revision(project_id, win["to_takeoff"]) or {}).get("payload") if win["to_takeoff"] else ann) or {}
    moved = changed_sheets(before_doc, after_doc, [before[0], after_model])
    delivered, replaced = addendum_sheets(rec)
    mine = delivered | replaced
    labels = sheet_rows(project_id, project, sorted({s for v in moved.values() for s in v}))
    rows, alts = [], []
    replaced_by = {}
    lin_all = addenda.lineage(project)
    for sid in labels:
        node = lin_all.get(sid) or lin_all.get(sid + "#1") or {}
        if node.get("superseded_by"):
            replaced_by[sid] = _canon(node["superseded_by"])
    bid_lines = _bid_lines(frozen) if frozen and not includes else {}
    for ln in diff["lines"]:
        where = sorted(moved.get(ln.get("scope_item_ref") or "", set()))
        # after the bid went out, a changed quantity is priced at the bid's unit price, as its change order is
        # (change_orders.create), so the screen and the change order show the same money
        bid_line = bid_lines.get(estimate_diff.baseline_key(ln)) or bid_lines.get(estimate_diff._key(ln)) or {}
        if bid_line.get("unit_price") is not None and ln["qty_delta"] is not None:
            ln = {**ln, "frozen_unit_price": bid_line["unit_price"],
                  "cost_delta": float(round(Decimal(str(ln["qty_delta"])) * Decimal(str(bid_line["unit_price"])), 2))}
        shown = [s for s in where if replaced_by.get(s) not in where]   # "A2.1 (rev 2)", not "A2.1, A2.1 (rev 2)"
        attributed = "this_addendum" if set(where) & mine else "other_sheets"
        row = {"item": ln["item"], "role": ln.get("role"), "unit": ln.get("unit"), "category": _category(ln),
               "cost_code": ln.get("cost_code") or "", "alternate": ln.get("alternate") or "",
               "before_qty": ln["before_qty"], "after_qty": ln["after_qty"], "qty_delta": ln["qty_delta"],
               "raw_before_qty": ln.get("raw_before_qty"), "raw_after_qty": ln.get("raw_after_qty"),
               "raw_qty_delta": ln.get("raw_qty_delta"),
               "unit_price_frozen": ln.get("frozen_unit_price"), "unit_price_after": ln.get("after_unit_price"),
               "delta_direct": None if ln["cost_delta"] is None else _r2(ln["cost_delta"]),
               "before_cost": ln.get("before_cost"), "after_cost": ln.get("after_cost"),
               "new_item": ln["new_item"], "removed": not ln["new_item"] and not ln["after_qty"],
               "scope_item_ref": ln.get("scope_item_ref"), "finish_tag": ln.get("finish_tag"),
               "sheets": [labels[s] for s in shown if s in labels], "attributed": attributed}
        (alts if row["alternate"] else rows).append(row)
    raw_direct = sum(r["delta_direct"] or 0 for r in rows)
    direct = _r2(raw_direct)
    by_cat = {k: _r2(sum(r["delta_direct"] or 0 for r in rows if r["category"] == k)) for k in CATEGORY_KEYS}
    before_sell = float(before[1]["totals"]["bid_total"])
    after_sell = float(after_priced["totals"]["bid_total"])
    delta_sell = _r2(after_sell - before_sell)
    other = [r for r in rows if r["attributed"] != "this_addendum"]
    mine_rows = [r for r in rows if r["attributed"] == "this_addendum"]
    raw_other = sum(r["delta_direct"] or 0 for r in other)
    other_direct = _r2(raw_other)
    mine_direct = _r2(raw_direct - raw_other)
    # the unattributed share sells at its own direct cost times the estimate's sell/direct ratio, unrounded until the
    # end (never a rounded net scaled); this addendum's share is the rest of the sell change, so the two add up to it
    factor = _sell_factor(after_priced)
    if factor is not None:
        other_sell = _r2(raw_other * factor)
    elif abs(raw_direct) >= 0.005:   # no direct cost after the window: split the sell change by direct cost
        other_sell = _r2((after_sell - before_sell) * raw_other / raw_direct)
    else:
        other_sell = delta_sell if not mine_rows else 0.0
    mine_sell = _r2(delta_sell - other_sell)
    mine_cat = {k: _r2(sum(r["delta_direct"] or 0 for r in mine_rows if r["category"] == k)) for k in CATEGORY_KEYS}
    alternates = _alternate_deltas(before[1], after_priced)
    phase = addenda_ack.phase(rec)
    if phase == "post_award" and any(abs(float(r["qty_delta"] or 0)) > 0 for r in mine_rows):
        base["warnings"].append({"code": "asi_notify"})
    if other:
        base["warnings"].append({"code": "unattributed", "count": len(other)})
    return {**base, "empty": False,
            "totals": {"before_sell": _r2(before_sell), "after_sell": _r2(after_sell), "delta_sell": delta_sell,
                       "delta_direct": direct, "delta_markup": _r2(delta_sell - direct), "by_category": by_cat,
                       "this_addendum": {"delta_direct": mine_direct, "delta_sell": mine_sell,
                                         "by_category": mine_cat, "lines": len(mine_rows)}},
            "lines": mine_rows + other, "alternates": alternates + [{"id": r["alternate"], "label": r["alternate"],
                                                                     "item": r["item"], "unit": r["unit"],
                                                                     "qty_delta": r["qty_delta"], "delta": r["delta_direct"]}
                                                                    for r in alts],
            "unattributed": {"count": len(other), "delta_direct": other_direct, "delta_sell": other_sell},
            "counts": {"lines": len(rows), "this_addendum": len(mine_rows), "unattributed": len(other),
                       "measures": diff["counts"]["measures"], "new_items": sum(1 for r in rows if r["new_item"]),
                       "removed_items": sum(1 for r in rows if r["removed"]),
                       "unpriced": sum(1 for r in rows if r["delta_direct"] is None)},
            "currency": after_priced.get("currency") or "USD"}


def _bid_lines(frozen: dict) -> dict:
    """The frozen bid's priced components by identity (the unit prices a change order bills at)."""
    try:
        from modules.estimator_guide.model import WorksheetModel
        return estimate_diff._group(frozen["priced"], WorksheetModel.model_validate(frozen["model"]))
    except Exception:   # noqa: BLE001 - an unreadable freeze leaves the window's own prices
        log.exception("reading the frozen bid's unit prices failed")
        return {}


def _sell_factor(priced: dict) -> float | None:
    """The estimate's sell per dollar of direct cost (bid total / direct cost of its base lines); None at $0 direct."""
    direct = sum(float(ln.get("extended") or 0) for ln in (priced or {}).get("lines") or []
                 if isinstance(ln, dict) and not ln.get("alternate"))
    if abs(direct) < 0.005:
        return None
    return float(((priced or {}).get("totals") or {}).get("bid_total") or 0) / direct


def _empty_totals(after_priced) -> dict:
    t = (after_priced or {}).get("totals") or {}
    return {"totals": {"before_sell": None, "after_sell": _r2(t.get("bid_total")) if t else None, "delta_sell": None,
                       "delta_direct": None, "delta_markup": None, "by_category": {}, "this_addendum": None},
            "unattributed": {"count": 0, "delta_direct": 0.0, "delta_sell": 0.0},
            "counts": {"lines": 0, "this_addendum": 0, "unattributed": 0, "measures": 0, "new_items": 0,
                       "removed_items": 0, "unpriced": 0},
            "currency": (after_priced or {}).get("currency") or "USD"}


def _alternate_deltas(before_priced: dict, after_priced: dict) -> list[dict]:
    def by_id(priced):
        out = {}
        for a in (priced or {}).get("alternates") or []:
            if isinstance(a, dict):
                key = a.get("id") or a.get("label")
                amount = a.get("delta", a.get("amount", a.get("total")))
                out[key] = {"label": a.get("label") or key, "amount": amount}
        return out
    b, a = by_id(before_priced), by_id(after_priced)
    out = []
    for key in sorted(set(b) | set(a), key=str):
        x, y = (b.get(key) or {}).get("amount"), (a.get(key) or {}).get("amount")
        if x == y:
            continue
        out.append({"id": key, "label": (a.get(key) or b.get(key))["label"], "before": x, "after": y,
                    "delta": None if x is None and y is None else _r2((y or 0) - (x or 0))})
    return out


# ── actions ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _mutate_record(project_id: str, addendum_id: str, fn) -> dict:
    holder = {}

    def write(cur):
        rec = next((a for a in addenda.records(cur) if a.get("id") == addendum_id), None)
        if rec is None:
            raise addenda.AddendumError("addendum not found", 404)
        holder["out"] = fn(cur, rec)
    try:
        cur = store.mutate_project(project_id, write)
    except addenda.AddendumError as e:
        raise HTTPException(e.status, str(e)) from None
    return {"project": cur, "out": holder.get("out")}


def mark_priced(project_id: str, addendum_id: str, *, actor: str, note: str = "") -> dict:
    """Close the window: "After Addendum N", an automatic named snapshot (kept like "as submitted": never deleted), plus
    the takeoff as it stands, so the attribution of this window never moves again."""
    import bid_snapshots
    import main
    from project_lock import project_write_lock
    with project_write_lock(project_id):
        project = store.get_project(project_id) or {}
        rec = find(project, addendum_id)
        if pipeline.load_model(project_id) is None:
            raise HTTPException(409, "There is no estimate to mark priced yet — build the estimate first")
        snap = bid_snapshots.save(project_id, f"After {rec.get('label') or addendum_id}", actor=actor, auto="after_addendum")
        take = main._snapshot_takeoff(project_id, f"After {rec.get('label') or addendum_id} (auto)", auto="after_addendum",
                                      addendum_id=addendum_id, saved_by=actor or "server")
        priced = {"snapshot_id": snap["id"], "takeoff_id": (take or {}).get("id"), "at": snap["created_at"], "by": actor,
                  "note": str(note or "").strip()[:500], "bid_total": snap.get("bid_total")}

        def apply(cur, r):
            r["priced"] = priced   # the money state is the estimator's (pricing it is not the owner agreeing to it)
            return priced
        _mutate_record(project_id, addendum_id, apply)
    return priced


def reopen(project_id: str, addendum_id: str) -> dict:
    def apply(cur, r):
        r.pop("priced", None)
        return True
    _mutate_record(project_id, addendum_id, apply)
    return {"ok": True}


def set_ack(project_id: str, addendum_id: str, on: bool, *, actor: str) -> dict:
    def apply(cur, r):
        if on:
            return {"line": addenda_ack.acknowledge(cur, r, actor)}
        return {"removed": addenda_ack.unacknowledge(cur, r)}
    res = _mutate_record(project_id, addendum_id, apply)
    rec = find(res["project"], addendum_id)
    return {**res["out"], **addenda_ack.annotate(res["project"], rec), "acknowledged": list(res["project"].get("addenda") or [])}


def set_money_state(project_id: str, addendum_id: str, state: str, phase: str | None = None) -> dict:
    if state not in MONEY_STATES:
        raise HTTPException(422, f"money state must be one of {', '.join(s for s in MONEY_STATES if s)}")
    if phase is not None and phase not in addenda_ack.PHASES:
        raise HTTPException(422, "phase must be bidding or post_award")

    def apply(cur, r):
        r["money_state"] = state
        if phase:
            r["phase"] = phase
        return {"money_state": state, "phase": addenda_ack.phase(r)}
    return _mutate_record(project_id, addendum_id, apply)["out"]


def reprice(project_id: str, addendum_id: str, reason: str, *, actor: str, actor_record: dict,
            expected_number=None) -> dict:
    """Reprice the submitted bid from this addendum's panel: a new freeze tagged with the addendum (D08 test 13)."""
    import main
    project = store.get_project(project_id) or {}
    rec = find(project, addendum_id)
    import change_orders
    if change_orders.awarded(project):
        raise HTTPException(409, {"code": "awarded", "message": "The bid is awarded: price this change with a change "
                                                                "order instead of repricing the bid."})
    view = money(project_id, addendum_id)
    blocking = [w for w in view["warnings"] if w["code"] in ("pending_suggestions", "unsent_canvas")]
    if blocking:
        raise HTTPException(409, {"code": "addendum_not_priced_yet", "warnings": blocking,
                                  "message": "The takeoff for this addendum is not all in the estimate yet: keep or dismiss "
                                             "the suggestions and save the canvas to the estimate before repricing."})
    reason = str(reason or "").strip() or f"{rec.get('label')}: {_signed(view['totals'].get('delta_sell'))}"
    result = bid_freeze.reprice(project_id, reason, snapshot_hook=main._snapshot_before_estimate_save, actor=actor,
                                actor_record=actor_record, expected_number=expected_number, addendum_id=addendum_id,
                                addendum_label=rec.get("label"))

    def apply(cur, r):
        r["reprice_bid_number"] = result["freeze"]["number"]
        cur["bid_freeze_number"] = result["freeze"]["number"]
        return True
    _mutate_record(project_id, addendum_id, apply)
    return result


def _signed(v) -> str:
    v = float(v or 0)
    return f"{'+' if v >= 0 else '-'}${abs(v):,.2f}"


def summary(project_id: str) -> dict:
    """The project roll-up: one row per addendum and the reconciliation "Bid #1 $X + Σ addenda + unattributed = now $Y"."""
    project = store.get_project(project_id)
    if project is None:
        raise HTTPException(404, "project not found")
    rows, total_mine, total_other = [], 0.0, 0.0
    first_before = None
    chain_ok = True
    for rec in ordered(project):
        try:
            v = money(project_id, rec["id"])
        except HTTPException as e:
            rows.append({"id": rec["id"], "label": rec.get("label"), "error": str(e.detail)})
            continue
        t = v.get("totals") or {}
        mine = (t.get("this_addendum") or {}).get("delta_sell")
        rows.append({"id": rec["id"], "label": rec.get("label"), "kind": rec.get("kind"), "date": rec.get("date"),
                     "received": rec.get("received") or str(rec.get("created_at") or "")[:10],
                     "phase": v["addendum"]["phase"], "ack": v["addendum"]["ack"], "priced": bool(rec.get("priced")),
                     "money_state": rec.get("money_state") or "", "empty": v["empty"], "delta_sell": mine,
                     "unattributed_sell": (v.get("unattributed") or {}).get("delta_sell"), "lines": (v.get("counts") or {}).get("lines"),
                     "pages": len(rec.get("pages") or []), "summary": addenda.summarize(rec.get("pages") or []),
                     "closed": v["window"]["closed"], "warnings": [w["code"] for w in v["warnings"]]})
        if v["empty"]:
            continue
        if first_before is None:
            first_before = t.get("before_sell")
        total_mine += float(mine or 0)
        total_other += float((v.get("unattributed") or {}).get("delta_sell") or 0)
        if not v["window"]["closed"] and rec is not ordered(project)[-1]:
            chain_ok = False
    try:
        current = float(bid_freeze.priced_for(project_id, live=True)["totals"]["bid_total"])
    except HTTPException:
        current = None
    frozen = bid_freeze.latest(project_id)
    recon = None
    if first_before is not None and current is not None:
        after_windows = _r2(first_before + total_mine + total_other)
        recon = {"baseline": _r2(first_before), "addenda": _r2(total_mine), "unattributed": _r2(total_other),
                 "since_last_window": _r2(current - after_windows), "current": _r2(current),
                 "chained": chain_ok,
                 "bid": {"number": frozen["number"], "total": frozen["priced"]["totals"]["bid_total"]} if frozen else None}
    return {"addenda": rows, "reconciliation": recon,
            "currency": ((frozen or {}).get("priced") or {}).get("currency") or "USD"}


def csv_text(view: dict) -> str:
    """Export: every line with its raw (unrounded) quantities and the sheets."""
    import csv_export
    out = []
    out.append(["attributed", "item", "role", "category", "unit", "before_qty", "after_qty", "qty_delta",
                "raw_before_qty", "raw_after_qty", "raw_qty_delta", "unit_price_frozen", "delta_direct", "alternate", "sheets"])
    for r in view.get("lines") or []:
        out.append([r["attributed"], r["item"], r.get("role") or "", r["category"], r.get("unit") or "", r["before_qty"],
                    r["after_qty"], r["qty_delta"], r.get("raw_before_qty"), r.get("raw_after_qty"), r.get("raw_qty_delta"),
                    r.get("unit_price_frozen"), r.get("delta_direct"), r.get("alternate") or "",
                    "; ".join(s["label"] for s in r.get("sheets") or [])])
    t = view.get("totals") or {}
    out.append([])
    out.append(["totals", "before_sell", t.get("before_sell"), "after_sell", t.get("after_sell"), "delta_sell",
                t.get("delta_sell"), "delta_direct", t.get("delta_direct"), "delta_markup", t.get("delta_markup")])
    return csv_export.write(out)
