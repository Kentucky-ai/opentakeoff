"""Numbered change-order ledger. Submitted financial payloads cannot be edited."""
from __future__ import annotations
import durable

import copy
import hashlib
import json
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING

from fastapi import HTTPException

import bid_freeze
import estimate_diff
import store
from markup import CATEGORIES
from money import ZERO, decimal, money, text
from project_lock import project_write_lock

TRANSITIONS = {"draft": {"submitted", "void"}, "submitted": {"approved", "rejected", "void"},
               "approved": set(), "rejected": set(), "void": set()}
LINE_FIELDS = ("description", "qty", "unit", "unit_cost", "category", "cost_code", "taxable")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _dir(project_id):
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    return store.PROJECTS_DIR / project_id / "change_orders"


def _path(project_id, co_id):
    if not re.fullmatch(r"CO-[0-9]{3,}", co_id):
        raise HTTPException(404, "change order not found")
    return _dir(project_id) / f"{co_id}.json"


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as output:
            json.dump(value, output, indent=2, allow_nan=False)
            output.flush()
            os.fsync(output.fileno())
        durable.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _seal(payload):
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _lines(raw, prior=None):
    if not isinstance(raw, list) or len(raw) > 1000:
        raise HTTPException(422, "A change order may contain at most 1000 lines")
    previous = {line["id"]: line for line in (prior or [])}
    result, seen = [], set()
    for entry in raw:
        if not isinstance(entry, dict):
            raise HTTPException(422, "Each change-order line must be an object")
        lid = str(entry.get("id") or f"col-{uuid.uuid4().hex[:12]}")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", lid) or lid in seen:
            raise HTTPException(422, "Change-order line IDs must be unique and valid")
        seen.add(lid)
        old = previous.get(lid, {})
        line = {**old, **{key: entry[key] for key in LINE_FIELDS if key in entry}, "id": lid}
        line["description"] = str(line.get("description") or "").strip()[:500]
        line["unit"] = str(line.get("unit") or "ea")[:40]
        line["category"] = str(line.get("category") or "material")
        line["cost_code"] = str(line.get("cost_code") or "")[:120]
        if line["category"] not in CATEGORIES or not line["description"]:
            raise HTTPException(422, "Each line needs a description and a valid category")
        if "taxable" in line and not isinstance(line["taxable"], bool):
            raise HTTPException(422, "taxable must be true or false")
        line["taxable"] = line.get("taxable", True)
        try:
            line["qty"] = None if line.get("qty") in (None, "") else format(decimal(line["qty"]), "f")
            signed_frozen = old.get("origin", {}).get("frozen_unit_cost") is not None
            line["unit_cost"] = None if line.get("unit_cost") in (None, "") else format(decimal(line["unit_cost"], negative=signed_frozen), "f")
            if old.get("origin", {}).get("frozen_unit_cost") is not None:
                frozen = decimal(old["origin"]["frozen_unit_cost"])
                if line["unit_cost"] is None or decimal(line["unit_cost"]) != frozen:
                    raise HTTPException(422, "A takeoff-change line keeps its frozen unit price; add a typed line for new work")
            line["extended"] = text(decimal(line["qty"]) * decimal(line["unit_cost"])) if line["qty"] is not None and line["unit_cost"] is not None else None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        result.append(line)
    return result


def _calculate(lines, steps):
    """Decimal counterpart of the snapshotted ordered markups; no new live rates."""
    raw = {c: ZERO for c in CATEGORIES}
    taxable = dict(raw)
    by_code = {}
    for line in lines:
        if line["extended"] is None:
            continue
        amount = decimal(line["extended"])
        raw[line["category"]] += amount
        if line["taxable"]:
            taxable[line["category"]] += amount
        code = line["cost_code"] or "Unassigned"
        by_code[code] = by_code.get(code, ZERO) + amount
    costs, sells = dict(raw), dict(raw)
    tax_costs, tax_sells = dict(taxable), dict(taxable)
    sell_fees = dict.fromkeys(CATEGORIES, ZERO)
    tax_fees = dict.fromkeys(CATEGORIES, ZERO)
    fees, report = [], []
    def total():
        return sum(sells.values(), ZERO) + sum(fees, ZERO)
    for step in steps:
        cats = step.get("categories") or list(CATEGORIES)
        kind, basis = step["kind"], step.get("basis", "sell")
        rate = decimal(step.get("rate_pct", 0), negative=False) / Decimal(100)
        before, base, amount = total(), ZERO, ZERO
        if kind == "cost":
            base = sum((costs[c] for c in cats), ZERO)
            amount = base * rate
            for c in cats:
                costs[c] *= 1 + rate
                tax_costs[c] *= 1 + rate
                sells[c], tax_sells[c] = costs[c], tax_costs[c]
        elif kind == "margin":
            base = sum((sells[c] for c in cats), ZERO)
            factor = Decimal(1) / (1 - rate)
            snapped = money(factor)
            if abs(factor - snapped) < Decimal(".00001"):
                factor = snapped
            for c in cats:
                sells[c] *= factor
                tax_sells[c] *= factor
            amount = sum((sells[c] for c in cats), ZERO) - base
        elif kind in ("tax", "sell"):
            values = costs if basis == "cost" else {c: sells[c] + sell_fees[c] for c in CATEGORIES}
            tax_values = tax_costs if basis == "cost" else {c: tax_sells[c] + tax_fees[c] for c in CATEGORIES}
            base = (sum((tax_values[c] for c in cats), ZERO) if kind == "tax" else
                    before if basis == "total" else sum((values[c] for c in cats), ZERO))
            amount = base * rate
            fees.append(amount)
            if kind == "sell":
                weight = sum((sells[c] for c in cats), ZERO)
                for c in cats:
                    portion = amount * (sells[c] / weight if weight else Decimal(1) / len(cats))
                    sell_fees[c] += portion
                    tax_fees[c] += portion * (tax_sells[c] / sells[c] if sells[c] else 1)
        elif kind == "round":
            base = before
            increment = decimal(step.get("round_to", 0), negative=False)
            if increment > 0 and before > 0:
                rounded = (money(before) / increment).to_integral_value(rounding=ROUND_CEILING) * increment
                amount = rounded - before
                fees.append(amount)
        else:
            raise HTTPException(409, "Unknown markup in the saved bid")
        report.append({**step, "base": text(base), "amount": text(amount), "total": text(total())})
    return {"direct_cost": text(sum(raw.values(), ZERO)), "cost": text(sum(costs.values(), ZERO)),
            "total": text(total()), "by_category": {c: text(raw[c]) for c in CATEGORIES},
            "by_cost_code": {k: text(v) for k, v in by_code.items()}, "steps": report,
            "unpriced": sum(line["unit_cost"] is None for line in lines),
            "needs_qty": sum(line["qty"] is None for line in lines)}


class _PerLine:
    """What markup.rollup reads of a model: it prices per line, whatever the company's rounding setting says."""
    rounding_method = "per_line"


def _calculate_per_line(lines, steps):
    """The bid's own rule (markup.rollup): each line sells at its cost marked up, rounded once; a category is the sum of its
    lines; each step is its rate x the printed base. So the same lines price the same here as in the bid."""
    import markup
    rows = [{"id": line["id"], "category": line["category"], "cost": float(decimal(line["extended"])),
             "taxable_cost": float(decimal(line["extended"])) if line["taxable"] else 0.0}
            for line in lines if line["extended"] is not None]
    out = markup.rollup(_PerLine(), {}, {}, steps, alternates=False, lines=rows)
    by_code = {}
    for line in lines:
        if line["extended"] is not None:
            code = line["cost_code"] or "Unassigned"
            by_code[code] = by_code.get(code, ZERO) + decimal(line["extended"])
    raw = {c: ZERO for c in CATEGORIES}
    for line in lines:
        if line["extended"] is not None:
            raw[line["category"]] += decimal(line["extended"])
    return {"direct_cost": text(sum(raw.values(), ZERO)), "cost": text(out["cost"]), "total": text(out["bid_total"]),
            "by_category": {c: text(raw[c]) for c in CATEGORIES}, "by_cost_code": {k: text(v) for k, v in by_code.items()},
            "steps": [{**{k: v for k, v in step.items() if k in ("id", "kind", "name", "categories", "rate_pct", "basis", "round_to")},
                       "base": text(step["base"]), "amount": text(step["amount"]), "total": text(step["total"])}
                      for step in out["markup_steps"]],
            "unpriced": sum(line["unit_cost"] is None for line in lines),
            "needs_qty": sum(line["qty"] is None for line in lines)}


def calculate(lines, steps, rule=None):
    """`rule` "per_line": the bid's rule (every change order made from 2026-11-20). Anything else is the aggregate rule a
    sealed or older draft was priced by and keeps (a sealed order is never re-priced)."""
    try:
        if rule == "per_line":
            return _calculate_per_line(lines, steps)
        return _calculate(lines, steps)
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(422, f"Change-order amounts exceed the supported bounds: {exc}") from exc


def _payload(value):
    return {key: value[key] for key in ("id", "title", "description", "currency", "bid_number", "bid_seal", "markup", "lines", "totals")}


def read(project_id, co_id):
    path = _path(project_id, co_id)
    if not path.exists():
        raise HTTPException(404, "change order not found")
    try:
        value = json.loads(path.read_text())
        submission = value.get("submission")
        verified = None if not submission else (submission.get("seal") == _seal(submission["payload"]) and
                                                submission["payload"] == _payload(value))
        return {**value, "verified": verified}
    except (ValueError, TypeError, KeyError, OSError) as exc:
        raise HTTPException(409, "Change order is unreadable — restore its audited file") from exc


def list_orders(project_id):
    return [read(project_id, p.stem) for p in sorted(_dir(project_id).glob("CO-*.json"))]


def _approved_identity(key, frozen_keys, source_keys):
    """Old generic origins can upgrade only when their component is unambiguous."""
    if len(key) != 5 or key in frozen_keys:
        return key
    matches = [candidate for candidate in frozen_keys if candidate[:5] == key]
    if not matches:
        matches = [candidate for candidate in source_keys if candidate[:5] == key]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise HTTPException(409, "An approved takeoff change has ambiguous component references; review its allocation before creating another takeoff change")
    return key


def change_order_steps(steps):
    """The bid's markups as they apply to a change order.

    A bid's ``round`` step rounds the whole bid up to a presentation increment
    (for example the next $1,000). Applied to a change order it would bill the
    increment itself, so a $50 change would become $1,000. Change orders keep
    every cost/margin/tax/sell step and are priced to the cent without it.
    """
    return [step for step in (steps or []) if step.get("kind") != "round"]


REQUEST_KINDS = ("request", "pco", "co", "ccd")


def _request(raw):
    """The GC's reference for an order: bounded text fields, a stated amount kept as text (it is what they wrote, not a
    price this ledger computes)."""
    def s(v, n):
        return re.sub(r"\s+", " ", str(v or "")).strip()[:n]
    kind = s(raw.get("kind"), 10).lower()
    return {"number": s(raw.get("number"), 40), "kind": kind if kind in REQUEST_KINDS else "request",
            "requested_by": s(raw.get("requested_by"), 200), "respond_by": s(raw.get("respond_by"), 10),
            "stated_amount": s(raw.get("stated_amount"), 40), "scope_note": s(raw.get("scope_note"), 1200),
            "message_id": s(raw.get("message_id"), 80), "documents": [s(d, 160) for d in raw.get("documents") or []
                                                                      if isinstance(d, str) and s(d, 160)][:20],
            "baseline": s(raw.get("baseline"), 200)}


def create(project_id, body, *, actor="server"):
    with project_write_lock(project_id):
        frozen = bid_freeze.latest(project_id)
        if not frozen or not frozen["verified"]:
            raise HTTPException(409, "A verified frozen bid is required for change orders")
        request_id = body.get("client_request_id")
        if request_id is not None and (not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", request_id)):
            raise HTTPException(422, "client_request_id must be 8-128 letters, digits, '-' or '_'")
        fingerprint = None
        if request_id:
            try:
                fingerprint = _seal({key: value for key, value in body.items() if key != "client_request_id"})
            except (TypeError, ValueError) as exc:
                raise HTTPException(422, "Change-order request must be finite JSON") from exc
            # A retried create (lost response, double submit) returns the order it already made.
            for order in list_orders(project_id):
                receipt = order.get("client_request") or {}
                if receipt.get("id") == request_id:
                    if receipt.get("fingerprint") != fingerprint:
                        raise HTTPException(409, "client_request_id was already used for a different change order")
                    return order
        paths = list(_dir(project_id).glob("CO-*.json"))
        number = max((int(p.stem.split("-")[1]) for p in paths), default=0) + 1
        cid = f"CO-{number:03d}"
        steps = (frozen["model"].get("markup_stack") or frozen["priced"].get("default_markup_stack")) if frozen["priced"]["totals"].get("pricing_engine") == "stack" else frozen["priced"]["legacy_markup_stack"]
        steps = change_order_steps(steps)
        lines, source = body.get("lines", []), None
        origins = {}
        if "from_takeoff" in body and not isinstance(body["from_takeoff"], bool):
            raise HTTPException(422, "from_takeoff must be true or false")
        if any(body.get(key) is not None and not isinstance(body[key], str) for key in ("from", "to")):
            raise HTTPException(422, "Estimate references must be strings")
        if body.get("from_takeoff"):
            # Price each changed quantity at the original bid rate, never the live feed.
            baseline = body.get("from") or f"bid:{frozen['number']}"
            source = estimate_diff.diff(project_id, baseline, body.get("to") or "live")
            from modules.estimator_guide.model import WorksheetModel
            frozen_lines = estimate_diff._group(frozen["priced"], WorksheetModel.model_validate(frozen["model"]))
            import package_cost_policy
            if any(row.get("responsibility_changed") or (estimate_diff.baseline_key(row) in frozen_lines
                   and package_cost_policy.signature(row) != package_cost_policy.signature(frozen_lines[estimate_diff.baseline_key(row)]))
                   for row in source["lines"]):
                raise HTTPException(409, "Package responsibility changed since the comparison baseline. Review the scope transfer and enter an explicit change order instead of automatically charging a quantity delta.")
            if any(row.get("responsibility_pending") for row in frozen_lines.values()):
                raise HTTPException(409, "The submitted bid has unresolved package responsibility. Resolve the scope transfer before generating a change order from takeoff.")
            source_keys = {estimate_diff._key(row) for row in source["lines"]}
            approved = {}
            for order in list_orders(project_id):
                if order["status"] != "approved" or order["bid_number"] != frozen["number"]:
                    continue
                if order["verified"] is not True:
                    raise HTTPException(409, "An approved change-order seal does not match")
                if body.get("from") and (order.get("source_diff") or {}).get("from") != baseline:
                    continue
                for line in order["lines"]:
                    key = tuple(line.get("origin", {}).get("key") or [])
                    if key and line["qty"] is not None:
                        key = _approved_identity(key, frozen_lines, source_keys)
                        approved[key] = approved.get(key, ZERO) + decimal(line["qty"])
            lines = []
            for row in source["lines"]:
                key = estimate_diff._key(row)
                # A re-coded component (cost code only) keeps its baseline identity for
                # the frozen price and for quantities already approved under either code.
                prior = estimate_diff.baseline_key(row)
                done = approved.get(key, ZERO) + (approved.get(prior, ZERO) if prior != key else ZERO)
                delta = None if row["qty_delta"] is None else decimal(row["qty_delta"]) - done
                original = frozen_lines.get(prior) or frozen_lines.get(key, {})
                if row["by_owner"] or original.get("by_owner") or original.get("by_others") or delta == 0:
                    continue
                original_price = original.get("unit_price")
                lid = f"col-{uuid.uuid4().hex[:12]}"
                lines.append({"id": lid, "description": row["item"], "qty": format(delta, "f") if delta is not None else None, "unit": row["unit"],
                              "unit_cost": original_price, "category": row["category"],
                              "cost_code": row["cost_code"], "taxable": row["taxable"]})
                origins[lid] = {"scope_item_ref": row["scope_item_ref"], "before_qty": row["before_qty"],
                                "after_qty": row["after_qty"], "new_item": row["new_item"],
                                "key": list(key), "approved_qty": format(done, "f"),
                                "frozen_unit_cost": original_price,
                                "placeholder": original.get("matched_by") == "stub"}
        normalized = _lines(lines, [{"id": lid, "origin": origin} for lid, origin in origins.items()])
        for line in normalized:
            if line["id"] in origins:
                line["origin"] = origins[line["id"]]
        value = {"id": cid, "number": number, "revision": 1, "status": "draft",
                 # the GC's own request this order answers (an Inbox change order request: their number, kind, who
                 # asked, when pricing is due, the message and its documents); a reference only, never priced
                 **({"request": _request(body["request"])} if isinstance(body.get("request"), dict) else {}),
                 "title": str(body.get("title") or ("Takeoff change" if source else "Change order"))[:200],
                 "description": str(body.get("description") or "")[:4000], "currency": frozen["priced"].get("currency") or "USD",
                 "bid_number": frozen["number"], "bid_seal": frozen["seal"], "markup": copy.deepcopy(steps),
                 "lines": normalized, "totals": calculate(normalized, steps, "per_line"), "pricing_rule": "per_line", "source_diff": source,
                 **({"client_request": {"id": request_id, "fingerprint": fingerprint}} if request_id else {}),
                 "created_at": _now(), "updated_at": _now(), "created_by": actor,
                 "history": [{"status": "draft", "at": _now(), "by": actor}]}
        _write(_path(project_id, cid), value)
        return {**value, "verified": None}


def update(project_id, co_id, body, *, actor="server"):
    with project_write_lock(project_id):
        value = read(project_id, co_id)
        if value["status"] != "draft":
            raise HTTPException(423, "Submitted change-order lines and markups are sealed")
        if body.get("revision") != value["revision"]:
            raise HTTPException(409, "Change order changed — reload before saving")
        for key, limit in (("title", 200), ("description", 4000)):
            if key in body:
                value[key] = str(body[key] or "").strip()[:limit]
        if "lines" in body:
            value["lines"] = _lines(body["lines"], value["lines"])
        # A draft saved before rounding was excluded is still editable; drop it here too.
        value["markup"] = change_order_steps(value["markup"])
        value["totals"] = calculate(value["lines"], value["markup"], value.get("pricing_rule"))
        value["revision"] += 1
        value["updated_at"] = _now()
        value["updated_by"] = actor
        value.pop("verified", None)
        _write(_path(project_id, co_id), value)
        return {**value, "verified": None}


def transition(project_id, co_id, body, *, actor="server"):
    with project_write_lock(project_id):
        value = read(project_id, co_id)
        target = body.get("status")
        if target == value["status"]:
            return value
        if body.get("revision") != value["revision"]:
            raise HTTPException(409, "Change order changed — reload before changing status")
        if target not in TRANSITIONS[value["status"]]:
            raise HTTPException(409, "Invalid change-order status transition")
        if value.get("submission") and value["verified"] is not True:
            raise HTTPException(409, "Change-order seal does not match")
        if target == "submitted":
            if not value["title"].strip() or not value["lines"] or value["totals"]["unpriced"] or value["totals"]["needs_qty"]:
                raise HTTPException(422, "Enter a title, quantities and unit costs for every line before submitting")
            payload = _payload(value)
            value["submission"] = {"payload": copy.deepcopy(payload), "seal": _seal(payload), "at": _now(), "by": actor}
        if target == "approved" and not awarded(store.get_project(project_id)):
            raise HTTPException(409, "Record the award before approving a change order")
        value["status"] = target
        value["revision"] += 1
        value["updated_at"] = _now()
        value["history"].append({"status": target, "at": _now(), "by": actor, "reason": str(body.get("reason") or "")[:2000]})
        value.pop("verified", None)
        _write(_path(project_id, co_id), value)
        return read(project_id, co_id)


def awarded(record):
    return bool(record and (record.get("status") in ("won", "awarded") or record.get("award")))


def contract_value(project_id):
    record = store.get_project(project_id) or {}
    award = (record.get("award") or {}).get("total")
    orders = list_orders(project_id)
    approved = [co for co in orders if co["status"] == "approved"]
    if any(co["verified"] is not True for co in approved):
        raise HTTPException(409, "An approved change-order seal does not match")
    # Same rule as create() and the accounting budget: a repriced bid (#N+1) already
    # carries the takeoff earlier orders charged for, so only current-bid orders add.
    frozen = bid_freeze.latest(project_id)
    current = frozen["number"] if frozen else None
    superseded = [co for co in approved if current is not None and co.get("bid_number") != current]
    approved = [co for co in approved if co not in superseded]
    total = sum((decimal(co["totals"]["total"]) for co in approved), ZERO)
    return {"award_total": text(award) if award is not None else None, "approved_change_orders": text(total),
            "contract_total": text(decimal(award) + total) if award is not None else None,
            "approved_count": len(approved),
            **({"bid_number": current, "superseded_orders": [{"id": co["id"], "bid_number": co.get("bid_number")}
                                                            for co in superseded]} if superseded else {})}
