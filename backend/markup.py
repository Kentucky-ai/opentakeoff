"""Ordered cost/sell steps for the optional v2 engine. Legacy math stays in pricing.

Money is carried in whole cents; every figure is reproducible by hand (the rounding rules above rollup).
Tax rates are customer entered; no external classification or tax tables ship.
"""
from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal

import company_library as lib
from modules.estimator_guide.model import COST_CATEGORIES as CATEGORIES
DIRECT = list(CATEGORIES[:-1])


def _tax_basis(model) -> str:
    try:
        import pricing
        return pricing.tax_basis(model)
    except Exception:  # noqa: BLE001 - a model outside the app taxes the marked-up price, as before
        return "sell"


def _tax_before_margins(steps: list[dict]) -> list[dict]:
    """A tax carried in the marked-up price runs with the cost steps, ahead of every margin."""
    tax = next((s for s in steps if s.get("kind") == "tax" and s.get("basis") == TAX_IN_COST), None)
    if tax is None:
        return steps
    rest = [s for s in steps if s is not tax]
    at = next((i for i, s in enumerate(rest) if s["kind"] != "cost"), len(rest))
    return rest[:at] + [tax] + rest[at:]


def LEGACY_STACK(model) -> list[dict]:
    def pct(field):
        return float(getattr(model, field, 0) or 0)
    return _tax_before_margins([
        {"id": "freight", "kind": "cost", "name": "Materials handling", "categories": ["material"], "rate_pct": pct("freight_rate_pct")},
        {"id": "labor_margin", "kind": "margin", "name": "Labor margin", "categories": ["labor"], "rate_pct": pct("labor_margin_pct")},
        {"id": "material_margin", "kind": "margin", "name": "Material margin", "categories": ["material"], "rate_pct": pct("material_margin_pct")},
        {"id": "tax", "kind": "tax", "name": "Sales tax", "categories": ["material"], "basis": _tax_basis(model), "rate_pct": pct("tax_rate_pct")},
        {"id": "overhead", "kind": "sell", "name": "Overhead", "categories": DIRECT, "basis": "cost", "rate_pct": pct("overhead_pct")},
        {"id": "contingency", "kind": "sell", "name": "Contingency", "categories": DIRECT, "basis": "cost", "rate_pct": pct("contingency_pct")},
        {"id": "bond", "kind": "sell", "name": "Bond", "categories": list(CATEGORIES), "basis": "total", "rate_pct": pct("bond_pct")},
        {"id": "round", "kind": "round", "name": "Round up", "round_to": pct("round_to")},
    ])


def default_stack(model, book) -> list[dict]:
    result = LEGACY_STACK(model)
    at = lambda sid: next(i for i, s in enumerate(result) if s["id"] == sid)   # noqa: E731
    result.insert(at("freight") + 1, {"id": "escalation", "kind": "cost", "name": "Escalation", "categories": DIRECT,
                                      "rate_pct": float(model.escalation_pct or 0)})
    result[at("material_margin") + 1:at("material_margin") + 1] = [
        {"id": "equipment_margin", "kind": "margin", "name": "Equipment margin", "categories": ["equipment"], "rate_pct": model.equipment_margin_pct},
        {"id": "subcontract_margin", "kind": "margin", "name": "Subcontract margin", "categories": ["subcontract"], "rate_pct": model.subcontract_margin_pct},
    ]
    result = _tax_before_margins(result)
    tax = book.get("taxes", {}).get(model.tax_jurisdiction)
    if tax:
        result = [{**step, "name": tax["name"], "rate_pct": tax["rate_pct"], "categories": tax["categories"],
                   "basis": tax["basis"], "jurisdiction": tax["id"]} if step["id"] == "tax" else step for step in result]
        if tax["basis"] == TAX_IN_COST:
            # tax on cost carried in the marked-up price is figured with the cost steps, before any margin
            step = next(s for s in result if s["id"] == "tax")
            result.remove(step)
            result.insert(next(i for i, s in enumerate(result) if s["kind"] != "cost"), step)
    result.insert(-2, {"id": "profit", "kind": "sell", "name": "Profit", "categories": list(CATEGORIES),
                       "basis": "total", "rate_pct": float(model.profit_pct or 0)})
    return result


# A tax taken of COST and carried inside the marked-up price: cost x (1 + tax) / (1 - margin). Some contractors' bid
# sheets tax the material cost and then apply the margin to cost + tax; the tax then never prints as its own row.
TAX_IN_COST = "cost_marked_up"


def in_cost(step) -> bool:
    """A step figured with the cost steps, before the margins: a cost step, or a tax carried in the marked-up price."""
    return step.get("kind") == "cost" or (step.get("kind") == "tax" and step.get("basis") == TAX_IN_COST)


def normalize_stack(raw):
    if not isinstance(raw, list) or len(raw) > 30:
        raise lib.LibraryError(422, "markup stack must contain at most 30 steps")
    result, seen = [], set()
    sell_started = False
    fees_started = False
    for index, step in enumerate(raw):
        if not isinstance(step, dict):
            raise lib.LibraryError(422, "each markup step must be an object")
        kind = step.get("kind")
        if kind not in ("cost", "margin", "sell", "tax", "round"):
            raise lib.LibraryError(422, "unknown markup step kind")
        sid = str(step.get("id") or f"step{index}")[:80]
        if sid in seen:
            raise lib.LibraryError(422, "markup step IDs must be unique")
        seen.add(sid)
        cats = step.get("categories", list(CATEGORIES))
        if not isinstance(cats, list) or not cats or any(c not in CATEGORIES for c in cats):
            raise lib.LibraryError(422, "select valid categories for each markup step")
        cats = list(dict.fromkeys(cats))
        try:
            rate = float(step.get("round_to", 0) if kind == "round" else step.get("rate_pct", 0))
        except (TypeError, ValueError, OverflowError):
            raise lib.LibraryError(422, "markup rates must be finite numbers")
        if not math.isfinite(rate) or rate < 0 or rate > (1e6 if kind == "round" else 95 if kind == "margin" else 100):
            raise lib.LibraryError(422, "markup rate is outside its allowed range")
        basis = step.get("basis", "sell")
        if basis not in ("cost", "sell", "total", TAX_IN_COST) or kind == "tax" and basis == "total" \
                or basis == TAX_IN_COST and kind != "tax":
            raise lib.LibraryError(422, "tax basis must be cost, sell or cost carried in the marked-up price; other steps may also use total")
        carried = kind == "tax" and basis == TAX_IN_COST
        if kind == "round" and index != len(raw) - 1:
            raise lib.LibraryError(422, "rounding must be the final step")
        if kind == "cost" and sell_started:
            raise lib.LibraryError(422, "cost steps must precede margins and sell steps")
        if carried and sell_started:
            raise lib.LibraryError(422, "a tax carried in the marked-up price must come before the margins")
        if kind == "margin" and fees_started:
            raise lib.LibraryError(422, "margins must precede tax and sell markups")
        if kind in ("sell", "tax", "round") and not carried:
            fees_started = True
        if kind != "cost" and not carried:
            sell_started = True
        result.append({**step, "id": sid, "name": str(step.get("name") or sid)[:80], "kind": kind,
                       "categories": cats, "basis": basis,
                       **({"round_to": rate} if kind == "round" else {"rate_pct": rate})})
    return result


def margin_factor(rate):
    value = 1 / (1 - max(0, min(95, rate)) / 100)
    snapped = round(value, 2)
    return snapped if abs(value - snapped) < 1e-5 else value


# ── the cents a contractor can reproduce (e2e round 4, P1 pennies) ───────────────────────────────────────────────────
# Every figure the engine reports can be checked by hand from the figures printed beside it:
#   * a line's cost is its printed quantity (2 decimals; a typed quantity as typed, to 4: typed_qty) × its unit cost
#     AT FULL PRECISION (a crew's $/hr ÷ units/hr, a price converted from SY to SF), rounded ONCE to the cent
#     (line_amount; the Estimate grid computes exactly this, frontend lib/estimateGrid.js shownLine). The unit cost the grid prints (2–4 decimals) is for display only: a
#     line is the hours × the rate, not the hours × a rate rounded for the screen (owner, 2026-11-20: exact to the cent);
#   * a line's selling price is its cost × (1 + each cost step on it) ÷ (1 − each margin on it), rounded ONCE;
#   * a category (Labor, Materials, …) is the sum of its lines' selling prices;
#   * each cost, tax and markup step is its rate × its printed base, rounded once; a cost step's cents are carried in
#     its categories' costs;
#   * the bid total is the sum of the printed rows.
# No printed figure ever needs a cent moved onto it to make a column add up.
_CENT = Decimal("0.01")


def dec(value) -> Decimal:
    """A float as the decimal it prints as (0.1 → Decimal('0.1'), never 0.1000000000000000055…)."""
    return value if isinstance(value, Decimal) else Decimal(repr(float(value or 0)))


def to_cents(value) -> int:
    """Dollars → integer cents, half away from zero (as on the page and in lib/estimateGrid.js toCents)."""
    return int((dec(value) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def cents(value) -> float:
    """Dollars, rounded half away from zero to the cent."""
    return float(dec(value).quantize(_CENT, rounding=ROUND_HALF_UP))


def rate_places(value) -> int:
    """The decimals a unit cost prints with: 2 to 4 (lib/estimateGrid.js ratePlaces)."""
    v = dec(value)
    for places in (2, 3):
        if abs(v.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP) - v) < Decimal("1e-9"):
            return places
    return 4


def printed_rate(value) -> Decimal:
    v = dec(value)
    return v.quantize(Decimal(1).scaleb(-rate_places(v)), rounding=ROUND_HALF_UP)


# A quantity the estimator types over a line in the Estimate (line_overrides) is priced and printed as typed, to at most
# TYPED_QTY_PLACES decimals (owner, E2): 558.354 SF at $2.37 prints 558.354 and amounts to $1,323.30, so the printed
# quantity × the printed unit price is the printed amount. A measured quantity stays on its two decimals.
TYPED_QTY_PLACES = 4


def typed_qty(value) -> float:
    """A typed quantity as it is priced and printed: half up to TYPED_QTY_PLACES decimals (558.35449 → 558.3545)."""
    return float(dec(value).quantize(Decimal(1).scaleb(-TYPED_QTY_PLACES), rounding=ROUND_HALF_UP))


def typed_places(value) -> int:
    """The decimals a typed quantity prints with: those typed, 0 to TYPED_QTY_PLACES, trailing zeros trimmed (13 → 0,
    558.3 → 1, 558.354 → 3). lib/estimateGrid.js typedPlaces is the same rule."""
    if not isinstance(value, (int, float, Decimal)) or isinstance(value, bool):
        return 2
    q = dec(typed_qty(value)).normalize()
    return max(0, min(TYPED_QTY_PLACES, -q.as_tuple().exponent))


def qty_places(line: dict | None) -> int:
    """The decimals a priced line's quantity prints with: a typed quantity's own (typed_places), else two."""
    line = line or {}
    return typed_places(line.get("qty")) if line.get("qty_typed") else 2


def line_amount(qty, unit_price, places: int = 2) -> float:
    """A line's cost: its printed quantity (2 decimals; a typed quantity's TYPED_QTY_PLACES) × its unit cost at full
    precision, rounded once to the cent. The printed unit cost (rate_places / printed_rate) is for display only."""
    q = dec(qty).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    return float((q * dec(unit_price)).quantize(_CENT, rounding=ROUND_HALF_UP))


def pct_of(rate_pct, base) -> float:
    """rate % of a printed base, to the cent."""
    return cents(dec(rate_pct) / 100 * dec(base))


def with_margin(value, rate_pct) -> Decimal:
    """value ÷ (1 − margin), unrounded; a margin whose markup is a round factor (33.3333% → ×1.5) multiplies by it."""
    factor = margin_factor(rate_pct)
    if factor == round(factor, 2):
        return dec(value) * dec(factor)
    return dec(value) / (1 - dec(max(0, min(95, rate_pct))) / 100)


def line_sell(cost, cost_rates=(), margin_rates=()) -> int:
    """A line's selling price in cents: cost × (1 + each cost step) ÷ (1 − each margin), rounded once."""
    value = dec(cost)
    for rate in cost_rates:
        value *= 1 + dec(rate) / 100
    for rate in margin_rates:
        value = with_margin(value, rate)
    return int((value * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def margin_pct(bid, cost) -> float:
    """Gross margin of a bid over its cost, in percent to one place: (bid - cost) / bid. Callers pass the bid WITHOUT
    sales tax (2026-11-05 parity run: a 7% tax on materials read as 31.5% margin on a bid priced at 33.3%)."""
    return round((bid - cost) / bid * 100, 1) if bid else 0


def line_sell_ops(cost, taxable, ops=(), margin_rates=()) -> int:
    """line_sell with the steps figured before the margins in their order: ("cost", rate) raises the line's cost,
    ("tax", rate) adds that rate of the line's taxable cost (a tax carried in the marked-up price). Rounded once."""
    value, taxed = dec(cost), dec(taxable)
    for kind, rate in ops:
        if kind == "tax":
            value += taxed * dec(rate) / 100
        else:
            value *= 1 + dec(rate) / 100
            taxed *= 1 + dec(rate) / 100
    for rate in margin_rates:
        value = with_margin(value, rate)
    return int((value * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def split_cents(total: int, weights: list[int]) -> list[int]:
    """Whole cents of `total` over `weights` in proportion, the remainder to the largest weight: the parts add up to
    `total` exactly. A cost step's cents over its categories (a 10% escalation of labor + material)."""
    if not weights:
        return []
    largest = max(range(len(weights)), key=lambda i: abs(weights[i]))
    base = sum(weights)
    if not base:
        out = [0] * len(weights)
        out[largest] = total
        return out
    out = [int((Decimal(total) * w / base).quantize(Decimal(1), rounding=ROUND_HALF_UP)) for w in weights]
    out[largest] += total - sum(out)
    return out


def rollup(model, buckets, legacy_travel, steps, *, alternates=True, taxable=None, lines=None):
    """The markup stack over the estimate's lines. `lines`: [{id, category, cost, taxable_cost}], each cost to the cent;
    without them each bucket is one line. Money is carried in whole cents, so every reported figure is a sum of
    printed figures (the rounding rules above). `line_sells` maps each line id to its selling price."""
    steps = normalize_stack(steps)
    import pricing
    if pricing.rounding_method(model) != "per_line":
        return sheet_rollup(model, buckets, legacy_travel, steps, alternates=alternates, taxable=taxable, lines=lines)
    if lines is None:
        taxable_in = buckets if taxable is None else taxable
        lines = [{"id": None, "category": cat, "cost": float(buckets.get(cat, 0) or 0),
                  "taxable_cost": float(taxable_in.get(cat, 0) or 0)}
                 for cat in CATEGORIES if buckets.get(cat) or taxable_in.get(cat)]
    rows = [{"id": l.get("id"), "category": l["category"] if l["category"] in CATEGORIES else "material",
             "cost": to_cents(l["cost"]), "taxable": to_cents(l.get("taxable_cost", l["cost"]))} for l in lines]
    if legacy_travel.get("travel_cost"):
        travel = to_cents(legacy_travel["travel_cost"])
        rows.append({"id": None, "category": "travel", "cost": travel, "taxable": travel})
    by_cat = {cat: [r for r in rows if r["category"] == cat] for cat in CATEGORIES}
    raw = {cat: sum(r["cost"] for r in by_cat[cat]) for cat in CATEGORIES}
    costs = dict(raw)
    sells = dict(raw)
    # Keep taxable dollars themselves. Dividing by net category cost loses tax
    # when an exempt credit cancels taxable work, or creates extreme ratios.
    taxable_costs = {cat: sum(r["taxable"] for r in by_cat[cat]) for cat in CATEGORIES}
    taxable_sells = dict(taxable_costs)
    cost_rates = {cat: [] for cat in CATEGORIES}
    cost_ops = {cat: [] for cat in CATEGORIES}     # cost steps and taxes carried in the price, in stack order
    margin_rates = {cat: [] for cat in CATEGORIES}
    taxable_fees = {cat: 0.0 for cat in CATEGORIES}     # cents: a category's share of a fee, rounded only into a base
    selling_fees = {cat: 0.0 for cat in CATEGORIES}
    fees: list[int] = []
    amounts: dict[str, int] = {}
    report = []
    rounding_adj = 0

    def total() -> int:
        return sum(sells.values()) + sum(fees)

    def priced_lines(cat):
        """Each line's selling price in this category (cents), and the taxable part of it."""
        rs = by_cat[cat]
        if any(margin_rates[cat]):
            ops = cost_ops[cat]
            sold = [line_sell_ops(dec(r["cost"]) / 100, dec(r["taxable"]) / 100, ops, margin_rates[cat]) for r in rs]
            taxed = [s if r["taxable"] == r["cost"] else
                     line_sell_ops(dec(r["taxable"]) / 100, dec(r["taxable"]) / 100, ops, margin_rates[cat])
                     for r, s in zip(rs, sold)]
            return sold, taxed
        # no margin: a line sells at its cost, with its share of the category's cost-step cents
        sold = split_cents(costs[cat], [r["cost"] for r in rs]) if cost_ops[cat] else [r["cost"] for r in rs]
        return sold, [s if r["taxable"] == r["cost"] else r["taxable"] for r, s in zip(rs, sold)]

    for step in steps:
        cats = step["categories"]
        before = total()
        rate = dec(step.get("rate_pct", 0))
        amount = 0
        if step["kind"] == "cost":
            base = sum(costs[c] for c in cats)
            amount = to_cents(rate * base / 10000)
            for cat, share in zip(cats, split_cents(amount, [costs[c] for c in cats])):
                was = costs[cat]
                costs[cat] += share
                sells[cat] = costs[cat]
                taxable_costs[cat] += share if taxable_costs[cat] == was else to_cents(rate * taxable_costs[cat] / 10000)
                taxable_sells[cat] = taxable_costs[cat]
                cost_rates[cat].append(step.get("rate_pct", 0))
                cost_ops[cat].append(("cost", step.get("rate_pct", 0)))
        elif step["kind"] == "tax" and step["basis"] == TAX_IN_COST:
            # rate x each category's taxable cost, rounded once per category and added to its cost: the margins then
            # mark it up with the material (normalize_stack keeps this step before them). Never a fee row of its own.
            base = sum(taxable_costs[c] for c in cats)
            for cat in cats:
                share = to_cents(rate * taxable_costs[cat] / 10000)
                amount += share
                costs[cat] += share
                sells[cat] = costs[cat]
                cost_ops[cat].append(("tax", step.get("rate_pct", 0)))
        elif step["kind"] == "margin":
            base = sum(sells[c] for c in cats)
            for cat in cats:
                margin_rates[cat].append(step["rate_pct"])
                if any(margin_rates[cat]):
                    sold, taxed = priced_lines(cat)
                    sells[cat], taxable_sells[cat] = sum(sold), sum(taxed)
            amount = sum(sells[c] for c in cats) - base
        elif step["kind"] in ("sell", "tax"):
            values = costs if step["basis"] == "cost" else {c: sells[c] + selling_fees[c] for c in CATEGORIES}
            if step["kind"] == "tax":
                tax_values = taxable_costs if step["basis"] == "cost" else {
                    c: taxable_sells[c] + taxable_fees[c] for c in CATEGORIES}
                base = to_cents(sum(tax_values[c] for c in cats) / 100)
            else:
                base = before if step["basis"] == "total" else to_cents(sum(values[c] for c in cats) / 100)
            amount = to_cents(rate * base / 10000)
            fees.append(amount)
            if step["kind"] == "sell":
                weight = sum(sells[c] for c in cats)
                for cat in cats:
                    selling_fees[cat] += amount * (sells[cat] / weight if weight else 1 / len(cats))
                    if weight:
                        taxable_fees[cat] += amount * taxable_sells[cat] / weight
                    else:
                        # Net zero taxable and exempt balances still carry
                        # separate taxable fees on the stated cost/sell basis.
                        taxable_fees[cat] += float(rate / 100) * (taxable_costs[cat] if step["basis"] == "cost"
                            else taxable_sells[cat] + taxable_fees[cat])
        else:
            base = before
            increment = to_cents(step["round_to"])
            if alternates and increment > 0 and before > 0:
                rounded = math.ceil(before / increment - 1e-9) * increment
                amount = rounding_adj = rounded - before
                fees.append(amount)
        amounts[step["id"]] = amounts.get(step["id"], 0) + amount
        report.append({**step, "base": base / 100, "amount": amount / 100, "total": total() / 100})

    line_sells: dict[str, float] = {}
    for cat in CATEGORIES:
        for r, s in zip(by_cat[cat], priced_lines(cat)[0]):
            if r["id"] is not None:
                line_sells[r["id"]] = round(line_sells.get(r["id"], 0) + s / 100, 2)
    bid = total() / 100
    cost_raw = sum(costs.values())
    hard = ("material", "equipment", "subcontract", "other")
    hard_cost = sum(costs[c] for c in hard)
    hard_bid = sum(sells[c] for c in hard)
    # The established two-section document interface carries all nonlabor work;
    # category detail remains available separately for v2 summaries/exports.
    lm_cost = cost_raw - costs["travel"]
    lm_bid = sells["labor"] + hard_bid
    tax = sum(amounts.get(s["id"], 0) for s in steps if s["kind"] == "tax" and s["basis"] != TAX_IN_COST)
    tax_in_cost = sum(amounts.get(s["id"], 0) for s in steps if s["kind"] == "tax" and s["basis"] == TAX_IN_COST)
    return {
        **legacy_travel,
        "labor_cost": raw["labor"] / 100, "material_cost": sum(raw[c] for c in hard) / 100,
        "hard_material_cost": hard_cost / 100, "labor_bid": sells["labor"] / 100,
        "hard_material_bid": hard_bid / 100, "material_bid": (hard_bid + sells["travel"]) / 100,
        "travel_cost": sells["travel"] / 100,
        "cost": cost_raw / 100, "bid_total": bid,
        "freight": amounts.get("freight", 0) / 100, "tax": tax / 100,
        # a tax carried in the marked-up price: already inside the category costs and sells (never added again)
        **({"tax_in_cost": tax_in_cost / 100} if tax_in_cost else {}),
        "overhead": amounts.get("overhead", 0) / 100, "contingency": amounts.get("contingency", 0) / 100,
        "bond": amounts.get("bond", 0) / 100, "profit": amounts.get("profit", 0) / 100,
        "escalation": amounts.get("escalation", 0) / 100, "rounding_adj": rounding_adj / 100,
        "blended_margin_pct": margin_pct(bid, cost_raw / 100),   # historical: the bid INCLUDING tax (goldens pin it)
        # sales tax is collected for the state, not earned: the margin an estimator set is figured without it
        "margin_excl_tax_pct": margin_pct(bid - tax / 100, cost_raw / 100),
        "tax_rate_pct": sum(s["rate_pct"] for s in steps if s["kind"] == "tax" and s["basis"] != TAX_IN_COST),
        "round_to": next((s["round_to"] for s in steps if s["kind"] == "round"), 0),
        "lm_margin_pct": round((lm_bid - lm_cost) / lm_bid * 100, 1) if lm_bid else 0,
        "markup_steps": report,
        "category_bids": {cat: sells[cat] / 100 for cat in CATEGORIES},
        "category_costs": {cat: costs[cat] / 100 for cat in CATEGORIES},
        "line_sells": line_sells,
        # every figure above is a sum of printed figures: nothing downstream moves a cent (proposal_export.breakdown)
        "rounding": "per_line",
    }


def sheet_round(value) -> float:
    """A reported figure as the company bid sheet (Spline's engine) rounds it: Python's round(float, 2)."""
    return round(float(value), 2)


def sheet_rollup(model, buckets, legacy_travel, steps, *, alternates=True, taxable=None, lines=None):
    """The markup stack the way the company bid sheet (Spline) figures it, pricing.rounding_method:
      "sheet"      every line's quantity x unit cost is carried unrounded through freight, tax, margins and fees; each
                   reported figure (a category's cost and sell, each tax and markup) and the bid total are rounded
                   once from the unrounded values (the bid sheet's total cell). Printed rows can then miss the total
                   by a cent; the proposal reconciles it onto a row (proposal_export._reconcile).
      "sheet_rows" each line's extended cost to the cent (as the sheet prints it), each row rounded once from those,
                   and the bid is the sum of the printed rows (the sent proposal's way).
    Rounding is Python's round(float, 2), as Spline's engine. Same result keys as rollup."""
    if lines is None:
        taxable_in = buckets if taxable is None else taxable
        lines = [{"id": None, "category": cat, "cost": float(buckets.get(cat, 0) or 0),
                  "taxable_cost": float(taxable_in.get(cat, 0) or 0)}
                 for cat in CATEGORIES if buckets.get(cat) or taxable_in.get(cat)]
    rows = [{"id": l.get("id"), "category": l["category"] if l["category"] in CATEGORIES else "material",
             "cost": dec(l.get("exact", l["cost"])),
             "taxable": dec(l.get("taxable_exact", l.get("taxable_cost", l["cost"])))} for l in lines]
    if legacy_travel.get("travel_cost"):
        travel = dec(legacy_travel["travel_cost"])
        rows.append({"id": None, "category": "travel", "cost": travel, "taxable": travel})
    by_cat = {cat: [r for r in rows if r["category"] == cat] for cat in CATEGORIES}
    raw = {cat: sum((r["cost"] for r in by_cat[cat]), Decimal(0)) for cat in CATEGORIES}
    costs, sells = dict(raw), dict(raw)
    taxable_costs = {cat: sum((r["taxable"] for r in by_cat[cat]), Decimal(0)) for cat in CATEGORIES}
    taxable_sells = dict(taxable_costs)
    factor = {cat: Decimal(1) for cat in CATEGORIES}          # a line's sell = cost x factor + taxable x tax_factor
    tax_factor = {cat: Decimal(0) for cat in CATEGORIES}
    selling_fees = {cat: Decimal(0) for cat in CATEGORIES}
    taxable_fees = {cat: Decimal(0) for cat in CATEGORIES}
    margined = {cat: False for cat in CATEGORIES}
    fees: list[Decimal] = []
    amounts: dict[str, Decimal] = {}
    report = []
    rounding_adj = Decimal(0)

    def total() -> Decimal:
        return sum(sells.values(), Decimal(0)) + sum(fees, Decimal(0))

    for step in steps:
        cats = step["categories"]
        rate = dec(step.get("rate_pct", 0)) / 100
        amount = Decimal(0)
        before = total()
        base = Decimal(0)
        if step["kind"] == "cost":
            base = sum((costs[c] for c in cats), Decimal(0))
            for cat in cats:
                amount += costs[cat] * rate
                costs[cat] *= 1 + rate
                taxable_costs[cat] *= 1 + rate
                sells[cat], taxable_sells[cat] = costs[cat], taxable_costs[cat]
                factor[cat] *= 1 + rate
                tax_factor[cat] *= 1 + rate
        elif step["kind"] == "tax" and step["basis"] == TAX_IN_COST:
            base = sum((taxable_costs[c] for c in cats), Decimal(0))
            for cat in cats:
                share = taxable_costs[cat] * rate
                amount += share
                costs[cat] += share
                sells[cat] = costs[cat]
                tax_factor[cat] += factor[cat] * rate
        elif step["kind"] == "margin":
            base = sum((sells[c] for c in cats), Decimal(0))
            for cat in cats:
                if step["rate_pct"]:
                    margined[cat] = True
                    sells[cat] = with_margin(sells[cat], step["rate_pct"])
                    taxable_sells[cat] = with_margin(taxable_sells[cat], step["rate_pct"])
                    k = with_margin(Decimal(1), step["rate_pct"])
                    factor[cat] *= k
                    tax_factor[cat] *= k
            amount = sum((sells[c] for c in cats), Decimal(0)) - base
        elif step["kind"] in ("sell", "tax"):
            if step["kind"] == "tax":
                values = taxable_costs if step["basis"] == "cost" else {c: taxable_sells[c] + taxable_fees[c] for c in CATEGORIES}
                base = sum((values[c] for c in cats), Decimal(0))
            else:
                values = costs if step["basis"] == "cost" else {c: sells[c] + selling_fees[c] for c in CATEGORIES}
                base = before if step["basis"] == "total" else sum((values[c] for c in cats), Decimal(0))
            amount = base * rate
            fees.append(amount)
            if step["kind"] == "sell":
                weight = sum((sells[c] for c in cats), Decimal(0))
                for cat in cats:
                    share = sells[cat] / weight if weight else Decimal(1) / len(cats)
                    selling_fees[cat] += amount * share
                    taxable_fees[cat] += amount * (taxable_sells[cat] / weight if weight else 0)
        else:
            base = before
            increment = dec(step["round_to"])
            if alternates and increment > 0 and before > 0:
                rounded = math.ceil(dec(sheet_round(before)) / increment - Decimal("1e-9")) * increment
                amount = rounding_adj = rounded - dec(sheet_round(before))
                fees.append(amount)
        amounts[step["id"]] = amounts.get(step["id"], Decimal(0)) + amount
        report.append({**step, "base": sheet_round(base), "amount": sheet_round(amount), "total": sheet_round(total())})

    line_sells: dict[str, float] = {}
    for cat in CATEGORIES:
        for r in by_cat[cat]:
            if r["id"] is not None:
                sold = r["cost"] * factor[cat] + r["taxable"] * tax_factor[cat]
                line_sells[r["id"]] = sheet_round(dec(line_sells.get(r["id"], 0)) + sold)
    import pricing
    if pricing.rounding_method(model) == "sheet_rows":
        # the sent proposal's way: the bid is the sum of its printed rows, each rounded once
        bid = round(sum(sheet_round(v) for v in sells.values()) + sum(sheet_round(f) for f in fees), 2)
    else:
        bid = sheet_round(total())   # the bid sheet's own total cell: rounded once from the unrounded sum
    cost_raw = sum(costs.values(), Decimal(0))
    hard = ("material", "equipment", "subcontract", "other")
    hard_cost = sum((costs[c] for c in hard), Decimal(0))
    hard_bid = sum((sells[c] for c in hard), Decimal(0))
    lm_cost = cost_raw - costs["travel"]
    lm_bid = sells["labor"] + hard_bid
    tax = sum((amounts.get(s["id"], Decimal(0)) for s in steps if s["kind"] == "tax" and s["basis"] != TAX_IN_COST), Decimal(0))
    tax_in_cost = sum((amounts.get(s["id"], Decimal(0)) for s in steps if s["kind"] == "tax" and s["basis"] == TAX_IN_COST), Decimal(0))
    return {
        **legacy_travel,
        "labor_cost": sheet_round(raw["labor"]), "material_cost": sheet_round(sum((raw[c] for c in hard), Decimal(0))),
        "hard_material_cost": sheet_round(hard_cost), "labor_bid": sheet_round(sells["labor"]),
        "hard_material_bid": sheet_round(hard_bid), "material_bid": sheet_round(hard_bid + sells["travel"]),
        "travel_cost": sheet_round(sells["travel"]),
        "cost": sheet_round(cost_raw), "bid_total": bid,
        "freight": sheet_round(amounts.get("freight", 0)), "tax": sheet_round(tax),
        **({"tax_in_cost": sheet_round(tax_in_cost)} if tax_in_cost else {}),
        "overhead": sheet_round(amounts.get("overhead", 0)), "contingency": sheet_round(amounts.get("contingency", 0)),
        "bond": sheet_round(amounts.get("bond", 0)), "profit": sheet_round(amounts.get("profit", 0)),
        "escalation": sheet_round(amounts.get("escalation", 0)), "rounding_adj": sheet_round(rounding_adj),
        "blended_margin_pct": margin_pct(bid, float(cost_raw)),
        "margin_excl_tax_pct": margin_pct(float(total() - tax), float(cost_raw)),
        "tax_rate_pct": sum(s["rate_pct"] for s in steps if s["kind"] == "tax" and s["basis"] != TAX_IN_COST),
        "round_to": next((s["round_to"] for s in steps if s["kind"] == "round"), 0),
        "lm_margin_pct": margin_pct(float(lm_bid), float(lm_cost)),
        "markup_steps": report,
        "category_bids": {cat: sheet_round(sells[cat]) for cat in CATEGORIES},
        "category_costs": {cat: sheet_round(costs[cat]) for cat in CATEGORIES},
        "line_sells": line_sells,
        # unrounded through the total: the proposal reconciles a printed row's cent to the bid (not "per_line")
        "rounding": "sheet",
    }
