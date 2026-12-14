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


CREDIT_RULES = ("net_increase", "full")


def credit_steps(lines, steps, credit_rule=None):
    """Overhead and profit on credits (company setting ``co_markup_on_credits``). ``net_increase`` (the default, A201
    §7.3.8): a change that nets to a DECREASE is credited at its net cost — no overhead, profit or fee is taken off; only
    tax follows the material. A net increase is marked up on the net (adds and credits together, line by line, as the
    bid prices). ``full``: credits carry the bid's markups like additions. An order made before the setting existed has
    no rule and keeps how it was priced."""
    if credit_rule != "net_increase":
        return steps
    net = sum((decimal(line["extended"]) for line in lines if line.get("extended") is not None), ZERO)
    if net >= 0:
        return steps
    return [step for step in steps if step.get("kind") == "tax"]


def calculate(lines, steps, rule=None, credit_rule=None):
    """`rule` "per_line": the bid's rule (every change order made from 2026-11-20). Anything else is the aggregate rule a
    sealed or older draft was priced by and keeps (a sealed order is never re-priced)."""
    steps = credit_steps(lines, steps, credit_rule)
    try:
        if rule == "per_line":
            return _calculate_per_line(lines, steps)
        return _calculate(lines, steps)
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(422, f"Change-order amounts exceed the supported bounds: {exc}") from exc


def _payload(value):
    out = {key: value[key] for key in ("id", "title", "description", "currency", "bid_number", "bid_seal", "markup", "lines", "totals")}
    # fields added later are sealed only when the order has them, so an order sealed before them still verifies
    for key in ("time_days", "credit_markup", "document"):
        if value.get(key) is not None:
            out[key] = value[key]
    return out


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
        if any(body.get(key) is not None and not isinstance(body[key], str) for key in ("from", "to", "addendum_id")):
            raise HTTPException(422, "Estimate references must be strings")
        time_days = _time_days(body.get("time_days"))
        document, keep_scopes, sheets_by_scope = None, None, {}
        if body.get("addendum_id"):
            # A change order for one addendum (or ASI, bulletin…): its own window, its own lines, its sheets on each line
            import addenda_money
            project = store.get_project(project_id) or {}
            rec = addenda_money.find(project, body["addendum_id"])
            # one change order per addendum: a second one would bill its window again
            taken = next((co for co in list_orders(project_id) if co["status"] != "void"
                          and (co.get("document") or {}).get("addendum_id") == rec["id"]), None)
            if taken is not None:
                raise HTTPException(409, {"code": "addendum_has_change_order", "change_order": taken["id"],
                                          "message": f"{taken['id']} already prices {rec.get('label') or rec['id']}. "
                                                     "Edit or void it instead of creating another."})
            win = addenda_money.window_for(project_id, rec, project)
            if win["empty"]:
                raise HTTPException(409, {"code": "empty_baseline", "message":
                    f"No priced estimate existed when {rec.get('label')} was recorded, so there is no change to price. "
                    "Enter the change order's lines by hand."})
            view = addenda_money.money(project_id, rec["id"])
            mine = [row for row in view["lines"] if body.get("include_unattributed") or row["attributed"] == "this_addendum"]
            keep_scopes = {row.get("scope_item_ref") or "" for row in mine}
            sheets_by_scope = {row.get("scope_item_ref") or "": row.get("sheets") or [] for row in view["lines"]}
            drawn = [addenda_money._canon(r["sheet_id"]) for r in rec.get("pages") or [] if r.get("status") in ("linked", "new")]
            delivered = addenda_money.sheet_rows(project_id, project, sorted(set(drawn) or addenda_money.addendum_sheets(rec)[0]))
            document = {"addendum_id": rec["id"], "label": rec.get("label") or rec["id"], "kind": rec.get("kind") or "addendum",
                        "phase": view["addendum"]["phase"], "date": rec.get("date") or "",
                        "sheets": [{"sheet_number": r["sheet_number"], "label": r["label"], "rev": r["rev"]} for r in delivered.values()][:40]}
            body = {**body, "from_takeoff": True, "from": win["from"], "to": win["to"],
                    "title": body.get("title") or f"{rec.get('label')} — change"}
        if body.get("from_takeoff"):
            # Price each changed quantity at the original bid rate, never the live feed.
            baseline = body.get("from") or f"bid:{frozen['number']}"
            _refuse_baseline_before_bid(project_id, baseline, frozen, document)
            source = estimate_diff.diff(project_id, baseline, body.get("to") or "live")
            if not body.get("from") and not sheets_by_scope:
                sheets_by_scope = _sheets_since_bid(project_id, frozen)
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
            approved, approved_all = {}, {}
            for order in list_orders(project_id):
                if order["status"] != "approved" or order["bid_number"] != frozen["number"]:
                    continue
                if order["verified"] is not True:
                    raise HTTPException(409, "An approved change-order seal does not match")
                same = not body.get("from") or (order.get("source_diff") or {}).get("from") == baseline
                for line in order["lines"]:
                    key = tuple(line.get("origin", {}).get("key") or [])
                    if key and line["qty"] is not None:
                        key = _approved_identity(key, frozen_lines, source_keys)
                        approved_all[key] = approved_all.get(key, ZERO) + decimal(line["qty"])
                        if same:
                            approved[key] = approved.get(key, ZERO) + decimal(line["qty"])
            lines = []
            for row in source["lines"]:
                if keep_scopes is not None and (row.get("scope_item_ref") or "") not in keep_scopes:
                    continue   # changed, but not on this addendum's sheets: not this addendum's change order
                key = estimate_diff._key(row)
                # A re-coded component (cost code only) keeps its baseline identity for
                # the frozen price and for quantities already approved under either code.
                prior = estimate_diff.baseline_key(row)
                done = approved.get(key, ZERO) + (approved.get(prior, ZERO) if prior != key else ZERO)
                delta = None if row["qty_delta"] is None else decimal(row["qty_delta"]) - done
                original = frozen_lines.get(prior) or frozen_lines.get(key, {})
                if document is not None and delta is not None:
                    delta = _unbilled_since_bid(delta, row, original, approved_all, key, prior)
                    done = decimal(row["qty_delta"]) - delta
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
                                "placeholder": original.get("matched_by") == "stub",
                                # drawing provenance: the sheets (number, revision) the change was measured on
                                "sheets": [{k: s.get(k) for k in ("sheet_number", "label", "rev", "addendum_id")}
                                           for s in sheets_by_scope.get(row.get("scope_item_ref") or "", [])][:12],
                                **({"addendum_id": document["addendum_id"]} if document else {})}
            if not lines:
                # B58: an empty change order is not a change order
                what = document["label"] if document else (f"bid #{frozen['number']}" if not body.get("from") else "the comparison baseline")
                raise HTTPException(409, {"code": "nothing_changed",
                                          "message": (f"Nothing in {what} changes a priced quantity since bid #{frozen['number']}."
                                                      if document else f"Nothing changed since {what}.")})
        normalized = _lines(lines, [{"id": lid, "origin": origin} for lid, origin in origins.items()])
        for line in normalized:
            if line["id"] in origins:
                line["origin"] = origins[line["id"]]
        credit_rule = credit_rule_setting()
        value = {"id": cid, "number": number, "revision": 1, "status": "draft",
                 # the GC's own request this order answers (an Inbox change order request: their number, kind, who
                 # asked, when pricing is due, the message and its documents); a reference only, never priced
                 **({"request": _request(body["request"])} if isinstance(body.get("request"), dict) else {}),
                 "title": str(body.get("title") or ("Takeoff change" if source else "Change order"))[:200],
                 "description": str(body.get("description") or "")[:4000], "currency": frozen["priced"].get("currency") or "USD",
                 "bid_number": frozen["number"], "bid_seal": frozen["seal"], "markup": copy.deepcopy(steps),
                 "lines": normalized, "totals": calculate(normalized, steps, "per_line", credit_rule), "pricing_rule": "per_line",
                 "credit_markup": credit_rule, **({"time_days": time_days} if time_days is not None else {}),
                 **({"document": document} if document else {}), "source_diff": source,
                 **({"client_request": {"id": request_id, "fingerprint": fingerprint}} if request_id else {}),
                 "created_at": _now(), "updated_at": _now(), "created_by": actor,
                 "history": [{"status": "draft", "at": _now(), "by": actor}]}
        _write(_path(project_id, cid), value)
        return {**value, "verified": None}


def _unbilled_since_bid(delta, row, original, approved_all, key, prior):
    """An addendum's window delta, capped at what the bid and every approved order on it have not billed yet: a quantity
    already charged by a takeoff change order (from the bid) or another addendum's order is not billed again."""
    after = row.get("raw_after_qty")
    if after is None or (original and original.get("qty") is None):
        return delta
    since_bid = decimal(estimate_diff._q(float(after) - float((original or {}).get("qty") or 0)), negative=True)
    billed = approved_all.get(key, ZERO) + (approved_all.get(prior, ZERO) if prior != key else ZERO)
    left = since_bid - billed
    if delta > 0:
        return max(ZERO, min(delta, left))
    if delta < 0:
        return min(ZERO, max(delta, left))
    return delta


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
        if "time_days" in body:
            days = _time_days(body["time_days"])
            if days is None:
                value.pop("time_days", None)
            else:
                value["time_days"] = days
        # A draft saved before rounding was excluded is still editable; drop it here too.
        value["markup"] = change_order_steps(value["markup"])
        value["totals"] = calculate(value["lines"], value["markup"], value.get("pricing_rule"), value.get("credit_markup"))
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


def credit_rule_setting():
    import settings
    rule = settings.get_settings().get("co_markup_on_credits") or "net_increase"
    return rule if rule in CREDIT_RULES else "net_increase"


def _time_days(raw):
    """The change in contract time, in days (G701). Blank = not stated."""
    if raw in (None, ""):
        return None
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        raise HTTPException(422, "Contract time change must be a whole number of days") from None
    if abs(value) > 3650:
        raise HTTPException(422, "Contract time change must be within ten years")
    return value


def _ref_time(project_id, ref):
    """When an estimate reference was taken, and the addendum it was banked for (rev_/snap_ refs only)."""
    if re.fullmatch(r"rev_[a-f0-9]+_[a-f0-9]+", ref or ""):
        path = store.PROJECTS_DIR / project_id / "takeoff_canvas" / "revisions" / f"{ref}.json"
        try:
            rec = json.loads(path.read_text())
        except (OSError, ValueError):
            return None, None
        return rec.get("created_at"), rec.get("addendum_id")
    if (ref or "").startswith("snap_"):
        import bid_snapshots
        try:
            snap = bid_snapshots.read(project_id, ref)
        except HTTPException:
            return None, None
        return snap.get("created_at"), None
    if re.fullmatch(r"v[1-9][0-9]*", ref or ""):
        # a saved version is dated by when its model was written (estimate_diff.versions)
        path = store.PROJECTS_DIR / project_id / "versions" / ref / "model.json"
        try:
            return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(), None
        except OSError:
            return None, None
    return None, None


def _refuse_baseline_before_bid(project_id, baseline, frozen, document=None):
    """B01: a change order measured from a state OLDER than the frozen bid re-bills what that bid already contains
    (an addendum recorded and priced before bid #1 went out). Refuse it, naming the addendum."""
    if baseline == frozen.get("estimate_snapshot_id"):
        return
    earlier = re.fullmatch(r"bid:([1-9][0-9]*)", baseline or "")
    if earlier and int(earlier.group(1)) < frozen["number"]:
        # an earlier bid: bid #N (the current one) already carries what changed since it
        raise HTTPException(409, {"code": "bid_includes_change", "bid_number": frozen["number"],
                                  "message": f"Bid #{frozen['number']} already includes what changed since bid "
                                             f"#{earlier.group(1)}. Use Create from takeoff change for what changed "
                                             "since the current bid."})
    at, addendum_id = _ref_time(project_id, baseline)
    if not at or str(at) >= str(frozen.get("created_at") or ""):
        return
    label = (document or {}).get("label")
    if not label and addendum_id:
        import addenda
        rec = next((a for a in addenda.records(store.get_project(project_id) or {}) if a.get("id") == addendum_id), None)
        label = (rec or {}).get("label") or addendum_id
    what = label or "this change"
    raise HTTPException(409, {"code": "bid_includes_change", "bid_number": frozen["number"],
                              "message": f"Bid #{frozen['number']} already includes {what}: it was frozen after {what} was "
                                         "recorded. Use Create from takeoff change for what changed since the bid."})


def _sheets_since_bid(project_id, frozen):
    """scope item → sheets its takeoff changed on since the bid froze (the freeze banks the takeoff beside the model)."""
    try:
        import addenda_money
        import main
        before = (addenda_money._read_revision(project_id, frozen.get("estimate_snapshot_id")) or {}).get("payload") or {}
        if not before:
            return {}
        after = main._read_annotations(project_id) if main._annotations_exist(project_id) else {}
        moved = addenda_money.changed_sheets(before, after, [])
        project = store.get_project(project_id) or {}
        labels = addenda_money.sheet_rows(project_id, project, sorted({x for v in moved.values() for x in v}))
        return {k: [labels[x] for x in sorted(v) if x in labels] for k, v in moved.items()}
    except Exception:   # noqa: BLE001 - provenance is a label; it never refuses the order
        return {}


def g701(project_id, value, orders=None):
    """The G701-style summary for one order: the original contract sum (the award, else the frozen bid it was
    awarded on), the net of earlier approved orders on the current bid, the sum before this order, this change, the new
    sum, and the change in contract time. Numbers as text to the cent (money.text)."""
    record = store.get_project(project_id) or {}
    award = (record.get("award") or {}).get("total")
    frozen = bid_freeze.latest(project_id)
    source = "award"
    if award is None and frozen:
        award, source = frozen["priced"]["totals"]["bid_total"], "bid"
    current = frozen["number"] if frozen else None
    prior = [co for co in (list_orders(project_id) if orders is None else orders) if co["status"] == "approved" and co["id"] != value["id"]
             and co.get("number", 0) < value.get("number", 0) and (current is None or co.get("bid_number") == current)]
    prior_total = sum((decimal(co["totals"]["total"]) for co in prior), ZERO)
    original = decimal(award) if award is not None else None
    this = decimal(value["totals"]["total"])
    by_cat = value["totals"].get("by_category") or {}
    return {"original": text(original) if original is not None else None, "original_source": source if original is not None else None,
            "prior_approved": text(prior_total), "prior_count": len(prior),
            "sum_prior": text(original + prior_total) if original is not None else None,
            "this_change": text(this), "new_sum": text(original + prior_total + this) if original is not None else None,
            "time_days": value.get("time_days"),
            "breakdown": {"labor": by_cat.get("labor", "0.00"), "material": by_cat.get("material", "0.00"),
                          "equipment": by_cat.get("equipment", "0.00"), "sub": by_cat.get("subcontract", "0.00"),
                          "other": text(sum((decimal(by_cat.get(k, "0")) for k in ("other", "travel")), ZERO))}}
