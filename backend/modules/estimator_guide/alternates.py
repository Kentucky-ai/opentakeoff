"""Bid alternates — membership, scenarios, and the priced difference.

A GC asks for alternates on its own numbering ("ALT 1: glue-down in lieu of stretch-in",
"VE-2: MSI 12 mil LVP"). Each one is priced SEPARATELY and never rides the base bid total.
Before this existed an alternate could only be faked as a blank-rate add-on, and the moment
a rate was typed it joined the base ; a real project carried three of
them in markdown beside the bid.

Membership lives on the thing it qualifies — an add-on, a build-up row, a canvas condition
or a single shape — as two fields:

  * ``alternate = <id>``            the item exists ONLY in that alternate (out of the base)
  * ``deduct_alternates = [<id>…]`` a BASE item those alternates take out

So the base is every item with no ``alternate``, and alternate X is the base minus what X
deducts plus what X adds. That one rule covers every real case:

  * add            ALT 1 floor scrape + primer (add-ons with ``alternate``)
  * deduct         R1 bathrooms (shapes with ``deduct_alternates``)
  * substitution   LVP VE (the VE product row has ``alternate``; the spec product
                   row it replaces has ``deduct_alternates``)
  * area add       Alt 1 restrooms (a condition with ``alternate``)

The PRICE of X is the bid total with X accepted minus the base bid total, both figured by
the real engine — never a proration. Containers round, seam factors and attic stock are not
linear, and a deduct of 172 SF out of a job whose adhesive rounds to the same pail count is
worth zero in adhesive, which only a re-run knows. Margins, tax and freight apply exactly as
on the base because it IS the base bid math, run twice.

Pure: quantities in, dollars only from ``pricing.price_model``; nothing here persists.
"""
from __future__ import annotations

import re
from typing import Iterable

__all__ = [
    "in_scenario", "membership", "normalize_row", "shape_membership", "item_in", "alternate_ids", "has_alternates", "scenario_model",
    "price_alternates", "mint_alternate_id", "resolve_alternate",
]


def _ids(v) -> list[str]:
    """A deduct list as ids — tolerant of a bare string (MCP / hand-typed payloads)."""
    if v is None or v == "":
        return []
    if isinstance(v, str):
        return [x.strip() for x in v.split(",") if x.strip()]
    return [str(x).strip() for x in v if str(x or "").strip()]


def membership(obj) -> tuple[str, list[str]]:
    """(alternate, deduct_alternates) of a dict or model object."""
    g = obj.get if isinstance(obj, dict) else (lambda k, d=None: getattr(obj, k, d))
    return (str(g("alternate", "") or "").strip(), _ids(g("deduct_alternates", None)))


def in_scenario(alt: str, deducts: Iterable[str], scenario: str | None) -> bool:
    """Is an item with this membership priced in `scenario` (None = the base bid)?

    An ``alternate`` item is in exactly one scenario — its own. Every other item is in the
    base and in every alternate that does not deduct it."""
    if alt:
        return bool(scenario) and alt == scenario
    return not (scenario and scenario in set(deducts or ()))


def normalize_row(row: dict) -> dict:
    """A canvas build-up row with its membership in canonical shape (a comma string from an
    MCP patch becomes a list; blanks drop). Everything else passes through untouched."""
    if not isinstance(row, dict) or ("alternate" not in row and "deduct_alternates" not in row):
        return row
    out = dict(row)
    out["alternate"] = str(out.get("alternate") or "").strip()
    out["deduct_alternates"] = [] if out["alternate"] else _ids(out.get("deduct_alternates"))
    return out


def item_in(obj, scenario: str | None) -> bool:
    alt, deducts = membership(obj)
    return in_scenario(alt, deducts, scenario)


def is_stair_landing(shape: dict | None) -> bool:
    """A landing drawn under a stairs condition (frontend/src/lib/stairs.js: shape.stair.kind, or the
    figured computed.stair.kind)."""
    if not isinstance(shape, dict):
        return False
    for st in (shape.get("stair"), (shape.get("computed") or {}).get("stair")):
        if isinstance(st, dict) and st.get("kind") == "landing":
            return True
    return False


def shape_membership(shape: dict, cond: dict | None) -> tuple[str, list[str]]:
    """A shape's EFFECTIVE membership: its own, else its condition's. A shape that names an
    add-alternate is that alternate's whatever its condition says; deducts are the union of
    the shape's and the condition's (a condition deducted by ALT 2 deducts every shape on
    it, and one bathroom on an otherwise-base condition can be deducted on its own)."""
    s_alt, s_ded = membership(shape or {})
    c_alt, c_ded = membership(cond or {})
    # A STAIR LANDING is in the BASE bid by default (the landing is not the alternate scope), even when its stair condition is an add-alternate — the alternate is the flights; the
    # landing stays itemized in the base. Only the shape's OWN membership moves it. Forward only:
    # a landing is a shape carrying `stair.kind == "landing"` (lib/stairs.js), which no record had
    # before the stair builder.
    if not s_alt and c_alt and is_stair_landing(shape):
        return "", list(dict.fromkeys(list(s_ded)))
    alt = s_alt or c_alt
    if alt:
        return alt, []
    return "", list(dict.fromkeys(list(c_ded) + list(s_ded)))


def alternate_ids(model=None, ann: dict | None = None) -> list[str]:
    """Every alternate id in play: the registry first (its order is the GC's order), then any
    id a member names that the registry doesn't — priced and flagged, never dropped."""
    out: list[str] = [a.id for a in (getattr(model, "alternates", None) or []) if getattr(a, "id", "")]
    seen = set(out)

    def _add(obj):
        alt, deducts = membership(obj)
        for x in ([alt] if alt else []) + list(deducts):
            if x and x not in seen:
                seen.add(x)
                out.append(x)

    for a in (getattr(model, "addons", None) or []):
        _add(a)
    for si in (getattr(model, "scope_items", None) or []):
        for b in (getattr(si, "buildup", None) or []):
            _add(b)
        for am in (getattr(si, "alternate_measures", None) or []):
            if am.alternate and am.alternate not in seen:
                seen.add(am.alternate)
                out.append(am.alternate)
    if isinstance(ann, dict):
        for c in ann.get("conditions") or []:
            if isinstance(c, dict):
                _add(c)
                for b in c.get("buildup") or []:
                    if isinstance(b, dict):
                        _add(b)
        for s in ann.get("shapes") or []:
            if isinstance(s, dict):
                _add(s)
    return out


def has_alternates(model) -> bool:
    return bool(alternate_ids(model))


# ── ids + lookup ─────────────────────────────────────────────────────────────

def mint_alternate_id(label: str, taken: Iterable[str]) -> str:
    """A readable, stable id from the GC's label: "ALT 1" → "alt-1", "VE Option 2" →
    "alt-ve-option-2". The label can be renamed later; the id never changes, so the members
    pointing at it never go stale."""
    slug = re.sub(r"[^a-z0-9]+", "-", (label or "").strip().lower()).strip("-") or "alt"
    base = slug if slug.startswith("alt") else f"alt-{slug}"
    taken = set(taken or ())
    cand, n = base, 2
    while cand in taken:
        cand, n = f"{base}-{n}", n + 1
    return cand


def resolve_alternate(model, ref: str) -> str | None:
    """An alternate id from an id OR its label (MCP callers speak the GC's numbering)."""
    ref = (ref or "").strip()
    if not ref:
        return None
    alts = getattr(model, "alternates", None) or []
    for a in alts:
        if a.id == ref:
            return a.id
    norm = " ".join(ref.lower().split())
    hits = [a.id for a in alts if " ".join((a.label or "").lower().split()) == norm]
    return hits[0] if len(hits) == 1 else None


# ── scenarios ────────────────────────────────────────────────────────────────

def scenario_model(model, scenario: str | None):
    """A deep copy of `model` set up for one scenario (None = the base), ready for
    ``takeoff.run_takeoff(copy, scenario=scenario)``: add-ons filtered to the scenario, and
    each scope item the scenario's shapes change carrying that scenario's measure and merged
    build-up (``ScopeItem.alternate_measures``, written by the commit). Build-up ROW
    membership is applied by run_takeoff itself, because the base estimate needs it too."""
    m = model.model_copy(deep=True)
    m.addons = [a for a in (m.addons or []) if item_in(a, scenario)]
    if scenario:
        for si in m.scope_items:
            am = next((x for x in (si.alternate_measures or []) if x.alternate == scenario), None)
            if am is None:
                continue
            meas = si.measure
            prior_area = meas.area_sf
            meas.area_sf = am.area_sf
            meas.perimeter_lf = am.perimeter_lf
            meas.wall_sf = am.wall_sf
            meas.count = am.count
            meas.volume_cy = am.volume_cy
            meas.params = dict(am.params)
            meas.parameter_metadata = dict(am.parameter_metadata)
            meas.quantity_metadata.update(am.quantity_metadata)
            meas.wall_measurements = list(am.wall_measurements)
            meas.seam_lf = am.seam_lf
            # stair measures ride the same way — only where the canvas figured stairs (a parsed
            # `steps` on an item the alternate does not draw as a stair is left alone)
            from modules.estimator_guide.model import STAIR_FIELDS
            if meas.treads is not None or any(getattr(am, f, None) is not None for f in STAIR_FIELDS):
                for f in STAIR_FIELDS:
                    setattr(meas, f, getattr(am, f, None))
            # The roll cut plan was figured by the canvas on the BASE rooms. A scenario that
            # changes the floor area has no plan of its own (the backend cannot figure one),
            # so the finish line prices the net and says so — the same rule as a stale plan.
            if meas.roll_plan == "figured" and (am.area_sf or 0.0) != (prior_area or 0.0):
                meas.roll_plan = "stale"
                meas.roll_plan_note = ("this alternate changes the carpet area and the roll cut "
                                       "plan was figured on the base rooms")
                meas.roll_order_lf = meas.roll_order_sf = meas.roll_net_sf = None
            # the tile layout likewise was laid on the base rooms and walls
            if meas.tile_plan == "figured" and (am.area_sf or 0.0) != (prior_area or 0.0):
                meas.tile_plan = "stale"
                meas.tile_plan_note = ("this alternate changes the tile area and the tile layout "
                                       "was figured on the base rooms and walls")
                meas.tile_order_sf = meas.tile_order_pieces = meas.tile_net_sf = None
                meas.tile_sku_orders = []
            if am.buildup is not None:
                si.buildup = [b.model_copy(deep=True) for b in am.buildup] or None
            # present in this scenario — unless the alternate deducts every shape it had
            nothing = all(v is None for v in (am.area_sf, am.perimeter_lf, am.wall_sf, am.count, am.volume_cy))
            si.alternate_only = nothing
    return m


def _line_key(l: dict) -> tuple:
    return (l.get("scope_item_ref") or "", l.get("role") or "", l.get("item") or "",
            (l.get("unit") or "").lower(), bool(l.get("addon")), bool(l.get("attic_stock")))


def _fold(lines: list[dict]) -> dict:
    out: dict = {}
    for l in lines:
        k = _line_key(l)
        e = out.setdefault(k, {"finish_tag": l.get("finish_tag") or "", "item": l.get("item") or "",
                               "role": l.get("role") or "", "unit": l.get("unit") or "",
                               "qty": 0.0, "extended": 0.0, "unit_price": None, "unpriced": False,
                               "by_owner": False, "addon": bool(l.get("addon")), "needs_qty": False})
        if l.get("cost_policy"):
            e.update({field: l.get(field) for field in ("scope_item_ref", "trade", "work_package_id", "scope_ownership", "cost_policy", "by_others", "responsibility_pending")})
        q = l.get("qty")
        if isinstance(q, (int, float)):
            e["qty"] += float(q)
        x = l.get("extended")
        if isinstance(x, (int, float)):
            e["extended"] += float(x)
        elif not l.get("by_owner") and not l.get("by_others"):
            e["unpriced"] = True
        e["needs_qty"] = e["needs_qty"] or bool(l.get("needs_qty"))
        if l.get("qty_typed"):
            e["qty_typed"] = True   # a typed quantity (owner E2): its change prints with its typed decimals
        if l.get("unit_price") is not None and e["unit_price"] is None:
            e["unit_price"] = l.get("unit_price")
        e["by_owner"] = e["by_owner"] or bool(l.get("by_owner"))
    return out


_DELTA_TOTALS = ("labor_cost", "material_cost", "hard_material_cost", "labor_bid",
                 "hard_material_bid", "tax", "freight", "cost", "bid_total")


def price_alternates(model, pricing: dict | None = None) -> list[dict]:
    """Every alternate, priced as (bid with it accepted) − (base bid), line by line.

    Both sides are re-run through the engine from the SAME model state, so anything the
    alternate does not touch cancels exactly — and the base side here is the base the
    engine produces today, even if the stored estimate is stale."""
    import pricing as pricing_mod
    from modules.estimator_guide.engines import takeoff as takeoff_engine

    ids = alternate_ids(model)
    if not ids:
        return []
    pricing = pricing or pricing_mod.load_pricing()
    registry = {a.id: a for a in (getattr(model, "alternates", None) or [])}

    base_m = scenario_model(model, None)
    takeoff_engine.run_takeoff(base_m, scenario=None)
    base = pricing_mod.price_model(base_m, pricing, scenario=None, alternates=False)
    base_lines = _fold(base["lines"])
    bt = base["totals"]

    out: list[dict] = []
    for aid in ids:
        reg = registry.get(aid)
        m = scenario_model(model, aid)
        takeoff_engine.run_takeoff(m, scenario=aid)
        got = pricing_mod.price_model(m, pricing, scenario=aid, alternates=False)
        gt = got["totals"]
        alt_lines = _fold(got["lines"])
        lines: list[dict] = []
        unpriced = 0
        for k in list(dict.fromkeys(list(base_lines) + list(alt_lines))):
            b, a = base_lines.get(k), alt_lines.get(k)
            dq = round((a["qty"] if a else 0.0) - (b["qty"] if b else 0.0), 4)
            dx = round((a["extended"] if a else 0.0) - (b["extended"] if b else 0.0), 2)
            src = a or b
            changed = abs(dq) > 1e-9 or abs(dx) >= 0.005
            # Missing quantities collapse to zero in numeric comparisons. Keep
            # newly added/removed unresolved scope visible anyway.
            changed = changed or (bool(a) != bool(b) and src["unpriced"])
            changed = changed or bool(a and b and a["unpriced"] != b["unpriced"])
            if not changed:
                continue
            # An unknown credit is just as unresolved as an unknown charge.
            hole = bool((a and a["unpriced"]) or (b and b["unpriced"]))
            unpriced += 1 if hole else 0
            lines.append({
                "finish_tag": src["finish_tag"], "item": src["item"], "role": src["role"],
                "unit": src["unit"], "section": "labor" if src["role"] == "labor" else "material",
                "base_qty": None if b and b["needs_qty"] else round(b["qty"], 4) if b else 0.0,
                "alt_qty": None if a and a["needs_qty"] else round(a["qty"], 4) if a else 0.0,
                "delta_qty": None if (a and a["needs_qty"]) or (b and b["needs_qty"]) else dq,
                "unit_price": src["unit_price"], "delta_cost": dx,
                "unpriced": hole, "by_owner": src["by_owner"], "addon": src["addon"],
                **({"needs_qty": True} if (a and a["needs_qty"]) or (b and b["needs_qty"]) else {}),
                **({"qty_typed": True} if (a or {}).get("qty_typed") or (b or {}).get("qty_typed") else {}),
                **({field: src.get(field) for field in ("scope_item_ref", "trade", "work_package_id", "scope_ownership", "cost_policy", "by_others", "responsibility_pending")} if src.get("cost_policy") else {}),
            })
        lines.sort(key=lambda l: (l["section"] != "labor", l["finish_tag"], l["item"]))
        delta = {k: round(float(gt.get(k) or 0.0) - float(bt.get(k) or 0.0), 2) for k in _DELTA_TOTALS}
        total = delta["bid_total"]
        kind = (getattr(reg, "kind", "") or "add") if reg else ""
        sign = "deduct" if total < 0 else "add"
        notes: list[str] = []
        if reg is None:
            notes.append(f"'{aid}' is named on the takeoff but is not in the Alternates list — add it "
                         "there so it has a label and a description")
        elif total and kind in ("add", "deduct") and kind != sign:
            notes.append(f"entered as {kind.upper()} but it prices as {sign.upper()} "
                         f"({'+' if total > 0 else '-'}${abs(total):,.2f}) — check what it adds and deducts")
        if not lines:
            notes.append("nothing is assigned to this alternate yet")
        if unpriced:
            notes.append(f"{unpriced} line{'s' if unpriced != 1 else ''} in this alternate "
                         f"{'have' if unpriced != 1 else 'has'} no price or a missing quantity and "
                         f"{'are' if unpriced != 1 else 'is'} not in its total")
        for si in model.scope_items:
            am = next((x for x in (si.alternate_measures or []) if x.alternate == aid), None)
            if am is not None and si.measure.roll_plan == "figured" and \
                    (am.area_sf or 0.0) != (si.measure.area_sf or 0.0):
                notes.append(f"{si.finish_tag}: roll cut plan not re-figured for this alternate — "
                             "its carpet is priced at the net area plus the row's waste")
        out.append({
            "id": aid,
            "label": (getattr(reg, "label", "") or aid) if reg else aid,
            "description": getattr(reg, "description", "") if reg else "",
            "kind": kind or sign,
            "sign": sign,
            "total": total,                       # SELL, signed: + adds to the bid, − deducts
            "delta": delta,                       # the section-level differences, signed
            "lines": lines,
            "unpriced": unpriced,
            "notes": notes,
            "registered": reg is not None,
        })
    return out
