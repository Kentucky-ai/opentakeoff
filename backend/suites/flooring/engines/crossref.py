"""Finish-tag cross-reference — the "click a tag, see everywhere it lives" index.

Anchored on the verbatim finish schedule (ground truth), it joins each finish tag to
(a) its schedule row (the definition), (b) the rooms that carry it, (c) the scope
items that take it off, and (d) the specified product — then grades coverage:

  ok                   — scheduled AND in the takeoff (a scope item exists)
  scheduled_not_scoped — on the schedule with no scope item, so nothing can measure it (the
                         missed-scope gap). Rooms carrying the tag do NOT clear this: being
                         placed on a plan is provenance, not scope.
  scoped_not_scheduled — used in the takeoff but absent from the schedule (reverse gap:
                         an extraction miss, a plan-only tag, or a tag typo)
  removed              — the estimator took it out of the bid (every scope item excluded,
                         no room placement). Not a gap: an answered question. The row is
                         kept — it is a real line on a real document — but reads muted and
                         folds away, and one click under Parsed scope -> removed restores it.
  other_trade          — another trade's row riding the schedule (paint, ceiling grid,
                         casework — trade.row_scope). NOT a gap and never amber: the UI
                         folds these under one muted "Other trades" group. An ACTIVE
                         (un-removed) scope item outranks the vocabulary — crossref never
                         hides something that's in the bid.

Pure/read-only. This is the data layer behind the Finish Schedule UI and the basis for
the reconciliation gate (verification.reconcile_finish_schedule).
"""
from __future__ import annotations

import functools
from pathlib import Path

import yaml

import config
from modules.estimator_guide import trade

# Manufacturer → who sells it (suppliers.yaml). Distinct from vendors.yaml RFQ-rep
# routing: this is the BUYING map surfaced beside each schedule line.
# The company's own supplier map (workspace/suppliers.yaml); a tenant starts with none.
# None = resolve against the workspace at first read; tests may pin a file here instead.
SUPPLIERS_FILE = None


@functools.lru_cache(maxsize=1)
def _suppliers() -> dict:
    f = SUPPLIERS_FILE or Path(config.WORKSPACE_DIR) / "suppliers.yaml"
    if f.exists():
        data = yaml.safe_load(f.read_text()) or {}
        return {str(k).lower(): (v or {}) for k, v in (data.get("suppliers") or {}).items()}
    return {}


def supplier_for(manufacturer: str):
    """Lowercase-substring match (first hit wins), same matching law as rfq._rep_for."""
    m = (manufacturer or "").lower().strip()
    if not m:
        return None
    for key, v in _suppliers().items():
        if key in m:
            return {"supplier": v.get("supplier", ""), "channel": v.get("channel", "")}
    return None


def _norm(t: str) -> str:
    return (t or "").upper().replace(" ", "")


# A supporting material the spec named under its ROLE rather than a finish tag —
# "GROUT", "MEMBRANE", "THINSET". These are products that ride WITH a finish, not
# finishes anyone schedules, measures or bids a line for. They were seeding their
# own rows here (a "GROUT" row and a "MEMBRANE" row sitting in
# the table graded "Not on schedule", which is true and useless — no schedule names
# a grout row). The product itself is untouched; only its claim to a row is denied.
_ROLE_PSEUDO_TAGS = frozenset({
    "GROUT", "MEMBRANE", "THINSET", "MORTAR", "ADHESIVE", "SEALER", "SEALANT",
    "PRIMER", "UNDERLAYMENT", "LEVELER", "SELFLEVELER", "PATCH", "CAULK",
})


def canvas_by_tag(annotations: dict | None) -> dict[str, dict]:
    """Read-only join of the takeoff canvas to finish tags (this module's `_norm`, a
    level-suffixed condition "LVT-1 — Level 2" joining its base tag): the conditions
    carrying each tag, how many reviewed shapes they hold, the rooms those shapes are
    labelled with and the sheets they sit on. NO quantities are summed here: the one
    number for a tag is the scope item's committed measure (Send to Scope's
    arithmetic), so the join can never count a shape twice or disagree with it."""
    from modules.estimator_guide.extract_merge import level_base_tag

    ann = annotations if isinstance(annotations, dict) else {}
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict) and c.get("id")}
    out: dict[str, dict] = {}
    for c in conds.values():
        tag = _norm(level_base_tag(c.get("finish_tag")) or c.get("finish_tag"))
        if tag:
            e = out.setdefault(tag, {"tag": str(c.get("finish_tag") or ""), "condition_ids": [],
                                     "shape_count": 0, "pencil_shape_count": 0, "rooms": set(), "sheet_ids": set()})
            e["condition_ids"].append(c["id"])
    by_cond = {cid: _norm(level_base_tag(c.get("finish_tag")) or c.get("finish_tag")) for cid, c in conds.items()}
    for s in ann.get("shapes") or []:
        if not isinstance(s, dict):
            continue
        e = out.get(by_cond.get(s.get("condition_id")) or "")
        if e is None or s.get("measure_role") in ("deduct", "surface_deduct"):
            continue
        if (s.get("origin") or {}).get("reviewed") is False:
            # a pending draft is not on the canvas yet, but it is counted apart (review 2026-12-03: shape_count 0 read
            # as "nothing drawn" for conditions holding only pencil shapes)
            e["pencil_shape_count"] += 1
            continue
        e["shape_count"] += 1
        if str(s.get("label") or "").strip():
            e["rooms"].add(str(s["label"]).strip())
        if s.get("sheet_id"):
            e["sheet_ids"].add(str(s["sheet_id"]))
    return {k: {**v, "rooms": sorted(v["rooms"]), "sheet_ids": sorted(v["sheet_ids"])} for k, v in out.items()}


def _cited_key(s) -> str:
    """The canvas sheet key a scope item cites (page 1 = the bare file), or "" when it
    cites no single page of one planset."""
    f = (getattr(s, "source_file", "") or "").strip()
    if not f or "," in f:
        return ""
    p = getattr(s, "source_page", None)
    return f if not p or p == 1 else f"{f}#{p}"


def _measured(s) -> bool:
    m = getattr(s, "measure", None)
    return bool(m and m.source == "canvas" and any(
        float(getattr(m, k, 0) or 0) > 0 for k in ("area_sf", "perimeter_lf", "wall_sf", "count")))


def build_cross_reference(model, annotations: dict | None = None) -> dict:
    rooms = list(getattr(model, "rooms", []) or [])
    scope = list(getattr(model, "scope_items", []) or [])
    products = list(getattr(model, "products", []) or [])
    schedule = list(getattr(model, "finish_schedule", []) or [])

    room_by_id = {r.id: r for r in rooms}
    sched_by_tag = {_norm(row.tag): row for row in schedule if row.tag}

    # tag → set of room ids (from a room's own finish_tags AND from scope item room_ids)
    rooms_by_tag: dict[str, set] = {}
    for r in rooms:
        for t in (r.finish_tags or []):
            rooms_by_tag.setdefault(_norm(t), set()).add(r.id)
    scope_by_tag: dict[str, list] = {}
    for s in scope:
        tag = _norm(s.finish_tag)
        if not tag:
            continue
        scope_by_tag.setdefault(tag, []).append(s)
        for rid in (s.room_ids or []):
            rooms_by_tag.setdefault(tag, set()).add(rid)
    # EVERY product the spec named for a tag, not just the first. A Division-9 spec
    # names the finish AND its supporting materials (adhesive, primer, membrane, the
    # base) under the same tag; `setdefault` kept one and dropped the rest, so the
    # condition's supporting-material lines had nothing to seed from and stayed
    # generic recipe names. The finish-role product sorts first so `product` (the
    # single-product field the UI has always read) means the same thing it did.
    prods_by_tag: dict[str, list] = {}
    for p in products:
        if p.finish_tag:
            prods_by_tag.setdefault(_norm(p.finish_tag), []).append(p)
    for plist in prods_by_tag.values():
        plist.sort(key=lambda p: 0 if (p.role or "finish") == "finish" else 1)
    prod_by_tag = {t: pl[0] for t, pl in prods_by_tag.items()}

    all_tags = set(sched_by_tag) | set(rooms_by_tag) | set(scope_by_tag) | set(prod_by_tag)
    all_tags.discard("")
    # a role word only earns a row if something REAL also uses it as a finish tag
    all_tags -= {t for t in _ROLE_PSEUDO_TAGS
                 if t not in sched_by_tag and t not in scope_by_tag and t not in rooms_by_tag}

    canvas = canvas_by_tag(annotations)
    out: list[dict] = []
    seen: dict[str, dict] = {}            # tag -> what the basis below reads (not emitted)
    keys: list[str] = []                  # out[i]'s tag key
    room_tags = {_norm(t) for r in rooms for t in (r.finish_tags or [])}
    for tag in sorted(all_tags):
        row = sched_by_tag.get(tag)
        sitems = scope_by_tag.get(tag, [])
        rids = rooms_by_tag.get(tag, set())
        prod = prod_by_tag.get(tag)
        # A tag whose ONLY source is scope items the estimator removed (excluded) has
        # no business on the Finish Schedule — a shared multi-tenant spec book seeds
        # dozens of these strays, and before this guard "remove" in the parsed-scope
        # list left the schedule row standing (the "duplicates" an estimator reported).
        #
        # A schedule-row-backed tag is NEVER dropped here (PTW1/PTW2
        # lesson: hiding a measurable finish is worse) — but it must not read as a
        # GAP either once the estimator has removed it. See the `removed` status
        # below for the removed-tag case.
        if sitems and all(getattr(s, "excluded", False) for s in sitems) \
                and row is None and not rids:
            continue
        # A row a reviewer marked "not a real row" (confidence `rejected` — the
        # near-duplicate lane) is a MIS-READ, not a gap. It was still emitted here and
        # the UI chipped it amber "Not in takeoff", so the mis-read read as missing
        # scope: GPT-1 is SPT-1 (same product, same color)
        # extracted twice, and it sat in the table demanding attention.
        # Same shape of guard as the strays above, same limit: it only vanishes when
        # NOTHING real uses it — no room placement, no live scope item. A rejected row
        # someone is actually bidding stays visible.
        if row is not None and getattr(row, "confidence", "") == "rejected" \
                and not rids and not [s for s in sitems if not getattr(s, "excluded", False)]:
            continue
        # "In the takeoff" means a SCOPE ITEM exists — that is the thing a condition resolves
        # to, a measure writes onto, and a bid sheet names. Rooms are PROVENANCE, not scope.
        #
        # This read `bool(rids or sitems)`, so a schedule row placed in rooms with no scope item
        # graded "ok" and ScheduleTable chipped it green "Scoped" — while the canvas had no way
        # to offer it (the add-condition picker is fed model.scope_items) and this table's own
        # add-as-condition control is gated on `scheduled_not_scoped`, so it was never shown
        # either. A real set hit it live: PTW1/PTW2 (porcelain WALL tile — in scope by the
        # pipeline's own rule) sat in 2 rooms each, reading "Scoped", measurable nowhere. A
        # finish that cannot be measured must never read as green.
        # Excluded items are OUT of the takeoff — grading them "ok" made removal look
        # like coverage. `active` (below) is the same filter the other-trade guard uses.
        in_takeoff = any(not getattr(s, "excluded", False) for s in sitems)
        scheduled = row is not None

        # rooms detail (sorted by number then name), with per-room area when known
        rdetail = []
        area_total = 0.0
        for rid in rids:
            rm = room_by_id.get(rid)
            if not rm:
                continue
            a = float(getattr(rm, "area_sf", 0) or 0)
            area_total += a
            rdetail.append({"id": rm.id, "number": rm.number or "", "name": rm.name or "",
                            "area_sf": a or None})
        rdetail.sort(key=lambda x: (x["number"], x["name"]))
        # fall back to scope measures when rooms carry no area
        if not area_total:
            area_total = round(sum(float(getattr(s.measure, "area_sf", 0) or 0) for s in sitems), 1)

        # Another trade's row (paint / ceiling / casework) is NOT a coverage gap — it
        # grades `other_trade` and the UI folds it away, muted. Two guards: an
        # estimator verdict on the row outranks the vocabulary (trade.row_scope), and
        # an ACTIVE scope item outranks everything — if the estimator is bidding it,
        # this table never hides it. A row-less tag (rooms/scope only) classifies from
        # the bare tag, so a room-placed P-1 stops reading as a blue reverse gap.
        active = [s for s in sitems if not getattr(s, "excluded", False)]
        row_trade_label = trade.row_trade(row) if row else (
            trade.exclusion_hit(tag) if not sitems else "")
        is_other = (trade.row_scope(row) == trade.SCOPE_OTHER_TRADE if row
                    else bool(row_trade_label)) and not active

        # The estimator ANSWERED for this tag: every scope item on it is removed from
        # the bid, and no room places it. The row stays (it is a real line on a real
        # document), but "removed" is not "missing". BPT-1 and
        # LVT-1 came off a shared unit-price form, were removed as
        # not-this-tenant, and still sat in the table chipped amber "Not in takeoff" —
        # a gap the estimator had already closed, demanding attention every time the
        # estimator opened the Scope tab. Muted and folded, not amber.
        removed = bool(sitems) and not active and not rids

        # The canvas, joined by tag (read-only). A tag is NAMED BY THE DOCUMENTS when a
        # schedule row, a product, a room or a parsed sheet names it, or a scope item
        # cites a page the tag was not traced on: a canvas commit stamps the traced page
        # as the citation of an item it mints, so that page alone proves nothing.
        cj = canvas.get(tag)
        traced = set(cj["sheet_ids"]) if cj else set()
        documented = bool(row is not None or prod is not None
                          or tag in room_tags
                          or any(getattr(s, "source_sheet", "") for s in active)
                          or any(_cited_key(s) and _cited_key(s) not in traced for s in active))
        measured = any(_measured(s) for s in active) or bool(cj and cj["shape_count"])
        seen[tag] = {"active": active, "prod": prod, "documented": documented}

        if is_other:
            status = "other_trade"
        elif removed:
            status = "removed"
        elif scheduled and not in_takeoff:
            status = "scheduled_not_scoped"
        elif not scheduled:
            # No schedule row: either a scope item the schedule never named, or rooms carrying
            # a tag nothing else knows. Both are the same reverse gap they were before.
            status = "scoped_not_scheduled"
        else:
            status = "ok"

        out.append({
            "tag": row.tag if row else (sitems[0].finish_tag if sitems else tag),
            "status": status,
            # Effective trade scope + the vocabulary's trade label ("paint", "casework"…).
            # `scope` is what the grading concluded (verdict- and bid-aware); `trade` is
            # what the vocabulary reads, kept even when an active scope item outranks it.
            "scope": trade.SCOPE_OTHER_TRADE if is_other else trade.SCOPE_FLOORING,
            "trade": row_trade_label,
            "schedule": ({
                "description": row.description, "manufacturer": row.manufacturer,
                "product": row.product, "color": row.color, "size": row.size,
                # The extractor's finish CATEGORY, read from the document (carpet /
                # tile / vct / resilient / transition / base / …). It was being
                # dropped here, so the UI fell back to keyword-guessing the flooring
                # type off the tag — and an opaque tag ("RB-1", "F-3") carries no
                # keyword, so it landed on the generic assembly with SF units.
                "type": getattr(row, "type", "") or "",
                "location": row.location, "remarks": row.remarks,
                "source_sheet": row.source_sheet, "source_page": row.source_page,
                "id": row.id,
                "needs_review": bool(getattr(row, "needs_review", False)),
                "review_reasons": list(getattr(row, "review_reasons", []) or []),
                "confidence": getattr(row, "confidence", "high") or "high",
            } if row else None),
            "rooms": rdetail,
            "room_count": len(rdetail),
            "scope_item_ids": [s.id for s in sitems],
            "active_item_ids": [s.id for s in sitems if not getattr(s, "excluded", False)],
            "excluded_item_ids": [s.id for s in sitems if getattr(s, "excluded", False)],
            "flooring_type": (sitems[0].flooring_type.value if sitems and getattr(sitems[0], "flooring_type", None) else ""),
            "product": ({"id": prod.id, "name": prod.name, "manufacturer": prod.manufacturer,
                         "role": prod.role, "owner_furnished": bool(getattr(prod, "owner_furnished", False))}
                        if prod else None),
            # every spec'd product for this tag, by role — the canvas seeds each
            # supporting-material line from the one matching its role, so what the
            # spec calls out is what the condition supplies
            "products": [{"id": p.id, "name": p.name, "manufacturer": p.manufacturer,
                          "role": p.role or "finish",
                          "owner_furnished": bool(getattr(p, "owner_furnished", False))}
                         for p in prods_by_tag.get(tag, [])],
            "supplier": supplier_for((row.manufacturer if row else "") or (prod.manufacturer if prod else "")),
            "area_sf": round(area_total, 1) or None,
            # the canvas side of the join: conditions on this tag, their reviewed shapes,
            # the rooms those shapes are labelled with (no quantities — see canvas_by_tag)
            "canvas": ({"condition_ids": cj["condition_ids"], "shape_count": cj["shape_count"],
                        "pencil_shape_count": cj["pencil_shape_count"], "rooms": cj["rooms"], "room_count": len(cj["rooms"])} if cj else None),
            "documented": documented,
            "measured": measured,
            "check": "",
        })
        keys.append(tag)

    # What the documents gave this scope to check the canvas against. A real schedule
    # table is the anchor (the statuses above). Without one, scope items the documents
    # named still are a list: say where it was read, and flag both directions — a canvas
    # tag the documents never name, a document tag nothing on the canvas measures.
    named = [k for k, t in zip(keys, out) if t["documented"] and t["status"] not in ("removed", "other_trade")]
    canvas_only = [{"tag": cj["tag"], "condition_ids": cj["condition_ids"], "shape_count": cj["shape_count"],
                    "pencil_shape_count": cj["pencil_shape_count"], "rooms": cj["rooms"], "check": "not_in_documents"}
                   for k, cj in sorted(canvas.items()) if k not in seen]
    if sched_by_tag:
        basis = {"kind": "schedule", "pages": []}
        for c in canvas_only:
            c["check"] = ""                   # a schedule's own statuses speak for it
    elif named:
        pages = list(dict.fromkeys(c for k in named for s in seen[k]["active"] if (c := _cited_key(s))))
        sources = [getattr(s, "source_sheet", "") or "" for k in named for s in seen[k]["active"]]
        sources += [p.source_sheet or "" for k in named for p in prods_by_tag.get(k, [])]
        basis = {"kind": "legend" if any("LEGEND" in x.upper() for x in sources) else "documents", "pages": pages}
        for t in out:
            if t["status"] in ("removed", "other_trade"):
                continue
            if t["documented"] and not t["measured"]:
                t["check"] = "nothing_measured"
            elif not t["documented"] and t["measured"]:
                t["check"] = "not_in_documents"
    else:
        basis = {"kind": "canvas" if (out or canvas_only) else "empty", "pages": []}
        for c in canvas_only:
            c["check"] = ""                   # nothing from the documents to check against

    counts = {
        "scheduled": len(sched_by_tag),
        "ok": sum(1 for t in out if t["status"] == "ok"),
        "scheduled_not_scoped": sum(1 for t in out if t["status"] == "scheduled_not_scoped"),
        "scoped_not_scheduled": sum(1 for t in out if t["status"] == "scoped_not_scheduled"),
        "other_trade": sum(1 for t in out if t["status"] == "other_trade"),
        "removed": sum(1 for t in out if t["status"] == "removed"),
    }
    return {"tags": out, "counts": counts, "basis": basis, "canvas_only": canvas_only}
