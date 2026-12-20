"""Bid Readiness — a one-glance "is this bid safe to send?" check over the model.

Reads the parsed worksheet (RFIs, estimate lines, scope, margin, partial-scope flag)
and the project record (GC contact) and returns a graded checklist. Pure/read-only.

Levels: ``ready`` (all clear) · ``warn`` (bid-able with stated assumptions) ·
``block`` (something would make the bid unsafe to send as-is).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone


def _enum(v, default: str = "") -> str:
    return v.value if hasattr(v, "value") else str(v or default)


_MEASURE_FIELDS = ("area_sf", "perimeter_lf", "wall_sf", "count", "joint_lf", "seam_lf", "steps", "volume_cy")


def _is_measured(scope_item) -> bool:
    """Does this scope item carry a quantity anything could price? Any measure field, because
    a base is bought by perimeter_lf and a stair nosing by count — an area_sf-only test reads
    every linear and count condition as unmeasured."""
    m = getattr(scope_item, "measure", None)
    if m is None:
        return False
    for f in _MEASURE_FIELDS:
        try:
            if float(getattr(m, f, 0) or 0) > 0:
                return True
        except (TypeError, ValueError):
            continue
    return False


_COVERING_WORDS = re.compile(r"\b(siding|lap|clapboard|plank|shake|shingle|panel|cladding|board and batten|board & batten)\b", re.I)
_AREA_UNITS = {"sf", "sq", "sy", "sqft", "square", "squares"}
_PIECE_UNITS = {"ea", "pc", "pcs", "piece", "pieces", "each"}


def _siding_priced_twice(lines) -> list:
    """[(tag, area item, area unit, piece item, piece unit)]: within one finish tag, a covering priced by area (the
    finish line) and another covering line counted in pieces. Pieces of siding are the same material as its SF."""
    by_tag: dict[str, list] = {}
    for l in lines:
        if getattr(l, "price_tbd", False) or getattr(l, "needs_qty", False) or getattr(l, "owner_furnished", False):
            continue
        by_tag.setdefault(getattr(l, "finish_tag", "") or "", []).append(l)
    out = []
    for tag, group in by_tag.items():
        area = next((l for l in group if getattr(l, "role", "") == "finish" and str(getattr(l, "unit", "")).lower() in _AREA_UNITS), None)
        if area is None or not _COVERING_WORDS.search(str(getattr(area, "item", "") or "")):
            continue
        for l in group:
            if l is not area and str(getattr(l, "unit", "")).lower() in _PIECE_UNITS and _COVERING_WORDS.search(str(getattr(l, "item", "") or "")) \
                    and not re.search(r"trim|corner|starter|j-?channel|flashing|nail|fastener|caulk|sealant", str(getattr(l, "item", "") or ""), re.I):
                out.append((tag or "siding", area.item, str(area.unit), l.item, str(l.unit)))
                break
    return out


def slope_counts_twice(cond: dict) -> bool:
    """An Insulation roof-board condition whose card applies the pitch's slope factor AND whose own multiplier is not 1: the
    slope would count twice (pass 2 insulation: a x1.0541 roof inflated a 9,625 SF roof to 10,146 SF)."""
    inputs = cond.get("trade_inputs") or {}
    try:
        mult = float(cond.get("multiplier") if cond.get("multiplier") not in (None, "") else 1)
    except (TypeError, ValueError):
        return False
    tag = str(cond.get("finish_tag") or "").upper()
    board = inputs.get("kind") == "roof_board" or (not inputs.get("kind") and (tag.startswith("INS-BOARD") or tag.startswith("RI-")))
    return (str(cond.get("trade") or "").lower() == "insulation" and board and str(inputs.get("pitch") or "").strip() != ""
            and abs(mult - 1) > 1e-9)


BLENDED_LABOR = "Blended labor rate"   # the name Setup › Labor saves a blended rate under (LaborSheet.jsx BLENDED)
_HOUR_UNITS = {"hr", "hrs", "hour", "hours", "mh", "mhr", "manhour", "manhours", "man-hour", "man-hours"}


def setup_labor_rate(book: dict | None = None) -> dict | None:
    """The company's own hourly labor rate from setup: the blended rate Setup › Labor saves, else the only labor class
    there is. {"id", "name", "rate"} (loaded: burden, fringe and overtime in), or None when there is none or several.
    Never applied by itself (founder 2026-11-30): readiness offers it, the person chooses."""
    import costbook
    try:
        book = book if book is not None else costbook.load()
        classes = [c for c in (book.get("labor_classes") or {}).values()
                   if isinstance(c, dict) and float(c.get("base_wage") or 0) > 0]
    except Exception:  # noqa: BLE001 - no library: no offer
        return None
    pick = [c for c in classes if str(c.get("name") or "").strip().lower() == BLENDED_LABOR.lower()]
    if not pick and len(classes) == 1:
        pick = classes
    if not pick:
        return None
    c = pick[0]
    rate = costbook.shown_loaded_rate(c)  # as Settings › Company › Labor rates shows it
    return {"id": c.get("id") or "", "name": c.get("name") or "", "rate": rate} if rate > 0 else None


def worker_labor_rates(book: dict | None = None) -> dict | None:
    """The company's worker rates when it has several and no blended rate (Setup › Labor's "Worker rates": a $29/hr
    apprentice to a $66/hr foreman), for the offer to choose from: {"workers": [{"id", "name", "rate"}] cheapest first,
    each loaded as costbook.shown_loaded_rate (the rates page's figure), "blended": {"rate", "n", "low", "high"} their plain average}. None with a setup
    rate (setup_labor_rate offers that) or fewer than two rates. Never applied by itself (founder 2026-11-30): the person
    picks the average or one worker's rate (QA 2026-12-15: "No company labor rate yet" beside $29-$66/hr worker rates)."""
    import costbook
    if setup_labor_rate(book) is not None:
        return None
    try:
        book = book if book is not None else costbook.load()
        classes = [c for c in (book.get("labor_classes") or {}).values()
                   if isinstance(c, dict) and float(c.get("base_wage") or 0) > 0]
    except Exception:  # noqa: BLE001 - no library: no offer
        return None
    workers = []
    for c in classes:
        rate = costbook.shown_loaded_rate(c)  # as Settings › Company › Labor rates shows it (QA: $66.62 vs $66.63)
        if rate > 0:
            workers.append({"id": c.get("id") or "", "name": str(c.get("name") or "").strip(), "rate": rate})
    if len(workers) < 2:
        return None
    workers.sort(key=lambda w: (w["rate"], w["name"].lower()))
    rates = [w["rate"] for w in workers]
    return {"workers": workers,
            "blended": {"rate": costbook.round_cents_js(sum(rates) / len(rates)), "n": len(rates), "low": rates[0], "high": rates[-1]}}


def labor_unpriced(model, pricing: dict | None) -> list[dict]:
    """Labor lines that carry no labor cost: unpriced, the $1.00 placeholder, or $0.00 without a $0 the person typed. Each with ``label`` (the
    label it prices under), ``finish_tag``, ``unit``, and ``hours_per_unit`` when the line or its cost item states one
    (what turns an hourly rate into a price per unit)."""
    if pricing is None:
        return []
    import costbook
    import pricing as pricing_mod
    try:
        items = (costbook.load().get("items") or {})
    except Exception:  # noqa: BLE001
        items = {}
    by_id = {ln.id: ln for ln in getattr(model, "estimate_lines", []) or []}
    out = []
    for line in pricing.get("lines", []) or []:
        if line.get("role") != "labor" and line.get("cost_category") != "labor":
            continue
        if line.get("by_owner") or line.get("by_others") or line.get("needs_qty") or line.get("installed"):
            continue
        if line.get("matched_by") in ("override", "installed_included", "by_owner", "by_others"):
            continue   # a rate the person typed, $0.00 included, is their price
        ext = line.get("extended")
        # the $1.00-per-unit placeholder (pricing_stub) is quantity wearing a dollar sign, not a labor price
        if ext is not None and float(ext) != 0 and line.get("matched_by") != "stub":
            continue
        if not (line.get("qty") or 0):
            continue
        ln = by_id.get(line.get("id"))
        label = pricing_mod._norm(pricing_mod._price_label(ln)) if ln is not None else pricing_mod._norm(line.get("item") or "")
        per = line.get("hours_per_unit")
        ref = line.get("cost_item_ref") or getattr(ln, "cost_item_ref", "") or ""
        item = items.get(ref) if ref else None
        if per in (None, "") and item and str(item.get("unit") or "").lower() == str(line.get("unit") or "").lower():
            per = item.get("hours_per_unit")
        try:
            per = float(per) if per not in (None, "") and float(per) > 0 else None
        except (TypeError, ValueError):
            per = None
        if per is None and str(line.get("unit") or "").strip().lower() in _HOUR_UNITS:
            per = 1.0
        # the line's own Library labor item (chosen on its build-up, or its material's labor twin) that states hours and
        # waits for a rate (a price book's labor twin): the offer gives that item the setup labor class, so it prices
        # hours x the rate wherever it is used. A labor line found by name keeps the project's labor rate edit.
        chosen = bool(line.get("labor_twin_of")) or bool(ln is not None and getattr(ln, "cost_item_ref", "") == ref)
        twin = item if chosen and item and item.get("category") == "labor" and item.get("unit_cost") in (None, "") \
            and not item.get("labor_class_id") and not item.get("crew_id") and per is not None else None
        out.append({"id": line.get("id"), "item": line.get("item") or "", "label": label,
                    "finish_tag": line.get("finish_tag") or "", "unit": line.get("unit") or "", "hours_per_unit": per,
                    **({"item_id": twin.get("id") or ref} if twin else {}),
                    # a line typed on the estimate (an add-on) prices from its own rate, not a project labor rate by label
                    **({"addon_id": line["addon_id"], "addon_part": line.get("addon_part") or "item"} if line.get("addon_id") else {})})
    return out


def labor_offer(model, pricing: dict | None, book: dict | None = None) -> dict | None:
    """The readiness check for labor with no cost, and the one-click offer of the setup rate (never applied by itself).
    None when every labor line is priced."""
    missing = labor_unpriced(model, pricing)
    if not missing:
        return None
    n = len(missing)
    names = ", ".join(sorted({m["item"] for m in missing if m["item"]})[:6])
    detail = f"Labor not priced on {n} line{'' if n == 1 else 's'}" + (f": {names}" if names else "") + "."
    setup = setup_labor_rate(book)
    usable = [m for m in missing if m["hours_per_unit"]]
    check = {"key": "labor_unpriced", "label": "Labor priced", "status": "warn", "count": n, "lines": [m["id"] for m in missing]}
    # each line's own hours, for the offer on the estimate line itself (final walk 2026-12-15: a labor line with hours and
    # no rate showed no offer unless it came from a price book's labor twin), with or without a setup rate to offer
    if usable:
        check["hours"] = [{"line": m["id"], "hours_per_unit": m["hours_per_unit"], "unit": m["unit"]} for m in usable]
    def edits_at(rate):
        return [{"label": m["label"], "finish_tags": [m["finish_tag"]] if m["finish_tag"] else [], "unit": m["unit"],
                 **({"rate": round(m["hours_per_unit"] * rate, 4)} if rate is not None else {}),
                 "hours_per_unit": m["hours_per_unit"], "line": m["id"],
                 **({"item_id": m["item_id"]} if m.get("item_id") else {}),
                 **({"addon_id": m["addon_id"], "addon_part": m["addon_part"]} if m.get("addon_id") else {})}
                for m in usable]
    workers = worker_labor_rates(book) if not setup and usable else None
    if setup and usable:
        edits = edits_at(setup["rate"])
        rest = n - len(usable)
        detail += (f" Your setup labor rate is ${setup['rate']:,.2f}/hr; using it prices "
                   f"{len(usable)} of them from their hours per unit."
                   + (f" {rest} more need hours per unit or a production rate first." if rest else ""))
        check["action"] = {"kind": "use_setup_labor_rate", "rate": setup["rate"], "labor_class": setup["name"], "labor_class_id": setup["id"],
                           "label": f"Use your setup labor rate (${setup['rate']:,.2f}/hr)", "edits": edits}
    elif workers:
        # several worker rates and no blended one: offered to choose from, each line's edit priced by the choice (its
        # hours per unit x the rate picked), never applied by itself
        b = workers["blended"]
        detail += (f" You have {b['n']} worker rates (${b['low']:,.2f}-${b['high']:,.2f}/hr) and no blended rate: use their "
                   f"average (${b['rate']:,.2f}/hr) or one worker's rate to price {len(usable)} of them from their hours per unit.")
        check["choose"] = {**workers, "edits": edits_at(None)}
    elif setup:
        detail += (f" Your setup labor rate is ${setup['rate']:,.2f}/hr, but these lines state no hours per unit to "
                   "apply it to: choose a production rate or type the labor price on each.")
    else:
        detail += " Set your labor rate in Setup › Labor, or type the labor price on each line."
    check["detail"] = detail
    return check


def _carried(tag: str, scope, links: dict, pricing: dict | None) -> bool:
    """Is a schedule condition's work in the bid although nothing is drawn on it: a measured scope item or a priced line
    with a quantity under its tag (or its tag as a word: "CPT Carpet tile"), the scope item it links to measured or priced,
    or a measured / priced condition renamed to the plain words its code names ("Carpet tile 24x24" for CPT, "Gypsum
    board" for GWB). A condition whose own tag is another code is never taken for it."""
    import proposal_export as px
    from modules.estimator_guide.extract_merge import norm_tag
    key, link = norm_tag(tag), links.get(tag)
    words = (px._letters_kind(tag) or px._SPELLED.get(re.sub(r"\d+[A-Z]?$", "", px.tag_key(tag)), "")).lower()

    def same(own_tag, name="") -> bool:
        own = str(own_tag or "")
        if norm_tag(own) == key or key in {norm_tag(w) for w in re.split(r"[\s,;:/()]+", own) if w}:
            return True
        # renamed to words: the code's own words start its tag or its item ("CPT" → carpet: "Carpet tile 24x24")
        return bool(words) and px.wordy(own) and any(str(x or "").lower().startswith(words) for x in (own, name))
    for s in scope or []:
        if _is_measured(s) and ((link and getattr(s, "id", "") == link) or same(getattr(s, "finish_tag", ""))):
            return True
    for ln in (pricing or {}).get("lines") or []:
        if not isinstance(ln, dict) or ln.get("needs_qty") or not float(ln.get("qty") or 0) > 0:
            continue
        if (link and ln.get("scope_item_ref") == link) or same(ln.get("finish_tag"), ln.get("item")):
            return True
    return False


def price_and_overhead_checks(pricing, *, today: date, stale_days: float) -> list[dict]:
    """Check included lines only. An advisory never adds an estimated cost."""
    def day(value):
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None

    expired, stale = [], []
    labor_trades, labels = set(), {}
    for line in pricing.get("lines") or []:
        if not line.get("extended") or not line.get("qty") or any(
                line.get(k) for k in ("by_owner", "by_others", "unassigned", "left_out", "responsibility_pending")):
            continue
        label = str(line.get("item") or line.get("id") or "")
        if line.get("matched_by") in ("costbook", "costbook_ref"):
            until, as_of = day(line.get("price_valid_until")), day(line.get("price_as_of"))
            if until and until < today:
                expired.append(f"{label} ({until})")
            elif as_of and (today - as_of).days > stale_days:
                stale.append(f"{label} ({as_of})")
        trade = str(line.get("trade") or "").strip().lower()
        if trade and line.get("cost_category") == "labor":
            labor_trades.add(trade)
        labels.setdefault(trade, []).append(label)

    checks = []
    for key, items, status, title in [
        ("expired_prices", expired, "block", "Expired supplier prices"),
        ("stale_prices", stale, "warn", "Older library prices"),
    ]:
        if items:
            examples = ", ".join(dict.fromkeys(items[:5]))
            checks.append(dict(key=key, status=status, label=title,
                               detail=f"Review {len(items)} priced line(s) before sending. Refresh the rate or enter a project price. {examples}"))
    # Shared allowances can cover multiple trades. Check for a group of
    # omissions to avoid nagging on every bid that bundles a single service.
    groups = [
        ("mobilization", r"\b(?:de)?mobili[sz]\w*|\bsite setup\b"),
        ("supervision", r"\b(?:supervis\w*|foreman|superintendent)\b"),
        ("cleanup or closeout", r"\b(?:clean[- ]?up|cleaning|punch(?:list)?|close[- ]?out|protection)\b"),
    ]
    gaps = []
    for trade in sorted(labor_trades):
        text = " ".join(labels.get(trade, []) + labels.get("", []) + labels.get("general", []))
        missing = [name for name, pattern in groups if not re.search(pattern, text, re.I)]
        if len(missing) >= 2:
            gaps.append(f"{trade} ({', '.join(missing)})")
    if gaps:
        checks.append(dict(key="overhead_review", status="warn", label="Review job overhead",
                           detail="No separate lines found for " + ", ".join(gaps) +
                           ". Check whether these costs are included in your rates. No costs were added."))
    return checks


def compute(model, project: dict | None = None, takeoff: dict | None = None,
            pricing: dict | None = None) -> dict:
    """`takeoff` — what the CANVAS holds, which is not in the model: ``shape_count`` and
    ``traced_tags`` {finish_tag: shape_count}. Supplied by the endpoint (readiness itself
    stays pure); absent, the commit check simply doesn't run. `pricing` — the price
    source's identity (``{"stub": bool}``), same contract: endpoint-supplied or skipped."""
    project = project or {}
    checks: list[dict] = []

    def add(key: str, label: str, status: str, detail: str = "") -> None:
        checks.append({"key": key, "label": label, "status": status, "detail": detail})

    # ── RFIs: information, never a stop (2026-10-21) ──────────────────
    # An RFI is a question a person sent to the GC/architect; the estimate keeps moving and carries the
    # assumption stated on it. Nothing is a "blocking" RFI any more, and an engine's old unsent suggestion
    # does not count.
    from modules.estimator_guide.model import person_rfis
    rfis = person_rfis(model)
    open_rfis = [r for r in rfis if _enum(getattr(r, "status", None), "open") != "resolved"]
    if open_rfis:
        add("rfis_open", "RFIs out", "ok",
            f"{len(open_rfis)} RFI(s) awaiting an answer — the bid carries the assumption stated on each.")

    # ── estimate lines ────────────────────────────────────────────────────────
    lines = list(getattr(model, "estimate_lines", []) or [])
    tbd = [l for l in lines if getattr(l, "price_tbd", False)]
    needs_qty = [l for l in lines if getattr(l, "needs_qty", False) and not getattr(l, "price_tbd", False)]
    if tbd:
        add("price_tbd", "Products specified", "warn",
            f"{len(tbd)} line(s) price-TBD — pick the product or type a rep quote to price it "
            "(the other lines are already counted; only these wait).")
    if needs_qty:
        add("quantities", "Quantities entered", "warn",
            f"{len(needs_qty)} line(s) still need a measured quantity.")

    # ── one material, two priced lines (Pass 2 siding): a covering priced by area AND again by pieces ────────────────
    twice = _siding_priced_twice(lines)
    if twice:
        add("same_material_twice", "Same material priced twice", "warn",
            "; ".join(f"{tag}: '{area}' ({a_unit.upper()}) and '{pcs}' ({p_unit.upper()}) are the same siding" for tag, area, a_unit, pcs, p_unit in twice)
            + ". Lap pieces are a count of the siding SF, not a second line: price one of them and remove or zero the other.")

    # ── concrete the takeoff measured but no line carries (coordinator 2026-11-21, Pass 2 sitework) ──────────
    # A kept pour's volume reaches the bid only through a concrete line (the card's ready-mix row, a priced item on the condition, or a
    # line added from the takeoff). A strip and pads whose condition held no item were 28 CY short of the bid with nothing saying so.
    unlined = []
    for si in (s for s in getattr(model, "scope_items", []) or [] if not getattr(s, "excluded", False)):
        vol = float(getattr(getattr(si, "measure", None), "volume_cy", None) or 0)
        if vol <= 0:
            continue
        have = any(getattr(l, "scope_item_ref", "") == si.id and str(getattr(l, "unit", "")).lower() == "cy" and (getattr(l, "qty", None) or 0) > 0
                   for l in getattr(model, "estimate_lines", []) or [])
        have = have or any(str(getattr(a, "qty_from", "") or "").startswith(f"{si.id}:") and str(getattr(a, "unit", "")).lower() == "cy"
                           for a in getattr(model, "addons", []) or [])
        if not have:
            unlined.append((getattr(si, "finish_tag", "") or si.id, vol))
    if unlined:
        total = sum(v for _t, v in unlined)
        add("concrete_unpriced", "Concrete priced", "warn",
            f"{total:,.2f} CY of concrete not priced: kept volume with no concrete line ("
            + ", ".join(f"{tag} {v:,.2f} CY" for tag, v in unlined[:6]) + "). Add the card's ready-mix row, price a concrete item on the condition, "
            "or add a line from the takeoff.")

    # ── scope present ─────────────────────────────────────────────────────────
    scope = list(getattr(model, "scope_items", []) or [])
    in_bid = [s for s in scope if not getattr(s, "excluded", False)]
    if not scope:
        add("scope", "Scope captured", "block", "No scope items yet — parse a planset or import a takeoff.")
    elif not in_bid:
        add("scope", "Scope captured", "block", "Every scope item is excluded — nothing is in the bid.")
    else:
        add("scope", "Scope captured", "ok", f"{len(in_bid)} scope item(s) in the bid.")

    from modules.estimator_guide.alternates import item_in
    from types import SimpleNamespace
    import package_cost_policy
    current_packages = package_cost_policy.packages(project)
    scopes_by_id = {s.id: s for s in scope}
    owned_products = {p.id for p in getattr(model, "products", None) or [] if p.owner_furnished}
    for si in in_bid:
        if getattr(model, "labor_only", False) or si.product_ref in owned_products:
            continue
        policy = package_cost_policy.for_line(SimpleNamespace(scope_item_ref=si.id, role="finish"), scopes_by_id, current_packages, "material")
        if policy.get("package_material_by_owner") or policy.get("by_others"):
            continue
        rows = [r for r in (si.buildup or []) if item_in(r, None)]
        if "stock roll" in (getattr(si.measure, "roll_plan_note", "") or ""):
            add("roll_stock_" + si.id, "Carpet cuts fit stock", "block", f"{si.finish_tag}: a cut is longer than the stock roll. Split it with a cross-seam or choose the correct stock before sending.")
        if any(s in (getattr(si.measure, "roll_plan_note", "") or "") for s in ("pattern column", "inconsistent")):
            add("roll_layout_" + si.id, "Roll layout verified", "block", f"{si.finish_tag}: " + si.measure.roll_plan_note)
        orders = getattr(si.measure, "tile_sku_orders", []) or []
        if len(orders) > 1:
            bindings = [r.purchase_calculation.tile_sku_id for r in rows if r.role == "finish" and r.purchase_calculation and r.purchase_calculation.tile_sku_id]
            missing = [str(o.get("name") or o["sku_id"]) for o in orders if o["sku_id"] not in bindings]
            duplicate = len(bindings) != len(set(bindings))
            if missing or duplicate:
                add("tile_skus_" + si.id, "Every tile SKU carried", "block",
                    f"{si.finish_tag}: " + ("add a separate finish material and select its layout SKU: " + ", ".join(missing) if missing else "a tile SKU is carried by multiple finish rows; remove the duplicate."))
        if _enum(si.flooring_type) == "terrazzo" and si.labor_class in ("epoxy", "cementitious"):
            parts = {r.purchase_calculation.terrazzo_part for r in rows if r.role == "finish" and r.purchase_calculation and r.purchase_calculation.terrazzo_part}
            if "complete_system" in parts and parts - {"complete_system"}:
                add("terrazzo_system_" + si.id, "Terrazzo system counted once", "block",
                    f"{si.finish_tag}: both a complete material system and its separate components are carried. Price the complete kit or its ingredients, or separate genuinely different systems into different conditions.")
            elif parts and "complete_system" not in parts and not {"binder", "aggregate"} <= parts:
                add("terrazzo_components_" + si.id, "Terrazzo mix reviewed", "warn",
                    f"{si.finish_tag}: confirm the supplier mix includes binder and aggregate, or state who supplies the missing component. No mix proportions are inferred.")

    # ── traced on the canvas, never sent to scope ─────────────────────────────
    # The canvas owns the GEOMETRY; a ScopeItem.Measure owns the QUANTITY; only Send to Scope
    # moves one to the other. Nothing noticed when that step was skipped, and the failure is
    # silent by construction — the Estimate tab simply looks empty, which reads as "the app is
    # broken" rather than "the takeoff hasn't been committed". A job shipped that
    # way once: hundreds of shapes traced across many conditions, every scope item still
    # source="extracted" with every field null, priced lines and not one quantity on them.
    traced = dict((takeoff or {}).get("traced_tags") or {})
    shape_count = int((takeoff or {}).get("shape_count") or 0)
    if shape_count:
        from modules.estimator_guide.extract_merge import norm_tag
        measured_tags = {norm_tag(getattr(s, "finish_tag", "")) for s in scope if _is_measured(s)}
        measured_tags.discard("")
        # A condition can land on a scope item its own tag does not name — a twin carries
        # its parent's scope_item_id, and the commit sums both onto that one item. Its
        # quantity IS in the bid, so checking the tag alone reported the shower as
        # uncommitted while its 757 SF was already inside CT's 2,657.
        measured_ids = {getattr(s, "id", "") for s in scope if _is_measured(s)}
        links = dict((takeoff or {}).get("traced_links") or {})
        uncommitted = sorted(t for t in traced
                             if norm_tag(t) not in measured_tags and links.get(t) not in measured_ids)
        # changed on the canvas since their last send (lib/dirty.js dirtyConditionIds): the estimate still carries the
        # old quantity. A drawing finished and left within the canvas's 8 s settle never reached the estimate, and the
        # client copy went out without it (concrete trade check 2026-11-21).
        changed = sorted({str(t) for t in (takeoff or {}).get("changed_tags") or () if t} - set(uncommitted))
        if not measured_tags:
            add("takeoff_committed", "Takeoff sent to scope", "block",
                f"{shape_count} shape(s) traced on the canvas but NO scope item carries a measured "
                f"quantity — nothing you drew is in the bid. Open the Takeoff Canvas and Send to Scope.")
        elif uncommitted or changed:
            parts = []
            if uncommitted:
                shown = ", ".join(uncommitted[:6]) + ("…" if len(uncommitted) > 6 else "")
                parts.append(f"{len(uncommitted)} condition(s) traced but not sent to scope ({shown}) — their "
                             f"quantities are not in the bid.")
            if changed:
                shown = ", ".join(changed[:6]) + ("…" if len(changed) > 6 else "")
                parts.append(f"{len(changed)} condition(s) changed on the canvas since they were sent ({shown}) — the "
                             f"bid still carries their old quantities. Bring them into the estimate.")
            add("takeoff_committed", "Takeoff sent to scope", "warn", " ".join(parts))
        else:
            add("takeoff_committed", "Takeoff sent to scope", "ok",
                f"{shape_count} shape(s) traced, every condition committed.")

    # ── suggestions waiting on review: never in the bid until kept (lib/suggestions.js sendStatus says the same) ────
    suggested = {str(t): int(n) for t, n in dict((takeoff or {}).get("suggested_tags") or {}).items() if t and n}
    if suggested:
        tags = sorted(suggested)
        shown = ", ".join(tags[:6]) + ("…" if len(tags) > 6 else "")
        add("suggestions_review", "Suggestions reviewed", "warn",
            f"{sum(suggested.values())} suggested mark(s) on {len(tags)} condition(s) ({shown}) wait for review — they reach "
            "the bid only once kept. Keep or dismiss them on the plans, or Keep all from the estimate.")

    # ── schedule rows taken in as conditions but counted nowhere (the Schedules tab's "count by hand") ─────────────
    uncounted = [str(t) for t in (takeoff or {}).get("schedule_uncounted") or () if t]
    # …and not carried by the bid some other way (retest 2026-12-16, item 8: CPT, GWB and LVT read "in no line of the bid"
    # beside their priced lines): drawn on a condition renamed to the item's plain name, or summed onto the scope item it
    # links to
    uncounted = [t for t in uncounted if not _carried(t, scope, (takeoff or {}).get("traced_links") or {}, pricing)]
    if uncounted:
        shown = ", ".join(uncounted[:8]) + ("…" if len(uncounted) > 8 else "")
        add("schedule_uncounted", "Schedule items taken off", "warn",
            f"{len(uncounted)} schedule item(s) with nothing taken off the plans yet ({shown}) — they are in no line of "
            "the bid. Count or measure them on the plans, or delete the condition if the job has none.")

    # ── schedule rows priced at the schedule's own count until they are counted on the plans ──────────────────────
    from_schedule = [str(t) for t in (takeoff or {}).get("schedule_counted") or () if t]
    if from_schedule:
        shown = ", ".join(from_schedule[:8]) + ("…" if len(from_schedule) > 8 else "")
        add("schedule_counted", "Schedule counts checked", "warn",
            f"{len(from_schedule)} schedule item(s) priced at the count the schedule gives ({shown}), not counted on the "
            "plans yet. Count them on the plans to check it; a count there replaces the schedule's.")

    # ── the same work measured twice (overlap_api / overlap_guard) ───────────────────────────────────────
    # A split bid's most expensive error: two estimators (or an estimator and the AI, or a revision and its
    # original) measuring one floor. A WARNING, never a blocker (owner decision 2026-11-21: a layered roof assembly
    # or a deliberate overlap must not hold a bid); each pair stays listed until trimmed or marked intentional.
    twice = [t for t in (takeoff or {}).get("slope_twice") or () if t]
    if twice:
        add("slope_twice", "Slope counted once", "warn",
            f"{', '.join(twice)}: the Insulation card applies the roof's slope from its pitch and the condition also has a "
            "multiplier, so the slope would count twice. Set the condition's multiplier to 1.")
    dc = (takeoff or {}).get("double_counts")
    if dc and dc.get("open"):
        units = dc.get("by_unit") or {}
        qty = ", ".join(f"{v:,.0f} {u}" for u, v in sorted(units.items()) if v)
        money = f" (≈ ${dc['usd_at_risk']:,.0f} at cost)" if dc.get("usd_at_risk") else ""
        where = "; ".join(dc.get("examples") or [])
        n = dc["open"]
        # a warning, never a bid blocker (owner decision 2026-11-21): two faces of a partition, a typical unit, a deliberate
        # overlap are all legitimate; the estimator trims or marks each, and the bid goes out either way. A pair that is
        # only possible (doors: two marks of one condition a tag's width apart, maybe a pair door's two leaves) says so.
        sure = dc.get("sure", n)
        add("double_counts", "Possible double counts cleared", "warn",
            f"{n} possible double count{'' if n == 1 else 's'}{': ' + qty if qty else ''}{money}"
            f"{' — ' + where if where else ''}. "
            + ("Trim one measurement of each pair, or mark it intentional." if sure else
               "Each is two marks of one condition close together: check it is not one opening counted twice, then "
               "mark it intentional or trim one."))
    # ── quantity QA review queue (collab.team.qa) ──────────────────────────────────────────────────────────────
    q = (takeoff or {}).get("qa")
    if q and (q.get("open") or q.get("awaiting_approval")):
        parts = [f"{q['open']} open" if q.get("open") else "", f"{q['awaiting_approval']} waiting for approval" if q.get("awaiting_approval") else "",
                 f"{q['overdue']} overdue" if q.get("overdue") else ""]
        text = ", ".join(p for p in parts if p)
        if q.get("high_value_open"):
            add("qa_review", "Quantity QA flags cleared", "block",
                f"QA flags: {text}. {q['high_value_open']} high-value flag(s) need an approval from someone who didn't change them.")
        else:
            add("qa_review", "Quantity QA flags cleared", "warn", f"QA flags: {text}.")

    # ── pricing source — the $1.00 stub is quantity wearing a dollar sign ─────
    # The stub badge on the Estimate tab is one small chip inside one panel; a
    # plausible-looking Bid Total built on $1.00/unit math deserves a line on the
    # one surface that grades "safe to send".
    if pricing is not None and (pricing.get("stub_lines") or
                               (pricing.get("stub") and "stub_lines" not in pricing)):
        add("pricing_stub", "Pricing source", "warn",
            "Prices are placeholders ($1.00 per unit) — every extended cost just mirrors "
            "its quantity. Enter finish prices and labor rates on the Estimate tab, or ask "
            "your admin to connect a price list, before trusting the total.")

    # ── margin ────────────────────────────────────────────────────────────────
    if pricing is not None:
        import settings
        try:
            stale_days = float(settings.get_settings().get("price_stale_days", 180))
        except (TypeError, ValueError):
            stale_days = 180
        checks.extend(price_and_overhead_checks(pricing, today=datetime.now(timezone.utc).date(), stale_days=stale_days))
        formula_issues = [line for line in pricing.get("lines", []) if line.get("formula_issue")]
        if formula_issues:
            names = ", ".join(str(line.get("item") or line.get("id")) for line in formula_issues[:6])
            add("quantity_formulas", "Quantity formulas calculated", "warn",
                f"{len(formula_issues)} formula(s) use saved fallback quantities: {names}. Review before sending.")
        frozen = pricing.get("freeze") or {}
        if frozen and not frozen.get("verified"):
            add("bid_seal", "Submitted bid seal", "block",
                "The frozen bid seal does not match. Restore its audited file before sending documents.")
        missing = [line for line in pricing.get("lines", [])
                   if line.get("extended") is None and not line.get("by_owner") and not line.get("by_others")
                   and not line.get("needs_qty")]
        if missing:
            names = ", ".join(str(line.get("item") or line.get("id")) for line in missing[:6])
            add("unpriced", "Every line priced", "block",
                f"{len(missing)} unpriced line(s): {names}" + ("…" if len(missing) > 6 else ""))
        # Setup starter-kit prices (costbook "sample", company_setup.py) are examples, not the company's prices: a
        # line still priced from one holds client documents until the price is replaced or typed for this project.
        samples = [line for line in pricing.get("lines", [])
                   if line.get("sample_price") and line.get("extended") is not None
                   and line.get("matched_by") not in ("override", "by_owner", "by_others", "installed", "installed_included")]
        if samples:
            names = ", ".join(str(line.get("item") or line.get("id")) for line in samples[:6])
            add("sample_prices", "No sample prices", "block",
                f"{len(samples)} line(s) still use a sample price from a setup starter kit: {names}"
                + ("…" if len(samples) > 6 else "") + ". Replace them with your prices in Library, or type this "
                "project's price on the line.")
    # ── labor with no cost (QA 2026-11-30: "Labor $0 on every line" while setup held a blended rate): a warning with the
    # one-click offer of the setup rate (founder: never applied by itself) ──────────────────────────────────────────
    if pricing is not None:
        try:
            labor = labor_offer(model, pricing)
        except Exception:  # noqa: BLE001 - a library read never breaks readiness
            labor = None
        if labor:
            checks.append(labor)
    labor_margin = float(getattr(model, "labor_margin_pct", 0) or 0)
    material_margin = float(getattr(model, "material_margin_pct", 0) or 0)
    margin_status = "ok" if labor_margin > 0 and material_margin > 0 else "warn"
    margin_detail = f"Labor {labor_margin:g}% · material {material_margin:g}% margin."
    # The company's minimum margin (Settings › Company › Markups & tax): the margin on the labor and material work,
    # tax and pass-throughs excluded (pricing totals lm_margin_pct), warned below it. 0 = no minimum.
    try:
        import settings as _settings
        floor = float(_settings.get_settings().get("min_margin_pct") or 0)
    except Exception:  # noqa: BLE001 - a settings read never breaks readiness
        floor = 0.0
    actual = ((pricing or {}).get("totals") or {}).get("lm_margin_pct")
    if floor > 0 and actual is not None and float(actual) < floor:
        margin_status = "warn"
        margin_detail += f" The bid's margin is {float(actual):g}%, below the company minimum of {floor:g}%."
    add("margin", "Margin set", margin_status, margin_detail)

    # ── whole-project scope (the 588-SF trap) — a GATE, not a stop ────────────
    # Surface partial-scope risk as a reviewable warning the estimator clears by
    # resolving the verification RFI (confirm full scope, or carry a stated
    # exclusion). It must never hard-block the bid — bidding is the estimator's call.
    gen = getattr(model, "general", None)
    if getattr(gen, "scope_may_be_partial", None):
        gate_cleared = any(
            _enum(getattr(r, "source", None)) == "verification"
            and _enum(getattr(r, "status", None), "open") == "resolved"
            for r in rfis
        )
        if not gate_cleared:
            add("partial", "Whole-project scope", "warn",
                "Measured area may cover only PART of a multi-building/unit project — confirm full "
                "scope or carry a stated exclusion. Resolve the scope RFI to clear this.")

    from specifications.extraction import is_book
    if any(isinstance(row,dict) and row.get('kind')!='attachment' and not row.get('superseded_by') and is_book(row)
           for row in project.get('source_files',[])):
        add('specification_review','Specification review','warn',
            'AI uses selected reviewed excerpts, not the complete specification. Review the indexed sources and confirm remaining requirements before relying on complete scope.')

    # ── GC contact, only matters when there are RFIs to send ──────────────────
    gc_email = (project.get("gc_email") or "").strip()
    if open_rfis and not gc_email:
        add("gc_contact", "GC contact for RFIs", "warn",
            "Open RFIs but no GC email on file — add one to send the RFI package.")

    order = {"block": 0, "warn": 1, "ok": 2}
    checks.sort(key=lambda c: order.get(c["status"], 3))
    level = ("block" if any(c["status"] == "block" for c in checks)
             else "warn" if any(c["status"] == "warn" for c in checks)
             else "ready")
    return {
        "level": level,
        "checks": checks,
        "summary": {"open_rfis": len(open_rfis), "tbd_lines": len(tbd), "needs_qty": len(needs_qty)},
    }
