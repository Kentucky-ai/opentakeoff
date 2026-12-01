"""Domain entry point shared by chat, MCP and direct agent HTTP callers."""
import re

from fastapi import HTTPException

from agent_runtime import approvals
from deps import current_user
from project_lock import project_write_lock


def approval_reference(request, body):
    header = request.headers.get("x-agent-approval-id")
    supplied = body.get("approval_id")
    if header and supplied and header != supplied:
        raise HTTPException(409, "Approval references disagree; use one exact request ID")
    return header or supplied


def inputs(action, body):
    allowed = {"propose_price_edit":("target","fields","base_rev","locked_ok"),
               "propose_quantity_edit": ("finish_tag", "item", "qty", "unit", "source", "unit_cost", "base_rev", "locked_ok"),
               "propose_coverage_edit": ("lookup_id", "candidate_id", "target", "finish_tag", "item", "item_id", "end",
                                         "base_rev", "locked_ok"),
               "apply_estimate_template": ("template_id", "locked_ok", "base_rev"),
               "scope_merge": ("keep_id", "drop_ids", "locked_ok", "base_rev"),
               "start_parse": ("confirm", "mode", "sheets"),
               "delete_rfi": ("rfi_id", "locked_ok", "base_rev"),
               "propose_estimate_changes": ("changes", "source", "base_rev", "locked_ok"),
               "propose_shape_review": ("op", "shape_ids", "reason")}
    args = {k: body[k] for k in allowed[action] if k in body}
    if action == "scope_merge":
        drops = args.get("drop_ids", [])
        if not isinstance(drops, list) or not all(isinstance(i, str) and i for i in drops):
            raise HTTPException(422, "drop_ids must be scope ID strings")
        args["drop_ids"] = sorted(set(args.get("drop_ids", [])) - {args.get("keep_id")})
    if action=='propose_price_edit':
        import math
        target=args.get('target');fields=args.get('fields',{})
        if target not in ('finish_price','labor_override','installed_price'):raise HTTPException(422,'Unsupported price target')
        key='rate' if target=='labor_override' else 'price'
        if not isinstance(fields,dict) or set(fields)-{'label',key,'finish_tags','unit'} or not str(fields.get('label','')).strip():
            raise HTTPException(422,'Name the exact price label and its new value')
        value=fields.get(key)
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:
            raise HTTPException(422,'Price must be finite and non-negative; zero clears the override')
        tags=fields.get('finish_tags')
        if tags is not None and (not isinstance(tags,list) or not tags or not all(isinstance(t,str) and t.strip() for t in tags)):
            raise HTTPException(422,'finish_tags is a list of the finish tags the change applies to')
        unit=fields.get('unit')
        if unit is not None and (not isinstance(unit,str) or not unit.strip()):
            raise HTTPException(422,'unit is the unit the person stated the price in (sy, sf, lf, ea)')
        if target=='installed_price' and (tags or unit):
            raise HTTPException(422,'finish_tags and unit apply to finish_price and labor_override')
        args['fields']={'label':' '.join(str(fields['label']).lower().split()),key:value,
                        **({'finish_tags':sorted({t.strip().upper() for t in tags})} if tags else {}),
                        **({'unit':unit.strip().lower()} if unit else {})}
    if action == "propose_quantity_edit":
        args = quantity_inputs(args)
    if action == "propose_estimate_changes":
        from agent_runtime import estimate_changes
        args = estimate_changes.inputs(args)
    if action == "propose_coverage_edit":
        args = coverage_inputs(args)
    if action == "propose_shape_review":
        import shape_review
        return shape_review.inputs(args)
    args["locked_ok"] = args.get("locked_ok") is True
    if action == "start_parse":
        import document_reading
        args = {"confirm": args.get("confirm") is True, "mode": "extract", "sheets": document_reading.normalize(args.get("sheets", []))}
    return args


def price_labels(model, target):
    """The labels the estimate's lines price under for a price target: material lines (finish_price) or labor lines
    (labor_override), normalized as the overrides are keyed (pricing._price_label / price_sources.resolve)."""
    import pricing
    labor=target=='labor_override'
    out=[]
    lines=list(getattr(model,'estimate_lines',None) or [])
    # A line that exists only inside a bid alternate (a substitute product: live 2026-10-20, Clinic ALT 1's Mohawk
    # plank) prices under its own label in that alternate's run, so its label is one of the estimate's too.
    try:
        from modules.estimator_guide import alternates
        from modules.estimator_guide.engines import takeoff as takeoff_engine
        for aid in alternates.alternate_ids(model):
            scenario=alternates.scenario_model(model,aid)
            takeoff_engine.run_takeoff(scenario,scenario=aid)
            lines+=list(scenario.estimate_lines or [])
    except Exception:  # noqa: BLE001 - the base lines still answer
        pass
    for ln in lines:
        if (ln.role=='labor')!=labor or (target=='installed_price' and ln.role!='finish'):
            continue
        key=' '.join(str(pricing._price_label(ln)).lower().split())
        if key and key not in out:
            out.append(key)
    return out


def _price_change_rows(project_id, model, target, fields, check=True):
    """What the card shows for a price change the person stated (owner 2026-10-22: humans set prices; told to change
    one, the assistant does exactly that, converts the units itself and shows the math): every estimate line it touches,
    from -> to in that line's own unit, the conversion, and the estimate total before -> after."""
    import pricing
    import bid_freeze
    from modules.estimator_guide import pipeline
    labor=target=='labor_override';key='rate' if labor else 'price'
    label=fields['label'];tags=fields.get('finish_tags') or [];unit=fields.get('unit') or ''
    lines=[ln for ln in (model.estimate_lines or []) if (ln.role=='labor')==labor
           and pricing._norm(pricing._price_label(ln))==label]
    if tags:
        have=sorted({ln.finish_tag for ln in lines if ln.finish_tag})
        missing=[t for t in tags if pricing._norm(t) not in {pricing._norm(h) for h in have}]
        if missing and check:
            raise HTTPException(422,{'code':'unknown_finish_tag','message':(
                f"No {label!r} line prices for {', '.join(missing)}. The finishes that have one: "+', '.join(have[:40])),
                'finish_tags':have[:80]})
        lines=[ln for ln in lines if pricing._norm(ln.finish_tag) in {pricing._norm(t) for t in tags}]
    if unit:
        bad=sorted({ln.unit for ln in lines if ln.unit and pricing.convert_rate(1.0,unit,ln.unit) is None})
        if bad and check:
            raise HTTPException(422,{'code':'unit_mismatch','message':(
                f"A price per {unit.upper()} does not convert to these lines' unit ({', '.join(u.upper() for u in bad)}). "
                "Ask the person for the price in the lines' unit.")})
    clone=model.model_copy(deep=True)
    overrides=clone.labor_rate_overrides if labor else clone.finish_price_overrides
    for k,v in pipeline.price_override_items(clone,fields,key,labor=labor):
        if v and v>0:overrides[k]=v
        else:overrides.pop(k,None)
    before=bid_freeze.priced_for(project_id,live=True,model=model)
    after=bid_freeze.priced_for(project_id,live=True,model=clone)
    was={l['id']:l for l in before.get('lines') or []};now={l['id']:l for l in after.get('lines') or []}
    rows=[{'finish_tag':ln.finish_tag,'line':ln.item,'qty':ln.qty,'unit':ln.unit,
           'from':(was.get(ln.id) or {}).get('unit_price'),'to':(now.get(ln.id) or {}).get('unit_price'),
           'extended_from':(was.get(ln.id) or {}).get('extended'),'extended_to':(now.get(ln.id) or {}).get('extended')}
          for ln in lines]
    math_line=''
    line_units=sorted({ln.unit for ln in lines if ln.unit})
    value=fields.get(key)
    if unit and value and line_units:
        math_line='; '.join(f"${value:g}/{unit.upper()} = ${pricing.convert_rate(value,unit,u):.4f}/{u.upper()}"
                            for u in line_units if pricing.convert_rate(value,unit,u) is not None)
    tb=(before.get('totals') or {}).get('bid_total');ta=(after.get('totals') or {}).get('bid_total')
    return {'rows':rows,'math':math_line,'total_before':tb,'total_after':ta,
            'total_delta':round(ta-tb,2) if isinstance(ta,(int,float)) and isinstance(tb,(int,float)) else None}


def price_dependencies(project_id, model, target, fields):
    """What a price card's approval depends on: this label's own overrides and the lines it prices, not the whole project.
    Live 2026-11-05: every price card went stale while the person approved the one before it, because each saved price
    changed the whole-model snapshot the others were pinned to. Another label's change leaves this card valid."""
    import pricing
    from agent_runtime.receipts import digest
    from modules.estimator_guide import pipeline
    labor = target == 'labor_override'
    values = {'finish_price': model.finish_price_overrides, 'labor_override': model.labor_rate_overrides,
              'installed_price': model.installed_prices}[target]
    label = fields['label']
    keys = {label}
    if target != 'installed_price':
        keys |= {k for k, _ in pipeline.price_override_items(model, fields, 'rate' if labor else 'price', labor=labor)}
    lines = sorted((ln.finish_tag or '', ln.unit or '', round(float(ln.qty or 0), 4), bool(ln.needs_qty))
                   for ln in (model.estimate_lines or []) if (ln.role == 'labor') == labor
                   and pricing._norm(pricing._price_label(ln)) == label)
    return digest({'project_id': project_id, 'target': target, 'label': label,
                   'values': {k: values.get(k) for k in sorted(keys)}, 'lines': lines,
                   'pricing_method': getattr(model, 'pricing_method', None)})


QUANTITY_UNITS = ("sf", "sy", "lf", "ea", "gal", "box", "ctn", "roll", "bag", "pc", "set", "ls", "hr", "day")


def quantity_inputs(args):
    """A typed quantity the person states for an estimate line (TL2 63 SF, 21 LF of edge trim): finish tag, the line's
    item, quantity, unit and where the number came from. Live 2026-11-05: the assistant had no way to enter one."""
    import math
    out = {}
    for key, limit in (("finish_tag", 40), ("item", 200), ("source", 240)):
        value = " ".join(str(args.get(key) or "").split())
        if len(value) > limit:
            raise HTTPException(422, f"{key} is limited to {limit} characters")
        out[key] = value
    if not out["finish_tag"] and not out["item"]:
        raise HTTPException(422, "Name the finish tag and/or the estimate line the quantity is for")
    if not out["source"]:
        raise HTTPException(422, "Say where the quantity comes from (the person's figure, a schedule, a sheet note)")
    qty = args.get("qty")
    if isinstance(qty, bool) or not isinstance(qty, (int, float)) or not math.isfinite(qty) or qty <= 0 or qty > 1e9:
        raise HTTPException(422, "qty must be a positive number")
    out["qty"] = float(qty)
    unit = str(args.get("unit") or "").strip().lower()
    if unit not in QUANTITY_UNITS:
        raise HTTPException(422, "unit must be one of " + ", ".join(QUANTITY_UNITS))
    out["unit"] = unit
    if args.get("unit_cost") is not None:
        cost = args["unit_cost"]
        if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not math.isfinite(cost) or cost < 0:
            raise HTTPException(422, "unit_cost must be a non-negative number the person stated")
        out["unit_cost"] = float(cost)
    for key in ("base_rev", "locked_ok"):
        if key in args:
            out[key] = args[key]
    return out


def _quantity_target(model, args, check=True):
    """The estimate line a typed quantity lands on: the line of that finish whose item (or price label) is the one
    named, or the finish's own line in that unit. None: no line matches, so the quantity becomes its own typed line."""
    import pricing
    tag = pricing._norm(args.get("finish_tag"))
    item = pricing._norm(args.get("item"))
    lines = [ln for ln in (model.estimate_lines or []) if not tag or pricing._norm(ln.finish_tag) == tag]
    if item:
        exact = [ln for ln in lines if item in (pricing._norm(ln.item), pricing._norm(pricing._price_label(ln)))]
        lines = exact or [ln for ln in lines if item in pricing._norm(ln.item)]
    else:
        lines = [ln for ln in lines if ln.role == "finish" and pricing._norm(ln.unit) == args["unit"]]
    keys = {}
    for ln in lines:
        keys.setdefault(pricing.line_key(ln), ln)
    if len(keys) > 1 and check:
        raise HTTPException(422, {"code": "ambiguous_line", "message": (
            "More than one estimate line matches; name the line's item exactly: "
            + "; ".join(f"{ln.finish_tag} {ln.item} ({ln.unit})" for ln in list(keys.values())[:20]))})
    line = next(iter(keys.values()), None)
    if line is not None and pricing._norm(line.unit) != args["unit"] and check:
        raise HTTPException(422, {"code": "unit_mismatch", "message": (
            f"{line.finish_tag} {line.item} is priced per {line.unit}; ask the person for the quantity in {line.unit}.")})
    return line


def addon_id(args):
    from agent_runtime.receipts import digest
    return "typed-" + digest([args.get("finish_tag"), args.get("item"), args["unit"]])[:16]


def quantity_preview(model, args, check=True):
    import pricing
    from agent_runtime.receipts import digest
    line = _quantity_target(model, args, check)
    name = " ".join(x for x in (args.get("finish_tag"), args.get("item")) if x)
    if line is not None:
        key = pricing.line_key(line)
        own = (getattr(model, "line_overrides", {}) or {}).get(key) or {}
        view = {"title": "Enter a typed quantity", "mode": "line", "line": f"{line.finish_tag} {line.item}".strip(),
                "line_key": key, "unit": line.unit, "from": None if line.needs_qty else line.qty,
                "override_from": own.get("qty"), "to": args["qty"], "source": args["source"],
                "warning": ("The line prices at this quantity; the takeoff's own figure stays beside it. "
                            "\"Back to the takeoff quantity\" in the estimate undoes it.")}
        deps = {"line": key, "unit": line.unit, "override": own}
    else:
        aid = addon_id(args)
        existing = next((a for a in model.addons if a.id == aid), None)
        view = {"title": "Add a typed quantity line", "mode": "addon", "line": name, "unit": args["unit"],
                "from": existing.qty if existing else None, "to": args["qty"], "source": args["source"],
                "unit_cost": args.get("unit_cost"),
                "warning": ("No estimate line carries this yet, so it is added as its own material line"
                            + ("." if args.get("unit_cost") is not None else ", unpriced until you give its price."))}
        deps = {"addon": aid, "existing": existing.model_dump(mode="json") if existing else None}
    return view, digest({"quantity": deps})


def run_quantity_edit(project_id, request, args):
    """The saved change for an approved typed quantity, through the estimate's own edit route (decision-logged)."""
    import main
    from modules.estimator_guide import pipeline
    model = pipeline.load_model(project_id)
    if model is None:
        raise HTTPException(404, "no model")
    view, _ = quantity_preview(model, args)
    note = f"Typed quantity {args['qty']:g} {args['unit'].upper()}: {args['source']}"[:300]
    if view["mode"] == "line":
        body = main.EditBody(target="line_override", id=view["line_key"],
                             fields={"qty": args["qty"], "description": f"{view['line']} ({note})"[:300]},
                             locked_ok=args.get("locked_ok") is True, base_rev=None)
    else:
        fields = {"name": view["line"] or "Typed quantity", "qty": args["qty"], "unit": args["unit"],
                  "section": "material", "note": note}
        if args.get("unit_cost") is not None:
            fields["unit_cost"] = args["unit_cost"]
        body = main.EditBody(target="addon_add", id=addon_id(args), fields=fields,
                             locked_ok=args.get("locked_ok") is True, base_rev=None)
    main._edit_model(project_id, request, body)
    return {"project_id": project_id, "state": "applied", "mode": view["mode"], "line": view["line"], "qty": args["qty"], "unit": args["unit"],
            "source": args["source"]}


def coverage_inputs(args):
    """Which saved lookup candidate, and where it goes: an estimate line (this project's coverage for that item and unit)
    or a company price-list item. The coverage, URL and quote are never arguments: they are read back from the saved
    lookup (coverage_lookup.save), so nothing the model typed can become a coverage."""
    out = {}
    lookup_id, candidate_id = str(args.get("lookup_id") or ""), str(args.get("candidate_id") or "")
    if not re.fullmatch(r"cov-[0-9a-f]{16}", lookup_id) or not re.fullmatch(r"[0-9a-f]{12}", candidate_id):
        raise HTTPException(422, "Pass the lookup_id and a candidate id from find_manufacturer_coverage")
    out.update(lookup_id=lookup_id, candidate_id=candidate_id)
    target = args.get("target") or "estimate_line"
    if target not in ("estimate_line", "price_list_item"):
        raise HTTPException(422, "target is estimate_line or price_list_item")
    out["target"] = target
    end = args.get("end") or "low"
    if end not in ("low", "high"):
        raise HTTPException(422, "end is low (the conservative end of a published range, the default) or high")
    out["end"] = end
    for key, limit in (("finish_tag", 40), ("item", 200), ("item_id", 64)):
        value = " ".join(str(args.get(key) or "").split())
        if len(value) > limit:
            raise HTTPException(422, f"{key} is limited to {limit} characters")
        if value:
            out[key] = value
    if target == "estimate_line" and not out.get("item"):
        raise HTTPException(422, "Name the estimate line's item (estimate_summary's line label)")
    if target == "price_list_item" and not out.get("item_id"):
        raise HTTPException(422, "Name the price-list item_id (read_costbook_records)")
    for key in ("base_rev", "locked_ok"):
        if key in args:
            out[key] = args[key]
    return out


def _coverage_candidate(project_id, args):
    import coverage_lookup
    found = coverage_lookup.saved_candidate(project_id, args["lookup_id"], args["candidate_id"])
    if found is None:
        raise HTTPException(422, {"code": "lookup_not_found", "message": (
            "That lookup or candidate is not saved for this project (lookups are kept 7 days). Run "
            "find_manufacturer_coverage again and use one of its candidate ids.")})
    record, candidate = found
    if not candidate.get("applies"):
        raise HTTPException(422, {"code": "not_applicable", "message": candidate.get("why_not") or
                                  "This figure is not stated per the line's own sales unit."})
    value = (candidate.get("range") or [candidate["coverage"]] * 2)[1] if args["end"] == "high" else candidate["coverage"]
    return record, candidate, float(value)


def coverage_preview(project_id, model, args, check=True):
    """The card for a manufacturer coverage: the figure, the exact quote, URL and date, the conditions it assumes and
    any the job does not share, and what it changes."""
    import coverage_lookup
    import pricing
    from agent_runtime.receipts import digest
    from modules.estimator_guide.engines.takeoff import coverage_key
    record, cand, value = _coverage_candidate(project_id, args)
    per_unit = cand["per_unit"]
    view = {"title": "Use the manufacturer's published coverage", "target": args["target"], "to": value,
            "measure": cand["coverage_unit"], "per": cand["per"], "per_unit": per_unit,
            "manufacturer": record.get("manufacturer") or "", "product": record.get("product") or "",
            "quote": cand["quote"], "url": cand["url"], "title_of_page": cand.get("title") or "",
            "retrieved_at": cand.get("retrieved_at") or record.get("retrieved_at"), "assumes": cand.get("assumes") or {},
            "differs": cand.get("differs") or [], "end": args["end"]}
    if cand.get("range"):
        view["range"] = cand["range"]
        view["range_note"] = (cand.get("range_note") if args["end"] == "low" else
                              f"published {cand['range'][0]:g}-{cand['range'][1]:g}: the HIGH end was asked for, which "
                              "orders fewer units than the conservative low end")
    if args["target"] == "estimate_line":
        tag, item = pricing._norm(args.get("finish_tag")), pricing._norm(args["item"])
        lines = [ln for ln in (model.estimate_lines or []) if pricing._norm(ln.item) == item
                 and (not tag or pricing._norm(ln.finish_tag) == tag)]
        if check and not lines:
            raise HTTPException(422, {"code": "unknown_line", "message": (
                f"No estimate line is {args['item']!r}" + (f" on {args['finish_tag']}" if args.get("finish_tag") else "")
                + ". Use estimate_summary's line label exactly.")})
        unit = next((ln.unit for ln in lines), per_unit)
        if check and coverage_lookup.unit_word(unit) != per_unit:
            raise HTTPException(422, {"code": "unit_mismatch", "message": (
                f"{args['item']} is sold per {unit}; this figure is per {cand['per']}. Not converted: ask the person "
                f"how many {per_unit}s are in one {unit}.")})
        key = coverage_key(lines[0].item if lines else args["item"], unit, args.get("finish_tag", ""))
        own = (getattr(model, "coverage_overrides", {}) or {}).get(key)
        view.update(mode="estimate_line", line=" ".join(x for x in (args.get("finish_tag"), args["item"]) if x),
                    key=key, unit=unit, **{"from": (own or {}).get("coverage")},
                    waiting=sum(1 for ln in lines if ln.needs_qty),
                    warning=("This project's " + (f"{args['finish_tag']} " if args.get("finish_tag") else "")
                             + f"{args['item']} lines are ordered at {value:g} {cand['coverage_unit']} per {unit}; "
                             "the source rides on each line. The company price list is unchanged."))
        deps = {"coverage": key, "own": own, "lines": sorted((ln.finish_tag or "", ln.unit or "") for ln in lines)}
    else:
        import costbook
        row = costbook.load()["items"].get(args["item_id"])
        if row is None:
            raise HTTPException(404, "price-list item not found")
        if check and coverage_lookup.unit_word(row.get("unit")) != per_unit:
            raise HTTPException(422, {"code": "unit_mismatch", "message": (
                f"{row['name']} is sold per {row.get('unit')}; this figure is per {cand['per']}. Not converted.")})
        view.update(mode="price_list_item", line=row["name"], item_id=args["item_id"], unit=row.get("unit"),
                    **{"from": row.get("coverage")},
                    warning=("Changes the company price list (an admin's approval): every new build-up row using this "
                             "item starts from this coverage. Existing estimates keep theirs."))
        deps = {"item": row}
    return view, digest({"coverage_edit": deps, "candidate": cand["id"], "end": args["end"]})


def run_coverage_edit(project_id, request, args):
    """The saved change for an approved coverage: a decision-logged project coverage, or the price-list item (admin)."""
    import main
    from modules.estimator_guide import pipeline
    model = pipeline.load_model(project_id)
    if model is None:
        raise HTTPException(404, "no model")
    view, _ = coverage_preview(project_id, model, args)
    record, cand, value = _coverage_candidate(project_id, args)
    source = {"source_url": cand["url"], "quote": cand["quote"][:1000], "retrieved_at": str(view["retrieved_at"] or "")[:40],
              "manufacturer": view["manufacturer"], "product": view["product"], "per_unit": cand["per_unit"],
              "per": cand["per"][:60], "title": view["title_of_page"][:300]}
    if view["mode"] == "estimate_line":
        fields = {"coverage": value, "measure": cand["coverage_unit"], **source, "conditions": view["assumes"], "end": args["end"],
                  **({"range": view["range"]} if view.get("range") else {})}
        main._edit_model(project_id, request, main.EditBody(target="coverage_override", id=view["key"], fields=fields,
                                                            locked_ok=args.get("locked_ok") is True, base_rev=None))
    else:
        import company_library as lib
        import costbook
        from library_api import _admin
        user = _admin(request)
        row = costbook.load()["items"][args["item_id"]]
        try:
            costbook.put("items", args["item_id"], {**row, "coverage": value, "coverage_source": {
                **source, "coverage": value, "measure": cand["coverage_unit"], "conditions": view["assumes"],
                **({"range": view["range"]} if view.get("range") else {})}}, by=user.get("name", ""))
        except lib.LibraryError as exc:
            raise HTTPException(exc.status, exc.message)
    return {"state": "applied", "mode": view["mode"], "line": view["line"], "coverage": value,
            "measure": cand["coverage_unit"], "per_unit": cand["per_unit"], "source_url": cand["url"]}


# Actions whose approval click applies the change itself: the person's own decision runs the exact saved request, so a
# price takes one click, not "Approve change", then "Make the change" and another model round (live 2026-11-05).
DIRECT = ("propose_price_edit", "propose_quantity_edit", "propose_estimate_changes", "propose_coverage_edit",
          "propose_shape_review")


def run_direct(project_id, request, action, args):
    import main
    if action == "propose_price_edit":
        main._edit_model(project_id, request, main.EditBody(target=args["target"], fields=dict(args["fields"]),
                                                            locked_ok=args.get("locked_ok") is True, base_rev=None))
        return {"state": "applied", "target": args["target"], "label": args["fields"]["label"]}
    if action == "propose_quantity_edit":
        return run_quantity_edit(project_id, request, args)
    if action == "propose_estimate_changes":
        from agent_runtime import estimate_changes
        return estimate_changes.run(project_id, request, args)
    if action == "propose_coverage_edit":
        return run_coverage_edit(project_id, request, args)
    if action == "propose_shape_review":
        import shape_review
        return shape_review.run(project_id, request, args)
    raise HTTPException(422, "This request is made by the assistant after approval")


def execute_approved(project_id, request, approval_id):
    """Run an approved request now, for the person who approved it. Same single-use, expiry and current-inputs checks
    as the assistant's own execution; the result is recorded, so an assistant replay of the same approval reports it
    instead of repeating it. Actions outside DIRECT stay approved for the assistant to carry out."""
    import main
    user = current_user(request)
    with project_write_lock(project_id):
        record = approvals._find(main._read_annotations(project_id), approval_id, user)
        if record["action"] not in DIRECT or record["state"] != "approved":
            return approvals.public(record)
        if record["dependencies"] != preview(project_id, record["action"], record["arguments"], check=False)[1]:
            raise HTTPException(409, "The project changed under this request; ask for a fresh preview")
        approvals.stamp(project_id, record, "executing")
        try:
            result = run_direct(project_id, request, record["action"], record["arguments"])
        except HTTPException:
            approvals.stamp(project_id, record, "approved")   # a refused save changed nothing: it can be retried
            raise
        except BaseException:
            approvals.stamp(project_id, record, "outcome_unknown")
            raise
        approvals.stamp(project_id, record, "committed", result)
        return approvals.public(main._read_annotations(project_id)[approvals.KEY][approval_id])


def preview(project_id, action, args, check=True):
    import main
    from modules.estimator_guide import pipeline
    ann = main._read_annotations(project_id)
    if action == "start_parse":
        import store
        record = store.get_project(project_id) or {}
        estimate = pipeline.estimate_parse(project_id, sheets=args["sheets"])
        settings = main._ai_settings(record)
        view = {"title": "Read plans and specs", "estimated_credits": estimate.get("estimated_credits"),
                "documents": {k: estimate[k] for k in ("pages", "files", "size_class", "sheets", "profile")}, "reader_settings": settings}
        import suite_extraction
        binding = suite_extraction.capture(project_id) if estimate["profile"] == "flooring" else None
        from specifications.extraction import capture,summary
        specification_binding=capture(project_id)
        if specification_binding:view['specifications']=summary(specification_binding)
        if binding:
            view.update(work_package=binding["package"], extraction_adapter=binding["adapter"], source_revision=binding["idempotency_key"])
        return view, approvals.snapshot(project_id, None, ann, {"estimate": estimate, "ai_settings": settings, "suite_binding": binding, **({'specification_binding':specification_binding} if specification_binding else {})})
    if action=='propose_price_edit':
        model=pipeline.load_model(project_id)
        if model is None:raise HTTPException(404,'no model')
        fields=args['fields'];target=args['target'];label=fields['label']
        known=price_labels(model,target) if check else []
        if known and label not in known:
            # Live 2026-10-20, Clinic: "lvt-1 installed" was approved and saved, matched no estimate line, and the
            # estimate kept its placeholder price. A label is one of the estimate's own, or the card is never shown.
            near=[k for k in known if re.search(r'(?<![\w-])'+re.escape(k)+r'(?![\w-])',label) or label in k]
            raise HTTPException(422,{'code':'unknown_price_label','message':(
                f"No estimate line prices under {label!r}, so this override would change nothing. "
                +(f"Did you mean {', '.join(repr(k) for k in near[:3])}? " if near else '')
                +"Use one of the estimate's own labels for this target, exactly: "+', '.join(repr(k) for k in known[:40])),
                'labels':known[:80]})
        values={'finish_price':model.finish_price_overrides,'labor_override':model.labor_rate_overrides,
                'installed_price':model.installed_prices}[target]
        if check and target in ('finish_price','labor_override') and not fields.get('finish_tags') and not (fields.get('resolved') or fields.get('condition_level')):
            import pricing
            scoped=sorted(k for k in (values or {}) if str(k).endswith(' :: '+pricing._norm(label)))
            if scoped:
                # live browser run (sweep 14): door prices approved per finish, then "$150 each" with no finish named was
                # approved and changed nothing; the per-finish price is checked before the plain label (pricing.scoped_price_key)
                raise HTTPException(422,{'code':'price_shadowed','message':(
                    f"An earlier {label!r} price is saved per finish ({', '.join(k.split(' :: ')[0] for k in scoped[:8])}); it "
                    "outranks a price with no finish named, so this would change nothing. Send it again with finish_tags "
                    "naming those finishes.")})
        value=fields['rate' if target=='labor_override' else 'price']
        view={'title':'Change project price','label':label,'target':target,
              'from':values.get(label),'to':value if value else None,
              'warning':'Changes this project only. Zero clears its override; quantities stay unchanged.'}
        if target in ('labor_override','finish_price') and (fields.get('finish_tags') or fields.get('unit')):
            view.update(_price_change_rows(project_id,model,target,fields,check))
        return view,price_dependencies(project_id,model,target,fields)
    if action == "propose_quantity_edit":
        model = pipeline.load_model(project_id)
        if model is None:
            raise HTTPException(404, "no model")
        return quantity_preview(model, args, check)
    if action == "propose_estimate_changes":
        from agent_runtime import estimate_changes
        return estimate_changes.preview(project_id, args, check)
    if action == "propose_coverage_edit":
        model = pipeline.load_model(project_id)
        if model is None:
            raise HTTPException(404, "no model")
        return coverage_preview(project_id, model, args, check)
    if action == "propose_shape_review":
        import shape_review
        return shape_review.preview(project_id, args, check)
    if action == "delete_rfi":
        model = pipeline.load_model(project_id)
        if model is None:
            raise HTTPException(404, "no model")
        rfi = next((r for r in model.rfis if r.id == args.get("rfi_id")), None)
        if rfi is None:
            raise HTTPException(404, "rfi not found")
        clone = model.model_copy(deep=True)
        pipeline.lift_rfi_guardrails(clone, rfi)
        before = {s.id: s for s in model.scope_items}
        changes = [{"scope_id": s.id, "finish_tag": s.finish_tag,
                    "from": before[s.id].status.value, "to": s.status.value}
                   for s in clone.scope_items if s.status != before[s.id].status]
        view = {"title": "Delete RFI", "removed_rfi": rfi.model_dump(mode="json"),
                "scope_status_changes": changes, "submitted_bid_override": args["locked_ok"],
                "warning": "Removes this RFI from the active record and lifts scope holds only where no other open RFI holds them. Takeoff is recalculated. Use Resolve RFI to retain an answered question."}
        return view, approvals.snapshot(project_id, model, ann)
    if action == "apply_estimate_template":
        import company_library as lib
        import library_api
        template, model = library_api._estimate_template(project_id, args)
        plan = lib.estimate_plan(model, template)
        view = {"title": "Apply estimate template", "template_name": template.get("name", template["id"]),
                "changes": plan, "submitted_bid_override": args["locked_ok"]}
        return view, approvals.snapshot(project_id, model, ann, template)
    if action == "scope_merge":
        model = pipeline.load_model(project_id)
        if model is None:
            raise HTTPException(404, "no model")
        ids = [args.get("keep_id"), *args.get("drop_ids", [])]
        if len(ids) < 2 or len(ids) > 33 or not all(isinstance(i, str) and i for i in ids):
            raise HTTPException(422, "Approval preview requires one keeper and 1..32 distinct dropped IDs")
        rows = {s.id: s for s in model.scope_items}
        if any(i not in rows for i in ids):
            raise HTTPException(404, "scope ID not found")
        if any(rows[i].trade != rows[ids[0]].trade for i in ids):
            raise HTTPException(400, "scope items from different trades cannot be merged")
        if any(rows[i].work_package_id != rows[ids[0]].work_package_id for i in ids):
            raise HTTPException(400, "scope items from different work packages cannot be merged")
        clone = model.model_copy(deep=True)
        pipeline.merge_scope_items(clone, ids[0], ids[1:])
        after = next(s for s in clone.scope_items if s.id == ids[0])
        before_record, after_record = rows[ids[0]].model_dump(mode="json"), after.model_dump(mode="json")
        changes = [{"field": key, "from": before_record[key], "to": value} for key, value in after_record.items()
                   if key != "measure" and value != before_record[key]]
        changes.extend({"field": "measure." + key, "from": before_record["measure"].get(key), "to": value}
                       for key, value in after_record["measure"].items() if value != before_record["measure"].get(key))
        view = {"title": "Merge duplicate scope", "keeper": rows[ids[0]].model_dump(mode="json"),
                "keeper_after": after.model_dump(mode="json"),
                "keeper_changes": changes,
                "removed_items": [rows[i].model_dump(mode="json") for i in ids[1:]],
                "relinked_conditions": [c.get("id") for c in ann.get("conditions", []) if c.get("scope_item_id") in ids[1:]],
                "warning": "Dropped records are removed. Keeper quantities win conflicts; blank fields can come from a dropped record. Quantities are not added.",
                "submitted_bid_override": args["locked_ok"]}
        return view, approvals.snapshot(project_id, model, ann)
    raise HTTPException(422, "unsupported approval action")


def perform_paid(project_id, request, body, callback, *, require_agent=False):
    """Commit an at-most-once launch claim before starting a background job.

    A job launch cannot participate in the annotation SQL transaction. Persist
    the claim first; a crash or failed launch remains uncertain and cannot be
    retried automatically, rather than rolling back authority after spending.
    """
    actor = current_user(request)
    if require_agent and actor.get("role") != "agent":
        raise HTTPException(409, {"code": "actor_context_changed", "needs_confirm": True,
            "message": "The request's actor context changed. No document reading started; reopen the approval request."})
    if actor.get("role") != "agent":
        return callback(None)
    action, args = "start_parse", inputs("start_parse", body)
    approval_id = approval_reference(request, body)
    with project_write_lock(project_id):
        previous = approvals.replay(project_id, request, action, args, approval_id)
        if previous is not None:
            return {**previous, "replayed": True}
        view, dependencies = preview(project_id, action, args)
        record = approvals.authorize(project_id, request, action, args, view, dependencies, approval_id)
        pending = approvals.public(record) if record["state"] == "pending" else None
        if pending is None:
            approvals.stamp(project_id, record, "executing")
    if pending is not None:
        raise HTTPException(409, {"code": "approval_required", "approval": pending,
            "message": "No document reading started. Review the documents and action; only your signed-in decision authorizes this job."})
    try:
        result = callback(view["reader_settings"])
    except BaseException:
        with project_write_lock(project_id):
            approvals.stamp(project_id, record, "outcome_unknown")
        raise
    with project_write_lock(project_id):
        approvals.stamp(project_id, record, "committed", result)
    return result


def perform(project_id, request, action, body, callback):
    if current_user(request).get("role") != "agent":
        return callback()
    args = inputs(action, body)
    approval_id = approval_reference(request, body)
    pending = None
    with project_write_lock(project_id):
        previous = approvals.replay(project_id, request, action, args, approval_id)
        if previous is not None:
            return {**previous, "replayed": True}
        from modules.estimator_guide import pipeline
        from deps import model_base_rev
        pipeline.check_model_revision(project_id, model_base_rev(request, body))
        view, dependencies = preview(project_id, action, args)
        record = approvals.authorize(project_id, request, action, args, view, dependencies, approval_id)
        if record["state"] == "pending":
            pending = approvals.public(record)
        else:
            approvals.stamp(project_id, record, "executing")
            try:
                from agent_runtime.request_policy import approved_override
                from collab.context import HUMAN_APPROVED
                approved = HUMAN_APPROVED.set(project_id)
                try:
                    with approved_override(project_id, record):
                        result = callback()
                finally:
                    HUMAN_APPROVED.reset(approved)
                approvals.stamp(project_id, record, "committed", result)
                return result
            except BaseException:
                # Postgres rolls back grant and domain effects together. File mode
                # conservatively refuses re-execution after a partially saved action.
                approvals.stamp(project_id, record, "outcome_unknown")
                raise
    # Raise after the pending request transaction commits, or SQL would discard it.
    raise HTTPException(409, {"code": "approval_required", "approval": pending,
                             "message": "No action ran. Review the exact change in the approval card; only your signed-in decision can authorize it."})
