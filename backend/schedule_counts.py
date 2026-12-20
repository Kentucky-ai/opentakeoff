"""How many times each schedule tag is drawn on the plans, from the Plan Indexer's tag locations.

The Scope panel shows this next to each schedule row ("on plans 12") and the "Add to conditions" step places one
suggested count mark at each location. The count is the one an estimator would make by hand:

* only plan sheets count. Schedule, legend, schematic/riser, detail and elevation sheets repeat tags without placing
  anything, and demolition plans show what comes out; each is reported, not counted.
* a tag printed in a schedule table or inside a legend/notes block on a plan sheet is that block's key, not a placement.
* the same floor drawn on several sheets (a ductwork plan and a piping plan, a power plan and a lighting plan) is
  counted once: the most tags any one of those sheets shows, never the sum.
* an enlarged plan repeats part of an overall plan: its tags count only when the overall plans show none of that tag.

Everything left out is returned with its reason so the panel can say what it did. Reads the indexer's graph and the
project record only; no PDF is opened and no model is called.
"""
from __future__ import annotations

import re
from collections import defaultdict

PLAN_ROLES = {"plan"}
REPORTED_ROLES = {"schedule": "schedule sheets", "legend": "legend sheets", "schematic": "riser / schematic sheets",
                  "detail": "detail sheets", "elevation": "elevation sheets", "demolition": "demolition plans"}
ENLARGED = re.compile(r"\bENLARGED|\bPARTIAL\b|\bBLOW[\s-]?UP|\bTOILET\s+ROOM\s+PLAN|\bTYPICAL\b", re.I)
# words that tell plans of one floor apart by discipline, not by place
_DISCIPLINE_WORDS = re.compile(
    r"\b(?:HVAC|MECHANICAL|MECH|DUCT(?:WORK)?|PIPING|HYDRONIC|PLUMBING|SANITARY|DOMESTIC|WATER|WASTE|VENT|GAS|"
    r"ELECTRICAL|POWER|LIGHTING|SYSTEMS?|SIGNAL|FIRE\s+ALARM|FIRE\s+PROTECTION|SPRINKLER|CONTROLS?|NEW|WORK|"
    r"REFLECTED|CEILING|FINISH(?:ES)?|FURNITURE|DIMENSION|PARTITION|OVERALL)\b", re.I)
MAX_MARKS = 400


def norm(tag) -> str:
    return re.sub(r"[\s\-._]+", "", str(tag or "").upper())


def _inside(b, r, slack=0.002) -> bool:
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return r[0] - slack <= cx <= r[2] + slack and r[1] - slack <= cy <= r[3] + slack


def _floor_key(view_title: str) -> str:
    t = re.sub(r"^\s*[A-Z0-9.]+/[A-Z0-9.\-]+\s+", "", str(view_title or "").upper())   # drop "1/H2.0 "
    t = re.sub(r"\(.*?\)|SCALE.*$", "", t)
    t = _DISCIPLINE_WORDS.sub(" ", t)
    return re.sub(r"[^A-Z0-9]+", " ", t).strip()


def _box(v):
    return isinstance(v, (list, tuple)) and len(v) == 4 and all(isinstance(x, (int, float)) for x in v)


def _prefix(sheet_no) -> str:
    m = re.match(r"^([A-Z]{1,2})[-\s.]?\d", str(sheet_no or "").upper())
    return m.group(1) if m else ""


def _ours(sheet_no, disciplines) -> bool:
    """A sheet of the trade's discipline (PL1.1 is plumbing's P, EL1.01 electrical's E), or one with no letter prefix."""
    p = _prefix(sheet_no)
    return not p or any(p.startswith(d) for d in disciplines)


def plan_counts(graph: dict, record: dict, keys=None, disciplines=()) -> dict[str, dict]:
    """{normalized tag: {n, sheets:[{sheet_id, sheet, n}], marks:[{sheet_id, at:[x, y]}], left_out:{reason: n}}}
    for every tag drawn on the set (or only ``keys``, normalized). ``disciplines`` (sheet number prefixes, e.g. ("M", "H")
    for mechanical) keeps a tag to its trade's own plans when it is drawn there: an electrical plan tags the fan coils it
    powers, which is no second set of fan coils."""
    g = (graph or {}).get("graph", graph) or {}
    entities = (record or {}).get("entities") or {}
    want = {norm(k) for k in keys} if keys is not None else None

    role, number, views, blocks = {}, {}, defaultdict(list), defaultdict(list)
    for s in g.get("sheets") or []:
        role[s.get("key")] = str(s.get("role") or "unknown")
        number[s.get("key")] = s.get("sheet_no") or ""
    for eid, e in entities.items():
        f = e.get("facts") or {}
        if eid.startswith("sheet:"):
            sid = eid[6:]
            number[sid] = number.get(sid) or f.get("number") or ""
            role.setdefault(sid, str(f.get("role") or "unknown"))
            for v in f.get("views_read") or []:
                if _box(v.get("bbox")):
                    views[sid].append(v)
        elif e.get("kind") in ("legend", "note", "scope_key", "abbreviation", "row", "schedule"):
            for s in e.get("sources") or []:
                b = s.get("bbox_norm")
                if s.get("sheet_id") and _box(b) and s.get("via") != "drawn_tag" and (b[2] - b[0]) * (b[3] - b[1]) > 0.0004:
                    blocks[s["sheet_id"]].append(b)

    def counted_role(sid) -> str:
        r = role.get(sid) or role.get(str(sid).split("#")[0]) or "unknown"
        if r == "unknown" and any(re.search(r"\bPLAN\b", str(v.get("title") or ""), re.I) for v in views.get(sid, [])):
            return "plan"
        return r

    # tag -> floor -> sheet -> [occurrences]; enlarged kept apart
    placed = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    enlarged = defaultdict(lambda: defaultdict(list))
    left = defaultdict(lambda: defaultdict(int))
    foreign = defaultdict(list)
    tags = list(g.get("tags") or [])
    for t in tags:
        k = norm(t.get("key") or t.get("text"))
        if not k or (want is not None and k not in want):
            continue
        sid, b = t.get("sheet"), t.get("bbox")
        if disciplines and sid and not _ours(number.get(sid), disciplines):
            foreign[k].append((sid, b, t))
            continue
        if not sid or not _box(b):
            continue
        if t.get("in_table"):
            left[k]["schedule tables"] += 1
            continue
        r = counted_role(sid)
        if r not in PLAN_ROLES:
            left[k][REPORTED_ROLES.get(r, "other sheets")] += 1
            continue
        if any(_inside(b, x) for x in blocks.get(sid, [])):
            left[k]["legends and notes"] += 1
            continue
        view = next((v for v in views.get(sid, []) if _inside(b, v["bbox"])), None)
        if view is None:     # outside every titled box: the sheet's one plan view names the floor when there is one
            plans = [v for v in views.get(sid, []) if re.search(r"\bPLAN\b", str(v.get("title") or ""), re.I)]
            view = plans[0] if len(plans) == 1 else None
        title = str((view or {}).get("title") or "")
        at = [round((b[0] + b[2]) / 2, 5), round((b[1] + b[3]) / 2, 5)]
        occ = {"sheet_id": sid, "at": at}
        if view is not None and ENLARGED.search(title):
            enlarged[k][sid].append(occ)
            continue
        floor = _floor_key(title) if view is not None else ""
        placed[k][floor or f"sheet:{sid}"][sid].append(occ)

    for k, occ in foreign.items():
        if placed.get(k) or enlarged.get(k):
            left[k]["other trades' plans"] += len(occ)
            continue
        for sid, b, t in occ:      # the trade's own plans show none: these are the placements
            r = counted_role(sid)
            if t.get("in_table"):
                left[k]["schedule tables"] += 1
            elif r not in PLAN_ROLES:
                left[k][REPORTED_ROLES.get(r, "other sheets")] += 1
            elif any(_inside(b, x) for x in blocks.get(sid, [])):
                left[k]["legends and notes"] += 1
            else:
                placed[k][f"sheet:{sid}"][sid].append({"sheet_id": sid, "at": [round((b[0] + b[2]) / 2, 5), round((b[1] + b[3]) / 2, 5)]})

    out = {}
    for k in set(placed) | set(enlarged) | set(left):
        sheets, marks = [], []
        dup = 0
        for floor, by_sheet in placed.get(k, {}).items():
            best = max(by_sheet, key=lambda s: (len(by_sheet[s]), str(s)))
            for sid, occ in by_sheet.items():
                if sid == best:
                    sheets.append({"sheet_id": sid, "sheet": number.get(sid) or sid, "n": len(occ)})
                    marks.extend(occ)
                else:
                    dup += len(occ)
        lo = dict(left.get(k, {}))
        if dup:
            lo["same floor on another sheet"] = dup
        big = enlarged.get(k, {})
        if big:
            if sheets:
                lo["enlarged plans"] = sum(len(v) for v in big.values())
            else:
                for sid, occ in big.items():
                    sheets.append({"sheet_id": sid, "sheet": number.get(sid) or sid, "n": len(occ), "enlarged": True})
                    marks.extend(occ)
        sheets.sort(key=lambda x: str(x["sheet"]))
        out[k] = {"n": len(marks), "sheets": sheets, "marks": marks[:MAX_MARKS], "left_out": lo}
    # a short mark the graph's tag list does not carry (FD, CO): the record's own located tags, when it has them
    for eid, e in entities.items():
        if e.get("kind") != "code" and not eid.startswith("code:"):
            continue
        k = norm(eid.split(":", 1)[1].split("@")[0])
        if k in out or (want is not None and k not in want):
            continue
        f = e.get("facts") or {}
        located = sum(int(x.get("tags") or 0) for x in (f.get("drawn_in_views") or []) + (f.get("drawn_outside_views") or [])
                      if not disciplines or _ours(x.get("sheet"), disciplines))
        if not located:
            continue
        sheets = defaultdict(int)
        for x in (f.get("drawn_in_views") or []) + (f.get("drawn_outside_views") or []):
            sheets[(x.get("sheet_id"), x.get("sheet"))] += int(x.get("tags") or 0)
        marks = [{"sheet_id": src["sheet_id"], "at": [round((b[0] + b[2]) / 2, 5), round((b[1] + b[3]) / 2, 5)]}
                 for src in e.get("sources") or [] if src.get("via") == "drawn_tag" and src.get("sheet_id")
                 for b in [src.get("bbox_norm")] if _box(b) and counted_role(src["sheet_id"]) in PLAN_ROLES][:located]
        out[k] = {"n": located, "sheets": [{"sheet_id": sid, "sheet": no or sid, "n": n} for (sid, no), n in sorted(sheets.items(), key=lambda x: str(x[0][1]))],
                  "marks": marks, "left_out": {}, "from": "record"}
    return out


_QTY = re.compile(r"^(?:QTY|QUANTITY|NO\.?|NUMBER|COUNT|TOTAL(?:\s+QTY)?|#\s*REQ(?:UIRED)?|REQ(?:UIRED)?)$", re.I)


def scheduled_qty(headers, cells) -> int | None:
    """The quantity the schedule itself states for a row (a QTY / QUANTITY column), else None."""
    for h in headers or []:
        if _QTY.match(str(h).strip()):
            m = re.match(r"^\s*(\d{1,5})\s*$", str((cells or {}).get(h) or ""))
            if m:
                return int(m.group(1))
    return None


# where a schedule condition's count came from, as its estimate line says it: the schedule's own QTY column or its rows
# (a door type grouping doors 1, 3 and 5 is three doors), else the tags the Plan Indexer found on the plans
SCHEDULE_QTY_FROM = ("schedule", "plans")


def condition_schedule_unit(cond: dict) -> str:
    """The drawing unit for a condition made from a schedule. Older flooring
    conditions have a type but no explicit tool. A missing trade tool is unknown."""
    if not cond.get("schedule_row"):
        return ""
    kind = cond.get("measure_kind")
    if not kind and not cond.get("trade") and cond.get("flooring_type"):
        kind = "linear" if cond["flooring_type"] in ("base", "transition") else "area"
    return {"area": "sf", "linear": "lf", "count": "ea", "each": "ea", "volume": "cy"}.get(kind, "")


def condition_schedule_count(cond) -> tuple[float, str] | None:
    """The count a condition made from a schedule row (the Schedules tab's Yes) carries until something is counted on
    the plans: ``(n, "schedule" | "plans")``, else None.

    Only a counted condition (measure_kind "count": doors, windows, fixtures) has one; an area or a run is measured, and a
    schedule never says how much of it there is. Read from ``schedule_row.qty`` (written by Yes: the row's QTY column,
    the rows a door type groups, or the plan tags found), else, for a condition made before it was written, the marks
    the row groups (each a door or window of the schedule). A drawn or counted takeoff replaces it (the commit uses it
    only while the condition has nothing measured)."""
    if not isinstance(cond, dict) or str(cond.get("measure_kind") or "") != "count":
        return None
    row = cond.get("schedule_row")
    if not isinstance(row, dict):
        return None
    q = row.get("qty")
    if isinstance(q, (int, float)) and not isinstance(q, bool) and 0 < q <= 100000:
        src = row.get("qty_from") if row.get("qty_from") in SCHEDULE_QTY_FROM else "schedule"
        return float(q), src
    marks = [m for m in row.get("marks") or [] if str(m or "").strip()] if isinstance(row.get("marks"), list) else []
    if marks:
        return float(len(marks)), "schedule"
    return None


# the count a schedule condition carries until it is counted on the plans (condition_schedule_count):
# recorded on the scope item's measure as its count's method, so its estimate line says where the number came from
SCHEDULE_COUNT_METHODS = {"schedule": "schedule.count", "plans": "schedule.plan_tags"}
# what an export's line says of it (the bid sheet's note, the takeoff export's quantity note)
QTY_FROM_NOTE = {"schedule": "Count from the schedule, not counted on the plans yet",
                 "plans": "Count from the tags on the plans, not counted yet"}


def schedule_count_metadata(measure, cond_ids, schedule_counted: dict) -> None:
    """Mark ``measure.count`` as read from the schedule (or the plan tags) when every condition on the item has
    nothing counted yet and carries one; clear a mark left by an earlier commit once something was counted."""
    from measurement_metadata import MethodRef, QuantityMetadata
    srcs = {schedule_counted.get(cid) for cid in cond_ids}
    old = measure.quantity_metadata.get("count")
    if old and old.method and old.method.id in SCHEDULE_COUNT_METHODS.values():
        measure.quantity_metadata.pop("count")
    if not cond_ids or None in srcs or not measure.count:
        return
    src = "schedule" if "schedule" in srcs else "plans"
    measure.quantity_metadata["count"] = QuantityMetadata(dimension="count", unit="each", state="saved",
                                                          method=MethodRef(id=SCHEDULE_COUNT_METHODS[src], version="1"),
                                                          recorded_value=measure.count)


def schedule_count_source(measure) -> str:
    """"schedule" | "plans" when a scope item's count is the schedule's (no takeoff yet), else ""."""
    meta = (getattr(measure, "quantity_metadata", None) or {}).get("count")
    method = getattr(getattr(meta, "method", None), "id", "")
    return next((k for k, v in SCHEDULE_COUNT_METHODS.items() if v == method), "")
