"""Compare saved quantities and priced results without re-tracing drawings.

Engine line IDs are sequential, so identity uses scope, label, role, unit and
alternate membership. Generic components also retain their cost and productivity
references. Inserting a preceding line must not look like substitution.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from fastapi import HTTPException

import bid_freeze
import package_cost_policy
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel

MEASURES = ("area_sf", "perimeter_lf", "wall_sf", "joint_lf", "count", "volume_cy")
QTY_DECIMALS = 2


def _q(value):
    """A quantity to the display precision; None and non-numbers kept."""
    if isinstance(value, bool) or not isinstance(value, float):
        return value
    out = round(value, QTY_DECIMALS)
    return 0.0 if out == 0 else out


def _key(line):
    base = tuple(str(line.get(k) or "") for k in ("scope_item_ref", "item", "role", "unit", "alternate"))
    if not line.get("trade"):
        return base  # historical flooring CO origins keep their exact five-field identity
    category = line.get("cost_category") or line.get("category") or ("labor" if line.get("role") == "labor" else "material")
    return base + (str(line["trade"]), str(line.get("cost_item_ref") or ""),
                   str(line.get("productivity_ref") or ""), str(category), str(line.get("cost_code") or ""))


def _group(priced, model=None):
    grouped = {}
    scopes = {scope.id: scope for scope in model.scope_items} if model else {}
    source_lines = {line.id: line for line in model.estimate_lines} if model else {}
    for line in priced.get("lines", []):
        scope = scopes.get(line.get("scope_item_ref"))
        if scope and scope.trade:
            source = source_lines.get(line.get("id"))
            line = {**line, "trade": scope.trade,
                    "cost_item_ref": line.get("cost_item_ref") or getattr(source, "cost_item_ref", ""),
                    "productivity_ref": line.get("productivity_ref") or getattr(source, "productivity_ref", "")}

        grouped.setdefault(_key(line), []).append(line)
    result = {}
    for key, lines in grouped.items():
        prices = {line.get("unit_price") for line in lines}
        result[key] = {**lines[0], "ids": [line.get("id") for line in lines],
                       "unit_price": prices.pop() if len(prices) == 1 else None,
                       "qty": None if any(line.get("qty") is None for line in lines) else sum(line["qty"] for line in lines),
                       "extended": None if any(line.get("extended") is None for line in lines) else sum(line["extended"] for line in lines)}
    return result


def baseline_key(row):
    """The component identity a diff row had in its baseline (differs after a re-code)."""
    return tuple(row["before_key"]) if row.get("before_key") else _key(row)


def _cost_code_pairs(removed, added):
    """before-key -> after-key for generic components whose only change is the cost code."""
    def stem(key):
        return key[:-1] if len(key) == 10 else None
    by_stem_removed, by_stem_added = {}, {}
    for key in removed:
        if stem(key) is not None:
            by_stem_removed.setdefault(stem(key), []).append(key)
    for key in added:
        if stem(key) is not None:
            by_stem_added.setdefault(stem(key), []).append(key)
    return {olds[0]: by_stem_added[s][0] for s, olds in by_stem_removed.items()
            if len(olds) == 1 and len(by_stem_added.get(s, [])) == 1}


def compare(before_model, after_model, before_priced, after_priced):
    before_scope = {si.id: si for si in before_model.scope_items}
    after_scope = {si.id: si for si in after_model.scope_items}
    measures = []
    for sid in sorted(set(before_scope) | set(after_scope)):
        old, new = before_scope.get(sid), after_scope.get(sid)
        for field in MEASURES:
            b = getattr(getattr(old, "measure", None), field, None)
            a = getattr(getattr(new, "measure", None), field, None)
            if b != a:
                measures.append({"scope_item_id": sid, "finish_tag": (new or old).finish_tag,
                                 "measure": field, "before": b, "after": a,
                                 "delta": (a or 0) - (b or 0)})
        for name in sorted(set(getattr(getattr(old, "measure", None), "params", {})) | set(getattr(getattr(new, "measure", None), "params", {}))):
            b = getattr(getattr(old, "measure", None), "params", {}).get(name)
            a = getattr(getattr(new, "measure", None), "params", {}).get(name)
            if b != a:
                measures.append({"scope_item_id": sid, "finish_tag": (new or old).finish_tag,
                                 "measure": "params." + name, "before": b, "after": a, "delta": (a or 0) - (b or 0)})
    before_lines, after_lines = _group(before_priced, before_model), _group(after_priced, after_model)
    # A cost-code reassignment is an accounting edit, not a removal plus new work:
    # pair a before-only and an after-only component that differ only in cost code
    # (when the pairing is unambiguous) so the delta keeps the original price.
    renamed = _cost_code_pairs(set(before_lines) - set(after_lines), set(after_lines) - set(before_lines))
    lines = []
    for key in sorted((set(before_lines) | set(after_lines)) - set(renamed)):
        old_key = next((b for b, a in renamed.items() if a == key), key)
        old, new = before_lines.get(old_key, {}), after_lines.get(key, {})
        bqty, aqty = old.get("qty", 0), new.get("qty", 0)
        bext, aext = old.get("extended", 0), new.get("extended", 0)
        policy_changed = bool(old and new and (old.get("cost_policy") or new.get("cost_policy"))
                              and package_cost_policy.signature(old) != package_cost_policy.signature(new))
        recoded = old_key != key
        if bqty == aqty and bext == aext and old.get("unit_price") == new.get("unit_price") and not policy_changed and not recoded:
            continue
        base = new or old
        lines.append({"item": base.get("item"), "role": base.get("role"), "unit": base.get("unit"), "alternate": base.get("alternate") or "",
                      "scope_item_ref": base.get("scope_item_ref"), "finish_tag": base.get("finish_tag"),
                      "category": base.get("cost_category") or ("labor" if base.get("role") == "labor" else "material"),
                      "cost_code": base.get("cost_code", ""), "by_owner": base.get("by_owner", False),
                      "taxable": old.get("taxable", base.get("taxable", True)),
                      # quantities to the unit's display precision (the hundredth, as the estimate shows them);
                      # the ruler's exact values stay in raw_* for exports (B21: "100.80000000000001")
                      "before_qty": _q(bqty), "after_qty": _q(aqty),
                      "qty_delta": None if bqty is None or aqty is None else _q(aqty - bqty),
                      "raw_before_qty": bqty, "raw_after_qty": aqty,
                      "raw_qty_delta": None if bqty is None or aqty is None else aqty - bqty,
                      "before_cost": bext, "after_cost": aext,
                      "cost_delta": None if bext is None or aext is None else round(aext - bext, 2),
                      "frozen_unit_price": old.get("unit_price"), "after_unit_price": new.get("unit_price"),
                      "new_item": not bool(old),
                      **({field: base.get(field) for field in (*package_cost_policy.FIELDS, "cost_policy")} if base.get("cost_policy") else {}),
                      **({"before_key": list(old_key), "before_cost_code": old.get("cost_code", "")} if recoded else {}),
                      **({"responsibility_changed": True, "before_scope_ownership": old.get("scope_ownership"),
                          "after_scope_ownership": new.get("scope_ownership")} if policy_changed else {}),
                      **({"trade": base["trade"], "cost_item_ref": base.get("cost_item_ref") or "",
                          "productivity_ref": base.get("productivity_ref") or ""} if base.get("trade") else {})})
    before_total = before_priced["totals"]["bid_total"]
    after_total = after_priced["totals"]["bid_total"]
    for m in measures:
        shown = {k: _q(m.get(k)) for k in ("before", "after", "delta")}
        if shown != {k: m.get(k) for k in shown}:
            m.update({**{f"raw_{k}": m.get(k) for k in shown}, **shown})
    # the headline counts the rows listed; measures (area and perimeter per scope item) are counted on their own
    return {"measures": measures, "lines": lines, "bid_total_before": before_total,
            "bid_total_after": after_total, "bid_total_delta": round(after_total - before_total, 2),
            "counts": {"lines": len(lines), "measures": len(measures),
                       "new_items": sum(1 for ln in lines if ln["new_item"]),
                       "removed_items": sum(1 for ln in lines if not ln["new_item"] and not ln["after_qty"]),
                       "unpriced": sum(1 for ln in lines if ln["cost_delta"] is None)},
            "rounding": {"qty_decimals": QTY_DECIMALS, "money": "cents"}}


def reference(project_id, ref):
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    if ref == "live":
        model = pipeline.load_model(project_id)
        if model is None:
            raise HTTPException(404, "no estimate")
        return model, bid_freeze.priced_for(project_id, live=True, model=model)
    if ref == "bid" or re.fullmatch(r"bid:[1-9][0-9]*", ref):
        value = bid_freeze.latest(project_id) if ref == "bid" else bid_freeze.read(project_id, int(ref.split(":")[1]))
        if value is None:
            raise HTTPException(404, "bid freeze not found")
        if not value["verified"]:
            raise HTTPException(409, "Bid freeze seal does not match")
        return WorksheetModel.model_validate(value["model"]), value["priced"]
    if re.fullmatch(r"v[1-9][0-9]*", ref):
        # a saved version (Audit › Save version) keeps the whole model; it prices at today's rates
        path = store.PROJECTS_DIR / project_id / "versions" / ref / "model.json"
        if not path.exists():
            raise HTTPException(404, "version not found")
        model = WorksheetModel.model_validate_json(path.read_bytes())
        return model, bid_freeze.priced_for(project_id, live=True, model=model)
    if ref.startswith("snap_"):
        # a named bid snapshot: compared at the dollars it froze, not re-priced
        import bid_snapshots
        value = bid_snapshots.read(project_id, ref)
        return WorksheetModel.model_validate(value["model"]), value["priced"]
    if not re.fullmatch(r"rev_[a-f0-9]+_[a-f0-9]+", ref):
        raise HTTPException(400, "Use live, bid, bid:N, a saved version (v1), a snapshot or an estimate revision ID")
    directory = store.PROJECTS_DIR / project_id / "takeoff_canvas" / "revisions"
    path = directory / "estimates" / f"{ref}.model.json"
    if not path.exists():
        raise HTTPException(404, "revision has no estimate snapshot")
    model = WorksheetModel.model_validate_json(path.read_bytes())
    rec = json.loads((directory / f"{ref}.json").read_text())
    return model, rec.get("priced_snapshot") or bid_freeze.priced_for(project_id, live=True, model=model)


def diff(project_id, from_ref="bid", to_ref="live"):
    before, before_price = reference(project_id, from_ref)
    after, after_price = reference(project_id, to_ref)
    return {"from": from_ref, "to": to_ref, **compare(before, after, before_price, after_price)}


def versions(project_id, limit=25):
    """Every earlier state of the estimate in one list, newest first (audit #70): submitted bids (bid:N), saved
    versions (vN) and the estimate snapshots banked before risky changes (rev_…). Each says when, who and its bid
    total, and is a `from` that diff() accepts against the current estimate. A row that cannot be priced still lists,
    with no total."""
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    rows = []
    bids = store.PROJECTS_DIR / project_id / "bids"
    for path in bids.glob("*.json") if bids.is_dir() else []:
        if not path.stem.isdigit():
            continue
        try:
            value = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        priced = value.get("priced") or {}
        rows.append({"ref": f"bid:{int(path.stem)}", "kind": "bid", "label": f"Bid #{int(path.stem)}",
                     **({"addendum_id": value["addendum_id"]} if value.get("addendum_id") else {}),
                     "note": value.get("reason") or "", "created_at": value.get("created_at") or "",
                     "author": value.get("created_by") or "", "bid_total": (priced.get("totals") or {}).get("bid_total"),
                     "currency": priced.get("currency") or "USD"})
    revisions = store.PROJECTS_DIR / project_id / "takeoff_canvas" / "revisions"
    for path in revisions.glob("rev_*.json") if revisions.is_dir() else []:
        try:
            rec = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if not rec.get("estimate_file") or rec.get("auto") == "bid_freeze":
            continue   # no estimate banked, or the bid itself is listed above
        rows.append({"ref": rec.get("id") or path.stem, "kind": "snapshot", "label": rec.get("name") or "Snapshot",
                     "note": "", "created_at": rec.get("created_at") or "", "author": rec.get("saved_by") or "",
                     "priced_snapshot": rec.get("priced_snapshot")})
    saved = store.PROJECTS_DIR / project_id / "versions"
    for folder in saved.iterdir() if saved.is_dir() else []:
        if not (folder.is_dir() and re.fullmatch(r"v[1-9][0-9]*", folder.name) and (folder / "model.json").exists()):
            continue
        stamp = datetime.fromtimestamp((folder / "model.json").stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
        rows.append({"ref": folder.name, "kind": "saved", "label": f"Version {folder.name[1:]}", "note": "",
                     "created_at": stamp, "author": "", "has_pdf": (folder / "guide.pdf").exists()})
    import bid_snapshots
    named = bid_snapshots.listing(project_id)
    covered = {f"bid:{row['bid_number']}" for row in named if row["auto"] == "as_submitted" and row.get("bid_number")}
    rows = [row for row in rows if row["ref"] not in covered]   # the "as submitted" snapshot IS that bid, by name
    for row in named:
        rows.append({"ref": row["id"], "kind": "named", "label": row["name"], "note": "", "created_at": row["created_at"],
                     "author": row["created_by"], "bid_total": row["bid_total"], "currency": row["currency"],
                     "auto": row["auto"], "lines": row["lines"], "takeoff": row["takeoff"], "verified": row["verified"]})
    rows.sort(key=lambda r: r["created_at"], reverse=True)
    rows = rows[:limit]
    for row in rows:
        snapshot = row.pop("priced_snapshot", None)
        if row.get("bid_total") is not None:
            continue
        try:
            priced = snapshot or reference(project_id, row["ref"])[1]
            row["bid_total"] = priced["totals"]["bid_total"]
            row["currency"] = priced.get("currency") or "USD"
        except (HTTPException, KeyError, TypeError, ValueError):
            row["bid_total"] = None
    try:
        current = reference(project_id, "live")[1]["totals"]["bid_total"]
    except HTTPException:
        current = None
    return {"versions": rows, "current_total": current}
