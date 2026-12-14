"""Step 5: each measured item to a condition through the record's links, never a guess.

Rules, tried in the spec's order; the first that books or excludes the item wins. A rule may instead leave a
pending question (a hatch below the bar, two finishes for one room); when no later rule books the item, the first
pending question becomes its decision. An item nothing speaks for becomes an "unassigned" decision.

  scope_key   the area's hatch matches a scope key ("cross hatch = not in contract") at or above the bar -> excluded
  room_finish room tag(s) inside the area -> the room finish schedule's code of the trade's family
  callout     a finish callout printed inside the area (floor_auto.callout_code)
  hatch       legend_index.match_hatch: booked only at score >= BOOK_SCORE and margin >= BOOK_MARGIN
  symbol      the legend entry the symbol was counted from (or whose description names the tool's condition)
  mark        the schedule mark the item carries (door type, fixture mark)
  linetype    the system the network reader matched to the legend's linetype
  tool        the condition the trade's own server tool already assigned, when it is a code in scope
  single_code the trade's only code, as a question with it carried (never booked silently)"""
from __future__ import annotations

import re

from project_record.schema import canonical

from .record_view import center

BOOK_SCORE = 0.85
BOOK_MARGIN = 0.10
UNASSIGNED_TAGS = {"UNASSIGNEDFLOOR", "UNASSIGNED", ""}


def _bar():
    try:
        import legend_index
        return legend_index.BOOK_SCORE, legend_index.BOOK_MARGIN
    except Exception:   # noqa: BLE001
        return BOOK_SCORE, BOOK_MARGIN


def polygon(item):
    verts = item.get("verts") or []
    if item.get("kind") != "area" or len(verts) < 3:
        return None
    try:
        from shapely.geometry import Polygon
        p = Polygon([tuple(v) for v in verts])
        return p if p.is_valid else p.buffer(0)
    except Exception:   # noqa: BLE001
        return None


def bbox(item):
    pts = [v for v in item.get("verts") or [] if isinstance(v, (list, tuple)) and len(v) == 2]
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)]


def booked(code, method, confidence, why, **kw):
    return {"status": "booked", "code_id": code["id"] if code else None, "code": code["label"] if code else None,
            "method": method, "confidence": round(float(confidence), 3), "why": why, **kw}


def pending(kind, title, options, why, carried=0, **kw):
    return {"status": "decision", "kind": kind, "title": title, "options": options, "carried": carried, "why": why, **kw}


# ── rules ───────────────────────────────────────────────────────────────────

def _ranked(run, item):
    """The hatch match of an area against its sheet's swatch legend and scope keys, best first, with the margin."""
    if "_hatch" in item:
        return item["_hatch"]
    item["_hatch"] = None
    poly = item.get("verts")
    if item.get("kind") != "area" or len(poly or []) < 3 or not run.has_swatches(item["sheet_id"]):
        return None
    try:
        ranked = run.platform.match_hatch(item["sheet_id"], poly) or []
    except Exception as error:   # noqa: BLE001 - a hatch read that fails is a stated reason, never a crash
        run.errors.append({"step": "assign", "item": item["id"], "why": f"hatch read failed: {str(error)[:200]}"})
        ranked = []
    item["_hatch"] = [(str(c), float(s)) for c, s in ranked] if ranked else None
    return item["_hatch"]


def _top(ranked, *, scope: bool):
    rows = [(c, s) for c, s in ranked if c.startswith("scope:") == scope]
    if not rows:
        return None
    best = rows[0]
    rest = [s for c, s in ranked if c != best[0]]
    return best[0], best[1], best[1] - (max(rest) if rest else 0.0)


def r_scope_key(run, item):
    ranked = _ranked(run, item)
    if not ranked:
        return None
    top = _top(ranked, scope=True)
    if not top or ranked[0][0] != top[0]:
        return None
    code, score, margin = top
    score_bar, margin_bar = _bar()
    effect = code.split(":", 1)[1]
    key = next((k for k in run.record.scope_keys_on(item["sheet_id"])), None)
    desc = ((key or {}).get("facts") or {}).get("description") or effect
    coded = [(room["key"], c["label"]) for room, _ in tags_inside(run, item)
             for c, lk in run.record.room_codes(room["id"], run.spec.families) if run.in_scope(c["id"])]
    if score >= score_bar and margin >= margin_bar and coded:
        # the documents give a room inside it this trade's code: a hatch read never overrides them silently
        rooms = sorted({r for r, _ in coded})
        codes = sorted({c for _, c in coded})
        return pending("scope_key_vs_schedule", f"Room {', '.join(rooms)}: its hatch reads as the scope key \"{desc}\", "
                       f"the documents give it {', '.join(codes)}",
                       [{"label": f"{codes[0]} (the documents)"}, {"label": f"Not in scope ({desc})"}],
                       f"the hatch matches the scope key (p={score:.2f}) but the record links the room to {', '.join(codes)}",
                       final=True)
    if score >= score_bar and margin >= margin_bar:
        return {"status": "excluded", "method": "scope_key", "confidence": round(score, 3), "scope_key": desc,
                "why": f"its hatch matches the plan's scope key \"{desc}\" (p={score:.2f})"}
    return pending("scope_key_uncertain", f"Is this area in scope? Its hatch looks like the scope key \"{desc}\"",
                   [{"label": "In scope (take it off)"}, {"label": f"Not in scope ({desc})"}],
                   f"hatch read p={score:.2f}, margin {margin:.2f}: below the bar to exclude it without asking")


def tags_inside(run, item):
    poly = polygon(item)
    if poly is None:
        return []
    from shapely.geometry import Point
    return [(room, b) for room, b in run.record.rooms_on(item["sheet_id"]) if poly.contains(Point(*center(b)))]


def r_room_finish(run, item):
    tags = tags_inside(run, item)
    if not tags:
        return None
    item["rooms"] = sorted({r["key"] for r, _ in tags})
    found = {}
    for room, _ in tags:
        codes = [c for c, lk in run.record.room_codes(room["id"], run.spec.families) if run.in_scope(c["id"])]
        found[room["key"]] = codes
    rooms_with = {k: v for k, v in found.items() if v}
    if not rooms_with:
        return None
    distinct = {c["id"]: c for v in rooms_with.values() for c in v}
    if len(distinct) == 1:
        code = next(iter(distinct.values()))
        conf = min(lk["confidence"] for room, _ in tags for c, lk in run.record.room_codes(room["id"], run.spec.families)
                   if c["id"] == code["id"]) if tags else 0.9
        return booked(code, "room_tag", conf, f"room {', '.join(sorted(rooms_with))} → {code['label']} "
                      "(room finish schedule)", rooms=sorted(rooms_with))
    if len(rooms_with) == 1:
        room = next(iter(rooms_with))
        opts = [{"label": f"{c['label']} for the whole room", "code_id": c["id"]} for c in distinct.values()]
        return pending("two_finishes", f"{run.spec.label.capitalize()} for room {room}: the schedule lists "
                       + ", ".join(c["label"] for c in distinct.values()), opts,
                       "the room finish schedule names more than one code of this trade for the room")
    by_code = {}
    for room, codes in rooms_with.items():
        for c in codes:
            by_code.setdefault(c["label"], []).append(room)
    opts = [{"label": f"{c['label']} for the whole area ({', '.join(by_code[c['label']])})", "code_id": c["id"]}
            for c in distinct.values()]
    return pending("merged_codes", f"One measured area holds rooms {', '.join(sorted(rooms_with))} with different "
                   f"{run.spec.label}", opts, "split it where the finish changes, or carry one code")


def printed_inside(run, item, poly) -> dict:
    """{code label: code} of the trade's codes the record places on this sheet inside the area (a finish stack, a
    callout): the record's own occurrences, when the plan's callout reader has none."""
    from shapely.geometry import Point
    keys = {item["sheet_id"], item["sheet_id"].removesuffix("#1")}
    out = {}
    for info in run.scope_codes():
        code = run.record.get(info["id"]) or {}
        for src in code.get("sources") or []:
            b = src.get("bbox_norm")
            if src.get("sheet_id") in keys and b and src.get("via") != "schedule_row" and poly.contains(Point(*center(b))):
                out[code["label"]] = code
    return out


def r_callout(run, item):
    poly = polygon(item)
    if poly is None:
        return None
    callouts = run.callouts(item["sheet_id"])
    if not callouts:
        printed = printed_inside(run, item, poly)
        if len(printed) == 1:
            label, code = next(iter(printed.items()))
            return booked(code, "callout", 0.85, f"{label} printed inside the area")
        if len(printed) > 1:
            return pending("printed_codes", f"The area holds several printed {run.spec.label} codes: "
                           + ", ".join(sorted(printed)), [{"label": k, "code_id": v["id"]} for k, v in sorted(printed.items())],
                           "more than one code of the trade is printed inside it: split it or carry one")
        return None
    try:
        import floor_auto
        code_text, _counts = floor_auto.callout_code(poly, callouts)
    except Exception:   # noqa: BLE001
        return None
    if not code_text:
        return None
    code = run.scope_code_for(code_text)
    if code is None:
        return pending("callout_unknown", f"Callout {code_text} inside this area is no code of the {run.spec.label} schedule",
                       [{"label": f"Carry it as {code_text}"}, {"label": "Not this trade"}],
                       f"the plan prints {code_text} inside the area, but no schedule row or legend defines it")
    return booked(code, "callout", 0.9, f"callout {code_text} printed inside the area")


def r_hatch(run, item):
    ranked = _ranked(run, item)
    if not ranked:
        return None
    top = _top(ranked, scope=False)
    if not top:
        return None
    code_text, score, margin = top
    score_bar, margin_bar = _bar()
    if code_text == "none":
        if score >= score_bar and margin >= margin_bar:
            return pending("no_finish_drawn", "No finish hatch is drawn in this area",
                           [{"label": "No work here (leave it out)"}, {"label": "Carry it under the trade's code"}],
                           f"no swatch of the legend matches (blank region, p={score:.2f})")
        return None
    code = run.scope_code_for(code_text)
    if code is not None and score >= score_bar and margin >= margin_bar:
        return booked(code, "hatch", score, f"hatch matches legend {code_text} (p={score:.2f}, margin {margin:.2f})")
    runner = [c for c, s in ranked if c != code_text and not c.startswith("scope:") and c != "none"][:1]
    opts = [{"label": code_text, "code_id": code["id"] if code else None}] + \
           [{"label": c, "code_id": (run.scope_code_for(c) or {}).get("id")} for c in runner]
    if len(opts) < 2:
        opts.append({"label": "Something else (pick on the canvas)"})
    return pending("hatch_uncertain", f"{run.spec.label.capitalize()} for this area: the hatch reads as {code_text}",
                   opts, f"hatch read p={score:.2f}, margin {margin:.2f}: below the bar "
                   f"(p ≥ {score_bar}, margin ≥ {margin_bar}) to book it without asking")


def r_symbol(run, item):
    lg = run.record.get(item.get("legend_id") or "")
    if lg is not None:
        code = run.code_of_legend(lg)
        if code is not None:
            return booked(code, "symbol", 0.95, f"counted from legend entry {code['label']}")
    tag = canonical(item.get("condition_tag") or item.get("label"))
    if tag:
        for lg in run.scope_legends(("symbol",)):
            desc = canonical((lg.get("facts") or {}).get("description"))
            if desc and (desc == tag or (len(tag) >= 8 and (tag.startswith(desc) or desc.startswith(tag)))):
                code = run.code_of_legend(lg)
                if code is not None:
                    return booked(code, "symbol", 0.9, f"the condition names legend entry {code['label']}")
    return None


def r_mark(run, item):
    for text in (item.get("code"), item.get("condition_tag"), item.get("label")):
        if not text:
            continue
        code = run.scope_code_for(text)
        if code is not None:
            return booked(code, "mark", 0.95, f"mark {text} → schedule row {code['label']}")
        m = re.match(r"^\s*([A-Z]{0,4}-?\d{1,4}[A-Z]?)\b", str(text).upper())
        code = run.scope_code_for(m.group(1)) if m else None
        if code is not None:
            return booked(code, "mark", 0.9, f"mark {m.group(1)} → schedule row {code['label']}")
    return None


def r_linetype(run, item):
    sys_ = item.get("system")
    if not sys_:
        return None
    code = run.scope_code_for(sys_)
    if code is not None:
        return booked(code, "linetype", 0.9, f"network drawn in the legend's {code['label']} linetype")
    return None


def r_circuit(run, item):
    """An electrical branch run read by its circuit tag: booked under its wiring condition (the conductor / conduit
    callout), never matched to an equipment tag and never a question (procedures.circuits)."""
    if not item.get("wiring"):
        return None
    return booked(None, "circuit", 0.85, f"run of circuit {item.get('circuit') or '(no tag)'} under {item['wiring']}",
                  condition_label=item["wiring"], model_class=True,
                  class_description="Branch circuit home runs by circuit, under the conductor / conduit callout")


def r_tool(run, item):
    tag = item.get("condition_tag") or ""
    if canonical(tag) in UNASSIGNED_TAGS:
        return None
    code = run.scope_code_for(tag)
    if code is not None:
        return booked(code, "tool", 0.8, f"{item.get('via') or 'the trade tool'} assigned it to {code['label']}")
    other = run.record.code_for_key(tag)
    if other is not None:
        # the tool put it under a code the record gives another trade (a floor area under PWT-1, a wall tile)
        fam = (other.get("facts") or {}).get("family") or "another"
        return pending("tool_family_mismatch", f"{run.spec.label.capitalize()}: the takeoff tool put this item under "
                       f"{other['label']}, a {fam} code", [{"label": f"Keep it as {other['label']}"}] +
                       [{"label": c["label"], "code_id": c["id"]} for c in run.scope_codes()[:2]],
                       f"{other['label']} is a {fam} code in the record, not one of the {run.spec.label}")
    if item.get("condition_id") and run.condition_is_trade(run.condition(item["condition_id"]) or {}):
        return booked(None, "tool", 0.7, f"{item.get('via') or 'the trade tool'} assigned it to its own condition {tag}",
                      condition_id=item["condition_id"], condition_label=tag)
    return None


def r_single_code(run, item):
    codes = run.scope_codes()
    if len(codes) != 1:
        return None
    c = codes[0]
    return pending("single_code", f"{run.spec.label.capitalize()}: carry this item as {c['label']}?",
                   [{"label": c["label"], "code_id": c["id"]}, {"label": "Not this trade"}],
                   "the trade has one code in the record, but nothing on the drawing links this item to it")


def r_label_code(run, item):
    """The item's own label ends with a code of this trade: a finish-zone piece from the floor route ("A205/A204/A215/A200
    CPT-2": one room cut along the plan's finish line, each piece named for the code printed in it). It keeps that code.
    Live 2026-11-01, Office Building #10: the room tags the piece shares with its sibling booked it under the schedule's first
    finish (room_finish), and the CPT-2 half of the break room / collaborative area was moved to LVT-1."""
    label = str(item.get("label") or "").strip()
    if " " not in label:
        return None
    code = run.scope_code_for(label.rsplit(" ", 1)[1])
    if not code or not run.in_scope(code["id"]):
        return None
    return booked(code, "label_code", 0.95, f"its label names {code['label']} (a piece cut along the plan's finish line)")


RULES = {"circuit": r_circuit, "scope_key": r_scope_key, "label_code": r_label_code, "room_finish": r_room_finish, "callout": r_callout, "hatch": r_hatch,
         "symbol": r_symbol, "mark": r_mark, "linetype": r_linetype, "tool": r_tool, "single_code": r_single_code}


def assign(run, item) -> dict:
    if item.get("wiring"):
        return r_circuit(run, item)
    if item.get("pipe_system"):
        # one condition per piping system + size ('3" SANITARY WASTE', '2" VENT', '3/4" DOMESTIC COLD WATER')
        lbl = f"{item.get('size') or ''} {item['pipe_system']}".strip().upper()[:40]
        return booked(None, "pipe_system", 0.85, f"run the sheet labels {item['pipe_system']}", condition_label=lbl,
                      model_class=True, class_description="Piping by system and size, as labelled on the plan")
    first_pending = None
    for name in run.spec.assign:
        got = RULES[name](run, item)
        if not got:
            continue
        if got["status"] in ("booked", "excluded") or got.get("final"):
            return got
        first_pending = first_pending or got
    if str(run.spec.name).startswith("model:") and item.get("model_kind"):
        # a catalogue model's find that no schedule row or legend ties to a code: its own class is its type (an RTU, a
        # supply duct), one condition per class, never a question per find (live 2026-12-03: 7 window finds became 7
        # "which condition?" questions offering only "Not this trade")
        cls = str(item.get("code") or item["model_kind"]).replace("_", " ").strip() or run.spec.label
        return booked(None, "model", 0.75, f"{item.get('via') or 'the model'} classed it as {cls}",
                      condition_label=cls.upper()[:40], model_class=True)
    if first_pending:
        return first_pending
    return pending("unassigned", f"Which {run.spec.label} condition does this item belong to?",
                   [{"label": c["label"], "code_id": c["id"]} for c in run.scope_codes()[:3]]
                   + [{"label": "Not this trade"}],
                   "no room tag, hatch, callout, symbol, mark or linetype in the record links it to a code")
