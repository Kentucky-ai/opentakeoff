"""Every price, purchase pack and waste the person states in one message, as ONE approval (propose_estimate_changes).

Live 2026-11-05: a new customer typed eight prices, two carton sizes, two pieces-per-LF and "use 10% waste on tile" in
one message. The assistant raised one card (the first material price); after it was approved the other seven prices and
the waste were gone and it asked for the rates again. Here the whole message is one request: the card lists every
change, line by line, with the estimate total before -> after, and the one approval saves all of them together (one
decision-log write, so none is applied without the others).

Kinds of change:
  price      a material price (finish_price), labor rate (labor_override) or installed price, in the unit the person
             said. $/PC on a base sold by the LF converts through the pieces per LF the same message states.
  container  the purchase pack ("15 SF/ctn", "20 pc/ctn at 1 pc/LF"): the finish's material row is bought in whole
             packs (a supplier-stated purchase calculation), rounded job-wide, and a per-SF/LF price is carried per pack
             through that size.
  waste      the finish rows' waste for the named finishes ("10% waste on tile").
  coverage   how much one bag / pail / gallon of a line covers (mortar, grout, adhesive): the person's figure, the
             company price-list item's, or a looked-up manufacturer candidate's; the line is then ordered in whole
             containers off its measured SF / LF (live 2026-11-06, Coffee Shop: "fill in the mortar and grout").
Nothing here invents a number: each value is one the person stated, and an item that cannot be placed is refused with
the reason, never dropped.

Before the estimate has lines (live 2026-11-06: fifteen prices typed while every shape was still pencil; the assistant
said they were "held" and nothing held them), a change lands on the CONDITION it names: a price is kept per finish tag
as the condition's material or install-labor price (price_sources.CONDITION_MATERIAL / CONDITION_LABOR), a pack or a
waste per finish tag as always. When the shapes are accepted and the estimate builds, its lines price from them. Labor
given by kind ("floor tile $5/SF", "tile base $2.50/LF", "wall tile $6/SF") names material_kind + surface instead of
tags, and goes to every condition of that material and surface (takeoff.material_kind).
"""
from __future__ import annotations

import math

from fastapi import HTTPException

MAX_CHANGES = 40
PRICE_TARGETS = ("finish_price", "labor_override", "installed_price")
PRICE_UNITS = ("sf", "sy", "lf", "ea", "pc", "ctn", "box", "gal", "bag", "roll", "set", "ls", "hr", "day", "m", "m2")
CONTAINERS = ("ctn", "carton", "box", "case")
_PLURAL = {"ctn": "ctns", "box": "boxes", "case": "cases"}
MEASURED = {"area_sf": "sf", "wall_sf": "sf", "perimeter_lf": "lf"}


def _num(value, what, *, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0 \
            or (positive and value <= 0):
        raise HTTPException(422, f"{what} must be a {'positive' if positive else 'non-negative'} number the person stated")
    return float(value)


def _tag(value):
    return " ".join(str(value or "").upper().split())


def inputs(args: dict) -> dict:
    """Normalized, validated request: {changes: [...], source}. Refuses the whole request on a malformed item."""
    changes = args.get("changes")
    if not isinstance(changes, list) or not changes:
        raise HTTPException(422, "changes is the list of every price, pack and waste the person stated")
    if len(changes) > MAX_CHANGES:
        raise HTTPException(422, f"at most {MAX_CHANGES} changes in one request")
    out = []
    for i, raw in enumerate(changes, 1):
        if not isinstance(raw, dict):
            raise HTTPException(422, f"change {i} is not an object")
        kind = raw.get("kind")
        if kind == "price":
            target = raw.get("target")
            if target not in PRICE_TARGETS:
                raise HTTPException(422, f"change {i}: target is one of {', '.join(PRICE_TARGETS)}")
            label = " ".join(str(raw.get("label") or "").lower().split())
            kind_of = _kind_of(raw, i)
            if not label and not raw.get("finish_tags") and not kind_of:
                raise HTTPException(422, f"change {i}: label is the estimate line's own label; before the estimate has "
                                         "lines, name the finish_tags (or material_kind + surface) the price is for")
            if not label and target == "installed_price":
                raise HTTPException(422, f"change {i}: an installed price needs the finish line's label")
            unit = str(raw.get("unit") or "").strip().lower().rstrip(".")
            unit = {"pcs": "pc", "piece": "pc", "pieces": "pc", "each": "ea", "carton": "ctn"}.get(unit, unit)
            if unit not in PRICE_UNITS:
                raise HTTPException(422, f"change {i}: unit is the unit the person stated ({', '.join(PRICE_UNITS)})")
            tags = raw.get("finish_tags") or []
            if not isinstance(tags, list) or not all(isinstance(t, str) and t.strip() for t in tags):
                raise HTTPException(422, f"change {i}: finish_tags is a list of finish tags")
            out.append({"kind": "price", "target": target, "label": label, "amount": _num(raw.get("amount"), f"change {i}: amount"),
                        "unit": unit, "finish_tags": sorted({_tag(t) for t in tags}), **kind_of})
        elif kind == "container":
            tag = _tag(raw.get("finish_tag"))
            if not tag:
                raise HTTPException(422, f"change {i}: finish_tag names the finish the pack is for")
            container = str(raw.get("container") or "ctn").strip().lower()
            container = "ctn" if container == "carton" else container
            if container not in CONTAINERS:
                raise HTTPException(422, f"change {i}: container is one of {', '.join(CONTAINERS)}")
            per_unit = str(raw.get("per_container_unit") or "").strip().lower()
            per_unit = {"pcs": "pc", "piece": "pc", "pieces": "pc", "ea": "pc"}.get(per_unit, per_unit)
            if per_unit not in ("sf", "lf", "pc"):
                raise HTTPException(422, f"change {i}: per_container_unit is sf, lf or pc")
            item = {"kind": "container", "finish_tag": tag, "container": container,
                    "per_container": _num(raw.get("per_container"), f"change {i}: per_container", positive=True),
                    "per_container_unit": per_unit}
            if raw.get("pieces_per_lf") is not None:
                item["pieces_per_lf"] = _num(raw["pieces_per_lf"], f"change {i}: pieces_per_lf", positive=True)
            if per_unit == "pc" and "pieces_per_lf" not in item:
                raise HTTPException(422, f"change {i}: a pack counted in pieces needs the pieces per LF the person "
                                         "stated; ask for it")
            out.append(item)
        elif kind == "waste":
            tags = raw.get("finish_tags") or []
            kind_of = _kind_of(raw, i)
            if not isinstance(tags, list) or not (tags or kind_of) or not all(isinstance(t, str) and t.strip() for t in tags):
                raise HTTPException(422, f"change {i}: finish_tags (or material_kind) lists every finish the waste is for")
            pct = _num(raw.get("waste_pct"), f"change {i}: waste_pct")
            pct = pct / 100 if pct > 1 else pct            # "10" and 0.10 both mean 10%
            if pct > 0.5:
                raise HTTPException(422, f"change {i}: waste over 50% is not a waste figure; ask the person")
            out.append({"kind": "waste", "finish_tags": sorted({_tag(t) for t in tags}), "waste_pct": round(pct, 6), **kind_of})
        elif kind == "coverage":
            out.append(_coverage_input(raw, i))
        else:
            raise HTTPException(422, f"change {i}: kind is price, container, waste or coverage")
    source = " ".join(str(args.get("source") or "").split())[:240]
    result = {"changes": out, "source": source or "stated by the person in the chat"}
    for key in ("base_rev", "locked_ok"):
        if key in args:
            result[key] = args[key]
    return result


def _coverage_input(raw: dict, i: int) -> dict:
    """A coverage for a line sold per bag / pail / gallon: the estimate line's item, and where the figure comes from:
    the person's own words (coverage + coverage_unit + per), the company price list (library_item_id: its coverage is
    read there), or a find_manufacturer_coverage candidate (lookup_id + candidate_id: read back from the saved lookup).
    Never a figure the assistant made up."""
    item = " ".join(str(raw.get("item") or "").split())[:200]
    if not item:
        raise HTTPException(422, f"change {i}: item is the estimate line's label (estimate_summary) the coverage is for")
    out = {"kind": "coverage", "item": item, "finish_tag": _tag(raw.get("finish_tag"))}
    sources = [k for k in ("coverage", "library_item_id", "lookup_id") if raw.get(k) not in (None, "")]
    if len(sources) != 1:
        raise HTTPException(422, f"change {i}: give exactly one source for the coverage: coverage (the figure the person "
                                 "stated), library_item_id (the company price-list item that carries one) or lookup_id + "
                                 "candidate_id (find_manufacturer_coverage)")
    if sources[0] == "coverage":
        per_unit = str(raw.get("coverage_unit") or "").strip().lower()
        if per_unit not in ("sf", "lf"):
            raise HTTPException(422, f"change {i}: coverage_unit is sf or lf (what one {raw.get('per') or 'bag'} covers)")
        out.update(coverage=_num(raw.get("coverage"), f"change {i}: coverage", positive=True), coverage_unit=per_unit,
                   per=" ".join(str(raw.get("per") or "").lower().split())[:20])
    elif sources[0] == "library_item_id":
        out["library_item_id"] = str(raw["library_item_id"])[:64]
    else:
        import re
        lookup_id, cand = str(raw.get("lookup_id") or ""), str(raw.get("candidate_id") or "")
        if not re.fullmatch(r"cov-[0-9a-f]{16}", lookup_id) or not re.fullmatch(r"[0-9a-f]{12}", cand):
            raise HTTPException(422, f"change {i}: lookup_id and candidate_id are a find_manufacturer_coverage result's")
        out.update(lookup_id=lookup_id, candidate_id=cand, end="high" if raw.get("end") == "high" else "low")
    return out


def _coverage_record(project_id, model, ch, source, problems):
    """(decision record, card item) for one coverage change, or (None, None) with the reason in problems."""
    import coverage_lookup
    import pricing
    from modules.estimator_guide.engines.takeoff import coverage_key, norm_unit
    want, tag = pricing._norm(ch["item"]), ch["finish_tag"]

    def named(ln):
        label = pricing._norm(ln.item)
        return label == want or label.split(" — ")[0] == want

    lines = [ln for ln in model.estimate_lines or [] if named(ln) and (not tag or _tag(ln.finish_tag) == tag)]
    if not lines:
        problems.append(f"no estimate line is {ch['item']!r}" + (f" on {tag}" if tag else "")
                        + " (use estimate_summary's line label)")
        return None, None
    units = {norm_unit(ln.unit) for ln in lines}
    if len(units) != 1 or not coverage_lookup.is_container(next(iter(units))):
        problems.append(f"{ch['item']!r} is not one line sold per a bag, pail or other container "
                        f"(units: {', '.join(sorted(u or '-' for u in units))}); a coverage does not apply")
        return None, None
    unit = next(iter(units))
    measure = {"area_sf": "SF", "wall_sf": "SF", "perimeter_lf": "LF"}.get(lines[0].basis or "", "SF")
    fields: dict = {}
    if "coverage" in ch:
        if ch["per"] and coverage_lookup.unit_word(ch["per"]) != coverage_lookup.unit_word(unit):
            problems.append(f"{ch['item']!r} is sold per {unit}; the figure is per {ch['per']}: ask how many {ch['per']}s "
                            f"are in one {unit}")
            return None, None
        value, measure_given = ch["coverage"], ch["coverage_unit"].upper()
        fields = {"by": f"stated by the person: {source}"[:120]}
        how = f"{value:g} {measure_given} per {unit}, as you stated"
    elif "library_item_id" in ch:
        import costbook
        row = (costbook.load_for_pricing().get("items") or {}).get(ch["library_item_id"])
        cov = (row or {}).get("coverage")
        if row is None or isinstance(cov, bool) or not isinstance(cov, (int, float)) or cov <= 0:
            problems.append(f"price-list item {ch['library_item_id']!r} carries no coverage (read_costbook_records)")
            return None, None
        if norm_unit(row.get("unit")) != unit:
            problems.append(f"price-list item {row.get('name')!r} is sold per {row.get('unit')}; {ch['item']!r} per {unit}")
            return None, None
        src = row.get("coverage_source") if isinstance(row.get("coverage_source"), dict) else {}
        value, measure_given = float(cov), str(src.get("measure") or measure)
        fields = {"by": f"company price list: {row.get('name', '')}"[:120],
                  **{k: src[k] for k in ("source_url", "quote", "retrieved_at", "manufacturer") if src.get(k)}}
        how = f"{value:g} {measure_given} per {unit} from the price list's {row.get('name', '')}"
    else:
        found = coverage_lookup.saved_candidate(project_id, ch["lookup_id"], ch["candidate_id"])
        if found is None or not found[1].get("applies"):
            problems.append(f"{ch['item']!r}: that lookup candidate is not saved for this project or not stated per "
                            f"{unit} (run find_manufacturer_coverage again)")
            return None, None
        rec, cand = found
        value = float((cand.get("range") or [cand["coverage"]] * 2)[1] if ch["end"] == "high" else cand["coverage"])
        measure_given = cand["coverage_unit"]
        fields = {"source_url": cand["url"], "quote": cand["quote"][:1000], "retrieved_at": str(cand.get("retrieved_at")
                  or rec.get("retrieved_at") or "")[:40], "manufacturer": rec.get("manufacturer") or "",
                  "product": rec.get("product") or "", "end": ch["end"],
                  **({"range": cand["range"]} if cand.get("range") else {})}
        how = f"{value:g} {measure_given} per {unit} from {cand['url']}"
    if measure_given != measure:
        problems.append(f"{ch['item']!r} is measured in {measure}; a coverage in {measure_given} does not convert")
        return None, None
    key = coverage_key(lines[0].item, unit, tag)
    record = {"target": "coverage_override", "id": key,
              "fields": {**{k: v for k, v in fields.items() if v not in (None, "")}, "coverage": value, "measure": measure}}
    item = {"kind": "coverage", "line": lines[0].item, "finish_tags": sorted({_tag(ln.finish_tag) for ln in lines if ln.finish_tag}),
            "summary": f"{ch['item']}" + (f" on {tag}" if tag else "") + f": {how}"}
    return record, item


KINDS = ("tile", "quarry", "stone", "resilient", "carpet", "wood", "terrazzo")
SURFACES = ("floor", "wall", "base", "transition")


def _kind_of(raw: dict, i: int) -> dict:
    """{material_kind, surface} of a change given by kind ("floor tile labor", "tile base"), or {}."""
    kind = str(raw.get("material_kind") or "").strip().lower()
    surface = str(raw.get("surface") or "").strip().lower()
    if not kind and not surface:
        return {}
    if kind and kind not in KINDS:
        raise HTTPException(422, f"change {i}: material_kind is one of {', '.join(KINDS)}")
    if surface and surface not in SURFACES:
        raise HTTPException(422, f"change {i}: surface is one of {', '.join(SURFACES)}")
    if not kind:
        raise HTTPException(422, f"change {i}: surface needs the material_kind it is for (tile, carpet, …)")
    return {"material_kind": kind, **({"surface": surface} if surface else {})}


def _loose(tag) -> str:
    return "".join(c for c in str(tag or "").upper() if c.isalnum())


def conditions(project_id, model) -> dict:
    """{FINISH TAG: {"kind", "surface", "lines": bool}} for every finish the project names: the canvas conditions (pencil
    shapes or none yet), the scope items and the estimate lines. kind is what the documents say it is made of
    (finish schedule row, product, condition name, flooring type); surface is floor | wall | base | transition."""
    from modules.estimator_guide.engines.takeoff import kind_from_shared_word, material_kind, type_kind
    import price_sources
    try:
        import main
        ann = main._read_annotations(project_id) if project_id else {}
    except Exception:   # noqa: BLE001 - no canvas: the model's own finishes still count
        ann = {}
    fs_by_tag, prod_by_tag = price_sources._tag_index(model)
    from modules.estimator_guide import identity
    out: dict = {}

    def texts_of(tag):
        fs = fs_by_tag.get(identity.ntag(tag))
        prod = prod_by_tag.get(identity.ntag(tag))
        return [*((fs.type, fs.description, fs.manufacturer, fs.product) if fs else ()),
                *((getattr(prod, "manufacturer", ""), getattr(prod, "name", "")) if prod else ())]

    rows_of: dict = {}                      # finish tag -> its own material rows' names (condition / scope build-up)

    def add(tag, words, surface, rows=()):
        tag = _tag(tag)
        if not tag:
            return
        row = out.setdefault(tag, {"kind": "", "surface": "", "lines": False})
        rows_of.setdefault(tag, []).extend(r for r in rows if r)
        row["kind"] = (row["kind"] or material_kind(*texts_of(tag)) or material_kind(*words) or material_kind(*rows)
                       or next((type_kind(w) for w in words if type_kind(w)), ""))
        row["surface"] = row["surface"] or surface

    def surface_of(kinds: set, measure: str, wall: bool) -> str:
        if kinds & {"base"}:
            return "base"
        if kinds & {"transition"}:
            return "transition"
        if wall:
            return "wall"
        return "base" if measure == "linear" else "floor"

    for c in (ann or {}).get("conditions") or []:
        if not isinstance(c, dict):
            continue
        tag = c.get("finish_tag") or c.get("tag")
        kinds = {str(c.get(k) or "").lower() for k in ("flooring_type", "schedule_type")}
        try:
            wall = main._wall_surface_condition(c, ann) or str(c.get("labor_class") or "") == "wall"
        except Exception:   # noqa: BLE001
            wall = str(c.get("labor_class") or "") == "wall"
        add(tag, [c.get("name"), c.get("product"), c.get("flooring_type"), c.get("schedule_type")],
            surface_of(kinds, str(c.get("measure_kind") or "area"), wall),
            [r.get("item") or "" for r in c.get("buildup") or [] if isinstance(r, dict)
             and r.get("role") in ("finish", "base", "transition")])
    for si in model.scope_items or []:
        ft = str(getattr(si, "flooring_type", "") or "").lower()
        wall = str(getattr(si, "surface", "floor") or "floor") == "wall" or str(getattr(si, "labor_class", "") or "") == "wall"
        add(si.finish_tag, [ft], surface_of({ft}, "", wall),
            [getattr(b, "item", "") or "" for b in si.buildup or [] if getattr(b, "role", "") in ("finish", "base", "transition")])
    for ln in model.estimate_lines or []:
        if ln.finish_tag:
            add(ln.finish_tag, [ln.item], "")
            out[_tag(ln.finish_tag)]["lines"] = True
    # A base / trim whose own words name no material ("Astronomy Solstice cove") is the material of the floor product
    # line it shares a distinctive word with ("Astronomy AT72 Solstice 12x24" = tile). Live 2026-11-06, Coffee Shop run B:
    # "10% waste on tile" reached FT and WT but the tile cove bases kept 1.5%.
    # The floors' own product rows count too: on a new project no schedule row exists, the assistant's conditions carry
    # a product name only (run D 2026-11-06: "10% waste on all tile" left the tile cove bases FTB-1 / FTB-2 out).
    floors = {t: (r["kind"], [*texts_of(t), *rows_of.get(t, [])]) for t, r in out.items()
              if r["kind"] and r["surface"] in ("floor", "wall", "")}
    for tag, row in out.items():
        if not row["kind"] and row["surface"] in ("base", "transition"):
            row["kind"] = kind_from_shared_word([*texts_of(tag), *rows_of.get(tag, [])], floors)
    return out


def _resolve_tags(tags, conds) -> tuple[list[str], list[str]]:
    """(canonical tags, unknown) for tags as the person or the assistant typed them (FT1 = FT-1)."""
    by_loose = {_loose(t): t for t in conds}
    got, unknown = [], []
    for t in tags:
        hit = t if t in conds else by_loose.get(_loose(t))
        (got if hit else unknown).append(hit or t)
    return sorted(set(got)), unknown


def _by_kind(ch, conds) -> list[str]:
    """The finishes of the change's material_kind (and surface). A labor rate for "tile" never takes a quarry floor (its
    own install and rate); a waste on "tile" does (a quarry tile is tile to buy)."""
    want = ch.get("material_kind")
    if not want:
        return []
    kinds = {want} | ({"quarry"} if want == "tile" and ch["kind"] == "waste" else set())
    return sorted(t for t, c in conds.items() if c["kind"] in kinds and (not ch.get("surface") or c["surface"] == ch["surface"]))


def _lines_for(model, tag):
    return [ln for ln in model.estimate_lines or [] if _tag(ln.finish_tag) == tag]


def _material_lines(model, tag):
    """The finish's own material lines: role finish, or a base's / transition's primary row (role base / transition),
    which takes waste and a purchase pack the same way (live 2026-11-06: "10% waste on FTB-1, cartons of 22 pieces"
    refused because the tile cove base was booked on a base row)."""
    from modules.estimator_guide.engines.takeoff import is_material_row
    return [ln for ln in _lines_for(model, tag) if is_material_row(ln.role or "", ln.flooring_type)]


def _condition_price(ch, tags, labor, pieces, model, problems):
    """(decision record, card item) for a price kept on the conditions of `tags` (price_sources.condition_override), or
    (None, None) with the reason in problems. The amount stays in the unit the person said; $/PC on a base converts
    through the pieces per LF the same request (or the finish's stated pack) gives."""
    import price_sources
    from pricing import scoped_price_key
    slot = price_sources.CONDITION_LABOR if labor else price_sources.CONDITION_MATERIAL
    resolved, units, maths = [], {}, []
    for tag in tags:
        amount, unit = ch["amount"], ch["unit"]
        if unit in ("pc", "ea"):
            per_lf = pieces.get(tag) or ((model.purchase_overrides or {}).get(tag) or {}).get("pieces_per_lf")
            if not per_lf:
                problems.append(f"{tag}: a price per {unit.upper()} needs the pieces per LF (state it)")
                return None, None
            amount, unit = amount * per_lf, "lf"
            maths.append(f"{tag}: ${ch['amount']:g}/PC x {per_lf:g} PC/LF = ${amount:.4f}/LF")
        key = scoped_price_key(tag, slot)
        resolved.append([key, round(amount, 6)])
        units[key] = unit
    record = {"target": "labor_override" if labor else "finish_price", "id": None,
              "fields": {"label": slot, ("rate" if labor else "price"): ch["amount"], "unit": ch["unit"],
                         "finish_tags": tags, "resolved": resolved, "resolved_units": units, "condition_level": True,
                         **({"material_kind": ch["material_kind"]} if ch.get("material_kind") else {}),
                         **({"surface": ch["surface"]} if ch.get("surface") else {})}}
    what = "labor" if labor else "material"
    by_kind = f" ({ch.get('surface') + ' ' if ch.get('surface') else ''}{ch['material_kind']})" if ch.get("material_kind") else ""
    item = {"kind": "price", "target": "labor_override" if labor else "finish_price", "label": slot,
            "finish_tags": tags, "condition_level": True,
            "summary": f"{', '.join(tags)}{by_kind} {what}: ${ch['amount']:g}/{ch['unit'].upper()} on the condition",
            "math": "; ".join(maths)}
    return record, item


def plan(project_id, model, args, check=True):
    """(view, decision records, dependency digest) for the request against the estimate as it stands."""
    import pricing
    import bid_freeze
    from agent_runtime.receipts import digest
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.engines import takeoff as takeoff_engine

    problems: list[str] = []
    conds = conditions(project_id, model)
    source = args["source"]
    records, items = [], []
    pieces = {}                                   # finish tag -> pieces per LF the same request states
    clone = model.model_copy(deep=True)
    waiting: set = set()                          # finishes with no estimate line yet: kept on the condition

    def tags_of(ch, *, field="finish_tags"):
        given = ch.get(field) or []
        given = [given] if isinstance(given, str) else given
        got, unknown = _resolve_tags(given, conds)
        if unknown:
            problems.append(f"no such finish {', '.join(unknown)} (the project's finishes: {', '.join(sorted(conds)[:40])})")
        kinded = _by_kind(ch, conds)
        if ch.get("material_kind") and not kinded:
            problems.append(f"no {(ch.get('surface') or '') + ' ' if ch.get('surface') else ''}{ch['material_kind']} "
                            f"finish on this project to carry it (finishes: {', '.join(sorted(conds)[:40])})")
        return sorted(set(got) | set(kinded))

    for ch in args["changes"]:
        if ch["kind"] == "container":
            got = tags_of(ch, field="finish_tag")
            if not got:
                continue
            tag = got[0]
            finish = _material_lines(model, tag)
            measured = {MEASURED.get(ln.basis or "area_sf") for ln in finish} - {None}
            if not finish and not conds[tag]["lines"]:
                # no estimate line yet (the shapes are pencil): the pack waits on the condition, in its own measure
                measured = {"lf" if conds[tag]["surface"] in ("base", "transition") else "sf"}
                waiting.add(tag)
            elif not finish or len(measured) != 1:
                problems.append(f"{tag}: no material line measured in SF or LF to buy by the {ch['container']} "
                                "(add the finish's material first)")
                continue
            typed = [(ln, (getattr(model, "line_overrides", None) or {}).get(pricing.line_key(ln)) or {}) for ln in finish]
            typed = [(ln, own["qty"]) for ln, own in typed if own.get("qty") is not None]
            if typed:
                # A typed quantity belongs to the row as it is bought now; a pack makes a different row (pricing.line_key),
                # so the figure the person typed would silently stop counting and the bid would move with no word of it.
                ln, qty = typed[0]
                problems.append(f"{tag}: you typed a quantity of {qty:g} {ln.unit} for {ln.item}, and a pack is figured from "
                                "the measured takeoff, so it would be dropped. Clear your quantity in the estimate first, then set the pack")
                continue
            unit = next(iter(measured))
            per, why = ch["per_container"], f"{ch['per_container']:g} {ch['per_container_unit'].upper()}/{ch['container']}"
            if ch["per_container_unit"] == "pc":
                if unit != "lf":
                    problems.append(f"{tag}: a pack counted in pieces fits a base sold by the LF; {tag} is measured in SF")
                    continue
                per = ch["per_container"] / ch["pieces_per_lf"]
                why += f" at {ch['pieces_per_lf']:g} pc/LF = {per:g} LF/{ch['container']}"
                pieces[tag] = ch["pieces_per_lf"]
            elif ch["per_container_unit"] != unit:
                problems.append(f"{tag} is measured in {unit.upper()}; a pack of {why} does not convert")
                continue
            elif ch.get("pieces_per_lf"):
                pieces[tag] = ch["pieces_per_lf"]
            fields = {"finish_tag": tag, "container": ch["container"], "per_container": round(per, 6), "unit": unit,
                      "source": f"{why}: {source}"[:500]}
            if ch.get("pieces_per_lf"):
                fields["pieces_per_lf"] = ch["pieces_per_lf"]
            if ch["per_container_unit"] == "pc":
                fields["pieces_per_container"] = ch["per_container"]
            records.append({"target": "purchase_override", "id": None, "fields": fields})
            items.append({"kind": "container", "finish_tag": tag, "summary": f"{tag}: buy in whole {_PLURAL.get(ch['container'], ch['container'] + 's')} of {why}"})
        elif ch["kind"] == "waste":
            for tag in tags_of(ch):
                if not _material_lines(model, tag):
                    if conds[tag]["lines"]:
                        problems.append(f"{tag}: no material line to carry {ch['waste_pct'] * 100:g}% waste")
                        continue
                    waiting.add(tag)
                records.append({"target": "waste_override", "id": None,
                                "fields": {"finish_tag": tag, "waste_pct": ch["waste_pct"]}})
                # a typed quantity prices as typed (pricing.price_model): the waste is saved but does not change that line
                typed = [ln for ln in _material_lines(model, tag)
                         if ((getattr(model, "line_overrides", None) or {}).get(pricing.line_key(ln)) or {}).get("qty") is not None]
                items.append({"kind": "waste", "finish_tag": tag, "summary": f"{tag}: {ch['waste_pct'] * 100:g}% waste"
                              + ("; typed quantity used as is, waste not applied" if typed else "")})
        elif ch["kind"] == "coverage":
            record, item = _coverage_record(project_id, model, ch, source, problems)
            if record:
                records.append(record)
                items.append(item)
    # A waste given by tags never silently skips a finish of the same material (run D 2026-11-06: FT / WT took 10%, the
    # tile cove bases FTB-1 / FTB-2 were not on the card and nobody was told): the card names what it leaves out.
    wasted = {r["fields"]["finish_tag"] for r in records if r["target"] == "waste_override"}
    named = {conds[t]["kind"] for t in wasted if conds.get(t, {}).get("kind")}
    named |= {"quarry"} if "tile" in named else set()
    left_out = [{"finish_tag": t, "kind": c["kind"], "surface": c["surface"]} for t, c in sorted(conds.items())
                if c["kind"] in named and t not in wasted]
    for record in records:
        pipeline._dispatch_decision(clone, record)
    takeoff_engine.run_takeoff(clone)

    for ch in args["changes"]:
        if ch["kind"] != "price":
            continue
        target, label, unit = ch["target"], ch["label"], ch["unit"]
        labor = target == "labor_override"
        key = "rate" if labor else "price"
        lines = [ln for ln in clone.estimate_lines or [] if (ln.role == "labor") == labor
                 and (target != "installed_price" or ln.role == "finish")
                 and pricing._norm(pricing._price_label(ln)) == label] if label else []
        if ch["finish_tags"] or ch.get("material_kind"):
            tags = tags_of(ch)
            if not tags:
                continue
            if target != "installed_price" and (not label or (not lines and not any(conds[t]["lines"] for t in tags))):
                # no line label to key it by (no estimate lines yet, or the price given by finish / by kind): the
                # price is the condition's own, and every line later built from that condition prices from it
                record, item = _condition_price(ch, tags, labor, pieces, clone, problems)
                if record:
                    records.append(record)
                    pipeline._dispatch_decision(clone, record)
                    items.append(item)
                    waiting |= {t for t in tags if not conds[t]["lines"]}
                continue
            ch = {**ch, "finish_tags": tags}
        if ch["finish_tags"]:
            have = {_tag(ln.finish_tag) for ln in lines}
            gone = [t for t in ch["finish_tags"] if t not in have]
            if gone:
                problems.append(f"{label!r} prices no line of {', '.join(gone)}"
                                + (f"; it prices {', '.join(sorted(have))}" if have else ""))
            lines = [ln for ln in lines if _tag(ln.finish_tag) in ch["finish_tags"]]
        if not lines:
            if not ch["finish_tags"]:
                from agent_runtime.protected_actions import price_labels
                known = price_labels(clone, target)
                problems.append(f"no estimate line prices under {label!r}; the {'labor' if labor else 'material'} "
                                f"labels are: {', '.join(repr(k) for k in known[:30])}")
            continue
        resolved, units, maths = [], {}, []
        by_key = {}
        for ln in lines:
            k = pricing.scoped_price_key(ln.finish_tag, label) if ch["finish_tags"] else label
            by_key.setdefault(k, []).append(ln)
        bad = False
        for k, group in by_key.items():
            measured = {(getattr(ln, "purchase_original_unit", "") or ln.unit or "").lower() for ln in group}
            if len(measured) != 1:
                problems.append(f"{label!r} prices lines in {', '.join(sorted(u.upper() for u in measured))}; name the finishes")
                bad = True
                break
            mu = next(iter(measured))
            value = pricing.convert_rate(ch["amount"], unit, mu)
            tag = _tag(group[0].finish_tag)
            if value is None and unit in ("pc", "ea") and mu == "lf":
                per_lf = pieces.get(tag) or ((clone.purchase_overrides or {}).get(tag) or {}).get("pieces_per_lf")
                if per_lf:
                    value = ch["amount"] * per_lf
                    maths.append(f"{tag}: ${ch['amount']:g}/PC x {per_lf:g} PC/LF = ${value:.4f}/LF")
            if value is None:
                problems.append(f"{label!r} on {tag or 'its lines'}: a price per {unit.upper()} does not convert to "
                                f"{mu.upper()}" + (" (state the pieces per LF)" if unit in ("pc", "ea") else ""))
                bad = True
                break
            if unit != mu and not maths:
                maths.append(f"${ch['amount']:g}/{unit.upper()} = ${value:.4f}/{mu.upper()}")
            resolved.append([k, round(value, 6)])
            units[k] = mu
        if bad:
            continue
        fields = {"label": label, key: ch["amount"], "unit": unit, "resolved": resolved, "resolved_units": units,
                  **({"finish_tags": ch["finish_tags"]} if ch["finish_tags"] else {})}
        if target == "installed_price":
            fields = {"label": label, "price": resolved[0][1], "resolved_units": {label: units[resolved[0][0]]}}
        record = {"target": target, "id": None, "fields": fields}
        records.append(record)
        pipeline._dispatch_decision(clone, record)
        what = "labor" if labor else "installed" if target == "installed_price" else "material"
        items.append({"kind": "price", "target": target, "label": label,
                      "finish_tags": sorted({_tag(ln.finish_tag) for ln in lines if ln.finish_tag}),
                      "summary": f"{label} ({what}): ${ch['amount']:g}/{unit.upper()}"
                                 + (f" on {', '.join(ch['finish_tags'])}" if ch["finish_tags"] else ""),
                      "math": "; ".join(maths)})
    if problems and check:
        raise HTTPException(422, {"code": "estimate_changes_refused", "message": (
            "Nothing was proposed; fix these and send every change again in one request: " + " | ".join(problems)),
            "problems": problems})

    before = bid_freeze.priced_for(project_id, live=True, model=model)
    after = bid_freeze.priced_for(project_id, live=True, model=clone)
    touched = {i.get("finish_tag") for i in items if i.get("finish_tag")} | {t for i in items for t in i.get("finish_tags") or []}
    labels = {i["label"] for i in items if i["kind"] == "price"} | {pricing._norm(i["line"]) for i in items if i["kind"] == "coverage"}
    was = {(l.get("finish_tag"), l.get("item"), l.get("role")): l for l in before.get("lines") or []}
    rows = []
    for ln in after.get("lines") or []:
        if _tag(ln.get("finish_tag")) not in touched and pricing._norm(ln.get("item") or "") not in labels:
            continue
        old = was.get((ln.get("finish_tag"), ln.get("item"), ln.get("role"))) or {}
        rows.append({"finish_tag": ln.get("finish_tag"), "line": ln.get("item"), "role": ln.get("role"),
                     "qty_from": old.get("qty"), "qty": ln.get("qty"), "unit_from": old.get("unit"), "unit": ln.get("unit"),
                     "from": old.get("unit_price"), "to": ln.get("unit_price"),
                     "extended_from": old.get("extended"), "extended_to": ln.get("extended"),
                     **({"issue": ln.get("rate_issue")} if ln.get("rate_issue") else {})})
    tb = (before.get("totals") or {}).get("bid_total")
    ta = (after.get("totals") or {}).get("bid_total")
    if (check and items and all(i["kind"] == "price" and not i.get("condition_level") for i in items) and rows
            and all(r.get("from") == r.get("to") and r.get("qty_from") == r.get("qty") for r in rows)):
        # live browser run (sweep 14): "$150 each" with no finish named wrote a job-wide price that an earlier price kept
        # per finish ($185, approved before) overrides, so the card changed nothing and could still be approved
        raise HTTPException(422, {"code": "estimate_changes_refused", "message": (
            "Nothing was proposed: none of these prices moves an estimate line (they equal what the lines carry now, or an "
            "earlier price saved for the finish wins over one with no finish named). Send them again with finish_tags "
            "naming each line's finish: " + ", ".join(sorted({t for r in rows for t in [r.get("finish_tag")] if t}))),
            "problems": ["no price moves a line"]})
    view = {"title": f"Apply {len(items)} estimate change{'s' if len(items) != 1 else ''}", "items": items,
            **({"on_conditions": sorted(waiting), "note": (
                f"{', '.join(sorted(waiting))} {'has' if len(waiting) == 1 else 'have'} no estimate line yet (the shapes "
                "are not accepted): these prices, packs and waste are saved on the condition and price its lines when "
                "the takeoff is accepted.")} if waiting else {}),
            "rows": rows[:120], "source": source, "total_before": tb, "total_after": ta,
            "total_delta": round(ta - tb, 2) if isinstance(ta, (int, float)) and isinstance(tb, (int, float)) else None,
            **({"problems": problems} if problems else {}),
            **({"not_included": left_out, "not_included_note": (
                "Not on this card: " + ", ".join(f"{x['finish_tag']} ({x['kind']}{' ' + x['surface'] if x['surface'] else ''})"
                                                 for x in left_out)
                + " keep their own waste; the waste here names only the finishes listed above.")} if left_out else {}),
            "warning": "Changes this project only, all together in one save. Prices are the ones you stated; "
                       "packs order whole cartons job-wide"
                       + ("; coverages order whole bags / pails off the measured SF or LF." if any(
                           i["kind"] == "coverage" for i in items) else ".")}
    deps = digest({"project_id": project_id, "records": records,
                   "values": {k: [getattr(model, k).get(x) for x in sorted(getattr(model, k))]
                              for k in ("finish_price_overrides", "labor_rate_overrides", "installed_prices",
                                        "purchase_overrides", "waste_overrides", "coverage_overrides")},
                   "lines": sorted((ln.finish_tag or "", ln.item or "", ln.role or "", ln.unit or "",
                                    round(float(ln.qty or 0), 4)) for ln in model.estimate_lines or []
                                   if _tag(ln.finish_tag) in touched)})
    return view, records, deps


def preview(project_id, args, check=True):
    from modules.estimator_guide import pipeline
    model = pipeline.load_model(project_id)
    if model is None:
        raise HTTPException(404, "no model")
    view, _, deps = plan(project_id, model, args, check)
    return view, deps


def run(project_id, request, args):
    """The approved request, saved: every change in one decision-log write."""
    import main
    from deps import current_user
    from modules.estimator_guide import pipeline
    model = pipeline.load_model(project_id)
    if model is None:
        raise HTTPException(404, "no model")
    main._guard_locked(project_id, args.get("locked_ok") is True)
    view, records, _ = plan(project_id, model, args)
    pipeline.record_and_project(project_id, records, actor=main.actor_fields(current_user(request)), base_rev=None)
    return {"state": "applied", "changes": len(view["items"]), "items": [i["summary"] for i in view["items"]],
            **({"on_conditions": view["on_conditions"], "note": view["note"]} if view.get("on_conditions") else {}),
            "total_before": view["total_before"], "total_after": view["total_after"]}
